"""Exact meeting confirmation and publication readback for the minutes screen."""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator

from apps.core.evidence_access import public_evidence
from apps.core.read_observation import read_observation
from apps.core.read_budget import limit_queries
from apps.core.models import Audit
from apps.agents.models import CaseUpload
from apps.documents.models import ControlledReview, PublicationJob, Version
from apps.identity.services import can, effective_actions
from apps.policy.services import decision_authority
from apps.pmo import meetings
from apps.pmo.models import ActionItem, Meeting, MeetingActionLink
from apps.workflows import factory_minutes
from apps.workflows.models import HumanTask

from .commands import require_line
from .http import BOOLEAN, DATETIME, ID, TEXT, array, choice, endpoint, nullable, obj
from .project_operations import ACTION, action_payload
from .reviews import VERSIONS
from .work import PAGE, WORK_RESULT, page_number, result


def name(person):
    return person.get_full_name() or person.username


def note_suggestions(extraction, note_id):
    """Keep the original proposal index when filtering to the selected notes."""
    proposals = extraction.result['proposals'] if extraction else {}
    rows = []
    for group, prefix, kind in (('decisions', 'decisions', 'decision'), ('actions', 'commitments', 'action')):
        for index, item in enumerate(proposals.get(group, [])):
            if item['evidence_id'] != note_id:
                continue
            rows.append({
                'key': f'{prefix}-{index}', 'kind': kind, 'quote': item['quote'],
                'proposed_title': item.get('text') or item.get('description') or item['quote'],
                'proposed_owner_id': item.get('owner_id'),
                'proposed_client_owner': item.get('client_owner') or None,
                'proposed_due_on': item.get('due_on'), 'evidence_id': note_id,
            })
    return rows


def tola_reading(work, extraction):
    """Where Tola's reading of the notes stands, in plain words (9 Dec 2026): reading, ready, or why the PM types instead."""
    if extraction is not None:
        result = extraction.result
        return {'state': 'ready', 'message': None, 'summary': result.get('summary') or None, 'purpose': result.get('purpose') or None,
                'held_at': result.get('held_at') or None}
    if work.activities.filter(kind='ACT04', status='succeeded').exists():
        why = factory_minutes.observed(work, 'finding') or 'Tola has nothing to suggest from these notes. Type the summary, decisions and actions.'
        return {'state': 'unavailable', 'message': why, 'summary': None, 'purpose': None, 'held_at': None}
    return {'state': 'reading', 'message': 'Tola is reading the notes. You can type the minutes now if you prefer.', 'summary': None,
            'purpose': None, 'held_at': None}


def meeting_facts(meeting, grants):
    """The meeting as recorded (10 Dec 2026, for the station pages): when, what about, and who was there, PSL staff and the client's people."""
    if meeting is None or meeting.current is None or 'meeting.read' not in grants:
        return None
    v = meeting.current
    staff = {p.pk: p for p in get_user_model().objects.filter(pk__in=v.participant_ids)}
    attendees = [{'name': name(staff[pk]), 'side': 'psl', 'role': None} for pk in v.participant_ids if pk in staff]
    attendees += [{'name': c['name'], 'side': 'client', 'role': c['role'] or None} for c in v.client_attendees]
    return {'kind': v.kind, 'held_at': v.occurred_at, 'purpose': v.purpose, 'summary': v.summary, 'attendees': attendees,
            'decisions': [row['text'] for row in v.decisions]}


def notes_facts(notes, too_old=False, can_replace=False):
    """Where the minutes came from: an uploaded file (its name) or typed notes, and who added them when. `too_old`: the notes are past
    the line's age limit, so Tola cannot draft from them (13 Dec 2026, finding 67); `can_replace`: this reader may add them again."""
    upload = None
    if notes.source.startswith(factory_minutes.UPLOADED_NOTES) and notes.source[len(factory_minutes.UPLOADED_NOTES):].isdigit():
        upload = CaseUpload.objects.filter(case=notes.case, pk=int(notes.source[len(factory_minutes.UPLOADED_NOTES):])).first()
    return {'source': 'upload' if upload else 'typed', 'filename': upload.name if upload else None, 'added_by': name(notes.created_by), 'added_at': notes.created_at,
            'too_old': too_old, 'can_replace': can_replace}


