"""Lines 11–18 PostgreSQL guards (9 Dec 2026; D-238):

1. Line 11 (Leadership report): accept D-218 organisation execution settings where preparer_id / executor_id are null
   (resolved via D05 PMO Lead), accept PMO Lead role actions for draft/review/publish, and accept CEO standalone read
   access on leadership distribution/access checks.
2. Line 15 (Go-live acceptance): update psl_gl_attestation() to accept PM's GoLiveSentRecord (sent_record_id) when
   factory client sending is not set up, mirroring D-233 SowSentRecord, while preserving strict publication-receipt
   validation when receipt_id is used.
3. Shared 6-role DB guards (psl_schedules_grants): preserve 0117's Finance Lead + assigned preparer branches and add
   PMO Lead, Finance Lead closure confirmation, and CTO standalone decision/verification actions so DB triggers align
   with apps/identity/factory_access.py.
"""
from importlib import import_module

from django.db import migrations


PRIOR_LEADERSHIP = import_module('apps.workflows.migrations.0103_leadership_department_scope')
PRIOR_PHASE0 = import_module('apps.workflows.migrations.0117_phase0_guard_and_pmo_lead_fixes')
PRIOR_ROLES = import_module('apps.workflows.migrations.0105_finance_lead_role_guards')
PRIOR_PREPARER = import_module('apps.workflows.migrations.0110_factory_preparer')

FINANCE_LEAD_EXTRA = ('delivery.read', 'delivery.finance_confirm')
FINANCE_LEAD_ACTIONS = tuple(sorted(set(PRIOR_PHASE0.FINANCE_LEAD_ACTIONS) | set(FINANCE_LEAD_EXTRA)))

PMO_LEAD_ACTIONS = (
    'case.read', 'change.manage', 'change.read', 'delivery.closure_decide', 'delivery.planning_decide',
    'delivery.read', 'delivery.source', 'delivery.verify', 'document.draft', 'document.publish',
    'document.read', 'document.request_review', 'document.review_controlled', 'emergency.authorize',
    'emergency.decide', 'emergency.followup', 'emergency.manage', 'emergency.read',
    'emergency.record_outcome', 'emergency.retrospective_decide', 'emergency.review',
    'evidence.add', 'factory.execute', 'factory.read', 'factory.start', 'meeting.read',
    'issue.read', 'report.draft', 'report.read',
)

CTO_ACTIONS = (
    'case.read', 'change.read', 'delivery.read', 'delivery.verify', 'document.read',
    'emergency.authorize', 'emergency.decide', 'emergency.read', 'emergency.retrospective_decide',
    'emergency.review', 'evidence.add', 'factory.read', 'pmo.gate_verify',
)

ROLE_BRANCH_TEMPLATE = """
  OR (EXISTS(SELECT 1 FROM auth_user WHERE id=uid AND is_active)
   AND actions <@ ARRAY[{actions}]::text[]
   AND EXISTS(SELECT 1 FROM core_case home
    JOIN core_case assigned ON assigned.tenant=home.tenant AND assigned.synthetic=home.synthetic AND assigned.kind='project'
    JOIN identity_staffmembership membership ON membership.case_id=assigned.id
    WHERE home.id=cid AND home.kind='project' AND membership.user_id=uid AND membership.active
     AND membership.mode='{mode}' AND membership.role='{role}'))"""

