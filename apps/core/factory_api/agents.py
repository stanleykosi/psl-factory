from uuid import UUID as CursorID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from apps.agents import (
    assistant, assistant_history, assistant_images, chat_operations, file_draft_reviews, upload_recovery, workflow_handoffs,
)
from apps.agents.assistant_models import AssistantConversation, AssistantTurn
from apps.agents.assistant_presentation import (
    OPEN_TITLE, conversation_preview, current_turns, listed_conversations, open_conversation,
)
from apps.agents.models import AgentJob, CaseUpload
from apps.agents.upload_jobs import ROLES, authorize
from apps.agents.upload_views import queue_draft, upload_file
from apps.documents.contracts import digest
from apps.core.presentation import workspace_name
from apps.identity.services import require
from apps.pmo.gates import GATE_OWNERS

from .http import BOOLEAN, DATETIME, ID, TEXT, UUID, Problem, array, choice, endpoint, nullable, obj


PERSONA = choice(*assistant.PERSONAS)
ROLE = choice(*ROLES)
HASH = {'type': 'string', 'pattern': '^[a-f0-9]{64}$'}
STATUS = choice('queued', 'running', 'draft', 'reviewed', 'held', 'interrupted')
STRING = {'type': 'string'}
SCOPE = choice('project', 'department')
PERSONAL = ('topic', 'archived', 'pinned', 'custom_title', 'can_rename')
CONVERSATION = obj({'conversation_id': UUID, 'case_id': UUID, 'scope': SCOPE, 'agent': PERSONA, 'updated_at': DATETIME,
                    'django_url': TEXT, 'title': TEXT, 'last_status': nullable(TEXT), 'topic': STRING,
                    'pinned': BOOLEAN, 'archived': BOOLEAN, 'can_rename': BOOLEAN,
                    'custom_title': nullable(STRING)}, optional=PERSONAL)
SOURCE = obj({'label': TEXT, 'django_url': TEXT})
BAR = {'type': 'integer', 'minimum': -1000, 'maximum': 1000}
COMPARISON = obj({'current': TEXT, 'previous': TEXT, 'rows': array(obj({
    'label': TEXT, 'current': TEXT, 'previous': TEXT, 'change': TEXT, 'current_bar': BAR, 'previous_bar': BAR,
}), limit=5)})
TOOL_RESULT = obj({
    'kind': TEXT, 'title': STRING, 'status': STRING, 'as_of': DATETIME, 'refresh': BOOLEAN,
    'metrics': array(obj({'label': TEXT, 'value': STRING, 'detail': STRING})),
    'links': array(obj({'label': TEXT, 'url': TEXT, 'download': BOOLEAN})),
    'suggestions': array(TEXT), 'upload_case_id': STRING, 'comparison': COMPARISON,
}, optional=('upload_case_id', 'comparison'))
FILES = {**array(ID, limit=3), 'uniqueItems': True}
XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
TURN = obj({
    'id': UUID, 'question': TEXT, 'status': TEXT, 'answer': nullable(STRING), 'sources': array(SOURCE),
    'at': DATETIME, 'started_at': nullable(DATETIME), 'finished_at': nullable(DATETIME),
    'image_upload_ids': array(ID, limit=assistant_images.MAX_IMAGES),
    'started_work_id': nullable(ID), 'draft_url': nullable(TEXT), 'transfer_url': nullable(TEXT),
    'transfer_agent': PERSONA, 'result': nullable(TOOL_RESULT), 'file_upload_ids': FILES,
    'reconciliation_required': BOOLEAN, 'reconciliation_url': nullable(TEXT), 'reconciliation_summary': nullable(TEXT),
}, optional=('transfer_agent', 'result', 'file_upload_ids'))


def _topic_clip(text, limit=88):
    clean = ' '.join((text or '').split())
    if len(clean) <= limit:
        return clean
    clipped = clean[:limit - 1].rsplit(' ', 1)[0].rstrip(' ,;:-')
    return (clipped or clean[:limit - 1]) + '…'


