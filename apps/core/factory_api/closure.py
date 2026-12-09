"""Capture an exact successor report on an existing controlled closure journey."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.core.models import Evidence
from apps.core.read_budget import limit_queries
from apps.core.read_observation import read_observation
from apps.core.services import add_evidence, lock_case
from apps.identity.factory_access import readable_cases
from apps.identity.services import require
from apps.finance import payments_overview
from apps.finance.fixed_charge import case_access
from apps.pmo import delivery, delivery_closure
from apps.pmo.models import DeliveryDossier, MeetingVersion
from apps.workflows import factory, factory_closure
from apps.workflows.factory_progress import wake_waiting
from apps.workflows.models import FactoryWork, HumanTask

from .commands import require_line
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, array, choice, endpoint, nullable, obj
from .intake_sources import positive_id
from .reviews import VERSIONS
from .work import WORK_RESULT, result


PROOF = obj({'id': ID, 'version': ID, 'kind': TEXT})


def proof_rows(case):
    rows = public_evidence(Evidence.objects.filter(case=case)).only('kind', 'version').order_by('-pk')[:50]
    return [{'id': row.pk, 'version': row.version, 'kind': row.kind} for row in rows]


def closure_decision(actor, case, dossier, recorded):
    """The prepared closure report and the proofs a decision may cite; null unless this person may decide it now."""
    if recorded is not None:
        return None
    try:
        require(actor, case, 'delivery.closure_decide')
        factory.access(actor, case, 'factory.read', factory_closure.DEFINITION)
    except PermissionDenied:
        return None
    work = FactoryWork.objects.filter(case=case, definition=factory_closure.DEFINITION, request__dossier=dossier.pk
                                      ).exclude(status='cancelled').order_by('-pk').first()
    version = factory_closure.document(work) if work else None
    if version is None or HumanTask.objects.filter(version=version, status='open').exists():
        return None
    # 3 Dec 2026 / 7 Dec 2026: the decisions this person may make here, as the project's PMO Lead (D05),
    # with legacy fallback for historical 'Head of PMO' records.
    from apps.policy.services import decision_authority

    verdicts = []
    for verdict in ('approve', 'return'):
        for role in ('PMO Lead', 'Head of PMO'):
            try:
                decision_authority(actor, case, role, verdict)
            except (PermissionDenied, ValidationError):
                continue
            verdicts.append(verdict)
            break
    if not verdicts:
        return None
    return {'version_id': version.pk, 'proofs': proof_rows(case), 'verdicts': verdicts}


def closure_review(actor, case, dossier, recorded):
    """The closure report waiting for this person's controlled-document review; null otherwise."""
    if recorded is not None:
        return None
    try:
        require(actor, case, 'document.review_controlled')
    except PermissionDenied:
        return None
    work = FactoryWork.objects.filter(case=case, definition=factory_closure.DEFINITION, request__dossier=dossier.pk
                                      ).exclude(status='cancelled').order_by('-pk').first()
    version = factory_closure.document(work) if work else None
    if version is None or not HumanTask.objects.filter(version=version, status='open').exists():
        return None
    return {'version_id': version.pk}


def finance_scope(actor, case_id, dossier_id):
    case = get_object_or_404(readable_cases(actor), pk=case_id, kind='project')
    require(actor, case, 'delivery.finance_confirm')
    return case, get_object_or_404(DeliveryDossier.objects.filter(case=case), pk=dossier_id)


@endpoint(response=obj({'revision': REVISION, 'confirmation_id': nullable(ID), 'finding': nullable(TEXT),
    'milestones': array(obj({'milestone_id': ID, 'receipt_id': ID}), limit=200), 'proofs': array(PROOF, limit=50)},
        optional=('proofs',)),
          summary='Read the exact milestone notifications Finance must confirm before closure')
def finance_options(request, case_id, dossier_id):
    case, dossier = finance_scope(request.user, case_id, dossier_id)
    known, finding, confirmation_id = [], None, None
    with limit_queries(500):
        try:
            known = delivery_closure.finance_inputs(dossier)['milestones']
        except ValidationError as exc:
            finding = exc.messages[0]
        if finding is None:
            try:
                confirmation_id = delivery_closure.current_finance_confirmation(dossier).pk
            except ValidationError:
                pass
    return {'revision': case.revision, 'confirmation_id': confirmation_id, 'finding': finding,
            'milestones': [{'milestone_id': row[0], 'receipt_id': row[1]} for row in known], 'proofs': proof_rows(case)}


@endpoint(method='POST', request=obj({'revision': REVISION, 'milestone_ids': array(ID, limit=200),
    'inventory_complete': {'const': True}, 'evidence_id': nullable(ID), 'note': {**TEXT, 'maxLength': 4000}},
    optional=('evidence_id',)),
    response=obj({'confirmation_id': ID, 'revision': REVISION}), status=201,
    summary='Confirm the complete milestone notification inventory with Finance proof')