LEADERSHIP_SQL = r"""
CREATE OR REPLACE FUNCTION psl_leadership_ceo(cid uuid, uid bigint) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT EXISTS(
  SELECT 1 FROM core_case home
  JOIN core_case assigned ON assigned.tenant=home.tenant AND assigned.synthetic=home.synthetic AND assigned.kind='project'
  JOIN identity_staffmembership membership ON membership.case_id=assigned.id
  JOIN auth_user staff ON staff.id=membership.user_id AND staff.is_active
  WHERE home.id=cid AND home.kind='project' AND membership.user_id=uid AND membership.active
    AND membership.mode='standalone' AND membership.role='ceo'
 );
$$;

CREATE OR REPLACE FUNCTION psl_leadership_org_setting(cid uuid, pid bigint) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT EXISTS(
  SELECT 1 FROM core_case c JOIN core_audit a ON a.case_id=c.id
  WHERE c.id=cid AND NOT c.synthetic
    AND a.action IN ('policy.execution_settings_in_force', 'policy.organisation_rule_copied')
    AND a.data->>'configuration'=pid::text
 );
$$;

CREATE OR REPLACE FUNCTION psl_leadership_d05_holder(cid uuid, uid bigint, role_name text) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT EXISTS(
  SELECT 1 FROM policy_configuration pc
  WHERE pc.case_id=cid AND pc.component='D05.role_principal_assignments'
    AND psl_reporting_policy(cid, pc.id)
    AND psl_reporting_role(cid, uid, pc.id, role_name)
 );
$$;

CREATE OR REPLACE FUNCTION psl_leadership_role_grants(cid uuid, uid bigint, actions text[]) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT psl_reporting_grants(cid, uid, actions)
  OR COALESCE((
   SELECT actions <@ ARRAY['case.read','report.read','factory.start','evidence.add','document.receive:internal','document.receive:management']::text[]
       OR (lead_role='pmo-lead' AND actions <@ ARRAY[
           'case.read','report.read','report.draft','factory.start','factory.execute','factory.manage',
           'evidence.add','meeting.read','issue.read','change.read',
           'document.read','document.draft','document.request_review','document.publish','document.review_controlled',
           'document.receive:internal','document.receive:management'
       ]::text[])
   FROM psl_leadership_lead(cid, uid) lead_role WHERE lead_role IS NOT NULL), false)
  OR (psl_leadership_ceo(cid, uid) AND actions <@ ARRAY[
      'case.read','report.read','document.read','document.receive:internal','document.receive:management'
  ]::text[]);
$$;

CREATE OR REPLACE FUNCTION psl_leadership_principals(wid bigint, vid bigint, publisher bigint) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT EXISTS(
  SELECT 1 FROM workflows_factorywork w
  JOIN documents_version v ON v.id=vid
  JOIN policy_configuration p ON p.id=w.policy_id
  JOIN pmo_minutesreportbinding b ON b.version_id=v.id,
  LATERAL psl_reporting_refs(p.id) cfg
  WHERE w.id=wid AND p.component='OPS.factory_leadership_execution'
    AND psl_reporting_policy(w.case_id, p.id)
    AND cfg->>'definition'='pmo-leadership-report/v1'
    AND cfg->'enabled'='true'::jsonb
    AND (cfg->>'executor_id'=publisher::text
         OR (cfg->'executor_id'='null'::jsonb AND psl_leadership_org_setting(w.case_id, p.id)
             AND psl_leadership_d05_holder(w.case_id, publisher, 'PMO Lead')))
    AND (cfg->>'preparer_id'=v.created_by_id::text
         OR (cfg->'preparer_id'='null'::jsonb AND psl_leadership_org_setting(w.case_id, p.id)
             AND psl_leadership_d05_holder(w.case_id, v.created_by_id, 'PMO Lead')))
    AND psl_leadership_role_grants(w.case_id, publisher, ARRAY['case.read','report.read','factory.execute','document.publish'])
    AND psl_leadership_role_grants(w.case_id, v.created_by_id, ARRAY['case.read','report.read','factory.execute','report.draft','document.draft','evidence.add'])
    AND psl_leadership_access(w.case_id, publisher, b.manifest)
    AND psl_leadership_access(w.case_id, v.created_by_id, b.manifest)
 );
$$;

CREATE OR REPLACE FUNCTION psl_leadership_distribution(cid uuid, vid bigint, pins jsonb, recipients jsonb, retention integer) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT EXISTS(
  SELECT 1 FROM documents_version v JOIN pmo_minutesreportbinding b ON b.version_id=v.id
  WHERE v.id=vid AND v.audience IN ('internal','management')
    AND jsonb_array_length(recipients)>0
    AND pins ?& ARRAY['D11.template_storage_retention_rules','D11.recipient_grant_refs','OPS.leadership_audience']
    AND pins-ARRAY['D11.template_storage_retention_rules','D11.recipient_grant_refs','OPS.leadership_audience']='{}'::jsonb
    AND NOT EXISTS(SELECT 1 FROM jsonb_each_text(pins) pin WHERE NOT EXISTS(
        SELECT 1 FROM policy_configuration p WHERE p.id=pin.value::bigint AND p.component=pin.key AND psl_reporting_policy(cid,p.id)))
    AND EXISTS(SELECT 1 FROM pmo_periodreport report, LATERAL psl_reporting_refs((pins->>'OPS.leadership_audience')::bigint) purpose
        WHERE report.id=b.report_id AND (purpose->(report.kind||':'||v.audience)) @> recipients AND recipients @> (purpose->(report.kind||':'||v.audience)))
    AND recipients=COALESCE((SELECT jsonb_agg(DISTINCT (r->>'user_id')::bigint ORDER BY (r->>'user_id')::bigint)
        FROM psl_reporting_refs((pins->>'D11.recipient_grant_refs')::bigint) r WHERE r->>'audience'=v.audience),'[]'::jsonb)
    AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements_text(recipients) r
        WHERE NOT psl_leadership_role_grants(cid, r::bigint, ARRAY['document.receive:'||v.audience])
           OR NOT psl_leadership_access(cid, r::bigint, b.manifest))
    AND EXISTS(SELECT 1 FROM psl_reporting_refs((pins->>'D11.template_storage_retention_rules')::bigint) storage
        WHERE storage->>'retention_days'=retention::text AND storage->'template_ids' @> jsonb_build_array(v.template_id))
 );
$$;
"""

