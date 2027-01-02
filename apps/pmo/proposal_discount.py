"""A discount agreed with the client on a commercial proposal (design engineer decision, 4 Dec 2026).

When a client asks for money off PSL's price, the PM records it on the current proposal: a percentage or an amount, a
reason and the client's request as proof. The price drops and the costs stay the same (the same team days), so PSL's
margin shrinks:

* the price before the discount is the price of the costing calculation the proposal is bound to, at the level the PM chose on
  the billing split (Standard unless Baseline or Floor was chosen, 7 Dec 2026);
* the health label compares the discounted price with the calculation's own prices (4 Dec 2026, decided under the
  user's overnight authority): Healthy at or above its baseline price, Below baseline under the baseline price and at
  or above its floor price, Below floor under the floor price;
* the margin is shown as markup on cost, (price - project cost) / project cost, the way the rate card states its
  margins ("8.00% over cost; PSL's floor is 10% over cost").

Within the floor the discount goes through the normal approvals (PM, then PMO Lead, then Finance, then CEO); approvals given before
the discount do not cover its price. Below the floor the proposal cannot go to the client until the CEO named by the
project's role assignment separately approves the below-floor discount, and never the person who recorded it. Unknown
is never zero: without a known cost, price, baseline price or floor price nothing is worked out, nothing is recorded and a below-floor
check cannot pass. The discounted total is the price the SOW states and the one billing must add up to.

The figures include the resource and operational breakdown where the bound calculation reports it. Previously recorded
contingency is included for those versions. The client document states the price only.
"""
from copy import copy
from apps.core.read_observation import observed_value
import json
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max

from apps.core.services import add_evidence, bump, event, lock_case
from apps.identity.services import require
from apps.policy.services import decision_authority

from .costing_models import CostingBinding
from .discount_models import BelowFloorApproval, ProposalDiscount

KINDS = ('percent', 'amount')
LABELS = {'healthy': 'Healthy', 'below_baseline': 'Below baseline', 'below_floor': 'Below floor', 'unknown': 'Unknown'}
BANDS = ('standard', 'baseline', 'floor')
EVIDENCE_KIND = 'client_discount_request'
CENT = Decimal('0.01')


def _number(value):
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _text(number):
    return None if number is None else format(number, 'f')


def bands_of(rule):
    """The rule's margin bands as fractions (0.15 for 15%), or None when the rule does not carry all three."""
    factors = {row['key']: row['value'] for row in rule.payload.get('parameters', [])}
    result = {}
    for key in BANDS:
        factor = _number(factors.get('margin:' + key))
        if factor is None:
            return None
        result[key] = factor - 1
    return result


def health(price, cost, thresholds):
    """(markup, label): the markup on cost and the label from the calculation's baseline and floor prices.

    Any unknown input gives an unknown markup or label, never zero.
    """
    markup = None if price is None or cost is None or cost <= 0 else (price - cost) / cost
    if price is None or markup is None or thresholds is None or thresholds.get('baseline') is None or thresholds.get('floor') is None:
        return markup, 'unknown'
    if price >= thresholds['baseline']:
        return markup, 'healthy'
    if price >= thresholds['floor']:
        return markup, 'below_baseline'
    return markup, 'below_floor'


def percent(fraction, places='0.01'):
    return None if fraction is None else _text((fraction * 100).quantize(Decimal(places), rounding=ROUND_HALF_UP))


def bound_run(revision):
    binding = CostingBinding.objects.select_related('run__rule').filter(costing_id=revision.sources.get('costing')).first()
    return binding.run if binding else None


def discounted(price, kind, value):
    """The price after the discount, or a ValidationError naming what to fix."""
    if kind not in KINDS:
        raise ValidationError('Choose a percentage or an amount.')
    value = _number(value)
    if value is None or value <= 0:
        raise ValidationError('Enter a discount of more than zero.')
    if kind == 'percent':
        if value >= 100:
            raise ValidationError('Enter a percentage below 100.')
        return (price * (100 - value) / 100).quantize(CENT, rounding=ROUND_HALF_UP), value
    if value != value.quantize(CENT):
        raise ValidationError('Enter the amount to two decimal places at most.')
    if value >= price:
        raise ValidationError('The discount must be less than the price.')
    return price - value, value