def conversation_data(conversation):
    allowed = assistant_history.may_rename(conversation)
    custom = conversation.custom_title if allowed else None
    return {'conversation_id': conversation.pk, 'case_id': conversation.case_id, 'agent': conversation.persona,
            'scope': conversation.scope, 'updated_at': conversation.updated_at,
            'title': OPEN_TITLE if conversation.scope == 'department' else workspace_name(conversation.case),
            'last_status': getattr(conversation, 'last_status', None),
            'pinned': conversation.pinned_at is not None, 'archived': conversation.archived_at is not None,
            'custom_title': custom, 'can_rename': allowed,
            'topic': custom or _topic_clip(getattr(conversation, 'topic', '')),
            'django_url': f'/assistant/{conversation.pk}'}


def _before(request):
    if 'before' not in request.GET:
        return None
    try:
        return CursorID(request.GET['before'])
    except ValueError:
        raise Problem(422, 'invalid_input', 'Refresh this conversation list to continue.') from None


@endpoint(response=obj({'items': array(CONVERSATION, limit=25), 'as_of': DATETIME,
                        'next_before': nullable(UUID)}, optional=('next_before',)),
          query={'before': UUID, 'archived': choice('1', '0')},
          summary='List current or archived conversations with pinned conversations first')
def conversations(request):
    archived = request.GET.get('archived', '0')
    if archived not in ('0', '1'):
        raise Problem(422, 'invalid_input', 'Choose recent or archived conversations.')
    rows, cursor = listed_conversations(request.user, archived=archived == '1', before=_before(request))
    return {'items': [conversation_data(row) for row in rows], 'as_of': timezone.now(), 'next_before': cursor}


@endpoint(method='POST', request=obj({
    'action': choice('rename', 'pin', 'unpin', 'archive', 'restore'),
    'name': {**STRING, 'maxLength': 88},
}, optional=('name',)), response=CONVERSATION,
    summary='Organize your own conversations without changing messages or underlying work')
@sensitive_variables()
def organize_conversation(request, conversation_id, *, body):
    row = assistant_history.organize(request.user, conversation_id, body['action'], body.get('name'))
    return conversation_data(conversation_preview(request.user, row))


@endpoint(method='POST', request=obj({'agent': PERSONA, 'case_id': UUID, 'idempotency_key': UUID, 'scope': SCOPE},
                                     optional=('case_id', 'scope')),
          response=CONVERSATION, summary='Open an assistant conversation across all your projects, or for one project')
def start_conversation(request, *, body):
    # Without case_id the conversation is open ("All your projects", scope department): it reads every project the
    # person may ask this assistant about. A case_id keeps the earlier project conversation (scope defaults to project).
    if 'case_id' not in body:
        if body.get('scope', 'department') != 'department':
            raise Problem(422, 'invalid_input', 'Choose a project for a project conversation.')
        return conversation_data(open_conversation(request.user, body['agent'], None, body['idempotency_key'], 'department'))
    case = get_object_or_404(assistant.cases_for(request.user, body['agent']), pk=body['case_id'])
    return conversation_data(open_conversation(request.user, body['agent'], case, body['idempotency_key'], body.get('scope', 'project')))


def _owned(actor, conversation_id):
    row = get_object_or_404(AssistantConversation.objects.select_related('case'), pk=conversation_id, actor=actor)
    row.actor = actor
    try:
        assistant.check(actor, row)
    except PermissionDenied:
        raise Http404 from None
    return row


def _turn_data(turn):
    visible = turn.status == 'answered' and not turn.stale
    op = turn.operation or {}
    result = chat_operations.public_result(turn)
    reconcile = chat_operations.reconciliation_required(turn)
    reconciliation_url = None
    if reconcile:
        work_id = getattr(turn, 'reconciliation_work_id', None)
        reconciliation_url = f'/work/{work_id}' if work_id else f'/assistant/{turn.conversation_id}?assistant_turn={turn.pk}'
    if result and getattr(turn, 'historical', False):
        result = {**result, 'suggestions': [], 'refresh': False}
        result.pop('upload_case_id', None)
    return {'id': turn.pk, 'question': turn.question, 'at': turn.created_at,
            'status': 'source_changed' if turn.stale else turn.status,
            'started_at': turn.started_at.isoformat() if turn.started_at else None, 'finished_at': turn.finished_at,
            'reconciliation_required': reconcile,
            'reconciliation_summary': 'Outcome uncertain. Reconcile the original action before retrying.' if reconcile else None,
            'reconciliation_url': reconciliation_url,
            'image_upload_ids': turn.image_upload_ids if not turn.stale else [],
            'file_upload_ids': op.get('files', []) if not turn.stale else [],
            'answer': turn.answer if (visible or (turn.status == 'running' and not turn.stale and turn.answer)) else None,
            'result': result,
            'sources': [{'label': item['label'], 'django_url': item['url']} for item in turn.sources] if visible else [],
            'started_work_id': turn.started_work_id if visible and getattr(turn, 'started_visible', False) else None,
            'draft_url': getattr(turn, 'next_url', None), 'transfer_url': getattr(turn, 'transfer_url', None),
            **({'transfer_agent': turn.transfer_agent} if visible and getattr(turn, 'transfer_agent', None) else {})}