GL_ATTESTATION_SQL = r"""
CREATE OR REPLACE FUNCTION psl_gl_attestation(r pmo_deliveryrecord) RETURNS boolean LANGUAGE plpgsql VOLATILE AS $$
DECLARE a jsonb:=r.data->'attestation'; d pmo_deliverydossier; c pmo_deliverycandidate;
 req core_evidence; rel pmo_deliveryrecord; rec documents_publicationreceipt;
 sr pmo_golivesentrecord;
 v documents_version; b pmo_deliverydocumentbinding; old pmo_deliveryrecord;
 s jsonb; e core_evidence; role text; k text; mode text:=COALESCE(r.data->>'mode','fresh_signatures');
 allowed bigint[]:=ARRAY[r.id]; previous_id bigint; released timestamptz; signed timestamptz;
 use_sent boolean:=COALESCE(r.data ? 'sent_record_id', false);
 delivery_key text:=CASE WHEN COALESCE(r.data ? 'sent_record_id', false) THEN 'sent_record_id' ELSE 'receipt_id' END;
BEGIN
 IF r.kind NOT IN ('go_live','go_live_reaffirmation') OR a IS NULL THEN RETURN false; END IF;
 IF NOT psl_gl_keys(r.data,CASE WHEN r.kind='go_live' THEN
  ARRAY[delivery_key,'pm_signature_id','client_signature_id','note','authority','attestation'] ELSE
  ARRAY[delivery_key,'pm_signature_id','client_signature_id','note','authority','attestation','mode','previous_acceptance_id'] END)
  OR jsonb_typeof(r.data->'note')<>'string' OR length(btrim(r.data->>'note')) NOT BETWEEN 1 AND 4000
  OR NOT psl_gl_keys(a,ARRAY['protocol','purpose','case_id','dossier_id','candidate','release','report','signatures','attesting_actor_id'])
  OR a->>'protocol'<>'go-live-attestation/v1' OR a->>'purpose'<>'go_live_business_acceptance'
  OR NOT psl_gl_keys(a->'signatures',ARRAY['PM','Client']) OR mode NOT IN ('fresh_signatures','metadata_binding')
 THEN RETURN false; END IF;
 FOREACH k IN ARRAY ARRAY[delivery_key,'pm_signature_id','client_signature_id'] LOOP
  IF NOT psl_gl_integer(r.data->k) THEN RETURN false; END IF;
 END LOOP;
 FOREACH k IN ARRAY ARRAY['dossier_id','attesting_actor_id'] LOOP
  IF NOT psl_gl_integer(a->k) THEN RETURN false; END IF;
 END LOOP;
 IF NOT psl_gl_integer(a->'candidate'->'id') OR NOT psl_gl_integer(a->'release'->'id')
  OR NOT psl_gl_integer(a->'candidate'->'requirements'->'id') OR NOT psl_gl_integer(a->'candidate'->'requirements'->'version') THEN RETURN false; END IF;
 FOREACH k IN ARRAY ARRAY['document_id','version_id','number',delivery_key] LOOP
  IF NOT psl_gl_integer(a->'report'->k) THEN RETURN false; END IF;
 END LOOP;
 SELECT * INTO STRICT d FROM pmo_deliverydossier WHERE id=r.dossier_id;
 SELECT * INTO STRICT c FROM pmo_deliverycandidate WHERE id=d.candidate_id AND case_id=d.case_id;
 SELECT * INTO STRICT req FROM core_evidence WHERE id=c.requirements_id AND case_id=d.case_id;
 SELECT * INTO STRICT rel FROM pmo_deliveryrecord WHERE dossier_id=d.id AND kind='release_outcome';
 IF use_sent THEN
  SELECT * INTO STRICT sr FROM pmo_golivesentrecord WHERE id=(r.data->>'sent_record_id')::bigint AND dossier_id=d.id AND case_id=d.case_id;
  SELECT * INTO STRICT v FROM documents_version WHERE id=sr.version_id;
  IF a->'report'<>jsonb_build_object('document_id',v.document_id,'version_id',v.id,'number',v.number,'payload_sha256',v.payload_sha256,'sent_record_id',sr.id)
  THEN RETURN false; END IF;
 ELSE
  SELECT rr.* INTO STRICT rec FROM documents_publicationreceipt rr WHERE rr.id=(r.data->>'receipt_id')::bigint;
  SELECT vv.* INTO STRICT v FROM documents_version vv JOIN documents_publication p ON p.version_id=vv.id WHERE p.id=rec.publication_id;
  IF a->'report'<>jsonb_build_object('document_id',v.document_id,'version_id',v.id,'number',v.number,'payload_sha256',v.payload_sha256,'receipt_id',rec.id)
   OR rec.payload_sha256<>v.payload_sha256 OR rec.payload<>v.payload
  THEN RETURN false; END IF;
 END IF;
 SELECT * INTO STRICT b FROM pmo_deliverydocumentbinding WHERE version_id=v.id AND dossier_id=d.id AND purpose='go_live';
 IF a->'case_id'<>to_jsonb(d.case_id::text) OR a->'dossier_id'<>to_jsonb(d.id) OR a->'attesting_actor_id'<>to_jsonb(r.actor_id)
  OR a->'candidate'<>jsonb_build_object('id',c.id,'reference',c.reference,'requirements',jsonb_build_object('id',req.id,'version',req.version,'sha256',req.sha256))
  OR a->'release'<>jsonb_build_object('id',rel.id,'external_ref',rel.data->'external_ref','released_at',rel.data->'released_at')
  OR b.snapshot<>r.snapshot OR r.snapshot->>'outcome_id'<>rel.id::text OR v.audience<>'client'
  OR NOT EXISTS(SELECT 1 FROM documents_document dd WHERE dd.id=v.document_id AND dd.case_id=d.case_id AND dd.current_id=v.id)
  OR NOT psl_schedules_grants(d.case_id,r.actor_id,ARRAY['case.read','delivery.manage'])
  OR NOT psl_schedules_authority_current(d.case_id,r.data->'authority')
  OR NOT psl_schedules_role_current(d.case_id,r.actor_id,r.data->'authority','PM')
 THEN RETURN false; END IF;
 IF r.kind='go_live' THEN
  IF r.parent_id IS DISTINCT FROM rel.id OR NOT psl_gl_keys(r.data->'authority',ARRAY['D05.role_principal_assignments']) THEN RETURN false; END IF;
 ELSE
  IF NOT psl_gl_keys(r.data->'authority',ARRAY['D05.role_principal_assignments','D05.decision_action_matrix'])
   OR NOT psl_schedules_policy_current(d.case_id,(r.data->'authority'->>'D05.decision_action_matrix')::bigint)
   OR NOT EXISTS(SELECT 1 FROM psl_reporting_refs((r.data->'authority'->>'D05.decision_action_matrix')::bigint) ref,
       LATERAL jsonb_array_elements(ref->'rules') rule WHERE rule->>'role'='PM' AND rule->'actions' ? 'reaffirm_go_live')
  THEN RETURN false; END IF;
  SELECT * INTO STRICT old FROM pmo_deliveryrecord WHERE id=r.parent_id AND dossier_id=d.id AND kind IN ('go_live','go_live_reaffirmation');
  IF r.data->'previous_acceptance_id'<>to_jsonb(old.id) OR r.id<=old.id OR r.created_at<old.created_at
   OR EXISTS(SELECT 1 FROM pmo_deliveryrecord later WHERE later.dossier_id=d.id AND later.kind IN ('go_live','go_live_reaffirmation') AND later.id>old.id AND later.id<r.id)
  THEN RETURN false; END IF;
 END IF;
 IF EXISTS(SELECT 1 FROM pmo_deliveryrecord closed WHERE closed.dossier_id=d.id AND closed.kind='closure' AND closed.id<r.id) THEN RETURN false; END IF;
 IF mode='metadata_binding' THEN
  IF r.kind<>'go_live_reaffirmation' OR (old.data->delivery_key) IS DISTINCT FROM (r.data->delivery_key)
   OR (old.data->'pm_signature_id') IS DISTINCT FROM (r.data->'pm_signature_id')
   OR (old.data->'client_signature_id') IS DISTINCT FROM (r.data->'client_signature_id') OR old.snapshot<>r.snapshot
   OR (old.data ? 'attestation' AND ((old.data->'attestation')-'attesting_actor_id')<>(a-'attesting_actor_id')) THEN RETURN false; END IF;
  IF EXISTS(SELECT 1 FROM jsonb_each(a->'signatures') sig WHERE (sig.value->>'signed_at')::timestamptz>old.created_at) THEN RETURN false; END IF;
  previous_id:=old.id;
  WHILE previous_id IS NOT NULL LOOP
   SELECT * INTO STRICT old FROM pmo_deliveryrecord WHERE id=previous_id;
   EXIT WHEN old.kind NOT IN ('go_live','go_live_reaffirmation');
   allowed:=array_append(allowed,old.id); previous_id:=old.parent_id;
  END LOOP;
 END IF;
 released:=(a->'release'->>'released_at')::timestamptz;
 FOREACH role IN ARRAY ARRAY['PM','Client'] LOOP
  s:=a->'signatures'->role;
  IF NOT psl_gl_keys(s,ARRAY['evidence','source_system','source_reference','decision_id','decision_version','signer_reference','purpose','signed_at'])
   OR s->>'purpose'<>'go_live_business_acceptance' THEN RETURN false; END IF;
  FOREACH k IN ARRAY ARRAY['source_system','source_reference','decision_id','decision_version','signer_reference'] LOOP
   IF jsonb_typeof(s->k)<>'string' OR (s->>k)!~'^[A-Za-z0-9][A-Za-z0-9._:/@+ -]{0,239}$' OR btrim(s->>k)<>s->>k THEN RETURN false; END IF;
  END LOOP;
  IF jsonb_typeof(s->'signed_at')<>'string' OR (s->>'signed_at')!~'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}:\d{2})$' THEN RETURN false; END IF;
  signed:=(s->>'signed_at')::timestamptz;
  IF signed<=released OR signed>statement_timestamp() THEN RETURN false; END IF;
  IF NOT psl_gl_integer(s->'evidence'->'id') OR NOT psl_gl_integer(s->'evidence'->'version') THEN RETURN false; END IF;
  SELECT * INTO STRICT e FROM core_evidence WHERE id=(r.data->>(CASE role WHEN 'PM' THEN 'pm_signature_id' ELSE 'client_signature_id' END))::bigint AND case_id=d.case_id AND kind='signature';
  IF s->'evidence'<>jsonb_build_object('id',e.id,'version',e.version,'sha256',e.sha256)
   OR EXISTS(SELECT 1 FROM pmo_gaterecord g WHERE g.evidence_id=e.id AND g.kind IN ('uat_product_manager','uat_product_owner','uat_client'))
   OR EXISTS(SELECT 1 FROM pmo_deliveryrecord used JOIN pmo_deliverydossier dd ON dd.id=used.dossier_id
       WHERE dd.case_id=d.case_id AND used.kind IN ('go_live','go_live_reaffirmation') AND NOT (used.id=ANY(allowed))
       AND (used.data->>'pm_signature_id'=e.id::text OR used.data->>'client_signature_id'=e.id::text
        OR EXISTS(SELECT 1 FROM jsonb_each(used.data->'attestation'->'signatures') sig WHERE
          sig.value->'source_system'=s->'source_system' AND sig.value->'source_reference'=s->'source_reference'
          AND sig.value->'decision_id'=s->'decision_id' AND sig.value->'decision_version'=s->'decision_version')))
  THEN RETURN false; END IF;
 END LOOP;
 RETURN r.evidence_id=(r.data->>'pm_signature_id')::bigint AND r.data->>'pm_signature_id'<>r.data->>'client_signature_id';
EXCEPTION WHEN OTHERS THEN RETURN false;
END $$;
"""