def context(work, actor, grants, confirmation, data, binding):
    """Where the minutes stand, who reviews, what was sent, the actions and what a returned draft changes (9 Dec 2026)."""
    meeting = Meeting.objects.filter(case=work.case, reference=work.request['reference']).select_related('current').first()
    review = {'can_review': False, 'verdicts': [], 'reviewers': [], 'history': []}
    sending = {'mode': 'none', 'can_record_sent': False, 'record_reason': None, 'sent': None, 'can_record_answer': False, 'answers': []}
    if 'document.read' in grants:
        task = HumanTask.objects.filter(case=work.case, version=binding.version, status='open').first() if binding else None
        if task is not None and work.status != 'verified' and not work.cancel_requested:
            review['reviewers'] = [task.required_role]
            for verdict in ('approve', 'return'):
                try:
                    decision_authority(actor, work.case, task.required_role, verdict)
                except (ValidationError, PermissionDenied):
                    continue
                review['verdicts'].append(verdict)
            review['can_review'] = bool(review['verdicts'])
        if binding:
            rows = ControlledReview.objects.filter(version__document_id=binding.version.document_id).select_related('actor', 'version').order_by('pk')
            review['history'] = [{'id': r.pk, 'version_id': r.version_id, 'verdict': r.verdict, 'note': r.note, 'by': name(r.actor),
                                  'at': r.created_at} for r in rows]
        if data['publish']:
            record = factory_minutes.sent_record(work, binding)
            reason = factory_minutes.why_not_record(actor, work, data, binding)
            by_record = factory_minutes.by_record(work.case)
            sending.update(mode='record' if by_record else 'factory', can_record_sent=reason is None, record_reason=reason,
                           answers=factory_minutes.client_answers(work, binding),
                           can_record_answer=bool(record) and 'document.publish' in grants and work.status != 'cancelled')
            if record:
                sending['sent'] = {'to': record.sent_to, 'how': record.get_how_display(), 'where': record.where or None,
                                   'sent_on': record.sent_on.isoformat(), 'by': name(record.actor), 'recorded_at': record.created_at}
    actions = [{'id': a.pk, 'reference': a.reference, 'description': a.current.description,
                'owner': name(a.current.owner) if a.current.owner_id else f'{a.current.client_owner} (client)' if a.current.client_owner else None, 'due_at': a.current.due_at, 'status': a.current.status}
               for a in (meetings.meeting_actions(meeting).select_related('current__owner') if meeting else [])]
    returned = Audit.objects.filter(case=work.case, action='factory.minutes_returned', data__work=work.pk).select_related('actor').order_by('-pk').first()
    earlier = None
    last = Audit.objects.filter(case=work.case, action='factory.minutes_confirmed', data__work=work.pk).order_by('-pk').first()
    if meeting and meeting.current_id and not confirmation and last:
        v = meeting.current
        # The correction form returns an unchanged timestamp verbatim. Django's default
        # datetime encoder would truncate the original microseconds to milliseconds.
        earlier = {'kind': v.kind, 'occurred_at': v.occurred_at.isoformat(), 'purpose': v.purpose, 'summary': v.summary,
                   'participant_ids': list(v.participant_ids), 'client_attendee_keys': [c['key'] for c in v.client_attendees],
                   'decisions': [row['text'] for row in v.decisions]}
    stage = ('complete' if work.status == 'verified' else 'confirmation' if not confirmation else 'draft' if binding is None else 'publication')
    return {'stage': stage, 'next_step': work.finding, 'reference': work.request['reference'], 'audience': data['audience'],
            'review': review, 'sending': sending, 'actions': actions, 'earlier': earlier, 'meeting': meeting_facts(meeting, grants),
            'returned': {'by': name(returned.actor), 'note': returned.data['note'], 'at': returned.created_at} if returned and not confirmation else None}