def _one(actor, row, key):
    payroll = assistant.payroll_report_only(row)
    plain = row.turns.filter(pk=key, operation__isnull=True, status='answered')
    # Department threads have no generic draft actions. Their plain answers build
    # their own question-specific evidence when current_turns rechecks each turn.
    sources, choices = assistant.cached_tool_context(row) if row.scope != 'department' and plain.exists() else ([], [])
    turns = current_turns(actor, row, sources, choices, payroll, turn_id=key)
    if not turns:
        raise Http404
    return _turn_data(turns[0])


@endpoint(response=TURN, summary='Read one private chat answer and the current state of its requested work')
def chat_turn(request, turn_id):
    turn = get_object_or_404(AssistantTurn.objects.only('conversation_id'), pk=turn_id, conversation__actor=request.user)
    row = _owned(request.user, turn.conversation_id)
    return _one(request.user, row, turn.pk)


@endpoint(response={'type': 'string', 'format': 'binary'}, media_type=XLSX,
          summary='Download the exact Finance workbook after rechecking the conversation, source and version')
def chat_download(request, turn_id):
    return _chat_attachment(request, turn_id, XLSX)


@endpoint(response={'type': 'string', 'format': 'binary'}, media_type='application/pdf',
          summary='Download the issued invoice PDF for this exact private Finance conversation')
def chat_invoice_pdf(request, turn_id):
    return _chat_attachment(request, turn_id, 'application/pdf')


def _chat_attachment(request, turn_id, media_type):
    turn = get_object_or_404(AssistantTurn.objects.select_related('conversation__case'), pk=turn_id,
                             conversation__actor=request.user, status='answered', conversation__persona='chidi')
    turn.conversation.actor = request.user
    assistant.check(request.user, turn.conversation)
    name, data = chat_operations.download(turn, invoice=media_type == 'application/pdf')
    from django.utils.http import content_disposition_header

    response = HttpResponse(data, content_type=media_type)
    response['Content-Disposition'] = content_disposition_header(True, name)
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@endpoint(response=obj({
    **CONVERSATION['properties'], 'messages': array(TURN, limit=30), 'earlier_before': nullable(UUID),
    'available_sources': array(obj({'key': HASH, **SOURCE['properties']})),
    'question_options': array(TEXT), 'greeting': STRING, 'questions_only': BOOLEAN,
}, optional=(*PERSONAL, 'greeting', 'questions_only', 'earlier_before')),
    query={'compact': choice('1'), 'before': UUID},
    summary='Read current assistant answers and authorised evidence selections')
def conversation(request, conversation_id):
    row = _owned(request.user, conversation_id)
    before = _before(request)
    compact = before is not None or request.GET.get('compact') == '1'
    needs_context = not compact or (row.scope != 'department' and row.turns.filter(
        operation__isnull=True, status='answered').exists())
    sources, next_work = assistant.cached_tool_context(row) if needs_context else ([], [])
    payroll_only = assistant.payroll_report_only(row)
    row._recipient_only = payroll_only
    turns = current_turns(request.user, row, sources, next_work, payroll_only, before=before)
    if turns:
        row.last_status = 'source_changed' if turns[-1].stale else turns[-1].status
    return {
        **conversation_data(row), 'earlier_before': row.earlier_before,
        'available_sources': [] if compact else [
            {'key': digest(item), 'label': item['label'], 'django_url': item['url']} for item in sources],
        'greeting': chat_operations.greeting(row), 'questions_only': payroll_only,
        'question_options': [] if before else (list(assistant.payroll_questions_for(row)) if payroll_only else
                             chat_operations.starters(row) if not turns else []),
        'messages': [_turn_data(turn) for turn in turns],
    }


