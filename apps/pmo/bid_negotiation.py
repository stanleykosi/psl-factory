"""Negotiation of the outward quotation. Internal costs keep their own Finance controls."""
import json
from decimal import Decimal, ROUND_HALF_UP, localcontext

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Audit
from apps.core.services import add_evidence, bump, event, lock_case
from apps.finance.rules import decimal
from apps.identity.services import require
from apps.policy.services import decision_authority
from apps.workflows import factory_rfp as factory
from apps.workflows.models import FactoryWork
from . import rfp, rfp_pricing
from .services import subject

EVENT = 'rfp.price_negotiation'
MANAGERS = ('PMO Lead', 'CEO', 'Head of PMO')


def latest(work):
    return Audit.objects.filter(case=work.case, action=EVENT, data__work=work.pk,
                                data__head=work.source_head_id).order_by('-pk').first()


def hold(work):
    last = latest(work)
    if last and last.data['step'] in ('request', 'counter', 'accept'):
        raise ValidationError('Finish the price discussion or return the request before submitting this bid.')


def require_settled_response(response):
    last = Audit.objects.filter(case=response.rfp.case, action=EVENT, data__response=response.pk).order_by('-pk').first()
    if last and last.data['step'] != 'return':
        raise ValidationError('Complete the price discussion and use the freshly reviewed response.')


def quote(work):
    pk = factory.inputs(work)['public_terms']
    if not pk:
        return None
    terms = subject(work.case, pk, 'rfp_commercial_terms')
    return rfp_pricing.read(terms, rfp_pricing.QUOTE)


def _below_floor(work, after):
    """Return True when the bid has a bound rate-card floor price and the offered price sits below it."""
    response = factory.response_for(work)
    if not response or not getattr(response, 'commercial_id', None):
        return False
    from .proposal_discount import level_price
    floor = level_price(response.commercial, 'floor')
    if floor is None:
        return False
    return Decimal(str(after)) < floor


def permissions(actor, work, last):
    from .commercial_stations import uses_psl_line
    if uses_psl_line(work.case):
        return []
    root = factory.subject(work)
    try:
        pm = rfp.current_assignment(root).pm_id == actor.pk
        if pm:
            require(actor, work.case, 'factory.manage')
    except (PermissionDenied, ValidationError):
        pm = False
    if not last or last.data['step'] in ('return', 'applied'):
        return ['request'] if pm else []
    if last.data['step'] in ('counter', 'accept'):
        return ['apply', 'return'] if pm else []
    if last.data['requester'] == actor.pk:
        return []
    roles = ('CEO',) if _below_floor(work, last.data.get('after', '0')) else MANAGERS
    for role in roles:
        try:
            require(actor, work.case, 'commercial.decide')
            decision_authority(actor, work.case, role)
            return ['accept', 'counter', 'return']
        except (PermissionDenied, ValidationError):
            continue
    return []


