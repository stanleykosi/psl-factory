"""Current, actor-scoped assistant conversation and turn projections for API readers."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q

from apps.documents.contracts import digest
from apps.identity.factory_access import role_managed

from . import assistant
from .assistant_drafts import FIELDS
from .assistant_models import AssistantConversation


def owned_conversations(actor):
    scope = Q(pk__in=[])
    for persona in assistant.PERSONAS:
        scope |= Q(scope='project', persona=persona, case_id__in=assistant.cases_for(actor, persona).values('pk'))
        scope |= Q(scope='department', persona=persona, case_id__in=assistant.open_cases(actor, persona).values('pk'))
    return AssistantConversation.objects.filter(actor=actor).filter(scope).select_related('case')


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


def current_turns(actor, conversation, sources, next_work, payroll_only, *, turn_id=None):
    """Check every visible answer against the evidence this actor can still use."""
    conversation._chat_read_cache = {}
    try:
        return _read_turns(actor, conversation, sources, next_work, payroll_only, turn_id)
    finally:
        del conversation._chat_read_cache


def _read_turns(actor, conversation, sources, next_work, payroll_only, turn_id):
    history = conversation.turns.all()
    if turn_id is not None:
        history = history.filter(pk=turn_id)
    if payroll_only:
        history = history.filter(question__in=assistant.payroll_questions_for(conversation)).filter(
            Q(sources__contains=[{'record': {'field': 'payroll_report'}}]) | Q(sources=[], next_work=''))
    turns = list(reversed(history.select_related('rfp_answer', 'transferred_to')
                          .order_by('-created_at', '-pk')[:30]))
    started_ids = [turn.started_work_id for turn in turns if turn.started_work_id and not payroll_only]
    visible_work = set()
    role_sources = role_managed(actor)
    if started_ids:
        from apps.workflows.factory_views import visible

        visible_work = set(visible(actor, candidates=started_ids).values_list('pk', flat=True))
    for turn in turns:
        turn.stale = False
        turn.conversation = conversation
        if turn.operation:
            from . import chat_operations
            chat_operations.project(turn, latest=turn is turns[-1])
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
        if turn.stale or turn.status != 'answered' or turn.next_work not in next_work:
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
