"""Organisation-wide execution settings for every Factory line (design engineer decision, 6 Dec 2026; D-218).

Every line's agent work reads its execution profile (`OPS.factory_*_execution`) and, for the governed coordinator, the
coordination setting (`OPS.factory_coordinator`). An operational organisation had none of them, so no line could run.
Here they are set once for the organisation through the organisation-rules mechanism (apps/policy/organisation_rules.py):
the set-up account puts each line's setting in force on the home workspace and registers an identical copy as the
organisation's rule, on a recorded `policy_decision`; every new project gets a copy when it is created and existing
projects get one with `manage.py apply_execution_settings --tenant <key> --apply` (only where a project never had a
version of its own, which is kept).

The values are ENGINEERING DEFAULTS, not PSL business policy: the governed coordinator, and the limits the platform's
fixtures (fixtures/factory-*.json) already use. Business choices a fixture carries (an accounting allocation mode or
audience, a template, a submission route) are left empty, so a line that needs one waits for it.

People are never stored. A setting leaves every person field empty and the line's person is resolved by role at each
run from the project's current Who does what (`D05.role_principal_assignments`): the project manager for project lines,
Finance for Finance lines, the PMO Lead for the leadership report. A reassignment takes effect at the next run, and the
work's bound profile never changes (no `policy_changed` stop). Where Who does what names nobody in the role, the work waits
with a plain message naming the role; it never falls back to another person. The governed coordinator's accountable
person is the person the work already runs as (who must hold the line's execute permission there).

Synthetic organisations keep their seeded settings: nothing here applies to them.
"""
import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Audit
from apps.core.services import add_evidence, event

from . import organisation_rules, scopes

COORDINATOR = 'OPS.factory_coordinator'
GOVERNED = 'governed_factory_v1'
IN_FORCE = 'policy.execution_settings_in_force'
COPIED = 'policy.organisation_rule_copied'
PM, FINANCE, PMO_LEAD = 'PM', 'Finance', 'PMO Lead'
FIELDS = ('information_resolver_id', 'executor_id', 'preparer_id')
FIELD_LABELS = {'information_resolver_id': 'Information resolver', 'executor_id': 'Publisher',
                'preparer_id': 'Preparer'}
ROLE_LABELS = {PM: 'project manager', FINANCE: 'Finance lead', PMO_LEAD: 'PMO lead'}

# 11 Dec 2026: every line's AI work allowance is the highest value the settings allow (the schemas and the Setup form cap it
# here); the cap stays as a runaway guard. An engineering default, not PSL business policy.
MAX_TOKENS = 1000000

# 24 Dec 2026 (design engineer decision, finding P69): a line works from a record for 31 days, not 24 hours (D-218's earlier
# default), on every line. An engineering default, not PSL business policy; the age limits in Finance's own rules are separate.
RECORD_AGE_SECONDS = 31 * 86400

# The platform's engineering defaults for a line with no fixture of its own (the values its tests run on).
LIMITS = {'max_steps': 40, 'max_tokens': MAX_TOKENS, 'tokens_per_call': 100, 'max_children': 100, 'max_depth': 1,
          'lease_seconds': 120, 'max_age_seconds': RECORD_AGE_SECONDS}