@endpoint(response=obj({
    **VERSIONS, 'source_head_id': ID, 'notes_evidence_id': ID, 'predecessor_id': nullable(ID),
    'extraction_id': nullable(ID), 'can_confirm': BOOLEAN, 'confirmed_meeting_version_id': nullable(ID),
    'suggestions': array(obj({'key': TEXT, 'kind': choice('decision', 'action'), 'quote': TEXT, 'evidence_id': ID,
        'proposed_title': TEXT, 'proposed_owner_id': nullable(ID), 'proposed_client_owner': nullable(TEXT),
        'proposed_due_on': nullable(TEXT)})),
    'tola': obj({'state': choice('reading', 'ready', 'unavailable'), 'message': nullable(TEXT), 'summary': nullable(TEXT),
                 'purpose': nullable(TEXT), 'held_at': nullable(TEXT)}),
    'document': nullable(obj({'version_id': ID, 'audience': choice('internal', 'client'),
        'can_request_review': BOOLEAN,
        'preview': array(obj({'heading': TEXT, 'text': {'type': 'string'}}))})),
    'delivery': nullable(obj({'job_id': ID, 'state': TEXT, 'recipients': array(obj({
        'name': TEXT, 'status': TEXT, 'receipt_id': nullable(ID), 'recorded_at': nullable(DATETIME),
    }))})),
    'stage': TEXT, 'next_step': TEXT, 'reference': TEXT, 'audience': choice('internal', 'client'),
    'review': obj({'can_review': BOOLEAN, 'verdicts': array(TEXT), 'reviewers': array(TEXT), 'history': array(obj({
        'id': ID, 'version_id': ID, 'verdict': TEXT, 'note': TEXT, 'by': TEXT, 'at': DATETIME}))}),
    'sending': obj({'mode': choice('none', 'factory', 'record'), 'can_record_sent': BOOLEAN, 'record_reason': nullable(TEXT),
        'sent': nullable(obj({'to': TEXT, 'how': TEXT, 'where': nullable(TEXT), 'sent_on': TEXT, 'by': TEXT, 'recorded_at': DATETIME})),
        'can_record_answer': BOOLEAN,
        'answers': array(obj({'id': ID, 'text': TEXT, 'answered_on': TEXT, 'by': TEXT, 'recorded_at': DATETIME}))}),
    'actions': array(obj({'id': ID, 'reference': TEXT, 'description': TEXT, 'owner': nullable(TEXT), 'due_at': nullable(DATETIME),
                          'status': TEXT})),
    'returned': nullable(obj({'by': TEXT, 'note': TEXT, 'at': DATETIME})),
    'meeting': nullable(obj({'kind': TEXT, 'held_at': DATETIME, 'purpose': TEXT, 'summary': {'type': 'string'}, 'attendees': array(obj({
        'name': TEXT, 'side': choice('psl', 'client'), 'role': nullable(TEXT)}), limit=100),
        'decisions': array({'type': 'string'}, limit=50)})),
    'notes': obj({'source': choice('upload', 'typed'), 'filename': nullable(TEXT), 'added_by': TEXT, 'added_at': DATETIME,
                  'too_old': BOOLEAN, 'can_replace': BOOLEAN}),
    'earlier': nullable(obj({'kind': TEXT, 'occurred_at': DATETIME, 'purpose': TEXT, 'summary': TEXT, 'participant_ids': array(ID), 'client_attendee_keys': array(TEXT),
                             'decisions': array(TEXT)})),
}), summary='Read current minutes citations, confirmation, exact document and original recipient receipts')
@read_observation
def detail(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, factory_minutes.DEFINITION)
    # 600: a client meeting with confirmed actions waiting for PMO Lead review needed 309 queries on 9 Dec (cap was 250).
    with limit_queries(600):
        data, notes, _ = factory_minutes.source(work, actor, False)
        grants = effective_actions(actor, work.case, ('meeting.read', 'document.read', 'document.publish',
            'meeting.record', 'factory.manage', 'evidence.add', 'document.request_review'))
        extraction = factory_minutes.extraction(work)
        confirmation = factory_minutes.confirmation(work)
        active = not work.cancel_requested and work.status not in ('cancelled', 'followup_needed')
        old = work.status != 'verified' and factory_minutes.notes_too_old(work, notes)
        answer = {'expected_revision': work.revision, 'case_revision': work.case.revision,
                  'source_head_id': work.source_head_id, 'notes_evidence_id': notes.pk,
                  'predecessor_id': data['meeting_version_id'], 'extraction_id': extraction.pk if extraction else None,
                  'can_confirm': active and not confirmation and 'meeting.record' in grants,
                  'confirmed_meeting_version_id': confirmation.data['meeting_version'] if confirmation else None,
                  'suggestions': note_suggestions(extraction, notes.pk),
                  'tola': tola_reading(work, extraction), 'notes': notes_facts(notes, old, bool(old and active and {'factory.manage', 'evidence.add'} <= grants)),
                  'document': None, 'delivery': None}
        binding = None
        if 'document.read' in grants:
            try:
                binding = factory_minutes.current_document(work, actor)
            except (PermissionDenied, ValidationError):
                binding = None
        answer.update(context(work, actor, grants, confirmation, data, binding))
        if binding is not None:   # a draft already exists, so the age of the notes no longer holds anything back
            answer['notes'].update(too_old=False, can_replace=False)
        if binding is None:
            return answer
        version = binding.version
        answer['document'] = {'version_id': version.pk, 'audience': version.audience,
            'preview': [{'heading': section['heading'], 'text': section['text']}
                        for section in version.payload['sections']],
            'can_request_review': active and version.audience == 'client' and 'document.request_review' in grants
            and work.status != 'verified' and not HumanTask.objects.filter(case=work.case, version=version).exists()}
        job = PublicationJob.objects.filter(publication__factory_work=work, publication__factory_source_id=work.source_head_id,
                                           publication__version=version).first()
        if job:
            answer['delivery'] = {'job_id': job.pk, 'state': job.status, 'recipients': [
                {'name': row['recipient'], 'status': row['status'],
                 'receipt_id': row['receipt'].pk if row['receipt'] else None, 'recorded_at': row['at']}
                for row in factory_minutes.delivery_readback(work, actor)]}
    return answer


