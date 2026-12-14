"""Bind new usage invoices to their exact specialist protocol at insertion."""
from django.db import migrations


KEYS = "ARRAY['mode','coverage','preparation','reference','due_date','existing_invoice']"
PREVIOUS = f"psl_usage_keys(NEW.request,{KEYS})"
# The existing trigger compares the complete preparation snapshot with the
# native record. Check the protocol against that same record, never a client flag.
# Absence and JSON null are distinct. Retain old identities on UPDATE.
VERSIONED = f"""(psl_usage_keys(NEW.request - 'usage_review',{KEYS})
 AND NEW.request->'usage_review' IS NOT DISTINCT FROM (
   SELECT CASE WHEN p.kind='usage' THEN '"v1"'::jsonb END
   FROM finance_billingpreparation p WHERE p.id=NEW.preparation_id))"""


def install(schema_editor, before, after):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('psl_factory_preparation_work_guard()'::regprocedure)")
        definition = cursor.fetchone()[0]
    if definition.count(before) != 1:
        raise RuntimeError('Unexpected invoice preparation guard')
    schema_editor.execute(definition.replace(before, after), params=None)


def forwards(apps, schema_editor):
    install(schema_editor, PREVIOUS, VERSIONED)


def backwards(apps, schema_editor):
    install(schema_editor, VERSIONED, PREVIOUS)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0139_merge_finance_reviews_and_receipts')]
    operations = [migrations.RunPython(forwards, backwards)]