def price_after(original, mode, raw):
    if mode not in ('percentage', 'amount'):
        raise ValidationError('Choose either percentage or amount for the discount.')
    amount = decimal(raw, positive=True)
    if mode == 'percentage':
        if amount >= 100:
            raise ValidationError('A discount must be less than 100 percent.')
        with localcontext() as ctx:
            ctx.prec = 64
            amount = (original * amount / 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    if amount >= original or not amount:
        raise ValidationError('Choose a discount smaller than the quoted price.')
    with localcontext() as ctx:
        ctx.prec = 64
        return format(original - amount, 'f')


def available(work):
    return (work.status not in ('verified', 'cancelled', 'followup_needed') and not work.cancel_requested
            and not (work.lease_until and work.lease_until > timezone.now())
            and not factory.submission_for(work) and not factory.native_publications(work).exclude(job__status='cancelled').exists())


@transaction.atomic
def change(actor, work_id, data):
    work = FactoryWork.objects.select_for_update(of=('self',)).select_related('case', 'source_head').get(
        pk=work_id, definition=factory.DEFINITION)
    case = lock_case(actor, work.case_id, 'rfp.read', data['case_revision'])
    work.case = case
    if work.revision != data['expected_revision'] or not available(work):
        raise ValidationError('Refresh this bid. A sent or reserved bid needs a separate follow-up.')
    from .commercial_stations import uses_psl_line
    if uses_psl_line(case):
        raise ValidationError('This bid uses the Costing line. Record client discounts on the Costing line and update the bid price from there.')
    last = latest(work)
    if data['previous'] != (last.pk if last else None):
        raise ValidationError('The price discussion changed. Read the latest offer.')
    step = data['action']
    options = permissions(actor, work, last)
    if step == 'set_quote' and not quote(work) and 'request' in options:
        rfp.note(data['reason'])
        selected = factory.inputs(work)
        currency = str(data.get('currency') or 'NGN').strip().upper()
        payload = {'schema':rfp_pricing.QUOTE, 'amount':format(decimal(data['value'], positive=True),'f'),
                   'currency':currency,'basis':data['basis'],'terms':data['terms']}
        evidence = add_evidence(actor, case.pk, 'rfp_commercial_terms', json.dumps(payload, sort_keys=True),
                                f'psl:bid-opening-quotation:{work.pk}', case.revision)
        rfp_pricing.read(evidence, rfp_pricing.QUOTE)
        inputs = {k:selected[k] for k in factory.FIELDS}
        inputs['public_terms'] = evidence.pk
        case.refresh_from_db()
        return factory.correct(actor, work.pk, work.revision, case.revision, inputs, data['reason'])
    if step not in options:
        raise PermissionDenied('This price decision belongs to the assigned PM or an independent management reviewer.')
    rfp.note(data['reason'])
    current = quote(work)
    if not current or not current.get('currency'):
        raise ValidationError('Choose an outward quotation with a stated amount, currency and price basis first.')
    facts = dict(last.data) if last else {}
    if step == 'request':
        response = factory.response_for(work)
        if response is None:
            raise ValidationError('Prepare the bid response before requesting a discount.')
        proof = subject(case, data['proof_id'])
        from apps.core.evidence_access import public_evidence
        if not public_evidence(case.evidence.filter(pk=proof.pk)).exists():
            raise ValidationError('Choose project evidence of the client request.')
        facts = {'requester': actor.pk, 'proof': proof.pk, 'original': format(current['amount'], 'f'),
                 'basis': current['basis'], 'response': response.pk}
    if step in ('request', 'counter'):
        facts.update(mode=data['mode'], value=data['value'], after=price_after(current['amount'], data['mode'], data['value']))
    if step == 'counter' and _below_floor(work, facts['after']):
        try:
            require(actor, case, 'commercial.decide')
            decision_authority(actor, case, 'CEO')
        except (PermissionDenied, ValidationError):
            raise PermissionDenied('A bid counteroffer below the costing floor requires CEO approval.') from None
    if step in ('counter', 'accept'):
        facts['manager'] = actor.pk
    if step == 'apply':
        manager = last.actor
        # Recheck the manager who made the decision against the project today.
        proposal = Audit.objects.get(pk=last.data['previous'], case=case, action=EVENT)
        if 'accept' not in permissions(manager, work, proposal):
            raise ValidationError('The management decision requires fresh authority.')
        values = dict(current, amount=facts['after'])
        if not data['terms'].strip():
            raise ValidationError('Write the exact terms that should accompany the new price.')
        values['terms'] = data['terms'].strip()
        terms = add_evidence(actor, case.pk, 'rfp_commercial_terms', json.dumps(values, sort_keys=True),
                             f'psl:negotiated-bid:{work.pk}:{last.pk}', case.revision)
        selected = factory.inputs(work)
        inputs = {k: selected[k] for k in factory.FIELDS}
        inputs['public_terms'] = terms.pk
        case.refresh_from_db()
        revised = factory.correct(actor, work.pk, work.revision, case.revision, inputs, data['reason'], negotiated_offer=last.pk)
        facts.update(new_terms=terms.pk, previous_head=work.source_head_id)
        work = revised
    event(actor, case, EVENT, **dict(facts, work=work.pk, head=work.source_head_id,
                                    step='applied' if step == 'apply' else step, reason=data['reason'].strip(),
                                    previous=last.pk if last else None))
    bump(case)
    return work