def _install_extended_schedules_grants(schema_editor):
    finance_list = ','.join(f"'{action}'" for action in FINANCE_LEAD_ACTIONS)
    assigned_list = ','.join(f"'{action}'" for action in PRIOR_PREPARER.ASSIGNED_ACTIONS)
    pmo_list = ','.join(f"'{action}'" for action in PMO_LEAD_ACTIONS)
    cto_list = ','.join(f"'{action}'" for action in CTO_ACTIONS)
    body = (
        PRIOR_ROLES.ROLE % finance_list
        + PRIOR_PREPARER.ASSIGNED % assigned_list
        + ROLE_BRANCH_TEMPLATE.format(actions=pmo_list, mode='lead', role='pmo-lead')
        + ROLE_BRANCH_TEMPLATE.format(actions=cto_list, mode='standalone', role='cto')
    )
    schema_editor.execute(PRIOR_ROLES.definition('psl_schedules_grants', body), params=None)


def _update_leadership_access(schema_editor, forward):
    old = "OR lead_scope AND psl_leadership_lead(project_id,uid) IS NOT NULL)"
    new = "OR lead_scope AND (psl_leadership_lead(project_id,uid) IS NOT NULL OR psl_leadership_ceo(project_id,uid)))"
    src, dst = (old, new) if forward else (new, old)
    PRIOR_LEADERSHIP.update(
        schema_editor,
        'psl_leadership_access(uuid,bigint,jsonb)',
        lambda sql: sql.replace(src, dst) if src in sql else sql,
    )


