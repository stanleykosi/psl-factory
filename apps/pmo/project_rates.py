"""A different rate for one role on one project (design engineer decision, 4 Dec 2026).

PSL prices by role from its rate card (Setup -> Costing rule). A project may use a different monthly rate for a role, for
example a specialist contractor, without changing the card for anyone else:

* the project's PM asks for it on the project's costing, with the reason and proof (a quote, an agreed rate);
* it takes effect only when someone else approves it: the project's Head of PMO, or the CEO when the Head of PMO asked
  (4 Dec 2026, decided under the user's overnight authority);
* the daily rate is worked out the card's way (monthly / the card's working days), and every costing calculated on the
  project from then on uses it. A costing calculated before it no longer counts and is calculated again;
* 7 Dec 2026: on a card of daily rates the rate asked for is a daily rate (`rate_unit`), held in the same fields with one
  working day, so it is used as asked;
* it belongs to the exact costing rule it was asked against; a project moved to a newer card starts from the card again;
* once the statement of work is signed the project's rates are fixed.

The card's own examples still check the calculator itself; only the rate parameter for that role changes on the project.
"""
import json
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.services import add_evidence, bump, event, lock_case
from apps.identity.services import require
from apps.policy.services import decision_authority

from .project_rate_models import ProjectRate, ProjectRateDecision
from .rate_card import card_for, daily_rate

EVIDENCE_KIND = 'project_rate_request'
VERDICTS = ('approve', 'return', 'withdraw')
REVIEWER, FALLBACK = 'Head of PMO', 'CEO'
CENT = Decimal('0.01')


