"""A discount agreed with the client on the costing work's proposal, and the CEO's approval of a below-floor one (4 Dec 2026).

The read shows the price before and after the discount, the project cost and its breakdown (resource, operational and
third-party costs, contingency; 5 Dec 2026), the baseline and floor prices, the markup on
cost and the health label (Healthy, Below baseline, Below floor, or unknown), and whether the proposal is held. Prices, cost and margin are shown only to people
who may read the costing source. The writes are the PM's record of the discount (with the client's request as proof) and
the CEO's separate approval of a below-floor discount; every rule is the service's (apps/pmo/proposal_discount.py).
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.services import event
from apps.identity.services import require
from apps.pmo import commercial, proposal_discount as native
from apps.pmo.commercial_models import BaselineAdoption, CommercialDocumentBinding
from apps.pmo.discount_models import BelowFloorApproval
from apps.pmo.models import RFPResponse
from apps.policy.services import decision_authority
from apps.workflows import factory_commercial
from apps.workflows.factory_progress import wake_waiting
from apps.workflows.models import FactoryWork

from .commands import require_line
from .delivery import NOTE, RESPONSE, recorded
from .http import BOOLEAN, DATETIME, ID, TEXT, UUID, array, choice, endpoint, nullable, obj
from .reviews import VERSIONS

LABEL = choice(*native.LABELS)
MONEY = nullable(TEXT)
BREAKDOWN = obj({'resource_cost': MONEY, 'operational_cost': MONEY, 'contingency': MONEY, 'contingency_percent': MONEY,
                 'contingency_base': choice('resource_cost', 'resource_and_operational_cost')},
                optional=('contingency', 'contingency_percent', 'contingency_base'))
FIGURES = obj({'currency': nullable(TEXT), 'price_level': choice(*native.BANDS), 'price_standard': MONEY, 'price_before': MONEY, 'discount_amount': MONEY, 'price_after': MONEY,
               'project_cost': MONEY, 'price_baseline': MONEY, 'price_floor': MONEY, 'margin_percent': MONEY, 'label': LABEL,
               'bands': nullable(obj({'standard': TEXT, 'baseline': TEXT, 'floor': TEXT})),
               'breakdown': nullable(BREAKDOWN)})
DISCOUNT = obj({'id': ID, 'kind': choice(*native.KINDS), 'value': TEXT, 'reason': TEXT, 'recorded_by': TEXT,
                'recorded_at': DATETIME, 'figures': nullable(FIGURES), 'files': array(obj({'name': TEXT}), limit=10)})
BELOW_FLOOR = obj({'status': choice('not_needed', 'waiting', 'approved', 'unknown'), 'by': nullable(TEXT),
                   'at': nullable(DATETIME), 'note': nullable(TEXT), 'can_approve': BOOLEAN})
VALUE = {'type': 'string', 'pattern': r'^\d{1,18}(\.\d{1,4})?$'}
REASON = {**TEXT, 'maxLength': 4000}


def person(user):
    return (user.get_full_name() or user.username).strip()


def allowed(check, *args):
    try:
        check(*args)
        return True
    except (ValidationError, PermissionDenied):
        return False


def shown(figures):
    return {key: figures.get(key) for key in FIGURES['properties']}


def record_blocker(actor, case, revision):
    """Why this reader cannot record a discount on this proposal now, in words, or None."""
    if revision is None:
        return 'No proposal is ready yet.'
    if not (allowed(require, actor, case, 'commercial.prepare') and allowed(require, actor, case, 'evidence.add')
            and allowed(decision_authority, actor, case, 'PM')):
        return 'Only the project’s PM records a discount agreed with the client.'
    if RFPResponse.objects.filter(commercial=revision).exists():
        return 'A bid response is priced in the bid.'
    if commercial.terminal(revision) or BaselineAdoption.objects.filter(revision=revision).exists():
        return 'This proposal is closed; a revised proposal can carry a discount.'
    if CommercialDocumentBinding.objects.filter(revision=revision).exists():
        return 'The statement of work is already drafted from this proposal; a revised proposal can carry a discount.'
    return None


def can_approve(actor, case, revision, discount):
    if discount is None or native.below_floor_status(discount) != 'waiting' or actor.pk == discount.actor_id:
        return False
    if commercial.terminal(revision):
        return False
    return (allowed(require, actor, case, 'commercial.decide') and allowed(decision_authority, actor, case, 'CEO')
            and allowed(commercial.independence, actor, revision, 'CEO'))


def current_proposal(work):
    revision = factory_commercial.proposal(work)
    if revision is None:
        return None
    try:
        return commercial.current_revision(work.case, revision.pk)
    except ValidationError:
        return None


@endpoint(response=obj({**VERSIONS, 'proposal_id': nullable(ID), 'proposal_number': nullable(ID),
                        'figures_visible': BOOLEAN, 'standard': nullable(FIGURES), 'discount': nullable(DISCOUNT),
                        'below_floor': BELOW_FLOOR, 'hold': nullable(TEXT), 'can_record': BOOLEAN,
                        'record_reason': nullable(TEXT)}),
          summary='Read the discount agreed with the client: price before and after, cost, margin, health and any hold')
def detail(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, factory_commercial.DEFINITION)
    case = work.case
    revision = current_proposal(work)
    visible = allowed(require, actor, case, 'costing.source.read')
    discount = native.current(revision) if revision else None
    approval = BelowFloorApproval.objects.select_related('actor').filter(discount=discount).first() if discount else None
    status = native.below_floor_status(discount)
    blocker = record_blocker(actor, case, revision)
    value = None
    if discount:
        value = {'id': discount.pk, 'kind': discount.kind, 'value': format(discount.value.normalize(), 'f'),
                 'reason': discount.reason, 'recorded_by': person(discount.actor), 'recorded_at': discount.created_at,
                 'figures': shown(native.figures(revision, discount.kind, discount.value)) if visible else None,
                 'files': [{'name': row['name']} for row in native.proof_files(discount.evidence)][:10]}
    return {'expected_revision': work.revision, 'case_revision': case.revision,
            'proposal_id': revision.pk if revision else None, 'proposal_number': revision.number if revision else None,
            'figures_visible': visible, 'standard': shown(native.figures(revision)) if revision and visible else None,
            'discount': value,
            'below_floor': {'status': status, 'by': person(approval.actor) if approval and status == 'approved' else None,
                            'at': approval.created_at if approval and status == 'approved' else None,
                            'note': approval.note if approval and status == 'approved' else None,
                            'can_approve': can_approve(actor, case, revision, discount)},
            'hold': native.hold(revision) if revision else None,
            'can_record': blocker is None, 'record_reason': blocker}


@endpoint(method='POST', request={'oneOf': [
    obj({'action': {'const': 'record'}, **VERSIONS, 'proposal_id': ID, 'kind': choice(*native.KINDS), 'value': VALUE,
         'reason': REASON, 'upload_ids': array(ID, limit=10), 'operation_key': UUID, 'predecessor_id': nullable(ID)}),
    obj({'action': {'const': 'approve_below_floor'}, **VERSIONS, 'discount_id': ID, 'note': NOTE}),
]}, response=RESPONSE, status=201,
    summary='Record the discount agreed with the client (PM), or the CEO approval of a below-floor discount')
@transaction.atomic
def decide(request, work_id, *, body):
    actor = request.user
    bound = require_line(actor, work_id, factory_commercial.DEFINITION)
    work = FactoryWork.objects.select_for_update().select_related('case').get(pk=bound.pk)
    if work.revision != body['expected_revision'] or work.cancel_requested:
        raise ValidationError('STALE_VERSION: refresh the exact commercial work')
    if body['action'] == 'record':
        revision = current_proposal(work)
        if revision is None or revision.pk != body['proposal_id']:
            raise ValidationError('STALE_VERSION: choose this work’s current proposal')
        row = native.record(actor, work.case_id, revision.pk, body['kind'], body['value'], body['reason'],
                            body['upload_ids'], body['operation_key'], body['case_revision'], body['predecessor_id'])
    else:
        row = native.approve_below_floor(actor, work.case_id, body['discount_id'], body['note'], body['case_revision'])
    work.revision += 1
    if work.status == 'waiting':
        work.status = 'ready'
        work.finding = ''
    work.save()
    event(actor, work.case, 'factory.commercial_discount', work=work.pk, record=row.pk, command=body['action'])
    wake_waiting(work.pk)
    return recorded(work, row)
