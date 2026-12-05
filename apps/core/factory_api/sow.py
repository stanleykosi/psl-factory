"""The Costing line's stations in PSL's way of working and the client SOW in PSL's layout (5 Dec 2026).

The panel shows the line's path ("Answering a client RFP" or "Direct proposal") and its records: the scope (station 1),
the estimates and milestones (station 2), the billing split on the proposal (station 4) and the SOW overview (station 7),
with what still stops the SOW, how the line closed if it did, and the PDF. The PM saves each record; Tola drafts the
scope, the milestones and the overview for the PM to check. Setup records the organisation's office address and loads
PSL's SOW template; Finance reads the signed SOW's billing split. Every rule is the service's
(apps/pmo/commercial_stations.py, apps/pmo/sow_document.py); the PDF is adapters/sow_pdf.py.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404

from apps.core.services import event
from apps.documents.models import Template
from apps.identity.services import require, visible_cases
from apps.pmo import commercial, commercial_intake, commercial_stations as stations, sow_document as native
from apps.pmo.commercial_models import CommercialDocumentBinding
from apps.pmo.rate_card import RUNNING_COSTS
from apps.policy.services import decision_authority
from apps.workflows import factory_commercial
from apps.workflows.factory_progress import wake_waiting
from apps.workflows.models import FactoryWork

from .commands import require_line
from .delivery import RESPONSE, recorded
from .http import BOOLEAN, DATETIME, ID, TEXT, UUID, Problem, array, choice, endpoint, nullable, obj
from .proposal_discount import allowed, current_proposal, person
from .reviews import VERSIONS

SHORT = {**TEXT, 'maxLength': 400}
ITEM = {**TEXT, 'maxLength': 160}
TITLED = obj({'title': {**TEXT, 'maxLength': 120}, 'description': SHORT})
WEEK = {'type': 'integer', 'minimum': 1, 'maximum': stations.MAX_WEEKS}
MILESTONE = obj({'name': ITEM, 'start_week': WEEK, 'end_week': WEEK})
STAGE = obj({'name': ITEM, 'percent': {'type': 'string', 'pattern': r'^\d{1,3}(\.\d{1,2})?$'}, 'trigger': ITEM})
DAYS = {'type': 'string', 'pattern': r'^\d{1,4}(\.\d{1,3})?$'}
AMOUNT = {'type': 'string', 'pattern': r'^\d{1,15}(\.\d{1,2})?$'}
SOURCES = {'source_ids': array(ID, limit=20), 'drafted_by_agent': BOOLEAN}
SCOPE = {'design_deliverables': array(TITLED, limit=6), 'development_deliverables': array(TITLED, limit=6),
         'modules': array(TITLED, limit=8), 'out_of_scope': array(ITEM, limit=14), **SOURCES}
ROLE_IN = obj({'role_key': TEXT, 'days': DAYS, 'proof_evidence_id': nullable(ID), 'proof_upload_id': nullable(ID),
               'rfp_contribution_id': nullable(ID), 'source_party': nullable(ITEM)}, optional=('proof_upload_id',))
ROLE_OUT = obj({'role_key': TEXT, 'role': TEXT, 'days': TEXT, 'proof_evidence_id': ID, 'rfp_contribution_id': nullable(ID),
                'source_party': TEXT})
RUNNING = obj({key: AMOUNT for key, _ in RUNNING_COSTS})
ESTIMATES = {'roles': array(ROLE_IN, limit=20), 'running_costs': RUNNING, 'milestones': array(MILESTONE, limit=14),
             'milestones_drafted_by_agent': BOOLEAN}
SPLIT = {'billing_stages': array(STAGE, limit=6)}
OVERVIEW = {'brief': {**TEXT, 'maxLength': 300}, 'overview': {**TEXT, 'maxLength': 3000}, 'objectives': array(TITLED, limit=6), **SOURCES}
RECORDED = {'id': ID, 'recorded_by': TEXT, 'recorded_at': DATETIME}
SOURCE = obj({'key': TEXT, 'label': TEXT, 'evidence_id': nullable(ID)})
OPTION = obj({'id': ID, 'label': TEXT})


def _row(row, **more):
    return {'id': row.pk, 'recorded_by': person(row.actor), 'recorded_at': row.created_at, **row.payload, **more} if row else None


def record_blocker(actor, case):
    if not (allowed(require, actor, case, 'commercial.prepare') and allowed(require, actor, case, 'evidence.add')
            and allowed(decision_authority, actor, case, 'PM')):
        return 'Only the project’s PM records the scope, estimates, billing split and SOW overview.'
    return None


def proposal_blocker(revision):
    if revision is None:
        return 'No proposal is ready yet.'
    if commercial.terminal(revision):
        return 'This proposal is closed; a revised proposal carries its own billing split and SOW.'
    if CommercialDocumentBinding.objects.filter(revision=revision).exists():
        return 'The SOW is already drafted from this proposal.'
    return None


def intake_data(actor, work):
    try:
        return commercial_intake.read(actor, work.case, commercial_intake.latest(work.case))
    except (ValidationError, PermissionDenied):
        return None


@endpoint(response=obj({
    **VERSIONS, 'path': choice('rfp', 'direct'), 'path_label': TEXT, 'psl_layout': nullable(BOOLEAN), 'waiting': nullable(TEXT),
    'can_record': BOOLEAN, 'record_reason': nullable(TEXT),
    'scope': nullable(obj({**RECORDED, **SCOPE})),
    'estimates': nullable(obj({**RECORDED, 'roles': array(ROLE_OUT, limit=20), 'running_costs': RUNNING,
                               'milestones': array(MILESTONE, limit=14), 'milestones_drafted_by_agent': BOOLEAN, 'for_current_scope': BOOLEAN})),
    'roles': array(obj({'key': TEXT, 'name': TEXT}), limit=20), 'roles_problem': nullable(TEXT),
    'running_cost_labels': array(obj({'key': TEXT, 'label': TEXT})), 'team_inputs': array(OPTION, limit=20),
    'proposal_id': nullable(ID), 'proposal_number': nullable(ID), 'total': nullable(TEXT), 'proposal_reason': nullable(TEXT),
    'split': nullable(obj({**RECORDED, **SPLIT})), 'split_locked': BOOLEAN,
    'overview': nullable(obj({**RECORDED, **OVERVIEW})),
    'blockers': array(TEXT), 'closure': nullable(obj({'kind': choice('bid_lost', 'client_declined'), 'reason': TEXT, 'at': DATETIME})),
    'sources': array(SOURCE, limit=20), 'document_version_id': nullable(ID), 'pdf_url': nullable(TEXT),
    'bid': nullable(obj({'sent': TEXT, 'approved': nullable(TEXT), 'differs': BOOLEAN})), 'can_prepare_bid_price': BOOLEAN}),
    summary="Read the Costing line's scope, estimates, billing split and SOW overview, what still stops the SOW, and its PDF")
def detail(request, work_id):
    from apps.pmo.rfp_models import RFPContribution

    actor = request.user
    work = require_line(actor, work_id, factory_commercial.DEFINITION)
    case = work.case
    revision = current_proposal(work)
    blocker = record_blocker(actor, case)
    data = intake_data(actor, work)
    scope, estimates = stations.current_scope(case), stations.current_estimates(case)
    try:
        roles, problem = [{'key': k, 'name': n} for k, n in stations.card(case, actor)[0]], None
    except ValidationError as exc:
        roles, problem = [], exc.messages[0]
    total = None
    if revision is not None and allowed(require, actor, case, 'commercial.prepare'):
        price = native.price(revision)
        total = native.money(*price) if price else None
    version = factory_commercial.document(work)
    pinned = native.for_version(version)
    found = native.blockers(case, revision) if not pinned else []
    key, label = stations.path(case)
    team = RFPContribution.objects.filter(intake__rfp__case=case, person_days__isnull=False).order_by('-pk')[:20]
    return {
        'expected_revision': work.revision, 'case_revision': case.revision, 'path': key, 'path_label': label,
        'psl_layout': stations.psl_line(case, data) if data is not None else None,
        'waiting': work.finding or None if work.status == 'waiting' else None,
        'can_record': blocker is None, 'record_reason': blocker,
        'scope': _row(scope),
        'estimates': _row(estimates, for_current_scope=bool(scope and estimates.scope_id == scope.pk)) if estimates else None,
        'roles': roles, 'roles_problem': problem,
        'running_cost_labels': [{'key': k, 'label': v} for k, v in RUNNING_COSTS],
        'team_inputs': [{'id': row.pk, 'label': f'{row.team}: {row.person_days.normalize():f} days'
                         + (f' from {row.source_party}' if row.source_party else '')} for row in team],
        'proposal_id': revision.pk if revision else None, 'proposal_number': revision.number if revision else None,
        'total': total, 'proposal_reason': proposal_blocker(revision),
        'split': _row(stations.current_split(revision)), 'split_locked': bool(revision and revision.decisions.exists()),
        'overview': _row(stations.current_narrative(revision)),
        'blockers': found, 'closure': stations.closure(case, revision),
        'sources': [{'key': r['key'], 'label': r['label'], 'evidence_id': r['evidence_id']}
                    for r in native.carried_forward(actor, case, revision)][:20] if blocker is None else [],
        'document_version_id': version.pk if pinned else None,
        'pdf_url': f'/api/v1/work/{work.pk}/sow/pdf' if pinned or (blocker is None and revision is not None and not found) else None,
        'bid': stations.bid_price_check(case) if key == 'rfp' else None,
        'can_prepare_bid_price': blocker is None and key == 'rfp' and stations.bid_state(case) == 'open' and allowed(stations.approved_price, case),
    }


KEYED = {'operation_key': UUID, 'predecessor_id': nullable(ID)}


@endpoint(method='POST', request={'oneOf': [
    obj({'action': {'const': 'scope'}, **VERSIONS, **KEYED, **SCOPE}),
    obj({'action': {'const': 'estimates'}, **VERSIONS, **KEYED, **ESTIMATES}),
    obj({'action': {'const': 'billing_split'}, **VERSIONS, **KEYED, 'proposal_id': ID, **SPLIT}),
    obj({'action': {'const': 'overview'}, **VERSIONS, **KEYED, 'proposal_id': ID, **OVERVIEW}),
    obj({'action': {'const': 'bid_price'}, **VERSIONS}),
]}, response=RESPONSE, status=201,
    summary="The PM saves the scope, the estimates and milestones, the billing split or the SOW overview, or prepares the bid price from the approved proposal")
@transaction.atomic
def save(request, work_id, *, body):
    actor = request.user
    bound = require_line(actor, work_id, factory_commercial.DEFINITION)
    work = FactoryWork.objects.select_for_update().select_related('case').get(pk=bound.pk)
    if work.revision != body['expected_revision'] or work.cancel_requested:
        raise ValidationError('STALE_VERSION: refresh the exact commercial work')
    action = body['action']
    if action == 'bid_price':
        row = stations.record_bid_terms(actor, work.case_id, body['case_revision'])
        event(actor, work.case, 'factory.commercial_station', work=work.pk, record=row.pk, command=action)
        return recorded(work, row)
    fields = {'scope': SCOPE, 'estimates': ESTIMATES, 'billing_split': SPLIT, 'overview': OVERVIEW}[action]
    value = {key: body[key] for key in fields}
    args = (body['operation_key'], body['case_revision'], body['predecessor_id'])
    if action in ('billing_split', 'overview'):
        revision = current_proposal(work)
        if revision is None or revision.pk != body['proposal_id']:
            raise ValidationError('STALE_VERSION: choose this work’s current proposal')
        record = stations.record_split if action == 'billing_split' else stations.record_narrative
        row = record(actor, work.case_id, revision.pk, value, *args)
    else:
        record = stations.record_scope if action == 'scope' else stations.record_estimates
        row = record(actor, work.case_id, value, *args)
    work.revision += 1
    if work.status == 'waiting':
        work.status = 'ready'
        work.finding = ''
    work.save()
    event(actor, work.case, 'factory.commercial_station', work=work.pk, record=row.pk, command=action)
    wake_waiting(work.pk)
    return recorded(work, row)


DRAFTS = {'anyOf': [obj(SCOPE), obj({'milestones': array(MILESTONE, limit=14), **SOURCES}), obj(OVERVIEW)]}


@endpoint(method='POST', request=obj({**VERSIONS, 'kind': choice('scope', 'milestones', 'overview')}),
          response=obj({'kind': choice('scope', 'milestones', 'overview'), 'draft': DRAFTS, 'sources': array(SOURCE, limit=24)}),
          summary="Ask Tola to draft the scope, the milestones or the SOW overview for the PM to check (nothing is saved)")
def draft(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, factory_commercial.DEFINITION)
    blocker = record_blocker(actor, work.case)
    if blocker:
        raise PermissionDenied(blocker)
    from apps.agents.sow_writer import propose
    proposal, records = propose(actor, work.case, current_proposal(work), body['kind'])
    return {'kind': body['kind'], 'draft': proposal,
            'sources': [{'key': r['key'], 'label': r['label'], 'evidence_id': r['evidence_id']} for r in records][:24]}


@endpoint(response={'type': 'string', 'format': 'binary'}, media_type='application/pdf',
          summary="Download the SOW in PSL's Scope of Work layout: the drafted client version, or the PM's preview")
def pdf(request, work_id):
    from adapters import sow_pdf

    actor = request.user
    work = require_line(actor, work_id, factory_commercial.DEFINITION)
    case = work.case
    pinned = native.for_version(factory_commercial.document(work))
    if pinned:
        require(actor, case, 'document.read')
        document, preview = pinned.payload, False
    else:
        revision = current_proposal(work)
        if record_blocker(actor, case) or revision is None:
            raise PermissionDenied
        document, preview = native.build(case, revision), True
    response = HttpResponse(sow_pdf.render(document, preview=preview), content_type='application/pdf')
    name = 'scope-of-work-preview.pdf' if preview else f'scope-of-work-v{pinned.version.number}.pdf'
    response['Content-Disposition'] = f'attachment; filename="{name}"'
    return response


# Setup: the organisation's office address and PSL's SOW template.

def home_case(actor, case_id):
    return get_object_or_404(visible_cases(actor), pk=case_id)


@endpoint(response=obj({'office_address': nullable(TEXT), 'can_change': BOOLEAN, 'template_loaded': BOOLEAN,
                        'can_load_template': BOOLEAN, 'template_label': TEXT}),
          summary="Read the organisation's office address printed on every SOW, and whether PSL's SOW template is loaded")
def organisation(request, case_id):
    actor = request.user
    case = home_case(actor, case_id)
    require(actor, case, 'policy.read')
    from apps.policy.organisation_rules import current_set
    rule_set = current_set(case.tenant, case.synthetic)
    return {'office_address': native.office_address(case),
            'can_change': bool(rule_set and rule_set.home_id == case.pk and allowed(require, actor, case, 'policy.configure')),
            'template_loaded': Template.objects.filter(case=case, definition__layout=native.LAYOUT).exists(),
            'can_load_template': allowed(require, actor, case, 'document.template') and allowed(require, actor, case, 'evidence.add'),
            'template_label': native.TEMPLATE_LABEL}


@endpoint(method='POST', request={'oneOf': [
    obj({'action': {'const': 'office_address'}, 'office_address': {**TEXT, 'maxLength': 300}}),
    obj({'action': {'const': 'load_template'}}),
]}, response=obj({'record_id': nullable(ID)}), status=201,
    summary="Record the organisation's office address, or load PSL's SOW template on this workspace")
@transaction.atomic
def change_organisation(request, case_id, *, body):
    actor = request.user
    case = home_case(actor, case_id)
    if body['action'] == 'office_address':
        row = native.set_office_address(actor, case.pk, body['office_address'])
    else:
        require(actor, case, 'document.template')
        row = native.load_template(actor, case)
        if row is None:
            raise Problem(409, 'conflict', "PSL's SOW template is already loaded on this workspace.")
    return {'record_id': row.pk}


@endpoint(response=obj({'stages': nullable(obj({'currency': TEXT, 'total': TEXT, 'version_id': ID, 'proposal_number': ID,
                                                 'stages': array(obj({'name': TEXT, 'percent': TEXT, 'trigger': TEXT, 'amount': TEXT}))}))}),
          summary="Finance reads the signed SOW's billing split as the source for setting up billing (no invoice is made)")
def signed_stages(request, case_id):
    actor = request.user
    case = get_object_or_404(visible_cases(actor), pk=case_id, kind='project')
    return {'stages': native.signed_billing_stages(actor, case)}
