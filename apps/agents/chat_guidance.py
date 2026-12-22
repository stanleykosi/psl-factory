"""General conversation stays separate from claims about company records and all execution paths."""
import os
import re

from django.core.exceptions import PermissionDenied, ValidationError

from adapters import openrouter
from apps.identity.factory_access import role_managed
from .chat_types import Reply


def matches(question, *, follow_up=False):
    q = ' '.join(question.lower().split())
    if follow_up and re.search(r'^(?:why\??$|go on|say more|continue|tell me more|give me an example|'
                               r'simplify|shorter|(?:make|rewrite|expand|rephrase|translate) (?:it|that|this)|'
                               r'what else|(?:can you )?break (?:it|that) down)', q):
        return True
    if re.search(r'\b(?:quick\s*books?|qbo|psl|our (?:books|records|balance|income|data|reports?|customers?|'
                 r'projects?|invoices?|revenue|numbers|receivables)|my (?:dashboard|reports?|projects?|records)|'
                 r'last month|this month|today|work #|\d{4}-\d\d)\b', q):
        return False
    return bool(re.search(
        r'\b(?:brainstorm|(?:give|share|suggest|offer)(?: me)? (?:some |a |an |[0-9]+ )?(?:tips|ideas|strategies|'
        r'ways|example|sample|checklist|template|best practices)|'
        r'how (?:can|could|should|would|do) (?:we|i|you|teams?) (?:improve|reduce|prevent|organize|organise|'
        r'handle|manage|think about|prioriti[sz]e|speed up|streamline|avoid|plan for|explain|learn)|'
        r'(?:write|draft|rewrite|rephrase|compose)(?: me)? (?:an? |the |short |polite |friendly |professional |brief )*'
        r'(?:email|message|note|memo|letter|reminder|follow.up|agenda|checklist|reply)|'
        r'what (?:is|are) (?:an? |the difference between |best practices|some ways)|'
        r'(?:explain|define|teach me|what does) (?:the concept of |how |an? )?(?:profit|cash flow|cashflow|margin|'
        r'working capital|accrual|depreciation|revenue|burn rate|debtor days|dso|ebitda|budgeting|'
        r'milestones?|scope creep|change control|project risk|accounts receivable|accounts payable)|'
        r'in (?:plain english|simple terms|general)|how does .+ work)\b', q))


def handle(conversation, question, previous, key, *, hint=None):
    from .assistant import PERSONAS, check
    check(conversation.actor, conversation)
    if not current(conversation, previous):
        raise PermissionDenied
    history = []
    if previous.get('general'):
        from .chat_operations import verified
        for row in conversation.turns.exclude(pk=key).only('status', 'question', 'answer', 'operation').order_by(
                '-created_at', '-pk')[:4]:
            if row.status != 'answered' or (row.operation or {}).get('tool') != 'guidance':
                break
            if row.operation.get('disclosure') != 'conversation' or not verified(row):
                break
            history.append({'question': row.question[:900], 'answer': row.answer[:1600]})
    model = os.getenv('OPENROUTER_MODEL')
    if not model or not os.getenv('OPENROUTER_API_KEY'):
        return Reply('I can still check records and start work. Writing and general advice are temporarily unavailable.',
                     suggestions=['What do I have left to do?', 'What can I start?'])
    raw = openrouter.guidance(model, PERSONAS[conversation.persona][1], question, history[::-1])
    # Some providers add a separate plain-text qualification to the answer. Neither field is a tool.
    if (not isinstance(raw, dict) or set(raw) not in ({'answer'}, {'answer', 'note'})
            or not isinstance(raw['answer'], str) or not raw['answer'].strip()
            or not isinstance(raw.get('note', ''), str)):
        raise ValidationError('I could not verify the writing response.')
    answer = raw['answer'].strip()
    note = raw.get('note', '').strip()
    if note and note not in answer:
        answer += '\n\n' + note
    writing = re.search(r'\b(?:draft|write|compose|rephrase|rewrite)\b', question, re.I) or previous.get('writing')
    return Reply(answer, state={'general': True, 'writing': bool(writing)},
                 title='Suggested wording' if writing else 'General guidance',
                 status='Draft only' if writing else 'No company records used',
                 suggestions=['Make it shorter', 'Give me an example', 'What do I have left to do?'])


def current(conversation, state):
    return conversation.persona in ('chidi', 'tola', 'ops') and role_managed(conversation.actor)