def _update_leadership_review(schema_editor, forward):
    old = "psl_reporting_grants(cid,rv.actor_id,ARRAY['case.read','document.review_controlled'])"
    new = "psl_leadership_role_grants(cid,rv.actor_id,ARRAY['case.read','document.review_controlled'])"
    src, dst = (old, new) if forward else (new, old)
    PRIOR_LEADERSHIP.update(
        schema_editor,
        'psl_leadership_review(uuid,bigint,bigint)',
        lambda sql: sql.replace(src, dst) if src in sql else sql,
    )


GL_IDENTITY_OLD = """ IF NEW.definition='delivery-go-live/v1' AND NEW.status='verified' AND NOT EXISTS(
  SELECT 1 FROM documents_publication p JOIN documents_publicationreceipt r ON r.publication_id=p.id
  JOIN documents_version v ON v.id=p.version_id JOIN pmo_deliverydocumentbinding b ON b.version_id=v.id
  JOIN pmo_deliveryrecord g ON g.dossier_id=b.dossier_id AND g.kind IN ('go_live','go_live_reaffirmation')
  JOIN core_evidence pm ON pm.id=(g.data->>'pm_signature_id')::bigint
  JOIN core_evidence client ON client.id=(g.data->>'client_signature_id')::bigint
  JOIN core_evidence head ON head.id=NEW.source_head_id
  JOIN workflows_factoryactivity fa ON fa.work_id=NEW.id AND fa.kind='ACT13'
  JOIN workflows_factoryattempt a ON a.activity_id=fa.id AND a.phase='observed'
  WHERE p.factory_work_id=NEW.id AND p.factory_source_id=NEW.source_head_id AND b.purpose='go_live' AND v.audience='client'
   AND b.dossier_id=(NEW.request->>'dossier')::bigint AND g.data->>'receipt_id'=r.id::text AND g.snapshot=b.snapshot
   AND b.data=(head.body::jsonb->'inputs')-'template_id' AND v.template_id=(head.body::jsonb->'inputs'->>'template_id')::bigint
   AND pm.case_id=NEW.case_id AND client.case_id=NEW.case_id AND pm.kind='signature' AND client.kind='signature' AND pm.id<>client.id
   AND a.result->'verified'='true'::jsonb AND a.result->>'acceptance'=g.id::text
   AND a.result->>'document_version'=v.id::text AND a.result->>'head'=NEW.source_head_id::text)
 THEN RAISE EXCEPTION 'Observed exact native go-live acceptance, distinct actual signature evidence and source-bound client receipt required'; END IF;"""

