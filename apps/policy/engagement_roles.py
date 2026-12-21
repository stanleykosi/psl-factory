"""Who confirms the PM and who registers a new engagement: one company-wide rule (design engineer decision, 8 Dec 2026).

The PMO Lead confirms the project manager (`D11.engagement_assignment`, assignment_roles ['PMO Lead']); the PM does the rest,
including registering the project identifier (`D11.project_identifiers`, registration_roles ['PM'], planned start and client
contact required). PSL is to confirm these two choices. No synthetic allowance.

They are set once for the organisation through the organisation-rules mechanism (apps/policy/organisation_rules.py), exactly
as the execution settings are (apps/policy/execution_settings.py): the set-up account puts each rule in force on the home
workspace and registers an identical copy as the organisation's rule, on a recorded `policy_decision`. Every new project then
gets a copy when it is created, and an existing project that has no rule of its own gets one when its engagement starts
(`ensure`) or with `manage.py apply_engagement_roles --tenant <key> --apply`. A project's own newer version still wins:
nothing here replaces a rule a project already has.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.services import add_evidence, event

from . import organisation_rules, scopes
from .engagement_validators import ASSIGN, REGISTER

COMPONENTS = frozenset([ASSIGN, REGISTER])
IN_FORCE = 'policy.engagement_roles_in_force'

VALUES = {
    ASSIGN: {'assignment_roles': ['PMO Lead'], 'allow_synthetic': False},
    REGISTER: {'registration_roles': ['PM'], 'namespace': 'psl:project-id', 'format': 'ascii_token', 'max_length': 120,
               'case_sensitive': False, 'allow_synthetic': False,
               'required_details': {'planned_start': True, 'client_contact': True}},
}


def organisation_sources(tenant, synthetic=False):
    return {source.configuration.component: source
            for source in organisation_rules.active_sources(tenant, synthetic, components=COMPONENTS)
            if source.configuration.component in COMPONENTS}


def plan(tenant):
    """[(component, 'set' | 'kept')]: what putting the two rules in force would do."""
    present = organisation_sources(tenant)
    return [(name, 'kept' if name in present else 'set') for name in VALUES]


@transaction.atomic
def put_in_force(tenant):
    """The company-wide engagement rules on the home workspace, by the set-up account; returns the components set.

    Only for an operational organisation, and only for a rule the organisation has no rule for yet.
    """
    from .operator_drafts import draft_operator_policy
    from .services import resolve, transition

    rule_set = organisation_rules.current_set(tenant, False)
    if rule_set is None:
        raise ValidationError(f'"{tenant}" has no home workspace for organisation rules (operational organisations only).')
    home, applier = rule_set.home, rule_set.applier
    present = organisation_sources(tenant)
    missing = [name for name in VALUES if name not in present]
    if not missing:
        return []
    organisation_rules._grant(applier, home)
    decision = add_evidence(applier, home.pk, 'policy_decision',
                            'Who confirms the project manager and who registers a new engagement, organisation-wide '
                            '(design engineer decision, 8 Dec 2026; PSL to confirm): the PMO Lead confirms the PM, the PM '
                            'registers the project; planned start and client contact are required. No synthetic '
                            f'allowance. Rules: {", ".join(missing)}.', f'engagement-roles:{tenant}')
    now = timezone.now()
    for name in missing:
        if resolve(name, home).status != 'ACTIVE':
            own = draft_operator_policy(applier, home.pk, name, VALUES[name], decision.pk, now)
            transition(applier, own.pk, 'validated')
            transition(applier, own.pk, 'active')
            event(applier, home, IN_FORCE, configuration=own.pk, component=name)
        twin = draft_operator_policy(applier, home.pk, name, VALUES[name], decision.pk, now)
        transition(applier, twin.pk, 'validated')
        source = scopes.create(applier, twin.pk, 'organization', tenant, [])
        scopes.transition(applier, source.pk, 'validated')
        scopes.transition(applier, source.pk, 'active')
    event(applier, home, 'policy.engagement_roles_registered', components=missing, evidence=decision.pk)
    return missing


def apply_to_existing_projects(tenant):
    return organisation_rules.apply_to_existing_projects(tenant, False, components=COMPONENTS)


def ensure(case):
    """Give this project the company-wide rules it lacks, when its engagement starts. Never replaces a rule it has.

    An operational project of an organisation with a home workspace only. Anything the copy refuses leaves the project
    as it was: the plain Setup refusal then applies.
    """
    if case.synthetic or case.kind != 'project':
        return []
    from .services import _resolve
    wanted = [name for name in VALUES if _resolve(name, case).status == 'MISSING']
    if not wanted:
        return []
    rule_set = organisation_rules.current_set(case.tenant, False)
    if rule_set is None or case.pk == rule_set.home_id:
        return []
    try:
        with transaction.atomic():
            put_in_force(case.tenant)
            sources = [s for name, s in organisation_sources(case.tenant).items()
                       if name in wanted and not organisation_rules.has_own(case, name)]
            if not sources:
                return []
            applied, _ = organisation_rules._apply(rule_set, case, sources,
                                                   'Company-wide engagement rules applied when the engagement started')
            case.refresh_from_db()
            return [config.component for config in applied]
    except (ValidationError, PermissionDenied):
        return []