@transaction.atomic
def finance_confirmation(request, case_id, dossier_id, *, body):
    actor = request.user
    case, dossier = finance_scope(actor, case_id, dossier_id)
    case_rev = body['revision']
    evidence_id = body.get('evidence_id')
    if evidence_id is not None:
        get_object_or_404(public_evidence(case.evidence.all()), pk=evidence_id)
    else:
        ev = add_evidence(actor, case.pk, 'finance_confirmation', body['note'],
                          f'psl:finance-closure-confirm:{dossier.pk}', case_rev)
        evidence_id = ev.pk
        case.refresh_from_db(fields=['revision'])
        case_rev = case.revision
    row = delivery_closure.confirm_finance(actor, case.pk, dossier.pk, body['milestone_ids'],
                                          body['inventory_complete'], evidence_id, body['note'], case_rev)
    for wid in FactoryWork.objects.filter(
        case=case, definition=factory_closure.DEFINITION, request__dossier=dossier.pk
    ).values_list('pk', flat=True):
        wake_waiting(wid)
    case.refresh_from_db(fields=['revision'])
    return {'confirmation_id': row.pk, 'revision': case.revision}


@endpoint(response=obj({'revision': REVISION, 'as_of': DATETIME, 'ready_to_prepare': BOOLEAN,
    'recorded_closure_id': nullable(ID), 'checks': array(obj({'key': TEXT, 'title': TEXT,
        'status': choice('current', 'held', 'unknown', 'closed', 'recorded', 'unavailable'),
        'summary': TEXT, 'references': array(ID), 'finding': nullable(TEXT)})),
    'debt': nullable(obj({'items': array(obj({'reference': TEXT, 'currency': TEXT, 'basis': TEXT,
        'owed': nullable(TEXT), 'api_url': TEXT}), limit=25), 'limited': BOOLEAN, 'as_of': {'type': 'string', 'format': 'date'}})),
    'retrospective_url': nullable(TEXT),
    'decision': nullable(obj({'version_id': ID, 'proofs': array(PROOF, limit=50),
                              'verdicts': array(choice('approve', 'return'), limit=2)}, optional=('verdicts',))),
    'review': nullable(obj({'version_id': ID})),
}, optional=('decision', 'review')), query={'retrospective_id': ID, 'report_evidence_id': ID},
          summary='Read exact closure evidence and independent prerequisite holds before preparing closure')
@read_observation
def checklist(request, case_id, dossier_id):
    actor = request.user
    case = get_object_or_404(readable_cases(actor), pk=case_id, kind='project')
    require(actor, case, 'delivery.read')
    get_object_or_404(DeliveryDossier.objects.filter(case=case).only('pk'), pk=dossier_id)
    with limit_queries(1000):
        dossier = delivery.dossier_for(case, dossier_id, current=False)
        closed = delivery.latest(dossier, 'closure', False)
        if closed:
            checked = delivery_closure.recorded_closure_requirements(actor, dossier, closed)
        else:
            selection = {name: positive_id(request, name) for name in ('retrospective_id', 'report_evidence_id')}
            if selection['retrospective_id'] is None or selection['report_evidence_id'] is None:
                active_work = FactoryWork.objects.filter(
                    case=case, definition=factory_closure.DEFINITION, request__dossier=dossier.pk
                ).exclude(status='cancelled').order_by('-pk').first()
                if active_work is not None:
                    try:
                        _, data, _ = factory_closure.source(active_work, actor, current=False)
                        for name in ('retrospective_id', 'report_evidence_id'):
                            if selection[name] is None:
                                selection[name] = data['inputs'].get(name)
                    except (ValidationError, PermissionDenied):
                        pass
            public = public_evidence(case.evidence.all())
            if selection['retrospective_id'] is not None:
                get_object_or_404(MeetingVersion.objects.filter(meeting__case=case, kind='retrospective',
                    evidence_id__in=public.values('pk')).only('pk'), pk=selection['retrospective_id'])
            if selection['report_evidence_id'] is not None:
                get_object_or_404(public.filter(kind='closure_report').only('pk'), pk=selection['report_evidence_id'])
            checked = delivery_closure.closure_requirements(dossier, selection)
    retrospective_url = None
    retrospective_id = next((row['references'][0] for row in checked['checks']
                             if row['key'] == 'retrospective' and row['references']), None)
    if retrospective_id:
        try:
            require(actor, case, 'meeting.read')
        except PermissionDenied:
            pass
        else:
            meeting = MeetingVersion.objects.filter(meeting__case=case, pk=retrospective_id, kind='retrospective',
                evidence_id__in=public_evidence(case.evidence.all())).values_list('meeting_id', flat=True).first()
            if meeting:
                retrospective_url = f'/api/v1/projects/{case.pk}/meetings/{meeting}?version_id={retrospective_id}'
    debt = None
    try:
        require(actor, case, 'finance.read')
        case_access(actor, case)
    except (PermissionDenied, ValidationError):
        pass
    else:
        as_of = timezone.localdate()
        rows, _, ending, limited = payments_overview.page(actor, [case], '', '', None, as_of)
        debt = {'as_of': as_of, 'limited': limited or ending is not None, 'items': [
            {'reference': row['reference'], 'currency': row['currency'], 'basis': row['basis'],
             'owed': str(row['owed']) if row['owed'] is not None else None,
             'api_url': f"/api/v1/projects/{case.pk}/billing-invoices/{row['invoice_id']}"}
            for row in rows if row['owed'] != 0]}
    return {'revision': case.revision, 'as_of': checked['as_of'], 'ready_to_prepare': checked['ready_to_prepare'],
        'recorded_closure_id': checked['recorded_closure_id'], 'retrospective_url': retrospective_url, 'debt': debt,
        'decision': closure_decision(actor, case, dossier, checked['recorded_closure_id']),
        'review': closure_review(actor, case, dossier, checked['recorded_closure_id']),
        'checks': [{**row, 'finding': row.get('finding') or None} for row in checked['checks']]}


