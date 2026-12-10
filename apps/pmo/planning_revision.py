"""The PM's changes to Tola's plan (10 Dec 2026, design engineer decision, PSL to confirm).

Tola lays the plan out from Costing's milestones. Until the plan is confirmed, the PM who may confirm it can change it: rename a phase or
its milestone, move its weeks, reorder, add or remove a phase. Each save is a new numbered revision (who, when); earlier ones stay.
Costing's estimate is not touched and stays the baseline the screen compares with. After the signed SOW the PM records plan changes
with no approval (decision of 10 Dec 2026, PSL to confirm); a later change after the baseline is agreed goes through Request a change.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.services import bump, event

from . import planning, planning_costing
from .plan_revision_models import PlanRevision

ACTION = 'planning.plan_revised'
MAX_PHASES, MAX_WEEKS = 14, 52
KEYS = {'origin', 'phase', 'milestone', 'weeks'}


def costing_milestones(case):
    from . import commercial_stations as stations

    estimates = stations.current_estimates(case)
    return [{key: row[key] for key in ('name', 'start_week', 'end_week')} for row in (estimates.payload.get('milestones') or [])] if estimates else []


def baseline(case):
    """Tola's own plan: Costing's milestones in order, each as a phase of the same name."""
    return [{'origin': i, 'phase': m['name'], 'milestone': m['name'], 'weeks': m['end_week'] - m['start_week'] + 1} for i, m in enumerate(costing_milestones(case))]


def latest(case, packet):
    return PlanRevision.objects.filter(case=case, packet=packet).select_related('actor').order_by('-number').first() if packet else None


def clean(phases, count):
    """The phases as stored; each rule is refused for every input of its kind (wrong type, blank or padded words, repeated origin, out of range)."""
    if not isinstance(phases, list) or not 1 <= len(phases) <= MAX_PHASES:
        raise ValidationError(f'The plan has 1 to {MAX_PHASES} phases.')
    out, seen = [], set()
    for row in phases:
        if not isinstance(row, dict) or set(row) != KEYS:
            raise ValidationError('Each phase needs a phase name, a milestone and its weeks.')
        origin, weeks = row['origin'], row['weeks']
        if origin is not None and (type(origin) is not int or not 0 <= origin < count or origin in seen):
            raise ValidationError('A phase can only come from one of Costing’s milestones, once.')
        if type(weeks) is not int or not 1 <= weeks <= MAX_WEEKS:
            raise ValidationError(f'Weeks are a whole number from 1 to {MAX_WEEKS}.')
        words = []
        for key in ('phase', 'milestone'):
            value = row[key]
            if not isinstance(value, str) or not value.strip() or len(value.strip()) > 160:
                raise ValidationError('Name each phase and its milestone, in up to 160 characters.')
            words.append(value.strip())
        if origin is not None:
            seen.add(origin)
        out.append({'origin': origin, 'phase': words[0], 'milestone': words[1], 'weeks': weeks})
    if sum(row['weeks'] for row in out) > MAX_WEEKS:
        raise ValidationError(f'The plan runs up to {MAX_WEEKS} weeks.')
    return out


@transaction.atomic
def save(actor, case_id, packet_id, expected, phases):
    """The PM who may confirm the plan records their version of it. Nothing changes when it is the version already on record."""
    case = planning.locked(actor, case_id, 'coordinate')
    if case.revision != expected:
        raise ValidationError('Stale revision; refresh before retrying')
    packet, value = planning.packet(case, packet_id)
    if not value['payload'].get('costing_backed'):
        raise ValidationError('Only a plan drafted from the approved Costing proposal is changed here.')
    if not planning_costing.may_confirm(actor, case):
        raise PermissionDenied('The project’s PM changes the plan.')
    if planning_costing.confirmation(case, packet):
        raise ValidationError('The plan is already confirmed. A later change goes through Request a change.')
    phases = clean(phases, len(costing_milestones(case)))
    last = latest(case, packet)
    if (last.phases if last else baseline(case)) == phases:
        return last or packet
    row = PlanRevision.objects.create(case=case, packet=packet, number=(last.number if last else 0) + 1, phases=phases, actor=actor)
    event(actor, case, ACTION, packet_id=packet.pk, plan_revision=row.number)
    bump(case)
    return row