@endpoint(method='POST', request=obj({
    'text': {**TEXT, 'maxLength': 4000}, 'idempotency_key': UUID, 'source_keys': array(HASH, limit=5),
    'image_upload_ids': array(ID, limit=assistant_images.MAX_IMAGES), 'file_upload_ids': FILES,
    'open_with': PERSONA, 'turn_id': UUID, 'expected_claim': nullable(DATETIME),
}, optional=('source_keys', 'image_upload_ids', 'file_upload_ids', 'open_with', 'turn_id', 'expected_claim')),
    response=obj({'message_id': UUID, 'status': TEXT, 'message': nullable(TURN), 'conversation': CONVERSATION},
                 optional=('message', 'conversation')), status=202,
    summary='Ask an assistant, optionally opening the department conversation on the first question')
@sensitive_variables()
def message(request, conversation_id, *, body):
    question = body['text'].strip()
    if not question:
        raise Problem(422, 'invalid_input', 'Enter a message.')
    if 'open_with' not in body:
        return _ask(_owned(request.user, conversation_id), request.user, body, question)
    if str(conversation_id).lower() == str(body['idempotency_key']).lower():
        raise Problem(422, 'invalid_input', 'Choose separate keys for the conversation and first message.')
    # The path is the caller's opening key. A rejected first question must leave no empty thread.
    with transaction.atomic():
        row = open_conversation(request.user, body['open_with'], None, conversation_id, 'department')
        result = _ask(row, request.user, body, question, opening=True)
        row.last_status = result['status']
        row.topic = question
        return {**result, 'conversation': conversation_data(row)}


@sensitive_variables()
def _ask(row, actor, body, question, *, opening=False):
    turn = assistant.reserve(actor, row.pk, body['idempotency_key'], question, body.get('source_keys', []),
                             image_upload_ids=body.get('image_upload_ids', []),
                             file_upload_ids=body.get('file_upload_ids', []), opening=opening,
                             turn_id=body.get('turn_id'), expected_claim=body.get('expected_claim', assistant.UNSPECIFIED))
    if turn.status in ('queued', 'running') or getattr(turn, '_fresh_result', False):
        turn.stale = False
        if turn.started_work_id and getattr(turn, '_fresh_result', False):
            turn.started_visible = True
        data = _turn_data(turn)
    else:
        data = _one(actor, row, turn.pk)
    return {'message_id': turn.pk, 'status': turn.status, 'message': data}


@endpoint(method='POST', request=obj({'agent': PERSONA}), response=CONVERSATION,
          summary='Transfer an exact assistant result to an authorised department assistant')
def transfer(request, turn_id, *, body):
    return conversation_data(assistant.transfer(request.user, turn_id, body['agent']))


CITATION = obj({'title': TEXT, 'scope': TEXT, 'entries': array(obj({'label': TEXT, 'value': TEXT}))})


@endpoint(response=CITATION, summary='Read a current business unit aggregate received by this Finance reader')
def business_unit_report(request, case_id, report_id):
    from apps.finance import bu
    from apps.finance.bu_models import BUReceipt

    actor = request.user
    case = get_object_or_404(assistant.cases_for(actor, 'chidi'), pk=case_id)
    if not BUReceipt.objects.filter(actor=actor, report_id=report_id, report__work__case=case).exists():
        raise Http404
    try:
        # Recheck source, disclosure policy, publication, reviewer and recipient.
        report = bu.read_report(actor, report_id)
    except (PermissionDenied, ValidationError):
        raise Http404 from None
    amounts = [('Total allocated', report['allocated_total']), *sorted(report['by_bu'].items())]
    return {'title': f'Reviewed business unit report {report_id} · {report["period"]}',
            'scope': 'Totals cover the selected source population. Individual records remain private.',
            'entries': [{'label': unit, 'value': f'{report["currency"]} {amount}' if amount is not None else 'Unknown'}
                        for unit, amount in amounts]}


