import json

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.urls import reverse
from django.utils.dateparse import parse_date, parse_datetime

from apps.core.services import add_evidence
from apps.core.read_observation import read_observation
from apps.identity.services import require
from apps.workflows import factory_minutes, factory_rfp, factory_rfp_submission_pack as submission_pack
from apps.workflows.factory_rfp_views import human_command
from apps.workflows.models import FactoryWork

from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, UUID, Problem, choice, endpoint, nullable, obj
from .reviews import VERSIONS
from .work import WORK_RESULT, bound_work, result
from .work_proofs import owned_pdf


def require_line(actor, work_id, definition):
    work = bound_work(actor, work_id)
    if work.definition != definition:
        raise Http404
    return work


@endpoint(method='POST', request=obj({**VERSIONS, 'minutes': factory_minutes.FIELDS, 'extraction_id': nullable(ID)}),
          response=WORK_RESULT, summary='Confirm minutes and human-attributed actions against the selected notes')
def confirm_minutes(request, work_id, *, body):
    work = require_line(request.user, work_id, factory_minutes.DEFINITION)
    factory_minutes.confirm(request.user, work.pk, body['expected_revision'], body['case_revision'],
                            body['minutes'], body['extraction_id'])
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return result(work)


@endpoint(method='POST', request=obj({**VERSIONS, 'version_id': ID}), response=WORK_RESULT,
          summary='Request an independent review of the exact outward minutes')
def request_minutes_review(request, work_id, *, body):
    work = require_line(request.user, work_id, factory_minutes.DEFINITION)
    factory_minutes.request_outward_review(request.user, work.pk, body['expected_revision'], body['case_revision'],
                                           body['version_id'])
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return result(work)


MINUTES_HOW = choice(*[key for key, _ in factory_minutes.MinutesSentRecord.HOW])
DAY = {'type': 'string', 'format': 'date'}


@endpoint(method='POST', request=obj({**VERSIONS, 'sent_to': {**TEXT, 'maxLength': 160}, 'how': MINUTES_HOW,
                                      'where': {**TEXT, 'maxLength': 300}, 'sent_on': DAY, 'operation_key': UUID},
                                     optional=('where',)),
          response=WORK_RESULT, summary='Record that the reviewed client minutes were sent to the client (sending is not set up)')
def record_minutes_sent(request, work_id, *, body):
    work = require_line(request.user, work_id, factory_minutes.DEFINITION)
    factory_minutes.record_sent(request.user, work.pk, body['expected_revision'], body['case_revision'], body['sent_to'],
                                body['how'], body.get('where', ''), parse_date(body['sent_on']), body['operation_key'])
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return result(work)


@endpoint(method='POST', request=obj({**VERSIONS, 'answer': {**TEXT, 'maxLength': 2000}, 'answered_on': DAY}),
          response=WORK_RESULT, summary='Record the client’s answer to the minutes (optional)')
def record_minutes_answer(request, work_id, *, body):
    work = require_line(request.user, work_id, factory_minutes.DEFINITION)
    factory_minutes.record_client_answer(request.user, work.pk, body['expected_revision'], body['case_revision'],
                                         body['answer'], parse_date(body['answered_on']))
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return result(work)


class RenewNotesForm(forms.Form):
    expected_revision = forms.IntegerField(min_value=1, max_value=REVISION['maximum'])
    case_revision = forms.IntegerField(min_value=1, max_value=REVISION['maximum'])
    notes_file = forms.FileField()


@endpoint(method='POST', multipart=True, request=obj({**VERSIONS, 'notes_file': {'type': 'string', 'format': 'binary'}}), response=WORK_RESULT,
          summary='Add the meeting notes again when the notes on file are too old to draft the minutes from')
def renew_minutes_notes(request, work_id):
    work = require_line(request.user, work_id, factory_minutes.DEFINITION)
    form = RenewNotesForm(request.POST, request.FILES)
    if not form.is_valid():
        raise ValidationError('Choose the meeting notes file.')
    data = form.cleaned_data
    factory_minutes.renew_notes(request.user, work.pk, data['expected_revision'], data['case_revision'], data['notes_file'])
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return result(work)


PACK = obj({'pack_id': ID, 'number': REVISION, 'cover_note': {'type': 'string'}, 'document_version_id': nullable(ID),
            'decision': nullable(obj({'label': TEXT, 'created_at': DATETIME, 'document_number': REVISION,
                                      'note': nullable({'type': 'string'})})),
            'django_url': TEXT})


@endpoint(response=PACK, summary='Read the exact current bid pack and permitted review readback')
@read_observation
def bid_pack(request, work_id):
    work = require_line(request.user, work_id, factory_rfp.DEFINITION)
    require(request.user, work.case, 'document.read')
    response = factory_rfp.response_for(work)
    document = factory_rfp.review_document(work)
    data = submission_pack.panel(request.user, work, response, document=document)
    pack = data.get('submission_pack')
    if pack is None:
        raise Http404
    # A ready review URL and the latest exact decision refer to the same current pack.
    bound = (document and document.document.current_id == document.pk
             and document.rfpdocumentbinding.snapshot.get('submission_pack') == pack.pk)
    return {'pack_id': pack.pk, 'number': pack.number, 'cover_note': pack.cover_note,
            'document_version_id': document.pk if bound else None,
            'decision': data['submission_pack_decision'],
            'django_url': reverse('factory_invoice_decision', args=[work.pk])}


