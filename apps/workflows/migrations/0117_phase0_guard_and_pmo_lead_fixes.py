"""Phase 0 database guard fixes (7 Dec 2026).

1. Restore 0110's assigned Finance preparer branch in `psl_schedules_grants`, which 0113 inadvertently overwrote,
   while preserving 0113's `policy.read` and adding Finance Lead BU actions (`bu.read`, `bu.private.read`,
   `bu.calculate`, `bu.capture`).
2. Update `psl_factory_identity()` so bid costing step 2 accepts PSL's canonical `PMO Lead` role alongside legacy
   `Head of PMO` records.
3. Harden `psl_reporting_document()` (0114) to parse `content.body` through exception-safe `psl_escalation_json(...)`
   rather than raw `content.body::jsonb`.
"""
from importlib import import_module

from django.db import migrations

ROLE_GUARDS = import_module('apps.workflows.migrations.0105_finance_lead_role_guards')
PREPARER = import_module('apps.workflows.migrations.0110_factory_preparer')
POLICY_READ = import_module('apps.workflows.migrations.0113_finance_lead_policy_read')

BU_ACTIONS = ('bu.calculate', 'bu.capture', 'bu.private.read', 'bu.read')
FINANCE_LEAD_ACTIONS = tuple(sorted(set(POLICY_READ.FINANCE_LEAD_ACTIONS) | set(BU_ACTIONS)))

BID_ROLES_OLD = (
    "AND cd.role=CASE WHEN jsonb_array_length(s.snapshot->'costing_decisions')=3\n"
    "       THEN CASE item.nth WHEN 1 THEN 'PM' WHEN 2 THEN 'Head of PMO' WHEN 3 THEN 'CEO' END\n"
    "       ELSE CASE item.nth WHEN 1 THEN 'PM' WHEN 2 THEN 'Head of PMO' WHEN 3 THEN 'Finance' WHEN 4 THEN 'CEO' END END"
)
BID_ROLES_NEW = (
    "AND (CASE WHEN jsonb_array_length(s.snapshot->'costing_decisions')=3 THEN\n"
    "        CASE item.nth WHEN 1 THEN cd.role='PM' WHEN 2 THEN cd.role IN ('PMO Lead','Head of PMO') WHEN 3 THEN cd.role='CEO' ELSE FALSE END\n"
    "       ELSE\n"
    "        CASE item.nth WHEN 1 THEN cd.role='PM' WHEN 2 THEN cd.role IN ('PMO Lead','Head of PMO') WHEN 3 THEN cd.role='Finance' WHEN 4 THEN cd.role='CEO' ELSE FALSE END END)"
)


def install_role_guards(lead_actions, include_assigned, schema_editor):
    listed = ','.join(f"'{action}'" for action in lead_actions)
    assigned = ','.join(f"'{action}'" for action in PREPARER.ASSIGNED_ACTIONS)
    for name in ROLE_GUARDS.FUNCTIONS:
        extra = ROLE_GUARDS.ROLE % listed
        if name == 'psl_schedules_grants' and include_assigned:
            extra += PREPARER.ASSIGNED % assigned
        schema_editor.execute(ROLE_GUARDS.definition(name, extra), params=None)


def update_bid_roles(schema_editor, forward):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('psl_factory_identity()'::regprocedure)")
        ddl = cursor.fetchone()[0]
    old, new = (BID_ROLES_OLD, BID_ROLES_NEW) if forward else (BID_ROLES_NEW, BID_ROLES_OLD)
    if ddl.count(old) == 1:
        schema_editor.execute(ddl.replace(old, new), params=None)


def update_reporting_json(schema_editor, forward):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('psl_reporting_document(bigint,bigint,bigint)'::regprocedure)")
        ddl = cursor.fetchone()[0]
    old, new = ('content.body::jsonb', 'psl_escalation_json(content.body)')
    if not forward:
        old, new = new, old
    if old in ddl:
        schema_editor.execute(ddl.replace(old, new), params=None)


def update_delivery_ui_guards(schema_editor, forward):
    pairs = [
        (
            'psl_delivery_ui_verified(bigint,bigint)',
            'AND EXISTS(SELECT 1 FROM core_case WHERE id=d.case_id AND synthetic)',
            "AND (EXISTS(SELECT 1 FROM core_case WHERE id=d.case_id AND synthetic) OR (v.adapter NOT LIKE 'synthetic-%' AND COALESCE(v.result->>'source_receipt','') NOT LIKE 'synthetic:%'))",
        ),
        (
            'psl_delivery_ui_verification_guard()',
            'OR NOT EXISTS(SELECT 1 FROM core_case WHERE id=d.case_id AND synthetic)',
            "OR (NOT EXISTS(SELECT 1 FROM core_case WHERE id=d.case_id AND synthetic) AND (NEW.adapter LIKE 'synthetic-%' OR COALESCE(NEW.result->>'source_receipt','') LIKE 'synthetic:%'))",
        ),
    ]
    with schema_editor.connection.cursor() as cursor:
        for sig, old_sql, new_sql in pairs:
            cursor.execute("SELECT pg_get_functiondef(%s::regprocedure)", [sig])
            ddl = cursor.fetchone()[0]
            src, dst = (old_sql, new_sql) if forward else (new_sql, old_sql)
            if src in ddl:
                schema_editor.execute(ddl.replace(src, dst), params=None)


def forwards(apps, schema_editor):
    install_role_guards(FINANCE_LEAD_ACTIONS, True, schema_editor)
    update_bid_roles(schema_editor, True)
    update_reporting_json(schema_editor, True)
    update_delivery_ui_guards(schema_editor, True)


def backwards(apps, schema_editor):
    update_delivery_ui_guards(schema_editor, False)
    update_reporting_json(schema_editor, False)
    update_bid_roles(schema_editor, False)
    install_role_guards(POLICY_READ.FINANCE_LEAD_ACTIONS, False, schema_editor)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0116_commercial_finance_approval')]
    operations = [migrations.RunPython(forwards, backwards)]
