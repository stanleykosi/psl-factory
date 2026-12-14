"""Restore current change assurance and exact workbook sources lost in workflows 0088.

0088 rebuilt psl_factory_identity from the 0080 snapshot. Repair only the
affected expressions in the installed guard, preserving later workflow changes.
"""
from django.db import migrations


# The clauses introduced by pmo 0050 and finance 0073, respectively.
CLAUSES = (
    (1, "cc.execution_ids=b.execution_ids AND cc.pm_signature_id<>cc.client_signature_id",
     "cc.execution_ids=b.execution_ids AND psl_change_assurance_claim(cc,a.result)"),
    (2, "UNION SELECT (item->>'evidence_id')::bigint FROM jsonb_array_elements(s.payload->'items') item) exact_sources",
     "UNION SELECT (item->>'evidence_id')::bigint FROM jsonb_array_elements(s.payload->'items') item "
     "UNION SELECT (pin.value->>'id')::bigint FROM jsonb_each(coalesce(s.payload->'workbook_chain','{}'::jsonb)-'unit') "
     "pin WHERE pin.value<>'null'::jsonb) exact_sources"),
)
# Mark each repaired clause so rollback preserves any pre-existing repairs.
MARK = "/* workflows.0141 */ "


def restore(schema_editor, *, reverse):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('psl_factory_identity()'::regprocedure)")
        installed = cursor.fetchone()[0]
    updated = installed
    for expected, previous, current in CLAUSES:
        if installed.count(previous) + installed.count(current) != expected:
            raise RuntimeError("Unexpected change or workbook verification clause in psl_factory_identity()")
        if reverse:
            updated = updated.replace(MARK + current, previous)
        else:
            updated = updated.replace(previous, MARK + current)
    if updated != installed:
        schema_editor.execute(updated, params=None)


def forwards(apps, schema_editor):
    restore(schema_editor, reverse=False)


def backwards(apps, schema_editor):
    restore(schema_editor, reverse=True)


class Migration(migrations.Migration):
    dependencies = [
        ("workflows", "0140_usage_review_protocol"),
        ("pmo", "0050_change_client_applicability"),
    ]
    operations = [migrations.RunPython(forwards, backwards)]