# line -> (fixture or None, the people resolved by role: {field: D05 role}). Only fields a line uses are resolved.
# The commercial line has no information step of its own; its PM is named resolver too (6 Dec decision).
LINES = {
    'process-handoff/v1': ('factory-native-station', {'information_resolver_id': PM}),
    'pmo-issues/v1': ('factory-issues', {}),
    'pmo-leadership-report/v1': ('factory-leadership', {'preparer_id': PMO_LEAD, 'executor_id': PMO_LEAD}),
    'finance-ledger/v1': (None, {}),
    'finance-bu/v1': ('factory-bu', {}),
    'engagement/v1': ('factory-engagement', {}),
    'pmo-minutes/v1': (None, {'executor_id': PM}),
    # 9 Dec 2026 (Line 9): the PM prepares the escalation note and records its send, as on the weekly report. Where the factory's own
    # sending is set up, the database guard (escalation_factory_guard) still reads the publisher named in the project's own setting.
    'pmo-escalation/v1': ('factory-escalation', {'preparer_id': PM, 'executor_id': PM}),
    'pmo-weekly-report/v1': ('factory-reporting', {'preparer_id': PM, 'executor_id': PM}),
    'finance-schedules/v1': (None, {}),
    'finance-ppe/v1': (None, {}),
    'finance-forecast/v1': ('factory-forecast', {'preparer_id': FINANCE, 'executor_id': FINANCE}),
    'finance-payroll/v1': ('factory-payroll', {}),
    'pmo-emergency/v1': ('factory-emergency', {'preparer_id': PM, 'executor_id': PM}),
    'pmo-change/v1': ('factory-change', {'preparer_id': PM, 'executor_id': PM}),
    'rfp-response/v1': ('factory-rfp', {'information_resolver_id': PM, 'executor_id': PM}),
    'finance-accounts/v1': ('factory-accounting', {'information_resolver_id': FINANCE, 'executor_id': FINANCE}),
    'pmo-finance/v1': (None, {'information_resolver_id': PM, 'executor_id': FINANCE}),
    'planning/v1': ('factory-planning', {}),
    'commercial/v1': ('factory-commercial', {'information_resolver_id': PM, 'executor_id': PM}),
    'delivery-release/v1': ('factory-delivery', {}),
    'delivery-hypercare/v1': ('factory-hypercare', {}),
    'delivery-archive/v1': ('factory-archive', {'executor_id': PM}),
    'delivery-handover/v1': ('factory-handover', {'executor_id': PM}),
    'delivery-closure/v1': ('factory-closure', {'executor_id': PM}),
    'delivery-go-live/v1': ('factory-go-live', {'preparer_id': PM, 'executor_id': PM}),
}
# Lines with no fixture: the evidence their work reads (from the line modules).
EVIDENCE = {'finance-ledger/v1': ['agent_private_ledger_intake'], 'finance-schedules/v1': ['agent_private_schedules_intake'],
            'finance-ppe/v1': ['ppe_register'], 'pmo-minutes/v1': ['agent_private_minutes_intake', 'meeting_notes'],
            'pmo-finance/v1': ['completion']}
# Business choices a fixture carries that are not ours to make: left empty.
UNSET = {'finance-accounts/v1': {'allocation_mode': None, 'audience': None, 'template_id': None, 'bu_metrics': None},
         'rfp-response/v1': {'template_id': None, 'route_key': None}, 'pmo-minutes/v1': {'extraction_provider': None}}
REVIEW_ROLES = {'pmo-finance/v1': 'Finance', 'finance-accounts/v1': 'Finance'}


class RoleMissing(ValidationError):
    """The line's person is resolved by role and Who does what names nobody (or several people) in it here."""


def component(line):
    from apps.workflows.factory_definitions import definition

    return definition(line)['component']


def value_for(line):
    """The engineering-default execution setting of one line, with every person left empty."""
    fixture, _ = LINES[line]
    if fixture:
        value = json.loads(Path(settings.BASE_DIR, 'fixtures', fixture + '.json').read_text())
        value.pop('classification', None)
    else:
        value = dict(LIMITS, definition=line, required_evidence_kinds=EVIDENCE[line],
                     information_resolver_id=None, executor_id=None, review_role=REVIEW_ROLES.get(line))
    value.update(UNSET.get(line, {}), provider=GOVERNED, enabled=True)
    from .operator_validators import SCHEMAS

    shape = SCHEMAS[component(line)][1]
    for field in FIELDS:
        if field in value or field in shape.get('required', ()):
            value[field] = None
    return value


def coordinator_value():
    from .factory_coordinator_validators import SCOPE

    return {'mode': 'openrouter_coordination_v1', 'contract_id': None, 'planner_id': None, 'data_scope': SCOPE,
            'max_output_chars': 2048}


def settings_list():
    """[(component, line or None, value)] for every line and the coordinator, in a fixed order."""
    rows = [(component(line), line, value_for(line)) for line in LINES]
    return rows + [(COORDINATOR, None, coordinator_value())]


