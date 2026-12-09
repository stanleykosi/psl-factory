"""PSL allows Tola to read meeting notes and transcripts (D-250, 9 Dec 2026).

The permission is one value of the minutes line's execution setting (`OPS.factory_minutes_execution`, `extraction_provider`):
`tola_notes_v1` lets the line's agent step read the PM's notes and suggest the summary, decisions and actions; the PM confirms or
changes them. It is put in force the same way the organisation's execution settings are (apps/policy/execution_settings.py): a
new version on the home workspace and as the organisation's rule, on a recorded `policy_decision` citing the approval, then the
same version on every existing project that follows the organisation's rule. A project that switched on its own version keeps it.

    manage.py apply_minutes_reading --tenant psl [--apply]
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import add_evidence, event

from . import execution_settings, organisation_rules, scopes

LINE = 'pmo-minutes/v1'
READING = 'tola_notes_v1'
APPROVAL = 'PSL approval relayed by the design engineer, 9 Dec 2026'
REGISTERED = 'policy.minutes_reading_in_force'


def component():
    return execution_settings.component(LINE)


def current_value(tenant):
    """(the organisation's current minutes setting value, or the platform default when it has none)."""
    from .services import reference_values

    source = execution_settings.organisation_sources(tenant).get(component())
    return (reference_values(source.configuration)[0] if source else execution_settings.value_for(LINE)), source


def plan(tenant):
    """(organisation already allows it, [(project, 'follows' | 'current' | 'own')]) without changing anything."""
    value, source = current_value(tenant)
    allowed = source is not None and value.get('extraction_provider') == READING
    rule_set = organisation_rules.current_set(tenant, False)
    rows = []
    if rule_set is None:
        raise ValidationError(f'"{tenant}" has no home workspace for organisation rules (operational organisations only).')
    for case in Case.objects.filter(tenant=tenant, synthetic=False, kind='project').exclude(pk=rule_set.home_id).order_by('created_at', 'pk'):
        if source is not None and allowed and organisation_rules._holds(case, source):
            rows.append((case, 'current'))
        elif organisation_rules.has_own(case, component(), refresh=[component()]):
            rows.append((case, 'own'))
        else:
            rows.append((case, 'follows'))
    return allowed, rows


@transaction.atomic
def put_in_force(tenant):
    """The organisation's minutes setting with Tola's reading allowed, on its home and as its rule; True when a new version was set."""
    from .operator_drafts import draft_operator_policy
    from .services import transition

    value, source = current_value(tenant)
    if source is not None and value.get('extraction_provider') == READING:
        return False
    rule_set = organisation_rules.current_set(tenant, False)
    home, applier = rule_set.home, rule_set.applier
    organisation_rules._grant(applier, home)
    value = dict(value, extraction_provider=READING)
    decision = add_evidence(applier, home.pk, 'policy_decision',
                            'Tola may read meeting notes and transcripts and suggest the summary, decisions and actions; the '
                            f'project manager confirms or changes them and nothing is recorded until then. {APPROVAL}. '
                            'Set as the minutes line\'s execution setting (extraction_provider tola_notes_v1), organisation-wide.',
                            f'minutes-reading:{tenant}')
    now = timezone.now()
    own = draft_operator_policy(applier, home.pk, component(), value, decision.pk, now)
    transition(applier, own.pk, 'validated')
    transition(applier, own.pk, 'active')
    event(applier, home, execution_settings.IN_FORCE, configuration=own.pk, component=component())
    twin = draft_operator_policy(applier, home.pk, component(), value, decision.pk, now)
    transition(applier, twin.pk, 'validated')
    created = scopes.create(applier, twin.pk, 'organization', tenant, [])
    scopes.transition(applier, created.pk, 'validated')
    scopes.transition(applier, created.pk, 'active')
    event(applier, home, REGISTERED, configuration=own.pk, source=created.pk, evidence=decision.pk, approval=APPROVAL)
    return True


def apply_to_existing_projects(tenant):
    """The organisation's version on every project that follows the organisation's rule (a project's own version is kept)."""
    return organisation_rules.apply_to_existing_projects(tenant, False, components={component()}, refresh=[component()])
