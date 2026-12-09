"""9 Dec 2026: client minutes may be verified on the PM's record that they were sent.

Where sending is not set up the work has no publication or receipts; its verified state rests on a `pmo_minutessentrecord`
for the exact reviewed minutes version of the work's current source. Where a publication exists the guard is exactly as before.
"""
from django.db import migrations

OLD = """='false'::jsonb OR EXISTS(
     SELECT 1 FROM documents_publication p JOIN documents_controlledreview r ON r.id=p.review_id JOIN documents_version v ON v.id=p.version_id"""
NEW = """='false'::jsonb OR EXISTS(
     SELECT 1 FROM pmo_minutessentrecord sr JOIN documents_controlledreview r2 ON r2.version_id=sr.version_id
     WHERE sr.version_id=(a.result->>'document_version')::bigint AND sr.case_id=NEW.case_id AND sr.source_head_id=NEW.source_head_id
      AND a.result->'publication'='null'::jsonb AND r2.verdict='approve'
      AND r2.id=(SELECT max(id) FROM documents_controlledreview WHERE version_id=sr.version_id)) OR EXISTS(
     SELECT 1 FROM documents_publication p JOIN documents_controlledreview r ON r.id=p.review_id JOIN documents_version v ON v.id=p.version_id"""


def swap(schema_editor, forward):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('psl_factory_identity()'::regprocedure)")
        ddl = cursor.fetchone()[0]
    old, new = (OLD, NEW) if forward else (NEW, OLD)
    if ddl.count(old) != 1:
        raise RuntimeError('psl_factory_identity() has an unexpected minutes verification guard')
    schema_editor.execute(ddl.replace(old, new), params=None)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0122_engagement_automatic_assignment'), ('pmo', '0100_minutes_sent_record')]
    operations = [migrations.RunPython(lambda apps, editor: swap(editor, True), lambda apps, editor: swap(editor, False))]