COMPONENTS = frozenset([component(line) for line in LINES] + [COORDINATOR])


# -- putting them in force ---------------------------------------------------------------------------------------------

def organisation_sources(tenant, synthetic=False):
    """{component: active organisation source} for the execution settings."""
    return {source.configuration.component: source
            for source in organisation_rules.active_sources(tenant, synthetic, components=COMPONENTS)
            if source.configuration.component in COMPONENTS}


def plan(tenant):
    """What putting the settings in force would do: [(component, line, 'set' | 'kept')]."""
    present = organisation_sources(tenant)
    return [(name, line, 'kept' if name in present else 'set') for name, line, _ in settings_list()]


@transaction.atomic
def put_in_force(tenant):
    """The organisation's execution settings on its home workspace, by the set-up account; returns the components set.

    Only for an operational organisation, and only for a setting the organisation has no rule for yet. The home uses its
    own version in force where it has one; otherwise the setting is put in force there too.
    """
    from .operator_drafts import draft_operator_policy
    from .services import resolve, transition

    rule_set = organisation_rules.current_set(tenant, False)
    if rule_set is None:
        raise ValidationError(f'"{tenant}" has no home workspace for organisation rules (operational organisations only).')
    home, applier = rule_set.home, rule_set.applier
    missing = [row for row in settings_list() if row[0] not in organisation_sources(tenant)]
    if not missing:
        return []
    organisation_rules._grant(applier, home)
    names = ', '.join(name for name, _, _ in missing)
    decision = add_evidence(applier, home.pk, 'policy_decision',
                            'Execution settings for every line, organisation-wide (design engineer decision, 6 Dec 2026; '
                            'D-218): the governed coordinator and the platform\'s engineering-default limits, recorded as '
                            'engineering defaults, not PSL business policy. People are resolved by role from Who does '
                            f'what at each run; no person is named here. Settings: {names}.',
                            f'execution-settings:{tenant}')
    now = timezone.now()
    for name, _, value in missing:
        if resolve(name, home).status != 'ACTIVE':
            own = draft_operator_policy(applier, home.pk, name, value, decision.pk, now)
            transition(applier, own.pk, 'validated')
            transition(applier, own.pk, 'active')
            event(applier, home, IN_FORCE, configuration=own.pk, component=name)
        twin = draft_operator_policy(applier, home.pk, name, value, decision.pk, now)
        transition(applier, twin.pk, 'validated')
        source = scopes.create(applier, twin.pk, 'organization', tenant, [])
        scopes.transition(applier, source.pk, 'validated')
        scopes.transition(applier, source.pk, 'active')
    event(applier, home, 'policy.execution_settings_registered', components=[name for name, _, _ in missing],
          evidence=decision.pk)
    return [name for name, _, _ in missing]


def _below(configuration, field, target):
    from .services import reference_values

    return reference_values(configuration)[0].get(field, target) < target


def home_below(tenant, field, target):
    """The components whose setting in force on the home workspace is the organisation's and is below `target`."""
    from .services import resolve

    rule_set = organisation_rules.current_set(tenant, False)
    if rule_set is None:
        return []
    out = []
    for name in sorted(organisation_sources(tenant)):
        current = resolve(name, rule_set.home)
        if (current.status == 'ACTIVE' and organisation_setting(current.configuration)
                and _below(current.configuration, field, target)):
            out.append(name)
    return out


