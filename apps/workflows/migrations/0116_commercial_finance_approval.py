"""5 Dec 2026: a bid's costing approvals are PM, Head of PMO, Finance, then CEO (design engineer decision).

The bid line's verification guard pinned the three approvals PM, Head of PMO, CEO. It now accepts the four-approval
chain, and the three-approval one only where the CEO approved before this migration took effect (a bid approved under
the earlier chain). This migration's applied time is also the cut-over `apps.pmo.commercial.required_roles` reads.
"""
from django.db import migrations

COUNT = "AND jsonb_array_length(s.snapshot->'costing_decisions')=3 AND NOT EXISTS("
ROLES = "AND cd.role=CASE item.nth WHEN 1 THEN 'PM' WHEN 2 THEN 'Head of PMO' WHEN 3 THEN 'CEO' END"
NEW_COUNT = """AND (jsonb_array_length(s.snapshot->'costing_decisions')=4 OR jsonb_array_length(s.snapshot->'costing_decisions')=3
     AND NOT EXISTS(SELECT 1 FROM pmo_commercialdecision late WHERE late.id::text=s.snapshot->'costing_decisions'->>2
      AND late.created_at>=COALESCE((SELECT m.applied FROM django_migrations m WHERE m.app='workflows'
       AND m.name='0116_commercial_finance_approval'),'-infinity'::timestamptz))) AND NOT EXISTS("""
NEW_ROLES = """AND cd.role=CASE WHEN jsonb_array_length(s.snapshot->'costing_decisions')=3
       THEN CASE item.nth WHEN 1 THEN 'PM' WHEN 2 THEN 'Head of PMO' WHEN 3 THEN 'CEO' END
       ELSE CASE item.nth WHEN 1 THEN 'PM' WHEN 2 THEN 'Head of PMO' WHEN 3 THEN 'Finance' WHEN 4 THEN 'CEO' END END"""


def replace(schema_editor, forward):
    with schema_editor.connection.cursor() as c:
        c.execute("SELECT pg_get_functiondef('psl_factory_identity()'::regprocedure)")
        ddl = c.fetchone()[0]
        changes = ((COUNT, NEW_COUNT), (ROLES, NEW_ROLES)) if forward else ((NEW_COUNT, COUNT), (NEW_ROLES, ROLES))
        for old, new in changes:
            if ddl.count(old) != 1:
                raise RuntimeError('The installed bid verification rule differs from the expected migration.')
            ddl = ddl.replace(old, new)
        c.execute(ddl)


def apply(apps, schema_editor):
    replace(schema_editor, True)


def undo(apps, schema_editor):
    replace(schema_editor, False)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0115_contract_handover')]
    operations = [migrations.RunPython(apply, undo)]