@endpoint(response=CITATION, summary='Read a currently shared bid from the reader’s own PMO workspace')
def shared_bid(request, case_id, bid_id, sharing_id):
    from apps.pmo import bid_sharing

    actor = request.user
    workspace = get_object_or_404(assistant.cases_for(actor, 'tola'), pk=case_id)
    try:
        allowed = bid_sharing.available(actor, workspace).exclude(case=workspace).filter(
            pk=bid_id, is_public=True, sharing_version=sharing_id)
    except PermissionDenied:
        raise Http404 from None
    bid = get_object_or_404(allowed)
    entries = [{'label': row['label'], 'value': row['body']} for row in bid_sharing.record_entries(bid)]
    text = bid_sharing.original_document_text(actor, bid)
    if text:
        limit = bid_sharing.DOCUMENT_CHARS
        label = 'Original bid document' + (' (excerpt)' if len(text) > limit else '')
        entries.insert(0, {'label': label, 'value': text[:limit]})
    # An owner may have withdrawn the release while the original document was read.
    if (not allowed.filter(current_intake_id=bid.current_intake_id).exists()
            or not bid_sharing.workspaces(actor).filter(pk=workspace.pk).exists()):
        raise Http404
    return {'title': 'Shared bid · ' + bid.reference,
            'scope': 'Shared by the bid owner. Includes the received brief and client-facing records available to you.',
            'entries': entries}


FILE = obj({'upload_id': ID, 'name': TEXT, 'size': ID, 'sha256': HASH, 'download_url': TEXT})
DRAFT = obj({'pin': HASH, 'summary': TEXT, 'excerpts': array(TEXT), 'questions': array(STRING)})
JOB = obj({
    'job_id': ID, 'upload_id': ID, 'role': ROLE, 'status': STATUS, 'label': TEXT,
    'attempt': {'type': 'integer', 'minimum': 0}, 'draft': nullable(DRAFT), 'recovery_pin': nullable(HASH),
    'reviewed_evidence_id': nullable(ID), 'workflow_record_id': nullable(ID),
})


def file_data(upload):
    return {'upload_id': upload.pk, 'name': upload.name, 'size': upload.size, 'sha256': upload.sha256,
            'download_url': reverse('case_upload_download', args=[upload.case_id, upload.pk])}


def job_data(actor, job):
    authorize(actor, job.upload)
    progress = upload_recovery.describe(job)
    draft = None
    if job.status == 'draft' and file_draft_reviews.reviewable(job):
        draft = {'pin': file_draft_reviews.draft_digest(job), 'summary': job.result['summary'],
                 'excerpts': job.result['quotes'], 'questions': job.result['gaps']}
    return {'job_id': job.pk, 'upload_id': job.upload_id, 'role': job.role, 'status': job.status,
            'label': progress['label'], 'attempt': progress['attempt'], 'draft': draft,
            'recovery_pin': upload_recovery.pin(job) if progress['can_request_recovery'] else None,
            'reviewed_evidence_id': job.result.get('reviewed_evidence'), 'workflow_record_id': job.result.get('workflow_record')}


def owned_job(actor, case_id, job_id):
    job = get_object_or_404(AgentJob.objects.select_related('upload__case'), pk=job_id, actor=actor,
                            upload__case_id=case_id, upload__actor=actor)
    try:
        authorize(actor, job.upload)
    except PermissionDenied:
        raise Http404 from None
    return job


@endpoint(response=obj({'items': array(FILE, limit=50), 'jobs': array(JOB, limit=50),
                        'agents': array(obj({'key': ROLE, 'title': TEXT}))}),
          summary='List your private uploads and authorised file-agent work')
