"""The same private bid intake and current organisation delegation as Start work."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.utils.dateparse import parse_datetime
from django.shortcuts import get_object_or_404
from django.urls import reverse

from apps.core.views import accessible_case
from apps.pmo import rfp_fresh_intake, rfp_intake_context, rfp_intake_upload, rfp_replace_document as replacing
from apps.pmo.models import RFPIntake
from apps.workflows.factory_fresh_bid_views import ReceivedBidForm
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, UUID, Problem, array, choice, endpoint, nullable, obj


METHOD = choice(*(value for value, _ in rfp_intake_context.METHODS))
FACTS = obj({'prospect_name': nullable(TEXT), 'submission_method': nullable(METHOD),
             'submission_target': nullable(TEXT), 'source_version': REVISION})


@endpoint(response=obj({'id': ID, 'case_id': UUID, 'reference': TEXT, 'number': REVISION, 'current': BOOLEAN,
                        'received_at': DATETIME, 'deadline_status': choice('unknown', 'stated', 'not_stated'),
                        'deadline_at': nullable(DATETIME), 'customer_instructions': nullable(FACTS), 'note': nullable(TEXT),
                        'original': obj({'filename': TEXT, 'bytes': ID, 'download_url': TEXT}),
                        'replacements': array(obj({'intake_id': ID, 'replaced_at': DATETIME, 'by': TEXT, 'reason': TEXT}), limit=50)}),
          summary='Read one exact private received bid receipt and its authorised original file link')
def receipt(request, case_id, receipt_id):
    actor = request.user
    case = rfp_intake_upload.bid_workspace(actor, case_id)
    rfp_intake_upload.require_read(actor, case)
    intake = get_object_or_404(RFPIntake.objects.select_related('rfp', 'actor').defer('actor__password'),
                               rfp__case=case, pk=receipt_id)
    attachment = rfp_intake_upload.attachment_for(actor, case, intake)
    if attachment is None:
        raise Http404('Bid document unavailable.')
    visible = rfp_intake_context.visible(actor, case, intake)
    instructions = None
    if visible:
        facts = visible['facts']
        instructions = {'prospect_name': facts.prospect_name, 'submission_method': facts.submission_method,
                        'submission_target': facts.submission_target, 'source_version': visible['source_version']}
    return {'id': intake.pk, 'case_id': case.pk, 'reference': intake.rfp.reference, 'number': intake.number,
            'current': intake.pk == intake.rfp.current_intake_id, 'received_at': intake.received_at,
            'deadline_status': intake.deadline_status, 'deadline_at': intake.deadline_at,
            'note': intake.note if intake.note and intake.note != rfp_fresh_intake.RECEIPT_NOTE else None,
            'customer_instructions': instructions, 'original': {'filename': attachment.name, 'bytes': attachment.size,
                'download_url': reverse('rfp_intake_attachment', args=[case.pk, intake.pk])},
            'replacements': replacing.replacements(intake.rfp)[:50]}


@endpoint(response=obj({'items': array(obj({'id': ID, 'organisation': TEXT}))}),
          summary='List organisations where you can record a received bid')
def organisations(request):
    return {'items': [{'id': pk, 'organisation': tenant} for pk, tenant in
                      rfp_fresh_intake.available(request.user).values_list('pk', 'tenant')]}


@endpoint(method='POST', multipart=True, request=obj({
    'authority': ID, 'start_key': UUID, 'reference': {**TEXT, 'maxLength': 160},
    'project_name': {**TEXT, 'maxLength': 160, 'description': 'What the project is called; without it, "Bid <reference>".'},
    'note': {'type': 'string', 'maxLength': 4000},
    'received_at': DATETIME, 'deadline_status': choice('unknown', 'stated', 'not_stated'),
    'deadline_at': {'anyOf': [DATETIME, {'type': 'string', 'const': ''}],
                    'description': 'Required for a stated deadline. Otherwise omit it or send the native form’s empty value.'},
    'prospect_name': {**TEXT, 'maxLength': 160}, 'submission_method': METHOD,
    'submission_target': TEXT,
    'context_attested': {'anyOf': [BOOLEAN, {'type': 'string', 'const': 'on'}]},
    'document': {'type': 'string', 'format': 'binary', 'description': 'Original private Word or PDF file, up to 5 MiB.'},
    'definition': {'type': 'string', 'const': rfp_fresh_intake.LINE, 'deprecated': True,
                   'description': 'The optional hidden identifier sent by the existing Django form.'},
}, optional=('project_name', 'deadline_at', 'prospect_name', 'submission_method', 'submission_target', 'context_attested', 'definition', 'note')),
    response=obj({'receipt_id': ID, 'case_id': UUID, 'django_url': TEXT}), summary='Record the bid with its original private file')
def record(request):
    from apps.identity.factory_access import require_line

    require_line(request.user, rfp_fresh_intake.LINE)
    scopes = list(rfp_fresh_intake.available(request.user).only('pk','tenant'))
    if not scopes:
        raise PermissionDenied
    if request.content_type != 'multipart/form-data':
        raise Problem(415, 'unsupported_media_type', 'Send the bid document as a multipart upload.')
    form = ReceivedBidForm(scopes, request.POST, request.FILES)
    if not form.is_valid():
        fields = [{'name': key, 'message': str(message)} for key, errors in form.errors.items() for message in errors]
        raise Problem(422, 'invalid_input', 'Check the bid details.', fields=fields)
    receipt = form.record(request.user)
    return {'receipt_id': receipt.pk, 'case_id': receipt.rfp.case_id,
            'django_url': f"{reverse('rfp', args=[receipt.rfp.case_id])}?received={receipt.pk}"}


READ_ROW = obj({'value': TEXT, 'quote': TEXT})
READING = obj({'status': choice('read', 'unavailable', 'unreadable'),
               'project_name': nullable(READ_ROW), 'reference': nullable(READ_ROW), 'prospect_name': nullable(READ_ROW),
               'deadline': nullable(obj({'value': TEXT, 'quote': TEXT, 'time_stated': BOOLEAN})),
               'submission_method': nullable(obj({'value': METHOD, 'quote': TEXT})), 'submission_target': nullable(READ_ROW),
               'contacts': nullable(READ_ROW), 'requirements': nullable(READ_ROW)})


@endpoint(method='POST', multipart=True,
          request=obj({'document': {'type': 'string', 'format': 'binary', 'description': 'The bid document to read: Word or PDF, up to 5 MiB. Nothing is saved.'}}),
          response=READING,
          summary='Ask Tola to read a bid document and propose the details the person would type (nothing is saved; each value carries its quote)')
def read_document(request):
    from apps.agents import bid_reader
    from apps.identity.factory_access import require_line

    require_line(request.user, rfp_fresh_intake.LINE)
    if not rfp_fresh_intake.available(request.user).exists():
        raise PermissionDenied
    try:
        data = rfp_intake_upload.read_file(request.FILES['document'])
    except ValidationError as exc:
        raise Problem(422, 'invalid_input', 'Check the bid document.', fields=[{'name': 'document', 'message': exc.messages[0]}])
    status, fields = bid_reader.read(request.FILES['document'].name, data)
    return {'status': status, **{key: fields.get(key) for key in bid_reader.FIELDS}}


DOCUMENT = obj({'case_id': UUID, 'intake_id': ID, 'deadline_status': choice('unknown', 'stated', 'not_stated'),
                'deadline_at': nullable(DATETIME), 'allowed': BOOLEAN, 'reason': nullable(TEXT),
                'replacements': array(obj({'intake_id': ID, 'replaced_at': DATETIME, 'by': TEXT, 'reason': TEXT}), limit=50)})


@endpoint(response=DOCUMENT, summary='Read whether you may replace the received bid document, and the bid’s replacements')
def document(request, case_id):
    case = rfp_intake_upload.bid_workspace(request.user, case_id)
    found = replacing.state(request.user, case)
    if found is None:
        raise PermissionDenied
    return {**found, 'replacements': replacing.replacements(case.rfpcase)[:50]}


@endpoint(method='POST', multipart=True, request=obj({
    'intake': {'type': 'string', 'pattern': '^[0-9]{1,18}$', 'description': 'The bid version you were looking at.'},
    'reason': {**TEXT, 'maxLength': 4000},
    'deadline_at': {'anyOf': [DATETIME, {'type': 'string', 'const': ''}],
                    'description': 'The updated deadline; omit or leave empty to keep the current one.'},
    'document': {'type': 'string', 'format': 'binary', 'description': 'The correct private Word or PDF file, up to 5 MiB.'},
}, optional=('deadline_at',)), response=obj({'receipt_id': ID, 'case_id': UUID}), status=201,
    summary='Replace the received bid document with a new version; the old file stays in history')
def replace_document(request, case_id):
    case = rfp_intake_upload.bid_workspace(request.user, case_id)
    deadline = request.POST.get('deadline_at') or None
    if deadline is not None:
        deadline = parse_datetime(deadline)
        if deadline is None:
            raise Problem(422, 'invalid_input', 'Check the deadline.', fields=[{'name': 'deadline_at', 'message': 'Enter a valid date and time.'}])
    new = replacing.replace(request.user, case.pk, int(request.POST['intake']), request.FILES['document'],
                            request.POST['reason'], deadline)
    return {'receipt_id': new.pk, 'case_id': case.pk}