GL_IDENTITY_NEW = """ IF NEW.definition='delivery-go-live/v1' AND NEW.status='verified' AND NOT EXISTS(
  SELECT 1 FROM pmo_deliverydocumentbinding b
  JOIN documents_version v ON v.id=b.version_id
  JOIN pmo_deliveryrecord g ON g.dossier_id=b.dossier_id AND g.kind IN ('go_live','go_live_reaffirmation')
  JOIN core_evidence pm ON pm.id=(g.data->>'pm_signature_id')::bigint
  JOIN core_evidence client ON client.id=(g.data->>'client_signature_id')::bigint
  JOIN core_evidence head ON head.id=NEW.source_head_id
  JOIN workflows_factoryactivity fa ON fa.work_id=NEW.id AND fa.kind='ACT13'
  JOIN workflows_factoryattempt a ON a.activity_id=fa.id AND a.phase='observed'
  LEFT JOIN documents_publication p ON p.version_id=v.id AND p.factory_work_id=NEW.id AND p.factory_source_id=NEW.source_head_id
  LEFT JOIN documents_publicationreceipt r ON r.publication_id=p.id AND g.data->>'receipt_id'=r.id::text
  LEFT JOIN pmo_golivesentrecord sr ON sr.version_id=v.id AND sr.dossier_id=b.dossier_id AND sr.case_id=NEW.case_id AND g.data->>'sent_record_id'=sr.id::text
  WHERE b.purpose='go_live' AND v.audience='client'
   AND b.dossier_id=(NEW.request->>'dossier')::bigint AND g.snapshot=b.snapshot
   AND (r.id IS NOT NULL OR sr.id IS NOT NULL)
   AND b.data=(head.body::jsonb->'inputs')-'template_id' AND v.template_id=(head.body::jsonb->'inputs'->>'template_id')::bigint
   AND pm.case_id=NEW.case_id AND client.case_id=NEW.case_id AND pm.kind='signature' AND client.kind='signature' AND pm.id<>client.id
   AND a.result->'verified'='true'::jsonb AND a.result->>'acceptance'=g.id::text
   AND a.result->>'document_version'=v.id::text AND a.result->>'head'=NEW.source_head_id::text)
 THEN RAISE EXCEPTION 'Observed exact native go-live acceptance, distinct actual signature evidence and source-bound client receipt required'; END IF;"""


