"""9 Dec 2026: a client or internal escalation note may be verified on the PM's record that it was sent, and the project's PM may decide.

Where sending is not set up the work has no publication or receipts; its verified state rests on a `pmo_escalationsentrecord` for the
exact communication version of the work's current source, the request's current approving decision where one is needed, an approved latest
review where one is needed, and the factory's own observed verification. Where a publication exists the guard is exactly as before.
The decision guard also accepts the project's PM (a decision by 'PM'), beside the PMO Lead and the Head of PMO.
"""
from django.db import migrations

HEAD = "IF NEW.definition='pmo-escalation/v1' AND NEW.status='verified' AND NOT EXISTS("
OLD = HEAD + """
 SELECT 1 FROM documents_publication p JOIN documents_version v ON v.id=p.version_id JOIN documents_publicationjob j ON j.publication_id=p.id"""
NEW = HEAD + """
 SELECT 1 FROM pmo_escalationsentrecord sr JOIN documents_version v ON v.id=sr.version_id
 JOIN pmo_escalationdocumentbinding b ON b.version_id=v.id JOIN pmo_escalationrequest r ON r.id=b.request_id JOIN pmo_escalationprofile ep ON ep.id=r.profile_id
 JOIN documents_template t ON t.id=v.template_id
 JOIN workflows_factoryactivity fa ON fa.work_id=NEW.id AND fa.kind='ACT13' JOIN workflows_factoryattempt a ON a.activity_id=fa.id AND a.phase='observed'
 WHERE sr.case_id=NEW.case_id AND sr.source_head_id=NEW.source_head_id
 AND r.id=(psl_escalation_intake(NEW.source_head_id)->>'request_id')::bigint AND ep.id=(psl_escalation_intake(NEW.source_head_id)->>'profile_id')::bigint
 AND r.direction=NEW.request->>'direction' AND r.target=NEW.request->>'target'
 AND v.audience=CASE WHEN r.target='Client' THEN 'client' ELSE 'internal' END
 AND ((r.target<>'Client' AND b.decision_id IS NULL) OR EXISTS(SELECT 1 FROM pmo_escalationdecision d WHERE d.id=b.decision_id AND d.request_id=r.id
  AND d.id=(SELECT max(id) FROM pmo_escalationdecision WHERE request_id=r.id) AND d.verdict='approve' AND d.role IN ('PM','PMO Lead','Head of PMO')
  AND psl_escalation_grants(NEW.case_id,d.actor_id,ARRAY['issue.escalation_decide']) AND psl_escalation_authority(NEW.case_id,d.actor_id,d.role,d.delegated,d.authority)))
 AND ((v.audience<>'client' AND t.definition->'internal_review_required'='false'::jsonb AND NOT EXISTS(SELECT 1 FROM documents_controlledreview WHERE version_id=v.id))
  OR EXISTS(SELECT 1 FROM documents_controlledreview rv WHERE rv.version_id=v.id AND rv.id=(SELECT max(id) FROM documents_controlledreview WHERE version_id=v.id)
   AND rv.verdict='approve' AND rv.payload_sha256=v.payload_sha256 AND psl_escalation_grants(NEW.case_id,rv.actor_id,ARRAY['document.review_controlled'])))
 AND a.result->'verified'='true'::jsonb AND a.result->'issue_resolution_verified'='false'::jsonb AND a.result->'external_delivery_verified'='false'::jsonb
 AND a.result->>'head'=NEW.source_head_id::text AND a.result->>'verification_scope'='reviewed_escalation_communication'
 AND a.result->>'request'=r.id::text AND a.result->>'document_version'=v.id::text AND a.result->'publication'='null'::jsonb AND a.result->>'sent_record'=sr.id::text
 AND a.result->'decision'=COALESCE(to_jsonb(b.decision_id),'null'::jsonb))
 AND NOT EXISTS(
 SELECT 1 FROM documents_publication p JOIN documents_version v ON v.id=p.version_id JOIN documents_publicationjob j ON j.publication_id=p.id"""
ROLE_OLD = "d.verdict='approve' AND d.role IN ('PMO Lead','Head of PMO')"
ROLE_NEW = "d.verdict='approve' AND d.role IN ('PM','PMO Lead','Head of PMO')"


def swap(schema_editor, forward):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('psl_factory_identity()'::regprocedure)")
        ddl = cursor.fetchone()[0]
        cursor.execute("SELECT pg_get_functiondef('psl_escalation_document(bigint,bigint,bigint,bigint,bigint,bigint,jsonb,jsonb)'::regprocedure)")
        document = cursor.fetchone()[0]
    old, new = (OLD, NEW) if forward else (NEW, OLD)
    if ddl.count(old) != 1:
        raise RuntimeError('psl_factory_identity() has an unexpected escalation verification guard')
    schema_editor.execute(ddl.replace(old, new), params=None)
    old, new = (ROLE_OLD, ROLE_NEW) if forward else (ROLE_NEW, ROLE_OLD)
    if document.count(old) != 1:
        raise RuntimeError('psl_escalation_document() has an unexpected decision guard')
    schema_editor.execute(document.replace(old, new), params=None)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0127_leadership_publication_role_grants'), ('pmo', '0107_escalation_sent_record')]
    operations = [migrations.RunPython(lambda apps, editor: swap(editor, True), lambda apps, editor: swap(editor, False))]
