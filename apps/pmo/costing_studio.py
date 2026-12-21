"""Explicit organization-scoped calculator reuse through existing policy sources."""
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from apps.core.models import Case
from apps.identity.models import Grant
from apps.policy.models import ScopeVersion
from apps.policy.services import reference_values
from apps.policy.scopes import source_health, state


def usable(case, source, *, allow_pinned=False):
    if source_health(source) == 'ACTIVE':
        return True
    if allow_pinned and state(source) == 'superseded' and priced(case):
        previous = pinned(case)
        return previous is not None and previous.pk == source.pk
    return False


def kept(case, source_id):
    """Whether this priced project keeps this organisation version after a newer one was put in use (6 Dec 2026). Its rule then
    stays the project's even though the organisation's rule moved on; its confirmations and hashes are still checked."""
    source = ScopeVersion.objects.filter(pk=source_id, kind='organization', ref=case.tenant).first()
    return source is not None and source_health(source) != 'ACTIVE' and usable(case, source, allow_pinned=True)


def selected(case, source_id, *, allow_pinned=False):
    from apps.policy.costing_validators import COMPONENT

    source = ScopeVersion.objects.select_related('configuration__case').filter(
        pk=source_id, kind='organization', ref=case.tenant,
        configuration__component=COMPONENT,
        configuration__case__tenant=case.tenant,
        configuration__case__synthetic=case.synthetic).first()
    if source is None:
        raise ValidationError('Choose a current reviewed studio calculator source for this organization.')
    value = reference_values(source.configuration)[0]
    if 'studio_source_id' in value:
        raise ValidationError('A studio calculator must identify its original rule and examples.')
    if not usable(case, source, allow_pinned=allow_pinned):
        raise ValidationError('Choose a current reviewed studio calculator source for this organization.')
    return source, value


def source_case(actor, case, value):
    from . import costing

    source, expected = selected(case, value['studio_source_id'], allow_pinned=True)
    if {key: item for key, item in value.items() if key != 'studio_source_id'} != expected:
        raise ValidationError('The project must pin the exact reviewed studio calculator and examples.')
    owner_case = source.configuration.case
    if connection.in_atomic_block:
        owner_case = Case.objects.select_for_update().get(pk=owner_case.pk)
        list(Grant.objects.select_for_update().filter(case=owner_case).order_by('pk'))
        if not usable(case, source, allow_pinned=True):
            raise ValidationError('The studio calculator changed. Reassess its exact version.')
    if actor is not None and 'upload_id' not in value:
        costing.readable(actor, owner_case, True)
    return owner_case


@transaction.atomic
def draft_application(actor, case_id, source_id, evidence_id, effective_from):
    from . import costing
    from apps.policy.costing_drafts import draft_costing_policy

    case = costing.locked(actor, case_id, 'policy.configure')
    source, value = selected(case, source_id)
    costing.readable(actor, source.configuration.case, True)
    return draft_costing_policy(actor, case.pk, dict(value, studio_source_id=source.pk),
                                evidence_id, effective_from)


# 6 Dec 2026: the organisation's rule prices every project. When the organisation puts a new costing rule version in
# use, a project that has priced nothing yet follows it; a project that has priced work keeps the version it priced with.

def priced(case):
    """Whether this project has priced work bound to its costing rule.

    Priced work is any of: a costing calculation on the project (CostingRun, known or held), costing evidence for the
    commercial decisions (Evidence of kind "costing", including supplied legacy costing), a proposed new version of a rule
    held on the project (CostingProposal), a request for a different rate on the project (ProjectRate, waiting or decided),
    or a signed statement of work (Baseline). Any one of them keeps the project on the rule it priced with.
    """
    from apps.core.models import Evidence
    from .costing_models import CostingRun
    from .costing_proposal_models import CostingProposal
    from .models import Baseline
    from .project_rate_models import ProjectRate

    return (CostingRun.objects.filter(case=case).exists()
            or Evidence.objects.filter(case=case, kind='costing').exists()
            or CostingProposal.objects.filter(base__case=case).exists()
            or ProjectRate.objects.filter(case=case).exists()
            or Baseline.objects.filter(case=case, signed__isnull=False).exists())


def pinned(case):
    """The organisation calculator source the project's latest switched-on costing rule pins, or None."""
    from apps.policy.costing_validators import COMPONENT
    from apps.policy.models import PolicyState

    row = PolicyState.objects.filter(configuration__case=case, configuration__component=COMPONENT,
                                     state='active').select_related('configuration').order_by('-pk').first()
    if row is None:
        return None
    value = reference_values(row.configuration)[0]
    if 'studio_source_id' not in value:
        return None
    return ScopeVersion.objects.filter(pk=value['studio_source_id'], kind='organization').first()


def organisation_source(case):
    """The organisation's costing rule version in use now (its ACTIVE head), or None."""
    from apps.policy.costing_validators import COMPONENT
    from apps.policy.organisation_rules import active_sources

    return next((s for s in active_sources(case.tenant, case.synthetic, components=[COMPONENT]) if s.configuration.component == COMPONENT), None)


def changed_on(case):
    """When the organisation put in use a costing rule newer than the one this project still uses, or None."""
    old = pinned(case)
    head = organisation_source(case) if old is not None else None
    if head is None or head.pk == old.pk or head.configuration.case_id != old.configuration.case_id:
        return None
    return head.states.filter(state='active').latest('pk').created_at


def earlier_rule_note(case):
    """The plain note for a project still on an earlier organisation costing rule, or None."""
    from django.utils import timezone

    changed = changed_on(case)
    if changed is None:
        return None
    changed = timezone.localtime(changed)
    return f'PSL’s costing rule changed on {changed.day} {changed:%B %Y}; this project still uses the earlier rule.'
