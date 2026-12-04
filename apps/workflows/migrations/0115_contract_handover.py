"""Accept the contract decision or the PM's receipt as the observed Support outcome."""
from django.db import migrations

START = " IF NEW.definition='delivery-handover/v1' AND NEW.status='verified' AND NOT EXISTS("
OLD_WHERE = "WHERE p.factory_work_id=NEW.id AND p.factory_source_id=NEW.source_head_id AND b.purpose='handover'"
LEGACY = OLD_WHERE + """
   AND EXISTS(SELECT 1 FROM pmo_deliverydossier d WHERE d.id=b.dossier_id AND NOT d.contract_handover
      AND NOT EXISTS(SELECT 1 FROM pmo_deliveryrecord t WHERE t.dossier_id=d.id AND t.kind='support_terms'))"""
NATIVE = START + """
  SELECT 1 FROM pmo_deliverydossier d JOIN pmo_baseline base ON base.case_id=d.case_id
  JOIN pmo_deliveryrecord terms ON terms.dossier_id=d.id AND terms.kind='support_terms'
  JOIN pmo_deliveryrecord outcome ON outcome.dossier_id=d.id
  JOIN workflows_factoryactivity fa ON fa.work_id=NEW.id AND fa.kind='ACT13'
  JOIN workflows_factoryattempt a ON a.activity_id=fa.id AND a.phase='observed'
  WHERE d.case_id=NEW.case_id AND d.id::text=NEW.request->>'dossier'
   AND base.signed_id IS NOT NULL AND terms.snapshot=jsonb_build_object('sow_id',base.sow_id,'signed_id',base.signed_id)
   AND terms.evidence_id=base.sow_id AND d.baseline->>'sow_id'=base.sow_id::text
   AND NOT EXISTS(SELECT 1 FROM pmo_deliveryrecord newer WHERE newer.dossier_id=d.id AND newer.kind=terms.kind AND newer.id>terms.id)
   AND a.result @> jsonb_build_object('verified',true,'verification_scope','project_contract_handover',
           'head',NEW.source_head_id,'dossier',d.id,'support_outcome',outcome.id,'support_required',terms.data->'required')
   AND EXISTS(SELECT 1 FROM core_audit log WHERE log.case_id=d.case_id AND log.actor_id=terms.actor_id
       AND log.action='delivery.support_terms' AND log.data=jsonb_build_object('record',terms.id,'dossier',d.id))
   AND ((terms.data->'required'='false'::jsonb AND outcome.id=terms.id)
    OR (terms.data->'required'='true'::jsonb AND outcome.kind='pm_support_receipt' AND outcome.parent_id=terms.id
        AND outcome.evidence_id=terms.evidence_id AND outcome.data=jsonb_build_object('received',true)
        AND EXISTS(SELECT 1 FROM core_audit log WHERE log.case_id=d.case_id AND log.actor_id=outcome.actor_id
            AND log.action='delivery.pm_support_receipt' AND log.data=jsonb_build_object('record',outcome.id,'dossier',d.id))
        AND EXISTS(SELECT 1 FROM pmo_deliveryrecord g JOIN pmo_deliveryrecord ar ON ar.dossier_id=g.dossier_id
            WHERE g.dossier_id=d.id AND g.kind IN ('go_live','go_live_reaffirmation') AND ar.kind='archive'
              AND outcome.snapshot=jsonb_build_object('terms_id',terms.id,'go_live_id',g.id,'archive_id',ar.id)
              AND NOT EXISTS(SELECT 1 FROM pmo_deliveryrecord n WHERE n.dossier_id=d.id AND
                ((n.kind='archive' AND n.id>ar.id) OR (n.kind IN ('go_live','go_live_reaffirmation') AND n.id>g.id)))) ))
 ) AND NOT EXISTS("""

def replace(schema_editor, forward):
    with schema_editor.connection.cursor() as c:
        c.execute("SELECT pg_get_functiondef('psl_factory_identity()'::regprocedure)")
        ddl = c.fetchone()[0]
        changes = ((START,NATIVE),(OLD_WHERE,LEGACY)) if forward else ((NATIVE,START),(LEGACY,OLD_WHERE))
        for old,new in changes:
            if ddl.count(old) != 1:
                raise RuntimeError('The installed handover verification rule differs from the expected migration.')
            ddl = ddl.replace(old, new)
        c.execute(ddl)

def apply(apps, schema_editor):
    replace(schema_editor, True)

def undo(apps, schema_editor):
    replace(schema_editor, False)

class Migration(migrations.Migration):
    dependencies = [('workflows', '0114_weekly_client_sources'), ('pmo', '0091_contract_support')]
    operations = [migrations.RunPython(apply, undo)]