@endpoint(method='POST', request=obj({**VERSIONS, 'previous_evidence_id': nullable(ID),
    'report_text': {**TEXT, 'maxLength': 16000}, 'source_reference': {**TEXT, 'maxLength': 160},
    'reason': {**TEXT, 'maxLength': 2000},
}), response=obj({**WORK_RESULT['properties'], 'report_evidence_id': ID}), status=201,
          summary='Capture and bind a replacement closure report for fresh review against its exact predecessor')
@transaction.atomic
def replace_report(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, factory_closure.DEFINITION)
    work = FactoryWork.objects.select_for_update(of=('self',)).select_related('case', 'source_head').get(pk=work.pk)
    if work.revision != body['expected_revision']:
        raise ValidationError('STALE_VERSION: Open the current closure work before recording a replacement.')
    factory.access(actor, work.case, 'factory.manage', work.definition)
    case = lock_case(actor, work.case_id, 'evidence.add', body['case_revision'])
    work.case = case
    _, data, inputs = factory_closure.source(work, actor, current=False)
    if data['inputs']['report_evidence_id'] != body['previous_evidence_id']:
        raise ValidationError('STALE_VERSION: Review the current selected closure report.')
    report = body['report_text'].strip()
    reference = body['source_reference'].strip()
    if not report or not reference:
        raise ValidationError('Provide the observed report text and its source reference.')
    previous = inputs.get(body['previous_evidence_id'])
    if previous and previous.body == report:
        raise ValidationError('Submit the corrected report content or select an existing source.')
    evidence = add_evidence(actor, case.pk, 'closure_report', report, 'psl:closure-report:' + reference, case.revision)
    case.refresh_from_db(fields=['revision'])
    revised = factory_closure.correct(actor, work.pk, work.revision, case.revision,
        {**data['inputs'], 'report_evidence_id': evidence.pk}, body['reason'])
    wake_waiting(revised.pk)
    return {**result(revised), 'report_evidence_id': evidence.pk}


@endpoint(method='POST', request=obj({**VERSIONS, 'template_id': nullable(ID),
    'retrospective_id': nullable(ID), 'report_evidence_id': nullable(ID),
    'report_text': nullable({**TEXT, 'maxLength': 16000}), 'reason': {**TEXT, 'maxLength': 2000},
}, optional=('template_id', 'retrospective_id', 'report_evidence_id', 'report_text')),
    response=WORK_RESULT, status=200,
    summary='Supply or update closure template, retrospective or PM report inputs on an open closure work item')
@transaction.atomic
def update_inputs(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, factory_closure.DEFINITION)
    work = FactoryWork.objects.select_for_update(of=('self',)).select_related('case', 'source_head').get(pk=work.pk)
    if work.revision != body['expected_revision']:
        raise ValidationError('STALE_VERSION: Open the current closure work before updating its inputs.')
    factory.access(actor, work.case, 'factory.manage', work.definition)
    case = lock_case(actor, work.case_id, 'evidence.add', body['case_revision'])
    work.case = case
    _, data, _ = factory_closure.source(work, actor, current=False)
    updated = dict(data['inputs'])
    for key in ('template_id', 'retrospective_id', 'report_evidence_id'):
        if key in body and body[key] is not None:
            updated[key] = body[key]
    if body.get('report_text'):
        text = body['report_text'].strip()
        if text:
            ev = add_evidence(actor, case.pk, 'closure_report', text,
                              f'psl:closure-report:work-{work.pk}', case.revision)
            updated['report_evidence_id'] = ev.pk
            case.refresh_from_db(fields=['revision'])
    revised = factory_closure.correct(actor, work.pk, work.revision, case.revision, updated, body['reason'])
    return result(revised)
