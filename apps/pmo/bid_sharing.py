"""Owner-controlled, read-only access to an original bid from a PMO workspace."""
import re
from uuid import UUID

from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Case as SortCase, Exists, IntegerField, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Lower, StrIndex

from apps.core.evidence_access import public_evidence
from apps.core.models import Case, Evidence
from apps.core.workbench import granted
from apps.identity.factory_access import assistant_cases, department_cases, role_managed
from .models import BidConversationNote, BidSharingDecision, RFPCase, RFPOutcome, RFPSubmission
from .rfp_message_models import RFPFollowupReceipt
from .rfp_outcomes import assert_public_submission_sources, historical_submission


def workspaces(actor):
    if role_managed(actor):
        # 6 Dec 2026: a PMO member also reads the bids of the projects they manage (Who does what names them PM,
        # apps/identity/pm_projects.py), so Tola can draft the PM's scope from the bid they were assigned.
        from apps.identity.pm_projects import managed_cases
        return department_cases(actor, 'pmo-lead') | Case.objects.filter(pk__in=managed_cases(actor), kind='project')
    return granted(actor, ['case.read', 'rfp.read']).filter(kind='project')


def available(actor, workspace, *, department=False, cases=None):
    """Bids the reader may open from this workspace. `cases` adds the bids of further projects, and only those the
    reader reaches as bid workspaces themselves (an open assistant conversation's projects)."""
    if not actor.is_active or not workspaces(actor).filter(pk=workspace.pk).exists():
        raise PermissionDenied
    latest = BidSharingDecision.objects.filter(bid=OuterRef('pk')).order_by('-pk')
    source_scope = Q(case=workspace)
    if department:
        source_scope |= Q(case__in=department_cases(actor, 'pmo-lead', heads_only=True))
    if cases is not None:
        source_scope |= Q(case__in=workspaces(actor).filter(pk__in=cases.values('pk')))
    return RFPCase.objects.filter(case__tenant=workspace.tenant, case__synthetic=workspace.synthetic,
        case__kind='project', tenant=workspace.tenant, current_intake__isnull=False).annotate(
            is_public=Subquery(latest.values('public')[:1]), sharing_version=Subquery(latest.values('pk')[:1])
        ).filter(source_scope | Q(is_public=True)).select_related('case', 'current_intake')


def owns(actor, bid):
    if not bid.current_intake_id:
        return False
    return bid.current_intake.assignments.order_by('-pk').values_list('pm_id', flat=True).first() == actor.pk


def locked_owner(actor, workspace, bid_id):
    # Native intake and assignment commands serialize on this same project.
    case = Case.objects.select_for_update().filter(pk=workspace.pk, pk__in=workspaces(actor)).first()
    if case is None:
        raise PermissionDenied
    bid = RFPCase.objects.select_related('current_intake').filter(pk=bid_id, case=case).first()
    if not bid or not owns(actor, bid):
        raise PermissionDenied('Only the current bid owner can do that.')
    return bid


@transaction.atomic
def set_visibility(actor, workspace, bid_id, choice, expected):
    bid = locked_owner(actor, workspace, bid_id)
    if choice not in ('public', 'private'):
        raise ValidationError('Choose Private or Public.')
    current = bid.sharing_decisions.order_by('-pk').first()
    public = choice == 'public'
    if current and current.public == public:
        return current
    if expected != (current.pk if current else 0):
        raise ValidationError('Sharing changed. Reload the bid and check the current setting.')
    return BidSharingDecision.objects.create(bid=bid, actor=actor, public=public)


@transaction.atomic
def record_note(actor, workspace, bid_id, body, operation):
    bid = locked_owner(actor, workspace, bid_id)
    body = body.strip()
    if not 0 < len(body) <= 4000:
        raise ValidationError('Enter a conversation note of up to 4,000 characters.')
    try:
        operation = UUID(str(operation))
    except (TypeError, ValueError):
        raise ValidationError('Reload the bid before saving the note.') from None
    note, _ = BidConversationNote.objects.get_or_create(operation=operation, defaults={
        'bid': bid, 'actor': actor, 'body': body})
    if (note.bid_id, note.actor_id, note.body) != (bid.pk, actor.pk, body):
        raise ValidationError('Reload the bid before saving another note.')
    return note


def record_entries(bid):
    """Only intake, client-facing submissions and the recorded client conversation."""
    intake = bid.current_intake
    rows = []
    def add(label, body, date):
        if body:
            rows.append({'label': label, 'body': body, 'date': date})

    evidence = public_evidence(Evidence.objects.filter(case_id=bid.case_id, pk=intake.evidence_id,
                                                       kind='rfp_intake')).values_list('body', flat=True).first()
    add('Received bid', intake.note, intake.received_at)
    add('Original request', evidence, intake.received_at)
    for submission in RFPSubmission.objects.filter(response__rfp=bid).select_related('response').order_by('pk'):
        try:
            assert_public_submission_sources(bid.case, submission)
            response = historical_submission(bid.case, submission)
        except (PermissionDenied, ValidationError):
            continue
        for row in response.matrix:
            add(f'Submitted response {response.number} · {row["key"]}', row['response'], submission.submitted_at)
    for result in RFPOutcome.objects.filter(submission__response__rfp=bid).order_by('pk'):
        add('Client outcome · ' + result.result, result.note, result.observed_at)
    for receipt in RFPFollowupReceipt.objects.filter(delivered=True,
            dispatch__outcome__submission__response__rfp=bid).select_related('dispatch'):
        add('Follow-up sent to client', receipt.dispatch.payload['body'], receipt.created_at)
    for note in bid.conversation_notes.order_by('pk'):
        add('Client conversation', note.body, note.created_at)
    return sorted(rows, key=lambda row: row['date'])