def uploads(request, case_id):
    from apps.agents.upload_views import file_workspaces

    case = get_object_or_404(file_workspaces(request.user), pk=case_id)
    files = CaseUpload.objects.filter(case=case, actor=request.user).order_by('-pk')[:50]
    jobs, roles = [], []
    if case.synthetic:
        try:
            require(request.user, case, 'agent.extract')
        except PermissionDenied:
            pass
        else:
            jobs = [job_data(request.user, job) for job in AgentJob.objects.filter(
                upload__case=case, upload__actor=request.user, actor=request.user,
            ).select_related('upload__case').order_by('-pk')[:50]]
            roles = [{'key': key, 'title': values[0]} for key, values in ROLES.items()]
    return {'items': [file_data(item) for item in files], 'jobs': jobs, 'agents': roles}


@endpoint(method='POST', request=obj({'file': {'type': 'string', 'format': 'binary'}}),
          multipart=True, response=FILE, summary='Store a private file in the current case')
def upload(request, case_id):
    if request.content_type != 'multipart/form-data':
        raise Problem(415, 'unsupported_media_type', 'Send a multipart file upload.')
    from apps.agents.upload_views import file_workspaces

    case = get_object_or_404(file_workspaces(request.user), pk=case_id)
    if set(request.FILES) != {'file'} or len(request.FILES.getlist('file')) != 1:
        raise Problem(422, 'invalid_input', 'Select one file.')
    return file_data(upload_file(request.user, case, request.FILES['file']))


@endpoint(method='POST', request=obj({'role': ROLE}), response=JOB, status=202,
          summary='Queue one of the eight file agents on an exact private upload')
def queue(request, case_id, upload_id, *, body):
    from apps.agents.upload_views import file_workspaces

    source = get_object_or_404(CaseUpload.objects.select_related('case'), pk=upload_id,
                               case_id=case_id, actor=request.user, case__in=file_workspaces(request.user))
    return job_data(request.user, queue_draft(request.user, source, body['role']))


@endpoint(response=JOB, summary='Read your exact file-agent draft or current status')
def job(request, case_id, job_id):
    return job_data(request.user, owned_job(request.user, case_id, job_id))


@endpoint(method='POST', request=obj({'draft': HASH, 'summary': {**TEXT, 'maxLength': 4000},
                                     'gaps': array({**TEXT, 'maxLength': 1000}, limit=12),
                                     'note': {**TEXT, 'maxLength': 1000}}),
          response=JOB, summary='Save the human-reviewed version of the exact private draft')
def review(request, case_id, job_id, *, body):
    row = owned_job(request.user, case_id, job_id)
    file_draft_reviews.retain(request.user, row.upload.case, job_id, {**body, 'gaps': '\n'.join(body['gaps'])})
    row.refresh_from_db()
    return job_data(request.user, row)


@endpoint(method='POST', request=obj({'attempt_pin': HASH, 'reason': {**TEXT, 'maxLength': 500}, 'confirm': {'const': True}}),
          response=JOB, status=202, summary='Recover only the exact stopped file-agent attempt')
def recover(request, case_id, job_id, *, body):
    row = owned_job(request.user, case_id, job_id)
    return job_data(request.user, upload_recovery.retry(request.user, row.upload.case, str(job_id), body))


HANDOFF_FIELDS = {
    'A01': {}, 'A02': {},
    'A03': {'title': {**TEXT, 'maxLength': 240}, 'next_action': {**TEXT, 'maxLength': 1000}, 'owner': ID},
    'A04': {},
    'A05': {'start': {'type': 'string', 'format': 'date'}, 'end': {'type': 'string', 'format': 'date'}},
    'A06': {'occurred_at': DATETIME, 'purpose': {**TEXT, 'maxLength': 240}},
    'A07': {'candidate': ID, 'gate': choice(*GATE_OWNERS), 'external_ref': {**TEXT, 'maxLength': 240}},
    'A08': {},
}


@endpoint(method='POST', request={'oneOf': [
    obj({'role': {'type': 'string', 'const': role}, 'confirm': {'const': True}, **fields})
    for role, fields in HANDOFF_FIELDS.items()
]}, response=JOB, summary='Use a human-reviewed file draft in the native workflow')
def handoff(request, case_id, job_id, *, body):
    row = owned_job(request.user, case_id, job_id)
    if body['role'] != row.role:
        raise Http404
    values = {key: value for key, value in body.items() if key != 'role'}
    workflow_handoffs.consume(request.user, row.upload.case, job_id, values)
    row.refresh_from_db()
    return job_data(request.user, row)