def _raise(tenant, field, target, *, decision_text, reference, action, home_names=None, kept_on_home=frozenset()):
    """A new version of every organisation setting whose `field` is below `target`, with only that field changed.

    Drafts, validates and activates the organisation's source, and the home's own version where it is the
    organisation's (of the same components, or of `home_names`, never of `kept_on_home`). Old versions stay in history.
    Returns the components raised; none when there is nothing below the target.
    """
    from .operator_drafts import draft_operator_policy
    from .services import reference_values, resolve, transition

    rule_set = organisation_rules.current_set(tenant, False)
    if rule_set is None:
        raise ValidationError(f'"{tenant}" has no home workspace for organisation rules (operational organisations only).')
    home, applier = rule_set.home, rule_set.applier
    sources = organisation_sources(tenant)
    twins = {name for name, source in sources.items() if _below(source.configuration, field, target)}
    own_names = (twins if home_names is None else set(home_names) & set(sources)) - set(kept_on_home)
    names = sorted(twins | own_names)
    if not names:
        return []
    organisation_rules._grant(applier, home)
    decision = add_evidence(applier, home.pk, 'policy_decision', f'{decision_text} Settings: {", ".join(names)}.',
                            f'{reference}:{tenant}')
    now = timezone.now()
    for name in names:
        current = resolve(name, home)
        if (name in own_names and current.status == 'ACTIVE' and organisation_setting(current.configuration)
                and _below(current.configuration, field, target)):
            value = dict(reference_values(current.configuration)[0], **{field: target})
            own = draft_operator_policy(applier, home.pk, name, value, decision.pk, now)
            transition(applier, own.pk, 'validated')
            transition(applier, own.pk, 'active')
            event(applier, home, IN_FORCE, configuration=own.pk, component=name)
        if name in twins:
            value = dict(reference_values(sources[name].configuration)[0], **{field: target})
            twin = draft_operator_policy(applier, home.pk, name, value, decision.pk, now)
            transition(applier, twin.pk, 'validated')
            raised = scopes.create(applier, twin.pk, 'organization', tenant, [])
            scopes.transition(applier, raised.pk, 'validated')
            scopes.transition(applier, raised.pk, 'active')
    event(applier, home, action, components=names, evidence=decision.pk)
    return names


@transaction.atomic
def raise_allowance(tenant):
    """Raise every line's organisation setting to the platform maximum allowance; returns the components raised.

    Existing projects follow through `apply_raised_to_existing_projects`. Running it again raises nothing.
    """
    return _raise(tenant, 'max_tokens', MAX_TOKENS,
                  decision_text='Design engineer decision, 11 Dec 2026: AI work allowance raised to the platform maximum '
                                '(1,000,000 tokens) on every line; engineering default, not PSL business policy.',
                  reference='execution-allowance', action='policy.execution_allowance_raised')


def raise_record_age(tenant, *, kept_on_home=frozenset()):
    """Raise every line's record age limit to 31 days; returns the components raised. Call inside a transaction.

    `kept_on_home` names settings the home workspace keeps for now (work there cannot move yet); running it again
    later raises them. Existing projects follow through `apply_raised_to_existing_projects`.
    """
    return _raise(tenant, 'max_age_seconds', RECORD_AGE_SECONDS,
                  decision_text='Design engineer decision, 24 Dec 2026: a line works from a record for 31 days instead '
                                'of 24 hours, on every line; engineering default, not PSL business policy.',
                  reference='record-age', action='policy.record_age_raised',
                  home_names=home_below(tenant, 'max_age_seconds', RECORD_AGE_SECONDS), kept_on_home=kept_on_home)


def raised_components(tenant, field, target):
    """The components whose organisation setting is at `target` or above."""
    from .services import reference_values

    return {name for name, source in organisation_sources(tenant).items()
            if reference_values(source.configuration)[0].get(field, 0) >= target}


def apply_raised_to_existing_projects(tenant, field='max_tokens', target=MAX_TOKENS, **hooks):
    """The raised settings on every project whose copy is older (a project's own version of a setting is kept)."""
    raised = raised_components(tenant, field, target)
    if not raised:
        return []
    return organisation_rules.apply_to_existing_projects(tenant, False, components=raised, refresh=raised, **hooks)


def apply_to_existing_projects(tenant):
    """The settings on every existing project that never had a version of its own (organisation_rules' own rule)."""
    return organisation_rules.apply_to_existing_projects(tenant, False, components=COMPONENTS)


def pending_projects(tenant):
    """[(project, components it would get)] for a listing without changes."""
    from apps.core.models import Case

    rule_set = organisation_rules.current_set(tenant, False)
    if rule_set is None:
        return []
    sources = organisation_sources(tenant)
    out = []
    for case in Case.objects.filter(tenant=tenant, synthetic=False, kind='project').exclude(
            pk=rule_set.home_id).order_by('created_at', 'pk'):
        wanted = [name for name, _, _ in settings_list()
                  if not organisation_rules.has_own(case, name)
                  and not (name in sources and organisation_rules._holds(case, sources[name]))]
        if wanted:
            out.append((case, wanted))
    return out