def _money(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def signed(case):
    from .models import Baseline
    return Baseline.objects.filter(case=case, signed__isnull=False).exists()


def configured_rule(case, actor=None):
    """The costing rule this project is costed with, or None when it is not configured or not readable."""
    from . import costing
    try:
        _, rule, _, _ = costing.configured(case, actor)
    except (ValidationError, PermissionDenied):
        return None
    return rule


def rate_unit(card):
    """'month' for a card saved with monthly rates and working days, 'day' for a card of daily rates (7 Dec 2026)."""
    return 'month' if 'working_days' in card else 'day'


def card_roles(rule):
    """[(key, name, card rate in its unit)] for a rate-card rule, or [] for a rule not built from PSL's rate card."""
    card = card_for(rule) if rule else None
    if card is None:
        return [], None
    field = 'monthly_rate' if rate_unit(card) == 'month' else 'daily_rate'
    return [(row['key'], row['name'], Decimal(row[field]).quantize(CENT)) for row in card['roles']], card


def in_force(case, rule):
    """{role key: the approved request in force} for this exact rule: the newest approved request for each role."""
    rows = (ProjectRate.objects.filter(case=case, rule=rule, decision__verdict='approve')
            .select_related('decision__actor', 'actor', 'evidence').order_by('decision__pk'))
    return {row.role_key: row for row in rows}


def pending(case, rule):
    return {row.role_key: row for row in ProjectRate.objects.filter(case=case, rule=rule, decision__isnull=True)
            .select_related('actor', 'evidence').order_by('pk')}


def differs(row):
    return row.monthly_rate != row.card_monthly


def pins(case, rule):
    """What a calculation pins: the project rates in force that differ from the card, as [[id, monthly]] by role."""
    return [[row.pk, format(row.monthly_rate, 'f')] for key, row in sorted(in_force(case, rule).items()) if differs(row)]


def applied(case, rule):
    """(rule payload with this project's rates in force, pins). The payload is the rule's own when nothing differs."""
    rows = [row for _, row in sorted(in_force(case, rule).items()) if differs(row)]
    if not rows:
        return rule.payload, []
    payload = json.loads(json.dumps(rule.payload))
    by_key = {row['key']: row for row in payload['parameters']}
    for row in rows:
        parameter = by_key.get('rate:' + row.role_key)
        if parameter is None:
            raise ValidationError(f'The project rate for {row.role_name} no longer matches the costing rule.')
        parameter['value'] = format(daily_rate(row.monthly_rate, row.working_days), 'f')
        parameter['evidence_id'] = row.evidence_id
    return payload, [[row.pk, format(row.monthly_rate, 'f')] for row in rows]


def reviewer_role(case, requester_id):
    """Who decides a request from this person: the Head of PMO, or the CEO when the Head of PMO asked."""
    return FALLBACK if _holds(requester_id, case, REVIEWER) else REVIEWER


def _holds(user_id, case, role):
    from django.contrib.auth import get_user_model
    user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        return False
    try:
        decision_authority(user, case, role)
        return True
    except (ValidationError, PermissionDenied):
        return False


def decide_blocker(actor, row):
    """Why this person cannot approve or return this request, in words, or None."""
    case = row.case
    if actor.pk == row.actor_id:
        return 'You asked for this rate, so someone else approves it.'
    role = reviewer_role(case, row.actor_id)
    try:
        require(actor, case, 'costing.read')
        decision_authority(actor, case, role)
    except (ValidationError, PermissionDenied):
        return f'The project’s {role} approves this rate.'
    return None


def request_blocker(actor, case, rule):
    if rule is None:
        return 'This project has no costing rule from PSL’s rate card yet.'
    if signed(case):
        return 'The statement of work is signed, so the project’s rates are fixed.'
    try:
        require(actor, case, 'costing.calculate')
        require(actor, case, 'evidence.add')
        decision_authority(actor, case, 'PM')
    except (ValidationError, PermissionDenied):
        return 'Only the project’s PM asks for a different rate.'
    return None


def _proof(actor, case, upload_ids, body):
    from apps.agents.models import CaseUpload
    ids = list(dict.fromkeys(upload_ids or []))
    if not 1 <= len(ids) <= 10:
        raise ValidationError('Attach the proof for this rate (one to ten files), for example the quote.')
    uploads = list(CaseUpload.objects.filter(case=case, actor=actor, pk__in=ids).order_by('pk'))
    if len(uploads) != len(ids):
        raise ValidationError('Attach files you uploaded to this project.')
    body = dict(body, kind=EVIDENCE_KIND, files=[{'upload_id': row.pk, 'name': row.name, 'sha256': row.sha256,
                                                   'size': row.size} for row in uploads])
    return add_evidence(actor, case.pk, EVIDENCE_KIND, json.dumps(body, sort_keys=True), 'project-rate/v1')


def proof_files(evidence):
    try:
        return json.loads(evidence.body).get('files', [])
    except (ValueError, AttributeError):
        return []


def _note(text, what):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000:
        raise ValidationError(f'Write the {what} (up to 4,000 characters).')
    return text.strip()


@transaction.atomic
def request(actor, case_id, role_key, monthly_rate, reason, upload_ids, operation_key, expected):
    """The PM asks for a different monthly rate for one role on this project."""
    case = lock_case(actor, case_id, 'costing.calculate')
    old = ProjectRate.objects.filter(operation_key=operation_key).first()
    if old:
        if (old.actor_id, old.case_id, old.role_key, old.monthly_rate) != (actor.pk, case.pk, role_key, _money(monthly_rate)):
            raise ValidationError('IDEMPOTENCY_CONFLICT: this request was already used for a different rate.')
        return old
    if case.revision != expected:
        raise ValidationError('Stale revision; refresh before retrying')
    rule = configured_rule(case, actor)
    blocker = request_blocker(actor, case, rule)
    if blocker:
        raise PermissionDenied(blocker) if blocker.startswith('Only') else ValidationError(blocker)
    roles, card = card_roles(rule)
    role = next((r for r in roles if r[0] == role_key), None)
    if role is None:
        raise ValidationError('Choose a role from the project’s rate card.')
    monthly = _money(monthly_rate)
    if monthly is None or monthly <= 0 or monthly != monthly.quantize(CENT):
        raise ValidationError(f'Enter the {"monthly" if rate_unit(card) == "month" else "daily"} rate in naira, more than '
                              'zero, to two decimal places at most.')
    monthly = monthly.quantize(CENT)
    reason = _note(reason, 'reason for the different rate')
    if role_key in pending(case, rule):
        raise ValidationError(f'A different rate for {role[1]} is already waiting for a decision.')
    current = in_force(case, rule).get(role_key)
    now = current.monthly_rate if current else role[2]
    if monthly == now:
        raise ValidationError(f'{role[1]} is already at this rate on this project.')
    authority = decision_authority(actor, case, 'PM')
    proof = _proof(actor, case, upload_ids, {'rule_id': rule.pk, 'role': role_key, 'monthly_rate': format(monthly, 'f'),
                                            'reason': reason})
    row = ProjectRate.objects.create(case=case, rule=rule, role_key=role_key, role_name=role[1], card_monthly=role[2],
                                     monthly_rate=monthly, working_days=card.get('working_days', 1), reason=reason,
                                     evidence=proof, authority=authority, operation_key=operation_key, actor=actor)
    event(actor, case, 'costing.project_rate_requested', rate=row.pk, rule=rule.pk, role=role_key,
          monthly=format(monthly, 'f'), card=format(role[2], 'f'))
    bump(case)
    return row


@transaction.atomic
def decide(actor, case_id, rate_id, verdict, note, expected):
    """Approve or return a request (the Head of PMO, or the CEO when the Head of PMO asked), or withdraw your own."""
    case = lock_case(actor, case_id, 'case.read', expected)
    row = ProjectRate.objects.select_related('case', 'rule').filter(case=case, pk=rate_id).first()
    if row is None or verdict not in VERDICTS:
        raise ValidationError('Choose a rate request on this project and a decision.')
    if ProjectRateDecision.objects.filter(rate=row).exists():
        raise ValidationError('This rate request already has a decision.')
    note = _note(note, 'note')
    if verdict == 'withdraw':
        if actor.pk != row.actor_id:
            raise PermissionDenied('Only the person who asked can withdraw this request.')
        authority = {'requester': actor.pk}
    else:
        blocker = decide_blocker(actor, row)
        if blocker:
            raise PermissionDenied(blocker)
        authority = decision_authority(actor, case, reviewer_role(case, row.actor_id))
        if verdict == 'approve':
            if signed(case):
                raise ValidationError('The statement of work is signed, so the project’s rates are fixed.')
            rule = configured_rule(case, actor)
            if rule is None or rule.pk != row.rule_id:
                raise ValidationError('The project’s costing rule changed since this was asked; ask again.')
    decision = ProjectRateDecision.objects.create(rate=row, verdict=verdict, note=note, authority=authority, actor=actor)
    event(actor, case, 'costing.project_rate_decided', rate=row.pk, decision=decision.pk, verdict=verdict,
          role=row.role_key, monthly=format(row.monthly_rate, 'f'))
    bump(case)
    return decision
