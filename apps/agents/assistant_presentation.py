"""Current, actor-scoped assistant conversation and turn projections for API readers."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Case, F, OuterRef, Q, Subquery, When
from django.shortcuts import get_object_or_404

from apps.documents.contracts import digest
from apps.identity.factory_access import role_managed

from . import assistant, assistant_history
from .assistant_drafts import FIELDS
from .assistant_models import AssistantConversation, AssistantTurn


def owned_conversations(actor):
    scope = Q(pk__in=[])
    for persona in assistant.PERSONAS:
        scope |= Q(scope='project', persona=persona, case_id__in=assistant.cases_for(actor, persona).values('pk'))
        scope |= Q(scope='department', persona=persona, case_id__in=assistant.open_cases(actor, persona).values('pk'))
    return AssistantConversation.objects.filter(actor=actor).filter(scope).select_related('case')


def _recipient_turns(conversation):
    """An earlier HR conversation can now be open only through a report receipt."""
    return Q(question__in=assistant.payroll_questions_for(conversation), image_upload_ids=[],
             operation__isnull=True, next_work='') & (
        Q(sources__contains=[{'record': {'field': 'payroll_report'}}]) | Q(sources=[]))


def _previews(rows, turns, *, defer_hr=False):
    latest = turns.filter(conversation_id=OuterRef('pk')).order_by('-created_at', '-pk')
    status = Subquery(latest.values('status')[:1])
    topic = Subquery(latest.reverse().values('question')[:1])
    if defer_hr:
        # Never fetch unrestricted HR text into the list or its search index.
        status = Case(When(persona='zainab', then=None), default=status)
        topic = Case(When(persona='zainab', then=None), default=topic)
    return rows.annotate(last_status=status, topic=topic)


def listed_conversations(actor, *, archived=False, before=None):
    """Read one extra row for the next cursor. No global count or offset scan."""
    scope = owned_conversations(actor).filter(archived_at__isnull=not archived)
    if before:
        scope = assistant_history.after_conversation(scope, before)
    base = _previews(scope, AssistantTurn.objects.all(), defer_hr=True)
    page = list(base.order_by(F('pinned_at').desc(nulls_last=True), '-updated_at', '-pk')[:26])
    rows = page[:25]
    _recipient_previews(actor, rows)
    return rows, rows[-1].pk if len(page) > 25 else None


def conversation_preview(actor, row):
    """Return the first visible question after a personal edit, including a cleared name."""
    current = _previews(AssistantConversation.objects.filter(actor=actor, pk=row.pk).select_related('case'),
                        AssistantTurn.objects.all(), defer_hr=True).get()
    _recipient_previews(actor, [current])
    return current


def _recipient_previews(actor, rows):
    hr = {row.pk: row for row in rows if row.persona == 'zainab'}
    if hr:
        allowed = Q(pk__in=[])
        by_case = {}
        for row in hr.values():
            row.actor = actor
            if row.case_id not in by_case:
                restricted = assistant.payroll_report_only(row)
                by_case[row.case_id] = (restricted, _recipient_turns(row) if restricted else Q())
            row._recipient_only, predicate = by_case[row.case_id]
            allowed |= Q(conversation_id=row.pk) & predicate
        selected = AssistantConversation.objects.filter(actor=actor, pk__in=hr.keys())
        summaries = _previews(selected, AssistantTurn.objects.filter(allowed))
        for pk, topic, status in summaries.values_list('pk', 'topic', 'last_status'):
            hr[pk].topic = topic
            hr[pk].last_status = status


def open_conversation(actor, persona, case, key, scope='project'):
    """Open a conversation. An open one (scope 'department', "All your projects") needs no project: it is stored on
    open_anchor and reads every project open_cases allows. A project one reads only that project."""
    if persona not in assistant.PERSONAS or scope not in ('project', 'department'):
        raise PermissionDenied
    requested = case
    if scope == 'department':
        cases = assistant.open_cases(actor, persona)
        case = case or assistant.open_anchor(actor, persona)
    else:
        cases = assistant.cases_for(actor, persona)
    if case is None or not cases.filter(pk=case.pk).exists():
        raise PermissionDenied
    conversation, _ = AssistantConversation.objects.get_or_create(pk=key, defaults={
        'actor': actor, 'case': case, 'persona': persona, 'scope': scope,
    })
    assistant.check(actor, conversation)
    if (conversation.persona != persona or conversation.scope != scope
            or (requested is not None or scope == 'project') and conversation.case_id != case.pk):
        raise ValidationError('IDEMPOTENCY_CONFLICT: Open a new conversation for the selected project or agent.')
    return conversation


OPEN_TITLE = 'All your projects'


def draft_href(turn):
    return f'/assistant/{turn.conversation_id}?assistant_turn={turn.pk}'


def current_turns(actor, conversation, sources, next_work, payroll_only, *, turn_id=None, before=None):
    """Check every visible answer against the evidence this actor can still use."""
    conversation._chat_read_cache = {}
    try:
        return _read_turns(actor, conversation, sources, next_work, payroll_only, turn_id, before)
    finally:
        del conversation._chat_read_cache


def _read_turns(actor, conversation, sources, next_work, payroll_only, turn_id, before):
    history = conversation.turns.all()
    if turn_id is not None:
        history = history.filter(pk=turn_id)
    if payroll_only:
        history = history.filter(_recipient_turns(conversation))
    if before is not None:
        # The cursor must itself be readable in this conversation, including after a role change.
        anchor = get_object_or_404(history.only('pk', 'created_at'), pk=before)
        history = history.filter(Q(created_at__lt=anchor.created_at) |
                                 Q(created_at=anchor.created_at, pk__lt=anchor.pk))
    page = list(history.select_related('rfp_answer', 'transferred_to').order_by('-created_at', '-pk')[:31])
    turns = list(reversed(page[:30]))
    conversation.earlier_before = turns[0].pk if len(page) > 30 else None

    def work_reference(turn):
        if turn.started_work_id:
            return turn.started_work_id
        if turn.status == 'held':
            work = (turn.operation or {}).get('work')
            if type(work) is int and 0 < work < 2**63:
                return work

    started_ids = [pk for turn in turns if not payroll_only and (pk := work_reference(turn))]
    visible_work = set()
    role_sources = role_managed(actor)
    if started_ids:
        from apps.workflows.factory_views import visible

        visible_work = set(visible(actor, candidates=started_ids).values_list('pk', flat=True))
    for turn in turns:
        turn.stale = False
        turn.historical = before is not None
        turn.conversation = conversation
        if turn.operation:
            from . import chat_operations
            chat_operations.project(turn, latest=not turn.historical and turn is turns[-1])
        elif turn.context_hash:
            try:
                if (role_sources or conversation.persona == 'tola' or turn.question == assistant.TOTALS_QUESTION
                        or turn.image_upload_ids or getattr(turn, 'rfp_answer', None) is not None):
                    current, _ = assistant.turn_context(turn, pending=False, cached=True)
                else:
                    current = assistant.source_focus(sources, turn.selected_sources or turn.focus)
                turn.stale = turn.context_hash != digest(current)
            except (PermissionDenied, ValidationError):
                turn.stale = True
        turn.started_visible = turn.started_work_id in visible_work
        reference = work_reference(turn)
        turn.reconciliation_work_id = reference if reference in visible_work else None
        if turn.historical or turn.stale or turn.status != 'answered':
            continue
        if turn.operation and turn.next_work.startswith('assistant:') and conversation.scope == 'department':
            target = turn.next_work.removeprefix('assistant:')
            if (target in assistant.PERSONAS and target != conversation.persona
                    and assistant.handoff_available(conversation, target, turn.transferred_to)):
                if not turn.transferred_to_id:
                    turn.transfer_agent = target
                    turn.transfer_url = f'/api/v1/assistant/turns/{turn.pk}/transfer'
                else:
                    turn.transfer_url = f'/assistant/{turn.transferred_to_id}'
            continue
        if turn.next_work not in next_work:
            continue
        if turn.next_work.startswith('assistant:'):
            if not turn.transferred_to_id:
                turn.transfer_agent = turn.next_work.removeprefix('assistant:')
                turn.transfer_url = f'/api/v1/assistant/turns/{turn.pk}/transfer'
            elif (turn.transferred_to.actor_id == actor.pk and turn.transferred_to.case_id == conversation.case_id
                  and turn.transferred_to.scope == 'project'
                  and turn.next_work == 'assistant:' + turn.transferred_to.persona):
                turn.transfer_url = f'/assistant/{turn.transferred_to_id}'
        elif not turn.started_work_id and turn.next_work in FIELDS:
            turn.next_url = draft_href(turn)
    return turns
