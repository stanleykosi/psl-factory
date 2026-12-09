"""9 Dec 2026: a client weekly report may be verified on the PM's record that it was sent.

Where sending is not set up the work has no publication or receipts; its verified state rests on a `pmo_weeklysentrecord` for the
exact approved report version of the work's current source, an approved latest review that passes the same document and review
checks as before, and the factory's own observed verification. Where a publication exists the guard is exactly as before.
"""
from django.db import migrations

HEAD = "IF NEW.definition='pmo-weekly-report/v1' AND NEW.status='verified' AND NOT EXISTS("
OLD = HEAD + """
  SELECT 1 FROM documents_publication p JOIN documents_version v ON v.id=p.version_id"""
NEW = HEAD + """
  SELECT 1 FROM pmo_weeklysentrecord sr JOIN documents_version v ON v.id=sr.version_id
  JOIN documents_controlledreview rv ON rv.version_id=v.id
  JOIN workflows_factoryactivity fa ON fa.work_id=NEW.id AND fa.kind='ACT13'
  JOIN workflows_factoryattempt a ON a.activity_id=fa.id AND a.phase='observed'
  WHERE sr.case_id=NEW.case_id AND sr.source_head_id=NEW.source_head_id
   AND psl_reporting_document(NEW.id,NEW.source_head_id,v.id)
   AND rv.verdict='approve' AND rv.payload_sha256=v.payload_sha256
   AND rv.id=(SELECT max(id) FROM documents_controlledreview WHERE version_id=v.id)
   AND psl_reporting_review(NEW.case_id,rv.id)
   AND a.result->'verified'='true'::jsonb AND a.result->>'head'=NEW.source_head_id::text AND a.result->>'document_version'=v.id::text
   AND a.result->'publication'='null'::jsonb AND a.result->>'sent_record'=sr.id::text
   AND a.result->'complete_project_coverage'='false'::jsonb AND a.result->'external_delivery_verified'='false'::jsonb
   AND a.result->'business_approval_granted'='false'::jsonb)
 AND NOT EXISTS(
  SELECT 1 FROM documents_publication p JOIN documents_version v ON v.id=p.version_id"""


def swap(schema_editor, forward):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('psl_factory_identity()'::regprocedure)")
        ddl = cursor.fetchone()[0]
    old, new = (OLD, NEW) if forward else (NEW, OLD)
    if ddl.count(old) != 1:
        raise RuntimeError('psl_factory_identity() has an unexpected weekly report verification guard')
    schema_editor.execute(ddl.replace(old, new), params=None)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0123_minutes_verified_by_recorded_send'), ('pmo', '0103_weekly_sent_record')]
    operations = [migrations.RunPython(lambda apps, editor: swap(editor, True), lambda apps, editor: swap(editor, False))]
