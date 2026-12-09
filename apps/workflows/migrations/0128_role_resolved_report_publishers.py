"""9 Dec 2026 (live, D-245): the weekly report and client minutes publisher is the project's PM from Who does what.

Since D-218 the organisation's execution setting names nobody: the application resolves the weekly report's preparer and
publisher and the minutes publisher as the project's PM from the current `D05.role_principal_assignments`. The PostgreSQL
guards still compared the publisher with the person named in the stored setting, which is empty, so every reviewed weekly
report and client minutes publication was refused with "Exact same-case registered factory publication references required".

This is the change workflows 0124 (D-238) made for the leadership report. A named person is still checked exactly as before.
Only where the setting names nobody, it is the organisation's own setting (recorded when it was put in force or copied to the
project) and the case is operational, the person must hold the PM role in the project's current Who does what. Every other
condition of each guard is unchanged.
"""
from django.db import migrations


def held_by_pm(setting, field, person, case='w.case_id', policy='p.id'):
    return (f"({setting}->'{field}'='null'::jsonb AND psl_leadership_org_setting({case},{policy})"
            f" AND psl_leadership_d05_holder({case},{person},'PM'))")


# Weekly report: preparer and publisher (pmo-weekly-report/v1 resolves both from the PM).
REPORTING_OLD = " AND cfg->>'executor_id'=publisher::text AND cfg->>'preparer_id'=v.created_by_id::text"
REPORTING_NEW = (" AND (cfg->>'executor_id'=publisher::text OR " + held_by_pm('cfg', 'executor_id', 'publisher') + ")"
                 " AND (cfg->>'preparer_id'=v.created_by_id::text OR " + held_by_pm('cfg', 'preparer_id', 'v.created_by_id') + ")")

# Client minutes publication (pmo-minutes/v1 resolves the publisher from the PM).
MINUTES_SCOPE_OLD = "     AND NEW.actor_id=(psl_schedules_values(p.id)->0->>'executor_id')::bigint"
MINUTES_SCOPE_NEW = ("     AND (NEW.actor_id=(psl_schedules_values(p.id)->0->>'executor_id')::bigint OR "
                     + held_by_pm('psl_schedules_values(p.id)->0', 'executor_id', 'NEW.actor_id') + ")")

# Client minutes verification by its publication receipts.
MINUTES_VERIFIED_OLD = "      AND p.actor_id=(psl_schedules_values(NEW.policy_id)->0->>'executor_id')::bigint"
MINUTES_VERIFIED_NEW = ("      AND (p.actor_id=(psl_schedules_values(NEW.policy_id)->0->>'executor_id')::bigint OR "
                        + held_by_pm('psl_schedules_values(NEW.policy_id)->0', 'executor_id', 'p.actor_id',
                                     'NEW.case_id', 'NEW.policy_id') + ")")

SWAPS = [
    ('psl_reporting_principals(bigint,bigint,bigint)', REPORTING_OLD, REPORTING_NEW),
    ('psl_publication_factory_scope()', MINUTES_SCOPE_OLD, MINUTES_SCOPE_NEW),
    ('psl_factory_identity()', MINUTES_VERIFIED_OLD, MINUTES_VERIFIED_NEW),
]


def swap(schema_editor, forward):
    for signature, before, after in SWAPS:
        with schema_editor.connection.cursor() as cursor:
            cursor.execute('SELECT pg_get_functiondef(%s::regprocedure)', [signature])
            ddl = cursor.fetchone()[0]
        old, new = (before, after) if forward else (after, before)
        if new in ddl:
            continue
        if ddl.count(old) != 1:
            raise RuntimeError(f'{signature} has an unexpected publisher check')
        schema_editor.execute(ddl.replace(old, new), params=None)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0127_leadership_publication_role_grants')]
    operations = [
        migrations.RunPython(lambda apps, editor: swap(editor, True), lambda apps, editor: swap(editor, False)),
    ]
