"""The PM's changes to Tola's plan (10 Dec 2026, design engineer decision, PSL to confirm).

Tola splits the plan into phases from Costing's modules and team days by role (apps/pmo/plan_split.py), each with a milestone, its weeks, a
reason and the billing stage it carries. Until the plan is confirmed, the PM who may confirm it can change it: rename a phase or its
milestone, move its weeks, reorder, add or remove a phase, and move a billing stage to another milestone. Each save is a new numbered
revision (who, when); earlier ones stay. Costing's estimate and billing split are not touched; amounts are never changed here. A plan that
leaves a billing stage unplaced or on two milestones is refused. When the plan is confirmed, its milestones are made for delivery and PMO
(PlannedMilestone), each carrying its billing stage. After the signed SOW the PM records plan changes with no approval (decision of 10 Dec
2026, PSL to confirm); a later change after the baseline is agreed goes through Request a change.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.models import Audit
from apps.core.services import bump, event

from . import plan_split, planning, planning_costing
from .plan_revision_models import PlanRevision, PlannedMilestone

ACTION = 'planning.plan_revised'
DRAFTED = 'planning.phases_drafted'
MAX_PHASES, MAX_WEEKS = 14, 52
KEYS = {'origin', 'phase', 'milestone', 'weeks', 'stage', 'why'}


def costing_milestones(case):
    from . import commercial_stations as stations

    estimates = stations.current_estimates(case)
    return [{key: row[key] for key in ('name', 'start_week', 'end_week')} for row in (estimates.payload.get('milestones') or [])] if estimates else []


def costing_stages(case):
    """Costing's billing stages for this project, in Costing's order: {name, percent, trigger}. Empty before the split is proposed."""
    from . import commercial_stations as stations
    from .models import CommercialCase

    dossier = CommercialCase.objects.filter(case=case).select_related('current').first()
    split = stations.current_split(dossier.current) if dossier and dossier.current else None
    return [{key: row[key] for key in ('name', 'percent', 'trigger')} for row in split.payload['billing_stages']] if split else []


def sow_amounts(case):
    """The SOW's total and each billing stage's amount, in words with the currency (the last stage takes the rounding), from the approved price.
    (None, a None for each stage) when the price is not known: unknown is never zero."""
    from decimal import ROUND_HALF_UP, Decimal

    from . import sow_document
    from .models import CommercialCase

    stages = costing_stages(case)
    dossier = CommercialCase.objects.filter(case=case).select_related('current').first()
    try:
        known = sow_document.price(dossier.current) if dossier and dossier.current else None
    except ValidationError:
        known = None
    if known is None:
        return None, [None] * len(stages)
    currency, total = known
    amounts, given = [], Decimal('0.00')
    for i, row in enumerate(stages):
        amount = total - given if i == len(stages) - 1 else (total * Decimal(row['percent']) / 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        given += amount
        amounts.append(sow_document.money(currency, amount))
    return sow_document.money(currency, total), amounts


def rule_split(case):
    """Tola's phases by the rule (the fallback when no model is configured): Costing's modules and team days by role. [] when there are none."""
    from . import commercial_stations as stations

    estimates, scope = stations.current_estimates(case), stations.current_scope(case)
    if estimates is None:
        return []
    try:
        return plan_split.split(estimates.payload, scope.payload if scope else None, costing_stages(case), costing_milestones(case))
    except ValidationError:
        return []


def baseline(case, packet=None):
    """Tola's own plan: the phases she drafted for this packet (a model's, recorded when the plan was drafted), or else the rule's split."""
    row = Audit.objects.filter(case=case, action=DRAFTED, data__packet_id=packet.pk).order_by('-pk').first() if packet else None
    return row.data['phases'] if row else rule_split(case)


def draft(actor, case, packet):
    """When Tola's model is configured she splits the phases herself, once per packet; the rule's split stands when it is not or she fails."""
    from apps.agents import plan_writer

    if Audit.objects.filter(case=case, action=DRAFTED, data__packet_id=packet.pk).exists():
        return
    phases = plan_writer.propose(case, rule_split(case))
    if phases:
        event(actor, case, DRAFTED, packet_id=packet.pk, phases=phases, drafted_by='model')