def breakdown(run, outputs, known):
    """The internal costs reported by the bound calculation."""
    from .rate_card import BREAKDOWN, has_contingency
    if run is None or not set(BREAKDOWN).issubset(run.rule.payload['outputs']):
        return None
    figures = {key: _text(_number(outputs.get(key))) if known else None for key in BREAKDOWN}
    if has_contingency(run.rule.payload):
        rate = next((row['value'] for row in run.rule.payload['parameters'] if row['key'] == 'contingency:rate'), None)
        base = next((n for n in run.rule.payload['nodes'] if n['key'] == 'contingency'), None)
        figures.update(
            contingency=_text(_number(outputs.get('contingency'))) if known else None,
            contingency_percent=percent(_number(rate)),
            contingency_base='resource_and_operational_cost' if base and base['operands'][0] == 'node:contingency_base'
            else 'resource_cost',
        )
    return figures


def price_level(revision):
    """The price the PM chose on the proposal's billing split: 'standard', 'baseline' or 'floor' (7 Dec 2026, STATION-f-price).
    Standard until a split chooses another."""
    from .commercial_stations import current_split
    split = current_split(revision)
    return (split.payload.get('price_level') if split else None) or 'standard'


def _outputs(revision):
    run = bound_run(revision)
    outputs = {row['key']: row['value'] for row in (run.result.get('values') or [])} if run else {}
    return run, outputs, bool(run) and run.result.get('status') == 'known'


def level_price(revision, level):
    """The calculation's price at a level (a Decimal), or None when it is not known."""
    _, outputs, known = _outputs(revision)
    return _number(outputs.get('price:' + level)) if known and level in BANDS else None


def figures(revision, kind=None, value=None):
    """The price, cost, margin and label of the proposal, with the discount applied when one is given.

    The price before any discount is the calculation's price at the level the PM chose (Standard, Baseline or Floor).
    Values are decimal strings; anything not known is None and the label is 'unknown'.
    """
    run, outputs, known = _outputs(revision)
    level = price_level(revision)
    cost = _number(outputs.get('project_cost')) if known else None
    before = _number(outputs.get('price:' + level)) if known else None
    bands = bands_of(run.rule) if run else None
    thresholds = {key: _number(outputs.get('price:' + key)) if known else None for key in ('baseline', 'floor')}
    after = before
    if kind is not None and before is not None:
        after, _ = discounted(before, kind, value)
    elif kind is not None:
        after = None
    margin, label = health(after, cost, thresholds)
    return {
        'run': run.pk if run else None, 'currency': run.rule.payload.get('currency') if run else None,
        'price_level': level, 'price_standard': _text(_number(outputs.get('price:standard')) if known else None),
        'price_before': _text(before), 'discount_amount': _text(before - after) if before is not None and after is not None else None,
        'price_after': _text(after), 'project_cost': _text(cost),
        'price_baseline': _text(thresholds['baseline']), 'price_floor': _text(thresholds['floor']),
        'margin': _text(margin.quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)) if margin is not None else None,
        'margin_percent': percent(margin), 'label': label,
        'bands': {key: percent(bands[key]) for key in BANDS} if bands else None,
        'breakdown': breakdown(run, outputs, known),
    }


def current(revision):
    return copy(observed_value(('commercial.discount', revision.pk),lambda:_current(revision)))

def _current(revision):
    """The discount in force on this proposal version: the newest row that nothing replaces, or None."""
    return (ProposalDiscount.objects.filter(revision=revision, successor__isnull=True)
            .select_related('actor', 'evidence').order_by('-pk').first())


def approval_covers(discount, decision):
    """An approval covers a discount only when it was given after the discount was recorded."""
    return discount is None or decision.pk > discount.after_decision


def stale_roles(revision, decision_ids):
    """The roles whose approval was given before the discount in force, so do not cover its price."""
    discount = current(revision)
    if discount is None:
        return []
    from .commercial_models import CommercialDecision
    return list(CommercialDecision.objects.filter(pk__in=decision_ids, pk__lte=discount.after_decision)
                .order_by('pk').values_list('role', flat=True))


