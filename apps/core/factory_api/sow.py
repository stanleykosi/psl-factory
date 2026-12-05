"""The client SOW in PSL's own Scope of Work layout on the costing work (5 Dec 2026).

The panel shows the PM's SOW details on the current proposal (billing stages, milestones, out of scope and the narrative),
what still stops the SOW, and the PDF. The PM saves the details; Tola drafts the narrative from the records carried
forward from the won bid for the PM to check. Setup records the organisation's office address and loads PSL's SOW
template on a project; Finance reads the signed SOW's billing stages. Every rule is the service's
(apps/pmo/sow_document.py); the PDF is adapters/sow_pdf.py.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404

from apps.core.services import event
from apps.identity.services import require, visible_cases
from apps.policy.services import decision_authority
from apps.pmo import commercial, commercial_intake, sow_document as native
from apps.pmo.commercial_models import CommercialDocumentBinding
from apps.documents.models import Template
from apps.workflows import factory_commercial
from apps.workflows.factory_progress import wake_waiting
from apps.workflows.models import FactoryWork

from .commands import require_line
from .delivery import RESPONSE, recorded
from .http import BOOLEAN, DATETIME, ID, TEXT, UUID, Problem, array, endpoint, nullable, obj
from .proposal_discount import allowed, current_proposal, person
from .reviews import VERSIONS

SHORT = {**TEXT, 'maxLength': 400}
TITLED = obj({'title': {**TEXT, 'maxLength': 120}, 'description': SHORT})
MILESTONE = obj({'name': {**TEXT, 'maxLength': 160}, 'start_week': {'type': 'integer', 'minimum': 1, 'maximum': native.MAX_WEEKS},
                 'end_week': {'type': 'integer', 'minimum': 1, 'maximum': native.MAX_WEEKS}})
STAGE = obj({'name': {**TEXT, 'maxLength': 160}, 'percent': {'type': 'string', 'pattern': r'^\d{1,3}(\.\d{1,2})?$'},
             'trigger': {**TEXT, 'maxLength': 160}})
FIELDS = {'brief': {**TEXT, 'maxLength': 300}, 'overview': {**TEXT, 'maxLength': 3000},
          'objectives': array(TITLED, limit=6), 'design_deliverables': array(TITLED, limit=6),
          'development_deliverables': array(TITLED, limit=6), 'modules': array(TITLED, limit=8),
          'milestones': array(MILESTONE, limit=14), 'billing_stages': array(STAGE, limit=6),
          'out_of_scope': array({**TEXT, 'maxLength': 160}, limit=14), 'source_ids': array(ID, limit=20),
          'drafted_by_agent': BOOLEAN}
DRAFT_FIELDS = {**FIELDS, 'brief': {'type': 'string', 'maxLength': 300}, 'overview': {'type': 'string', 'maxLength': 3000}}
INPUTS = obj({'id': ID, 'recorded_by': TEXT, 'recorded_at': DATETIME, **FIELDS})
SOURCE = obj({'key': TEXT, 'label': TEXT, 'evidence_id': nullable(ID)})


def _inputs(row):
    return {'id': row.pk, 'recorded_by': person(row.actor), 'recorded_at': row.created_at, **row.payload}


def record_blocker(actor, case, revision):
    if revision is None:
        return 'No proposal is ready yet.'
    if not (allowed(require, actor, case, 'commercial.prepare') and allowed(require, actor, case, 'evidence.add')
            and allowed(decision_authority, actor, case, 'PM')):
        return 'Only the project’s PM enters the SOW details.'
    if commercial.terminal(revision):
        return 'This proposal is closed; a revised proposal carries new SOW details.'
    if CommercialDocumentBinding.objects.filter(revision=revision).exists():
        return 'The SOW is already drafted from this proposal.'
    return None


def layout_selected(actor, work):
    try:
        data = commercial_intake.read(actor, work.case, work.source_head)
    except (ValidationError, PermissionDenied):
        return None
    template = Template.objects.filter(case=work.case, pk=data['template_id']).first() if data['template_id'] else None
    return bool(template and native.is_psl_layout(template))


@endpoint(response=obj({**VERSIONS, 'proposal_id': nullable(ID), 'proposal_number': nullable(ID), 'inputs': nullable(INPUTS),
                        'can_record': BOOLEAN, 'record_reason': nullable(TEXT), 'stages_locked': BOOLEAN,
                        'blockers': array(TEXT), 'total': nullable(TEXT), 'psl_layout': nullable(BOOLEAN),
                        'sources': array(SOURCE, limit=20), 'document_version_id': nullable(ID), 'pdf_url': nullable(TEXT)}),
          summary="Read the SOW details for PSL's Scope of Work layout, what still stops the SOW, and its PDF")
def detail(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, factory_commercial.DEFINITION)
    case = work.case
    revision = current_proposal(work)
    inputs = native.current(revision)
    blocker = record_blocker(actor, case, revision)
    sources = []
    if revision is not None and blocker is None:
        sources = [{'key': row['key'], 'label': row['label'], 'evidence_id': row['evidence_id']}
                   for row in native.carried_forward(actor, case, revision)][:20]
    total = None
    if revision is not None and allowed(require, actor, case, 'commercial.prepare'):
        price = native.price(revision)
        total = native.money(*price) if price else None
    version = factory_commercial.document(work)
    pinned = native.for_version(version)
    previewable = blocker is None and revision is not None and not native.blockers(case, revision, inputs)
    return {'expected_revision': work.revision, 'case_revision': case.revision,
            'proposal_id': revision.pk if revision else None, 'proposal_number': revision.number if revision else None,
            'inputs': _inputs(inputs) if inputs else None, 'can_record': blocker is None, 'record_reason': blocker,
            'stages_locked': bool(revision and native.stages_locked(revision)),
            'blockers': native.blockers(case, revision, inputs) if not pinned else [], 'total': total,
            'psl_layout': layout_selected(actor, work), 'sources': sources,
            'document_version_id': version.pk if pinned else None,
            'pdf_url': f'/api/v1/work/{work.pk}/sow/pdf' if pinned or previewable else None}


@endpoint(method='POST', request=obj({**VERSIONS, 'proposal_id': ID, 'operation_key': UUID, 'predecessor_id': nullable(ID),
                                      **FIELDS}), response=RESPONSE, status=201,
          summary="Save the PM's SOW details (billing stages, milestones, out of scope, narrative) on the current proposal")
@transaction.atomic
def save(request, work_id, *, body):
    actor = request.user
    bound = require_line(actor, work_id, factory_commercial.DEFINITION)
    work = FactoryWork.objects.select_for_update().select_related('case').get(pk=bound.pk)
    if work.revision != body['expected_revision'] or work.cancel_requested:
        raise ValidationError('STALE_VERSION: refresh the exact commercial work')
    revision = current_proposal(work)
    if revision is None or revision.pk != body['proposal_id']:
        raise ValidationError('STALE_VERSION: choose this work’s current proposal')
    value = {key: body[key] for key in FIELDS}
    row = native.record(actor, work.case_id, revision.pk, value, body['operation_key'], body['case_revision'],
                        body['predecessor_id'])
    work.revision += 1
    if work.status == 'waiting':
        work.status = 'ready'
        work.finding = ''
    work.save()
    event(actor, work.case, 'factory.commercial_sow_inputs', work=work.pk, record=row.pk)
    wake_waiting(work.pk)
    return recorded(work, row)


@endpoint(method='POST', request=obj(VERSIONS), response=obj({'draft': obj(DRAFT_FIELDS), 'sources': array(SOURCE, limit=20)}),
          summary="Ask Tola to draft the SOW narrative from the records carried forward from the won bid (nothing is saved)")
def draft(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, factory_commercial.DEFINITION)
    revision = current_proposal(work)
    blocker = record_blocker(actor, work.case, revision)
    if blocker:
        raise PermissionDenied(blocker)
    from apps.agents.sow_writer import propose
    proposal, records = propose(actor, work.case, revision)
    return {'draft': proposal, 'sources': [{'key': row['key'], 'label': row['label'], 'evidence_id': row['evidence_id']}
                                           for row in records][:20]}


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
        if record_blocker(actor, case, revision):
            raise PermissionDenied
        document, preview = native.build(case, revision, native.current(revision)), True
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
          summary="Finance reads the signed SOW's billing stages as the source for setting up billing (no invoice is made)")
def signed_stages(request, case_id):
    actor = request.user
    case = get_object_or_404(visible_cases(actor), pk=case_id, kind='project')
    return {'stages': native.signed_billing_stages(actor, case)}