def latest(case, packet):
    return PlanRevision.objects.filter(case=case, packet=packet).select_related('actor').order_by('-number').first() if packet else None


def readable(phases):
    """Phases saved before billing stages were placed carry none."""
    return [{'stage': None, 'why': '', **row} for row in phases]


def standing(case, packet):
    """The plan as it stands: the PM's latest version, or Tola's."""
    last = latest(case, packet)
    return readable(last.phases if last else baseline(case, packet))


def clean(phases, count, stages=None):
    """The phases as stored; each rule is refused for every input of its kind (wrong type, blank or padded words, repeated origin, out of range)."""
    if not isinstance(phases, list) or not 1 <= len(phases) <= MAX_PHASES:
        raise ValidationError(f'The plan has 1 to {MAX_PHASES} phases.')
    out, seen = [], set()
    for row in phases:
        if not isinstance(row, dict) or set(row) != KEYS:
            raise ValidationError('Each phase needs a phase name, a milestone, its weeks, its billing stage and a reason.')
        origin, weeks, stage, why = row['origin'], row['weeks'], row['stage'], row['why']
        if origin is not None and (type(origin) is not int or not 0 <= origin < count or origin in seen):
            raise ValidationError('A phase can only come from one of Tola’s phases, once.')
        if type(weeks) is not int or not 1 <= weeks <= MAX_WEEKS:
            raise ValidationError(f'Weeks are a whole number from 1 to {MAX_WEEKS}.')
        if stage is not None and (type(stage) is not int or not 0 <= stage < (len(stages) if stages is not None else 14)):
            raise ValidationError('A milestone carries one of Costing’s billing stages, or none.')
        if not isinstance(why, str) or len(why.strip()) > 600:
            raise ValidationError('The reason is up to 600 characters.')
        words = []
        for key in ('phase', 'milestone'):
            value = row[key]
            if not isinstance(value, str) or not value.strip() or len(value.strip()) > 160:
                raise ValidationError('Name each phase and its milestone, in up to 160 characters.')
            words.append(value.strip())
        if origin is not None:
            seen.add(origin)
        out.append({'origin': origin, 'phase': words[0], 'milestone': words[1], 'weeks': weeks, 'stage': stage, 'why': why.strip()})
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
    stages = costing_stages(case)
    phases = clean(phases, len(baseline(case, packet)), stages)
    plan_split.check(phases, stages)
    last = latest(case, packet)
    if (last.phases if last else baseline(case, packet)) == phases:
        return last or packet
    row = PlanRevision.objects.create(case=case, packet=packet, number=(last.number if last else 0) + 1, phases=phases, actor=actor)
    event(actor, case, ACTION, packet_id=packet.pk, plan_revision=row.number)
    bump(case)
    return row


def assert_matches(case, packet):
    """The plan as it stands (the PM's or Tola's) places every billing stage once, so it matches the SOW. Refused with every problem otherwise."""
    plan_split.check(standing(case, packet), costing_stages(case))


def record_milestones(case, packet):
    """On confirmation: the plan's milestones for delivery and PMO, in order, each with the billing stage it carries. Made once per packet."""
    if PlannedMilestone.objects.filter(packet=packet).exists():
        return
    stages, week = costing_stages(case), 1
    for position, row in enumerate(standing(case, packet)):
        PlannedMilestone.objects.create(
            case=case, packet=packet, position=position, phase=row['phase'], name=row['milestone'], weeks=row['weeks'],
            start_week=week, end_week=week + row['weeks'] - 1, billing_stage=stages[row['stage']] if row['stage'] is not None else None)
        week += row['weeks']


def milestones(case, packet):
    return list(PlannedMilestone.objects.filter(case=case, packet=packet).order_by('position')) if packet else []


def stage_of(case, name):
    """The billing stage the confirmed plan puts on the milestone of this name, for Finance to invoice when PMO completes it; or None."""
    row = PlannedMilestone.objects.filter(case=case, name=name).order_by('-pk').first()
    return row.billing_stage if row else None


def confirmed_milestones(case):
    """The milestones of the plan the PM last confirmed, in order (empty before confirmation). Delivery, PMO and the project page read these."""
    last = PlannedMilestone.objects.filter(case=case).order_by('-packet_id').first()
    return milestones(case, last.packet) if last else []