def below_floor_status(discount):
    """'not_needed', 'waiting' or 'approved' (a current approval by the assigned CEO), or 'unknown' when the margin is."""
    if discount is None:
        return 'not_needed'
    label = figures(discount.revision, discount.kind, discount.value)['label']
    if label == 'unknown':
        return 'unknown'
    if label != 'below_floor':
        return 'not_needed'
    approval = BelowFloorApproval.objects.select_related('actor').filter(discount=discount).first()
    if approval is None:
        return 'waiting'
    try:
        if decision_authority(approval.actor, discount.revision.dossier.case, 'CEO') != approval.authority:
            return 'waiting'
    except (ValidationError, PermissionDenied):
        return 'waiting'
    return 'approved'


def hold(revision):
    """Why this proposal cannot go to the client because of its discount, in plain words, or None."""
    discount = current(revision)
    if discount is None:
        return None
    now = figures(revision, discount.kind, discount.value)
    if now['label'] == 'unknown' or now['price_after'] != discount.figures.get('price_after'):
        return ('The margin after the client discount is not known, so the proposal cannot go to the client. '
                'Check the costing the proposal uses.')
    status = below_floor_status(discount)
    if status == 'waiting':
        return (f'Below floor ({now["margin_percent"]}% over cost after the client discount, under the floor price): '
                'the proposal cannot go to the client until the CEO approves the below-floor discount.')
    return None


def require_clear(revision):
    message = hold(revision)
    if message:
        raise ValidationError(message)


def agreed_total(revision):
    """The price after the discount in force (a decimal string), or None when the proposal has no client discount."""
    discount = current(revision)
    return discount.figures['price_after'] if discount else None


def signed_agreed_total(case):
    """The discounted total of the proposal behind the current signed baseline, or None when it had no client discount."""
    from .commercial_models import BaselineAdoption
    from .models import Baseline
    baseline = Baseline.objects.filter(case=case).first()
    if baseline is None or baseline.signed_id is None:
        return None
    adoption = (BaselineAdoption.objects.filter(revision__dossier__case=case, response__evidence_id=baseline.signed_id)
                .select_related('revision').order_by('-pk').first())
    return agreed_total(adoption.revision) if adoption else None


def _proof(actor, case, upload_ids, revision, reason):
    from apps.agents.models import CaseUpload
    ids = list(dict.fromkeys(upload_ids or []))
    if not 1 <= len(ids) <= 10:
        raise ValidationError('Attach the client’s request (one to ten files).')
    uploads = list(CaseUpload.objects.filter(case=case, actor=actor, pk__in=ids).order_by('pk'))
    if len(uploads) != len(ids):
        raise ValidationError('Attach files you uploaded to this project.')
    body = json.dumps({'kind': EVIDENCE_KIND, 'revision_id': revision.pk, 'reason': reason,
                       'files': [{'upload_id': row.pk, 'name': row.name, 'sha256': row.sha256, 'size': row.size}
                                 for row in uploads]}, sort_keys=True)
    return add_evidence(actor, case.pk, EVIDENCE_KIND, body, f'proposal-discount/v1:{revision.pk}')


def proof_files(evidence):
    try:
        return json.loads(evidence.body).get('files', [])
    except (ValueError, AttributeError):
        return []