@endpoint(method='POST', request=obj({
    **VERSIONS, 'response_id': ID, 'base_pack_id': nullable(ID), 'cover_note': {'type': 'string', 'maxLength': 4000},
    'file_extension': {'type': 'string', 'maxLength': 16}, 'file_count': nullable({'type': 'integer', 'minimum': 1, 'maximum': 2**31 - 1}),
    'file_size_rule': choice('', *submission_pack.packs.SIZE_RULES), 'file_size_bytes': nullable(ID),
}), response=obj({'pack_id': ID, 'number': REVISION, **WORK_RESULT['properties']}),
          summary='Save a versioned bid pack with the exact cover note and customer file requirements')
def save_bid_pack(request, work_id, *, body):
    work = require_line(request.user, work_id, factory_rfp.DEFINITION)
    form = submission_pack.SubmissionPackForm({
        'pack-target': body['response_id'], 'pack-base': body['base_pack_id'] or 0,
        **{'pack-' + field: body[field] for field in submission_pack.packs.FIELDS},
    }, prefix='pack')
    if not form.is_valid():
        from django.core.exceptions import ValidationError

        raise ValidationError('Review the cover note and the supplied file requirements.')
    pack = submission_pack.record(request.user, work.pk, body['expected_revision'], body['case_revision'], form.cleaned_data)
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return {'pack_id': pack.pk, 'number': pack.number, **result(work)}


@endpoint(method='POST', request=obj({**VERSIONS, 'pack_id': ID, 'version_id': ID}), response=WORK_RESULT,
          summary='Send a particular bid pack version for independent review')
def request_bid_review(request, work_id, *, body):
    work = require_line(request.user, work_id, factory_rfp.DEFINITION)
    submission_pack.send_for_review(request.user, work.pk, body['expected_revision'], body['case_revision'],
                                    body['pack_id'], body['version_id'])
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return result(work)


@endpoint(method='POST', request=obj({
    **VERSIONS, 'submission_id': ID, 'verdict': choice('won', 'lost', 'pending', 'unknown'), 'observed_at': DATETIME,
    'role': {**TEXT, 'maxLength': 64}, 'evidence_id': nullable(ID), 'note': {'type': 'string', 'maxLength': 4000},
    'selection_packet': {**TEXT, 'maxLength': 256}, 'selection_acknowledged': BOOLEAN,
    'award_amount': {**TEXT, 'maxLength': 64}, 'award_currency': {**TEXT, 'maxLength': 8},
    'customer_expected_on': {'type': 'string', 'format': 'date'}, 'followup_on': {'type': 'string', 'format': 'date'},
    'remind_at': DATETIME, 'loss_reason_key': {**TEXT, 'maxLength': 100}, 'loss_catalog_id': ID,
    'debrief_version_id': ID,
    'upload_id': ID, 'checked': {'const': True},
}, optional=('selection_packet', 'selection_acknowledged', 'award_amount', 'award_currency',
             'customer_expected_on', 'followup_on', 'remind_at', 'loss_reason_key', 'loss_catalog_id',
             'debrief_version_id', 'upload_id', 'checked')), response=WORK_RESULT,
    summary='Record an observed customer outcome against the exact submitted bid')
@transaction.atomic
def bid_outcome(request, work_id, *, body):
    work = require_line(request.user, work_id, factory_rfp.DEFINITION)
    selection = None
    if body.get('selection_acknowledged'):
        selection = {'packet': body.get('selection_packet', ''), 'acknowledged': True}
    evidence_id, revision = body['evidence_id'], body['case_revision']
    if 'upload_id' in body:
        if evidence_id is not None or body.get('checked') is not True:
            raise Problem(422, 'invalid_input', 'Choose one proof and confirm the exact signed copy.')
        require(request.user, work.case, 'rfp.outcome')
        proof = owned_pdf(request.user, work.case, body['upload_id'])
        FactoryWork.objects.select_for_update().only('id').get(pk=work.pk)
        evidence = add_evidence(request.user, work.case_id, 'rfp_outcome',
            json.dumps({**proof, 'submission': body['submission_id'], 'outcome': body['verdict'],
                        'observed_at': body['observed_at'], 'checked': body['checked']}, sort_keys=True),
            f"bid-outcome-copy/v1:{proof['upload_id']}", revision)
        evidence_id, revision = evidence.pk, revision + 1
    human_command(
        request.user, work.pk, body['expected_revision'], revision, 'outcome',
        body['submission_id'], body['role'], body['verdict'], evidence_id, body['note'],
        parse_datetime(body['observed_at']), selection,
        followup_on=parse_date(body['followup_on']) if 'followup_on' in body else None,
        award_amount=body.get('award_amount'), award_currency=body.get('award_currency'),
        customer_expected_on=parse_date(body['customer_expected_on']) if 'customer_expected_on' in body else None,
        remind_at=parse_datetime(body['remind_at']) if 'remind_at' in body else None,
        loss_reason_key=body.get('loss_reason_key', ''), loss_catalog_id=body.get('loss_catalog_id'),
        debrief_version_id=body.get('debrief_version_id'),
    )
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return result(work)