# -- resolving people at run time --------------------------------------------------------------------------------------

def organisation_setting(config):
    """Whether this configuration is the organisation's execution setting (the home's own, or a project's copy)."""
    if config.component not in COMPONENTS or config.case.synthetic:
        return False
    from apps.core.read_observation import observed_value

    return observed_value(('execution.organisation-setting', config.pk), lambda: _put_in_force(config))


def _put_in_force(config):
    return Audit.objects.filter(case_id=config.case_id, action__in=(IN_FORCE, COPIED),
                                data__configuration=config.pk).exists()


def holder(case, role):
    """The one current person Who does what names in `role` here, or raise RoleMissing in plain words.

    Several project managers (a reassigned bid keeps the earlier row): the one the latest assignment named.
    """
    from apps.core.read_observation import observed_value

    return observed_value(('execution.holder', case.pk, role), lambda: _current_holder(case, role))


def _current_holder(case, role):
    from .role_assignments import COMPONENT, eligibility
    from .role_sync import PM_NAMED
    from .services import reference_values, resolve

    label = ROLE_LABELS.get(role, role)
    result = resolve(COMPONENT, case)
    values = reference_values(result.configuration) if result.status == 'ACTIVE' else []
    ids = {v['user_id'] for v in values if v['role'] == role}
    active = set(get_user_model().objects.filter(pk__in=ids, is_active=True).values_list('pk', flat=True))
    people = sorted(pk for pk in active if eligibility(case, values, pk, active=True)['eligible_role_bundle'])
    if len(people) > 1 and role == PM:
        latest = Audit.objects.filter(case=case, action=PM_NAMED, data__pm__in=people).order_by('-pk').first()
        people = [latest.data['pm']] if latest else people
    if not people:
        raise RoleMissing(f'owner_needed: Waiting for a {label}: Who does what names no {label} for this project. '
                          f'Name one in Setup, Who does what; the work carries on the next time it runs.')
    if len(people) > 1:
        raise RoleMissing(f'owner_needed: Waiting for one {label}: Who does what names more than one {label} for this '
                          f'project. Keep one in Setup, Who does what; the work carries on the next time it runs.')
    return people[0]


def people(work, config, value, *, recovery=False):
    """The execution value with each empty person field resolved by role, for the organisation's setting only.

    In recovery (reading or reconciling) a role nobody holds stays empty instead of stopping the read; the step that
    needs the person refuses on its own.
    """
    roles = LINES.get(work.definition, (None, {}))[1]
    if not roles or not organisation_setting(config):
        return value
    resolved = dict(value)
    for field, role in roles.items():
        if resolved.get(field) is None:
            try:
                resolved[field] = holder(work.case, role)
            except RoleMissing:
                if not recovery:
                    raise
    return resolved


def planner(work, policy, value):
    """The organisation's coordinator setting names no one: its accountable person is who the work runs as."""
    if value['planner_id'] is None and organisation_setting(policy):
        return dict(value, planner_id=work.execution_actor.pk)
    return value


# -- Setup: what is in force --------------------------------------------------------------------------------------------

def summary(tenant, synthetic):
    """One row per line (and the coordinator): whether the organisation's setting is in force, and its values."""
    from apps.workflows.factory_definitions import DEFINITIONS

    from .services import reference_values

    sources = organisation_sources(tenant, synthetic)
    rows = []
    for name, line, default in settings_list():
        source = sources.get(name)
        value = reference_values(source.configuration)[0] if source else None
        roles = LINES[line][1] if line else {}
        rows.append({
            'component': name, 'line': line,
            'title': DEFINITIONS[line]['title'] if line else 'Agent coordination (all lines)',
            'in_force': source is not None, 'version': source.revision if source else None,
            'value': value, 'default': default,
            'people': [{'field': FIELD_LABELS[field], 'role': role} for field, role in roles.items()],
        })
    return rows