@transaction.atomic
def record(actor, case_id, revision_id, kind, value, reason, upload_ids, operation_key, expected, predecessor_id=None):
    """The PM records the discount agreed with the client on the current proposal version."""
    from . import commercial
    from .commercial_models import BaselineAdoption, CommercialDocumentBinding
    from .costing import verify_costing
    from .models import RFPResponse
    from .services import subject

    case = lock_case(actor, case_id, 'commercial.prepare')
    old = ProposalDiscount.objects.filter(operation_key=operation_key).first()
    if old:
        if (old.actor_id, old.revision_id, old.kind, old.value, old.predecessor_id) != (
                actor.pk, revision_id, kind, _number(value), predecessor_id):
            raise ValidationError('IDEMPOTENCY_CONFLICT: this request was already used for a different discount.')
        return old
    if case.revision != expected:
        raise ValidationError('Stale revision; refresh before retrying')
    require(actor, case, 'evidence.add')
    revision = commercial.current_revision(case, revision_id)
    if RFPResponse.objects.filter(commercial=revision).exists():
        raise ValidationError('A bid response is priced in the bid; record a client discount on the project proposal.')
    if commercial.terminal(revision) or BaselineAdoption.objects.filter(revision=revision).exists():
        raise ValidationError('This proposal is closed; prepare a revised proposal to change the price.')
    if CommercialDocumentBinding.objects.filter(revision=revision).exists():
        raise ValidationError('The statement of work is already drafted from this proposal; prepare a revised proposal '
                              'to change the price.')
    authority = decision_authority(actor, case, 'PM')
    verify_costing(subject(case, revision.sources['costing'], 'costing'), revision.sources['plan'])
    commercial.note_required(reason)
    in_force = current(revision)
    if (in_force.pk if in_force else None) != predecessor_id:
        raise ValidationError('STALE_VERSION: the discount on this proposal changed; refresh and try again.')
    if bound_run(revision) is None:
        raise ValidationError('This proposal has no calculated price, so a discount cannot be worked out.')
    result = figures(revision, kind, value)
    if result['project_cost'] is None or result['price_before'] is None:
        raise ValidationError('The project cost or price is not known, so the margin cannot be worked out. '
                              'Complete the costing first.')
    if result['price_baseline'] is None or result['price_floor'] is None:
        raise ValidationError('The costing has no baseline and floor price, so the discounted price cannot be checked. '
                              'Use the costing rule from PSL’s rate card in Setup.')
    _, amount = discounted(_number(result['price_before']), kind, value)
    proof = _proof(actor, case, upload_ids, revision, reason.strip())
    after = revision.decisions.aggregate(last=Max('pk'))['last'] or 0
    row = ProposalDiscount.objects.create(
        revision=revision, run=bound_run(revision), kind=kind, value=amount, reason=reason.strip(), evidence=proof,
        figures=result, authority=authority, after_decision=after, predecessor=in_force, operation_key=operation_key,
        actor=actor)
    event(actor, case, 'commercial.discount_recorded', revision=revision.pk, discount=row.pk, kind=kind,
          value=_text(amount), price_after=result['price_after'], margin=result['margin'], label=result['label'],
          replaces=in_force.pk if in_force else None)
    case.refresh_from_db(fields=['revision'])
    bump(case)
    return row


@transaction.atomic
def approve_below_floor(actor, case_id, discount_id, note, expected):
    """The CEO's own, separately recorded approval of a below-floor discount; never by the person who recorded it."""
    from . import commercial

    case = lock_case(actor, case_id, 'commercial.decide', expected)
    discount = ProposalDiscount.objects.select_related('revision__dossier').filter(
        pk=discount_id, revision__dossier__case=case).first()
    if discount is None:
        raise ValidationError('Choose the discount on this project’s proposal.')
    revision = commercial.current_revision(case, discount.revision_id)
    if current(revision) != discount:
        raise ValidationError('STALE_VERSION: the discount on this proposal changed; refresh and try again.')
    if commercial.terminal(revision):
        raise ValidationError('This proposal is closed; a revised proposal needs its own approvals.')
    commercial.note_required(note)
    status = below_floor_status(discount)
    if status == 'unknown':
        raise ValidationError('The margin after the discount is not known, so a below-floor approval cannot be given.')
    if status == 'not_needed':
        raise ValidationError('This discount keeps the margin within the floor; it goes through the normal approvals.')
    if BelowFloorApproval.objects.filter(discount=discount).exists():
        raise ValidationError('The below-floor discount is already approved.')
    authority = decision_authority(actor, case, 'CEO')
    if actor.pk == discount.actor_id:
        raise PermissionDenied('You recorded this discount, so its below-floor approval needs the CEO, not you.')
    commercial.independence(actor, revision, 'CEO')
    result = figures(revision, discount.kind, discount.value)
    row = BelowFloorApproval.objects.create(discount=discount, note=note.strip(), figures=result, authority=authority,
                                            actor=actor)
    event(actor, case, 'commercial.below_floor_discount_approved', revision=revision.pk, discount=discount.pk,
          approval=row.pk, margin=result['margin'], price_after=result['price_after'])
    bump(case)
    return row
