"""9-10 Dec 2026 (live, D-245): where the sending setting names nobody, the publisher is the project's PM from Who does what.

Since D-218 the organisation's execution setting names nobody, and the escalation setting stores no person either; the
application resolves the person by role from the project's current `D05.role_principal_assignments`. The PostgreSQL guards
still compared the publisher (and preparer) with the person named in the stored setting, which is empty, so every reviewed
weekly report, client minutes and escalation publication was refused with "Exact same-case registered factory publication
references required".

Design engineer decision (10 Dec 2026, "yes to all your questions"): a named person is still checked exactly as before. Only
where the setting names nobody, the publisher (and the weekly and escalation preparer) must be the project's single active PM
in the current Who does what (`psl_project_pm`). Nobody else is accepted, not even the PMO Lead, and two PMs accept neither.
Every other condition of each guard is unchanged. Guards changed:
- weekly report: `psl_reporting_principals` (publication and verification),
- client minutes: the `pmo-minutes/v1` branch of `psl_publication_factory_scope` and its verification in `psl_factory_identity`,
- escalation: `psl_escalation_document` (publication and verification).
"""
from django.db import migrations

PROJECT_PM = """
CREATE OR REPLACE FUNCTION psl_project_pm(cid uuid) RETURNS bigint LANGUAGE sql STABLE AS $$
 SELECT CASE WHEN count(DISTINCT pm.uid)=1 THEN min(pm.uid) END FROM (
  SELECT (r->>'user_id')::bigint uid FROM policy_configuration pc, LATERAL psl_reporting_refs(pc.id) r
  WHERE pc.case_id=cid AND pc.component='D05.role_principal_assignments' AND psl_reporting_policy(cid,pc.id)
   AND r->>'role'='PM' AND psl_reporting_role(cid,(r->>'user_id')::bigint,pc.id,'PM')) pm;
$$;
"""


def named_or_pm(named, person, case):
    """The named person, or the project's single PM where the setting names nobody."""
    return f"({named}={person}::text OR ({named} IS NULL AND {person}=psl_project_pm({case})))"


SWAPS = [
    # Weekly report: preparer and publisher.
    ('psl_reporting_principals(bigint,bigint,bigint)',
     " AND cfg->>'executor_id'=publisher::text AND cfg->>'preparer_id'=v.created_by_id::text",
     " AND " + named_or_pm("cfg->>'executor_id'", 'publisher', 'w.case_id')
     + " AND " + named_or_pm("cfg->>'preparer_id'", 'v.created_by_id', 'w.case_id')),
    # Client minutes publication.
    ('psl_publication_factory_scope()',
     "     AND NEW.actor_id=(psl_schedules_values(p.id)->0->>'executor_id')::bigint",
     "     AND " + named_or_pm("(psl_schedules_values(p.id)->0->>'executor_id')", 'NEW.actor_id', 'w.case_id')),
    # Client minutes verification by its publication receipts.
    ('psl_factory_identity()',
     "      AND p.actor_id=(psl_schedules_values(NEW.policy_id)->0->>'executor_id')::bigint",
     "      AND " + named_or_pm("(psl_schedules_values(NEW.policy_id)->0->>'executor_id')", 'p.actor_id', 'NEW.case_id')),
    # Escalation publisher.
    ('psl_escalation_document(bigint,bigint,bigint,bigint,bigint,bigint,jsonb,jsonb)',
     " AND cfg.content->>'executor_id'=publisher_id_arg::text",
     " AND " + named_or_pm("cfg.content->>'executor_id'", 'publisher_id_arg', 'w.case_id')),
    # Escalation preparer.
    ('psl_escalation_document(bigint,bigint,bigint,bigint,bigint,bigint,jsonb,jsonb)',
     "psl_escalation_grants(w.case_id,(cfg.content->>'preparer_id')::bigint,",
     "psl_escalation_grants(w.case_id,COALESCE((cfg.content->>'preparer_id')::bigint,psl_project_pm(w.case_id)),"),
]


def swap(schema_editor, forward):
    if forward:
        schema_editor.execute(PROJECT_PM, params=None)
    for signature, before, after in (SWAPS if forward else reversed(SWAPS)):
        with schema_editor.connection.cursor() as cursor:
            cursor.execute('SELECT pg_get_functiondef(%s::regprocedure)', [signature])
            ddl = cursor.fetchone()[0]
        old, new = (before, after) if forward else (after, before)
        if new in ddl:
            continue
        if ddl.count(old) != 1:
            raise RuntimeError(f'{signature} has an unexpected publisher check')
        schema_editor.execute(ddl.replace(old, new), params=None)
    if not forward:
        schema_editor.execute('DROP FUNCTION psl_project_pm(uuid)', params=None)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0127_leadership_publication_role_grants')]
    operations = [
        migrations.RunPython(lambda apps, editor: swap(editor, True), lambda apps, editor: swap(editor, False)),
    ]