def visible_attachment(actor, bid):
    from .rfp_intake_upload import attachment_for, bound_attachment

    if bid.is_public or owns(actor, bid) or assistant_cases(actor, 'tola').filter(pk=bid.case_id).exists():
        return bound_attachment(bid.case, bid.current_intake, check_uploader=False)
    try:
        return attachment_for(actor, bid.case, bid.current_intake)
    except (PermissionDenied, ValidationError):
        return None


PRIVATE_COPY_NOTE = 'A private copy of the received bid document was retained with this intake.'


def original_document_text(actor, bid):
    from adapters import case_uploads, upload_text

    file = visible_attachment(actor, bid)
    if not file:
        return ''
    key = f'bid-original-text:{file.pk}:{file.sha256}'
    text = cache.get(key)
    if text is None:
        try:
            text = upload_text.extract(file.name, case_uploads.read(file))
        except (OSError, ValidationError):
            return ''
        cache.set(key, text, timeout=300)
    return text


DOCUMENT_CHARS = 4000
DOCUMENT_UNREADABLE = 'The original bid document is retained but its text could not be read here.'


def citation_href(workspace, bid):
    # Public sharing grants read access to this release, never to the source project.
    if bid.is_public and bid.case_id != workspace.pk:
        return f'/api/v1/projects/{workspace.pk}/assistant/shared-bids/{bid.pk}/releases/{bid.sharing_version}'
    return f'/received-bids/{bid.case_id}'


def chat_sources(conversation, question=''):
    if conversation.persona != 'tola':
        return []
    actor, workspace = conversation.actor, conversation.case
    open_scope = getattr(conversation, 'scope', 'project') == 'department'
    cases = None
    if open_scope:
        from apps.agents.department_context import conversation_cases

        cases = conversation_cases(conversation)
        if not workspaces(actor).filter(pk=workspace.pk).exists():
            # The anchor may be a project the reader reaches only as its PM; read bids from a bid workspace they hold.
            workspace = workspaces(actor).filter(pk__in=cases.values('pk')).order_by('created_at', 'pk').first()
            if workspace is None:
                return []
    try:
        bids = available(actor, workspace, cases=cases)
    except PermissionDenied:
        return []
    common = {'about', 'after', 'answer', 'another', 'before', 'client', 'could', 'does', 'from',
              'give', 'have', 'into', 'original', 'please', 'project', 'proposal', 'said', 'should',
              'that', 'their', 'them', 'there', 'these', 'this', 'what', 'when', 'where', 'which',
              'with', 'would'}
    words = [w for w in re.findall(r'\w{4,}', question.casefold()) if w not in common][:8]
    matches = Q(pk__in=[])
    for word in words:
        matches |= Q(body__icontains=word)
    bids = bids.annotate(match=StrIndex(Lower(Value(question)), Lower('reference')),
        named=StrIndex(Lower(Value(question)), Lower('case__title')),
        mentioned=Exists(BidConversationNote.objects.filter(matches, bid=OuterRef('pk'))),
        own=SortCase(When(case=workspace, then=Value(1)), default=Value(0), output_field=IntegerField()))
    sources = []
    for bid in bids.order_by('-match', '-named', '-mentioned', '-own', '-pk')[:5]:
        entries = record_entries(bid)
        ranked = sorted(reversed(entries), key=lambda row: -sum(w in row['body'].casefold() for w in words))
        parts = []
        # The received document comes first, bounded, so "what is this project about?" can be answered from it.
        if visible_attachment(actor, bid):
            document = original_document_text(actor, bid)
            if document:
                offsets = [document.casefold().find(w) for w in words if w in document.casefold()]
                start = max(0, min(offsets) - 250) if offsets else 0
                excerpt = document[start:start + DOCUMENT_CHARS]
                more = ' (excerpt)' if start or len(document) > start + DOCUMENT_CHARS else ''
                parts.append(f'Original bid document{more}: {excerpt}')
            else:
                parts.append(DOCUMENT_UNREADABLE)
            entries = [row for row in ranked if row['body'] != PRIVATE_COPY_NOTE]
        else:
            entries = ranked
        for row in entries[:10]:
            body = row['body']
            offsets = [body.casefold().find(w) for w in words if w in body.casefold()]
            start = max(0, min(offsets) - 250) if offsets else 0
            parts.append(f"{row['label']}: {body[start:start + 1400]}")
        fact = '\n'.join(parts)
        sources.append({'label': 'Original bid · ' + bid.reference, 'fact': fact or bid.reference,
            'url': citation_href(workspace, bid),
            'record': {'field': 'bid_record', 'pk': bid.pk, 'sharing': bid.sharing_version}})
    return sources