def _update_factory_identity_go_live(schema_editor, forward):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('psl_factory_identity()'::regprocedure)")
        ddl = cursor.fetchone()[0]
    old, new = (GL_IDENTITY_OLD, GL_IDENTITY_NEW) if forward else (GL_IDENTITY_NEW, GL_IDENTITY_OLD)
    if new in ddl:
        return
    if ddl.count(old) != 1:
        raise RuntimeError('psl_factory_identity() has an unexpected delivery-go-live verification guard')
    schema_editor.execute(ddl.replace(old, new), params=None)


def forwards(apps, schema_editor):
    schema_editor.execute(LEADERSHIP_SQL, params=None)
    _update_leadership_access(schema_editor, True)
    _update_leadership_review(schema_editor, True)
    schema_editor.execute(GL_ATTESTATION_SQL, params=None)
    _update_factory_identity_go_live(schema_editor, True)
    _install_extended_schedules_grants(schema_editor)


def backwards(apps, schema_editor):
    _update_factory_identity_go_live(schema_editor, False)
    _update_leadership_review(schema_editor, False)
    _update_leadership_access(schema_editor, False)
    PRIOR_PHASE0.install_role_guards(PRIOR_PHASE0.FINANCE_LEAD_ACTIONS, True, schema_editor)


class Migration(migrations.Migration):
    dependencies = [
        ('workflows', '0123_minutes_verified_by_recorded_send'),
        ('pmo', '0101_go_live_sent_record'),
    ]
    operations = [migrations.RunPython(forwards, backwards)]
