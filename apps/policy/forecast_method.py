"""The standard cash forecast calculation method (24 Dec 2026, P77).

Opening cash plus money in less money out equals closing cash is arithmetic, not PSL business policy, so it is put in force the way the
execution settings are (`execution_settings.put_in_force`): on the home workspace and as the organisation's rule, on a recorded
`policy_decision`, with check cases the code generates as its evidence. The other fields are engineering defaults too, the strictest
ordinary choice where there is one. `partial_publication` is decided: the Finance Lead may approve a forecast with gaps, marked
provisional with the gaps listed (design engineer, 24 Dec 2026; PSL to confirm). Currencies, release approver and recipients are not here.

    manage.py apply_forecast_method --tenant psl [--apply]
"""
import json

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import add_evidence, event

from . import organisation_rules, scopes
from .forecast_validators import chain

COMPONENT = 'D10.forecast_inclusion_rule_id'
REGISTERED = 'policy.forecast_method_in_force'
# (opening, money in, money out): a plain month, one with an unknown, one that closes below zero, one with nothing moving.
CHECKS = (('100', '50', '20'), ('100', None, '20'), ('10', '0', '20'), ('0', '0', '0'))


def checks():
    return [{'opening': o, 'inflow': i, 'outflow': out, 'expected': chain(o, i, out)} for o, i, out in CHECKS]


def standard():
    return {'implementation': 'monthly_cash_chain_v1', 'decimal_places': 2, 'opening_max_age_days': 0,
            'partial_publication': 'label_partial', 'matching': 'explicit_partial', 'match_reversal': 'full_once',
            'rollover': 'explicit_dates_and_reasons', 'actual_roles': ['Finance'], 'distinct_actual_reporter': False, 'oracles': checks()}


def with_evidence(actor, case, content):
    """The method with its check cases recorded on this workspace: a rule may only cite evidence of its own workspace."""
    proof = add_evidence(actor, case.pk, 'forecast_oracle', json.dumps(content['oracles']), 'psl:forecast-method-check-cases')
    case.refresh_from_db(fields=['revision'])
    return dict(content, oracle_evidence_id=proof.pk)


def _source(tenant, synthetic):
    found = organisation_rules.active_sources(tenant, synthetic, components=[COMPONENT], require_healthy=True)
    return next((s for s in found if s.configuration.component == COMPONENT), None)


def _home(tenant, synthetic):
    rule_set = organisation_rules.current_set(tenant, synthetic)
    if rule_set is None:
        raise ValidationError(f'"{tenant}" is not an operational organisation with a home workspace.')
    return rule_set


def _method(home):
    from .services import NO_ACTIVATED_VERSION, resolve
    current = resolve(COMPONENT, home)
    if current.status != 'ACTIVE' and not (current.status == 'MISSING' and current.reason == NO_ACTIVATED_VERSION):
        raise ValidationError(f'The home forecast method is unavailable ({current.status}). Review it before installing a replacement.')
    return current


def plan(tenant, synthetic=False):
    """(the organisation already has a method, [(project, 'would get it' | 'has its own' | 'has it')]); changes nothing."""
    rule_set, source = _home(tenant, synthetic), _source(tenant, synthetic)
    _method(rule_set.home)
    rows = []
    for case in Case.objects.filter(tenant=tenant, synthetic=synthetic, kind='project').exclude(pk=rule_set.home_id).order_by('created_at', 'pk'):
        if source is not None and organisation_rules._holds(case, source):
            rows.append((case, 'has it'))
        else:
            rows.append((case, 'has its own' if organisation_rules.has_own(case, COMPONENT) else 'would get it'))
    return source is not None, rows


@transaction.atomic
def put_in_force(tenant, synthetic=False):
    """True when the organisation's method was set; False when it already had one. A method the home workspace has is kept and shared."""
    from .finance_drafts import draft_finance_policy
    from .services import reference_values, transition

    rule_set = _home(tenant, synthetic)
    home = Case.objects.select_for_update().get(pk=rule_set.home_id)
    if _home(tenant, synthetic).pk != rule_set.pk:
        raise ValidationError('The organisation home changed. Run setup again.')
    current = _method(home)
    if _source(tenant, synthetic) is not None:
        return False
    applier = rule_set.applier
    organisation_rules._grant(applier, home)
    home.refresh_from_db(fields=['revision'])
    decision = add_evidence(applier, home.pk, 'policy_decision',
                            'Cash forecast calculation method, organisation-wide (24 Dec 2026): opening plus money in less money out '
                            'is closing cash, with engineering defaults, not PSL business policy. A forecast with gaps may be approved '
                            'as provisional with the gaps listed (design engineer, 24 Dec 2026; PSL to confirm).',
                            f'forecast-method:{tenant}')
    content = (dict(reference_values(current.configuration)[0]) if current.status == 'ACTIVE' else standard())
    content.pop('oracle_evidence_id', None)
    home.refresh_from_db(fields=['revision'])
    content = with_evidence(applier, home, content)
    now = timezone.now()
    if current.status != 'ACTIVE':
        own = draft_finance_policy(applier, home.pk, COMPONENT, content, decision.pk, now)
        transition(applier, own.pk, 'validated')
        transition(applier, own.pk, 'active')
    twin = draft_finance_policy(applier, home.pk, COMPONENT, content, decision.pk, now)
    transition(applier, twin.pk, 'validated')
    source = scopes.create(applier, twin.pk, 'organization', tenant, [])
    scopes.transition(applier, source.pk, 'validated')
    scopes.transition(applier, source.pk, 'active')
    home.refresh_from_db(fields=['revision'])
    event(applier, home, REGISTERED, source=source.pk, evidence=decision.pk)
    return True


def apply_to_existing_projects(tenant, synthetic=False):
    """The organisation's method on every project that never had one of its own."""
    source = _source(tenant, synthetic)
    if not source:
        raise ValidationError('The organisation forecast method is unavailable.')
    return organisation_rules.apply_to_existing_projects(tenant, synthetic, components={COMPONENT}, expected_source=source.pk)
