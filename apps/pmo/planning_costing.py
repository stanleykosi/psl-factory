"""Planning from the approved Costing proposal (9 Dec 2026, design engineer decision, PSL to confirm).

Costing already holds the departmental approvals of the scope and the estimates, and the PM, PMO Lead, Finance and CEO approvals
of the whole proposal. Planning does not ask the Product Owner and the Engineering Lead again. Tola drafts the plan and packet
from the proposal; the project's PM confirms it (or corrects it, which makes a new packet that needs a new confirmation); the PM
then agrees the baseline from the client-signed SOW. The role rule is D-236's: the PMO Lead assigns the PM, the PM does the rest.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.models import Audit
from apps.core.services import bump, event
from apps.identity.services import require

from . import commercial, engagement, planning
from .models import CommercialCase

ACTION = 'planning.plan_confirmed'
NEEDS_CONFIRMATION = 'The PM confirms Tola’s plan to continue.'


def _assigned_pm(case, actor_id):
    try:
        return engagement.current_assignment(case).data['pm_id'] == actor_id
    except (ValidationError, PermissionDenied):
        return False


def confirmation(case, packet):
    row = Audit.objects.filter(case=case, action=ACTION, data__packet_id=packet.pk, data__packet_sha256=packet.sha256).order_by('-pk').first()
    return row if row and _assigned_pm(case, row.actor_id) else None


def may_confirm(actor, case):
    try:
        require(actor, case, 'planning.coordinate')
    except (ValidationError, PermissionDenied):
        return False
    return _assigned_pm(case, actor.pk)


def state(actor, case, packet):
    """What the PM sees: whether this packet rests on Costing, whether it is confirmed, whether this person can confirm it."""
    done = confirmation(case, packet)
    return {'confirmed': done is not None, 'can_confirm': done is None and may_confirm(actor, case)}


@transaction.atomic
def confirm(actor, case_id, packet_id, expected):
    case = planning.locked(actor, case_id, 'coordinate')
    if case.revision != expected:
        raise ValidationError('Stale revision; refresh before retrying')
    packet, value = planning.packet(case, packet_id)
    if not value['payload'].get('costing_backed'):
        raise ValidationError('Only a plan drafted from the approved Costing proposal is confirmed here.')
    if not may_confirm(actor, case):
        raise PermissionDenied('The project’s PM confirms the plan.')
    if confirmation(case, packet):
        return packet
    from .planning_revision import assert_matches, latest, record_milestones

    assert_matches(case, packet)    # every billing stage on exactly one milestone, adding up to the SOW
    revised = latest(case, packet)
    record_milestones(case, packet)    # the delivery and PMO milestones come from the PM's confirmed plan
    event(actor, case, ACTION, packet_id=packet.pk, packet_sha256=packet.sha256, **({'plan_revision': revised.number} if revised else {}))
    bump(case)
    return packet


def inputs(case, packet, payload, correlation, reader):
    """Readiness inputs resting on Costing's approvals and the PM's confirmation of this exact packet."""
    from .planning import SOURCE_KINDS, proof
    if any(payload[k] is None for k in SOURCE_KINDS):
        raise ValidationError('PRD, scope and owning-team estimate sources remain unknown')
    dossier = CommercialCase.objects.filter(case=case).select_related('current').first()
    proposal = dossier.current if dossier else None
    if proposal is None:
        raise ValidationError('There is no approved Costing proposal behind this plan.')
    approvals = commercial.valid_approvals(proposal)
    sources = proposal.sources
    expected = {'prd_id': sources.get('requirements'), 'scope_id': sources.get('plan'),
                'engineering_estimate_id': sources.get('engineering_estimate'), 'security_estimate_id': sources.get('security_estimate')}
    if any(payload[k] != v for k, v in expected.items()):
        raise ValidationError('The plan no longer matches the approved Costing proposal; Tola drafts it again from the current proposal.')
    done = confirmation(case, packet)
    if done is None:
        raise ValidationError(NEEDS_CONFIRMATION)
    marker = Audit.objects.filter(case=case, action='planning.requests_opened', data__packet_id=packet.pk).order_by('-pk').first()
    if marker is None:
        raise ValidationError('The delivery candidate for this plan is prepared first.')
    return {'policy_id': None, 'alignment_links': {}, 'candidate_id': marker.data['candidate_id'], 'observations': {},
            'comparison_id': None, 'source_hashes': {k: proof(case, payload[k]).sha256 for k in SOURCE_KINDS},
            'source_correlation': correlation,
            'costing': {'proposal': proposal.pk, 'approvals': list(approvals), 'confirmation': done.pk},
            'native_verified': False}