@endpoint(response=obj({**VERSIONS, 'items': array(ACTION, limit=25), 'linked_action_ids': array(ID, limit=50),
                        'next_page': nullable(PAGE)}), query={'page': PAGE},
          summary='Read actions eligible for minutes confirmation and the links retained from its predecessor')
def action_options(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, factory_minutes.DEFINITION)
    case = work.case
    data, _, _ = factory_minutes.source(work, actor)
    if not can(actor, case, 'meeting.record'):
        raise PermissionDenied
    proof = public_evidence(case.evidence.all()).values('pk')
    actions = ActionItem.objects.filter(case=case, current__evidence_id__in=proof).select_related('current__owner')
    bound = list(MeetingActionLink.objects.filter(meeting__versions__pk=data['meeting_version_id'],
        evidence_id__in=proof, item_id__in=actions.values('pk')).values_list('item_id', flat=True).distinct()[:50]) if data['meeting_version_id'] else []
    page = Paginator(actions.order_by('reference', 'pk'), 25).get_page(page_number(request))
    return {'expected_revision': work.revision, 'case_revision': case.revision,
            'items': [action_payload(case, item, item.current) for item in page], 'linked_action_ids': bound,
            'next_page': page.next_page_number() if page.has_next() and page.number < PAGE['maximum'] else None}


@endpoint(method='POST', request=obj({**VERSIONS, 'job_id': ID, 'action': choice('cancel', 'retry'),
    'reason': {**TEXT, 'maxLength': 4000}}), response=WORK_RESULT,
    summary='Operate an exact original minutes publication under current recovery authority')
def operate(request, work_id, *, body):
    work = require_line(request.user, work_id, factory_minutes.DEFINITION)
    work = factory_minutes.operate(request.user, work.pk, body['expected_revision'], body['case_revision'],
                                  body['job_id'], body['action'], body['reason'])
    return result(work)
