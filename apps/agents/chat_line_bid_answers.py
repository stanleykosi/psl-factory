"""Requirements on an existing response. Never start the retired response line."""
from uuid import UUID, uuid5

from apps.core.factory_api import bid_requirements, bid_responses
from apps.identity.services import can

from .chat_line_actions import recorded
from .chat_line_reviews import show, versions
from .chat_line_tools import Unavailable, invoke, past

VIEW = 'Show bid answers'
PREVIEW = 'Review bid answer'
PROPOSE = 'Suggest bid answer'
PRIOR = 'Reuse winning answer'
CITE = 'Cite bid requirement'
QUESTIONS = 'Show bid clarifications'
QUESTION = 'Record bid question'
REPLY = 'Record bid clarification reply'
REVIEW = {key: key.title() + ' bid answer' for key in ('accept', 'edit', 'replace', 'undo')}
ACTIONS = {
    'answers': (r'(?:show|list|check|read|review) (?:the |my |this )?(?:rfp|bid) (?:answers|requirements|matrix)|'
                r'(?:start|open|create|prepare|draft|write|build|generate) (?:a |an |the |my |this )?'
                r'(?:(?:bid|rfp) response|response to (?:this |the |an? )?(?:rfp|bid))'),
    'answer': r'(?:show|read|review) (?:the |my |this )?(?:rfp|bid) (?:answer|requirement)',
    'suggest': r'(?:draft|propose|suggest) (?:the |a |an )?(?:rfp|bid|requirement) answer',
    'reuse': r'(?:use|reuse|choose) (?:the |a )?winning (?:bid )?answer',
    'cite': r'(?:cite|quote) (?:the |a )?(?:rfp|bid) requirement',
    'questions': r'(?:show|review|list|check) (?:the |my )?(?:rfp|bid) (?:clarifications|questions)',
    'record_reply': r'(?:log|record|capture) (?:the |a )?(?:rfp|bid) (?:clarification |question )?reply',
    'record_question': r'(?:log|record|capture) (?:the |a )?(?:rfp|bid) (?:clarification )?question',
    **{key: rf'{key} (?:the |a |this )?(?:rfp|bid|requirement) answer' for key in REVIEW},
}
DISPOSITIONS = [('addressed', 'Addressed'), ('clarification', 'Needs clarification', 'clarification'),
                ('out_of_scope', 'Out of scope')]


def number(text):
    if not text.isascii() or not text.isdecimal() or len(text) > 19 or not 0 < int(text) < 2**63:
        raise ValueError
    return int(text)


def options(f, panel, row):
    if not panel['can_write'] or not row['source']:
        return []
    steps = [CITE]
    if row['can_undo']:
        steps.insert(0, REVIEW['undo'])
    elif row['can_review']:
        steps[:0] = [REVIEW[key] for key in ('accept', 'edit', 'replace')]
    elif row['status'] not in ('queued', 'running') and can(f.actor, f.case, 'agent.rfp'):
        steps.insert(0, PROPOSE)
        if panel['prior_options']:
            steps.insert(1, PRIOR)
    if row['disposition'] == 'clarification':
        steps.extend([QUESTION, QUESTIONS])
    return steps


def view(f, panel, rows):
    counts = panel['counts']
    notes = [f"{counts['answered']} answered · {counts['reviewed']} reviewed · {counts['clarification']} need clarification",
             f"{counts['visible']} of {counts['total']} requirements have visible sources."]
    notes.extend(f"{r['key']} · {r['status']} · {r['disposition'].replace('_', ' ')}" for r in rows[:20])
    if len(rows) > 20:
        notes.append('Choose “Review bid answer” to page through the full list.')
    review = panel['response_review']
    if review:
        notes.append(f"{review['role']} · {review['verdict']} · {review['reason']}")
    actions = [PREVIEW] if rows else []
    for row in rows:
        actions.extend(options(f, panel, row))
        if len(actions) > 8:
            break
    return show(f, '\n'.join(notes), suggestions=list(dict.fromkeys(actions)), status='Bid answers')


def clarification(f, action, panel, row=None):
    events = f.read(bid_requirements.clarifications, f.state['work_id'])
    if action == 'questions':
        items = [f"{r['key']} · {r['kind']} · {r['at']}\n{r['text']}" for r in events['items']]
        if events['has_more']:
            items.append('This view includes up to 100 recent entries.')
        choices = []
        if panel['can_write'] and any(r['source'] and r['disposition'] == 'clarification' for r in panel['rows']):
            choices = [QUESTION]
            if any(r['kind'] == 'question' for r in events['items']):
                choices.append(REPLY)
        return show(f, '\n\n'.join(items) or 'No recorded question or reply is visible here.',
                    suggestions=choices, status='Bid clarifications')
    reply = action == 'record_reply'
    question = None
    if reply:
        question = f.choose('question_id', 'Question', [(r['id'], f"{r['text']} · {r['at']}") for r in events['items']
                                                        if r['kind'] == 'question' and r['key'] == row['key']])
    return dict(question_id=question,
                text=f.field('content', 'Exact wording', 'What was the exact wording of the reply?' if reply else
                             'What was the exact wording of the question you sent?', max_len=4000),
                observed_at=f.field('observed_at', 'Observed at', 'When did the exchange happen? Include date and time.', parse=past),
                evidence_id=f.field('evidence_id', 'Public project evidence', 'Give the record number of the project evidence '
                                    'for this exchange. The bid service will check it against this project.', parse=number))


def requirement(f, action, panel, row):
    body = dict(**versions(panel), action=action, key=row['key'], operation_key=f.state['request_key'])
    if action == 'cite':
        body.update(checked=True,
                    text=f.field('content', 'Exact quote', 'Quote the exact requirement from the retained source.', max_len=4000),
                    page=f.field('page_number', 'Page', 'Which page is it on? Say “skip” if there are no page numbers.',
                                 skip=True, parse=number))
        effect = 'You confirm checking the quote and location. I’ll match the wording against this requirement’s source.'
        phrase = 'Confirm requirement citation'
    else:
        body.update(clarification(f, action, panel, row))
        effect = 'I’ll record the exchange you witnessed against this exact requirement. No message will be sent.'
        phrase = 'Confirm bid clarification'
    f.confirm(phrase, body, effect)
    invoke(f.actor, bid_requirements.capture, f.state['work_id'], body=body)
    return recorded(f, 'I recorded the checked source detail.', suggestions=[VIEW if action == 'cite' else QUESTIONS])


def apply(f, action):
    pk = f.state['work_id']
    panel = f.read(bid_responses.answers, pk)
    rows = [r for r in panel['rows'] if r['source']]
    if action == 'answers':
        return view(f, panel, rows)
    if action == 'questions':
        return clarification(f, action, panel)
    if action != 'answer' and not panel['can_write']:
        raise Unavailable('This needs the currently assigned PM and a response still open for editing.')
    if action in REVIEW:
        rows = [r for r in rows if r['can_undo' if action == 'undo' else 'can_review']]
    elif action in ('record_question', 'record_reply'):
        rows = [r for r in rows if r['disposition'] == 'clarification']
    elif action in ('suggest', 'reuse'):
        rows = [r for r in rows if r['status'] not in ('queued', 'running')]
    key = f.choose('requirement_key', 'Requirement', [
        (r['key'], f"{r['key']} · {r['status']} · {r['source']['kind']} v{r['source']['version']}", r['key'])
        for r in rows], empty='There’s no visible requirement available for this action. Check the bid answers and source coverage.')
    row = next(r for r in rows if r['key'] == key)
    if row['citation']:
        quote = row['citation']
        f.facts.append(('Checked wording', quote['wording'] + (f" · page {quote['page']}" if quote['page'] else '')))
    f.facts.append(('Source evidence', f"#{row['evidence_id']}"))
    f.facts.append(('Current answer', row['response'] or 'Not provided'))
    f.facts.append(('Current coverage', row['disposition'].replace('_', ' ')))
    if row['suggested_answer']:
        f.facts.append(('Suggested answer', row['suggested_answer']))
    if action == 'answer':
        return show(f, '\n'.join(f'{k} · {v}' for k, v in f.facts), suggestions=options(f, panel, row), status='Requirement')
    if action in ('cite', 'record_question', 'record_reply'):
        return requirement(f, action, panel, row)
    body = versions(panel)
    if action in ('suggest', 'reuse'):
        # A suggestion creates its own AssistantTurn. It cannot reuse the UUID
        # of the originating chat turn, including when this command is retried.
        operation = str(uuid5(UUID(f.state['request_key']), 'bid-suggestion:' + key))
        body.update(action='suggest', key=key, operation_key=operation)
        if action == 'reuse':
            body['prior_answer'] = f.choose('prior', 'Winning answer', [(r['token'], r['label']) for r in panel['prior_options']],
                                            auto=False, empty='No released winning answer is visible for reuse.')
        phrase = 'Confirm answer proposal'
        effect = ('I’ll bring this released wording back for review.' if action == 'reuse' else
                  'I’ll ask Tola to draft from this requirement’s source. You decide what to keep.')
        success = 'The selected wording is ready for review.' if action == 'reuse' else 'I requested a sourced answer from Tola.'
    elif action == 'undo':
        body.update(action='undo', review_id=row['review_id'])
        phrase = 'Confirm answer undo'
        effect = 'I’ll restore the prior answer for this requirement and preserve the review in history.'
        success = 'I restored the earlier requirement answer.'
    else:
        item = dict(suggestion=row['suggestion_id'], predecessor=row['review_id'] or 0, verdict=action,
                    disposition=f.choose('disposition', 'Coverage', DISPOSITIONS), answer='')
        if action != 'accept':
            item['answer'] = f.field('answer', 'New answer', 'What exact wording should the client receive?', max_len=4000)
        item['note'] = f.field('note', 'Internal note', 'Why use this wording? The note stays internal. You can say “skip”.', skip=True) or ''
        body.update(action='review', decisions=[item])
        phrase = 'Confirm bid answer'
        effect = ('I’ll keep the suggested answer' if action == 'accept' else 'I’ll save your revised wording') + \
                 ' for this requirement. The response still needs its independent reviews.'
        success = 'I saved your reviewed answer against this requirement.'
    f.confirm(phrase, body, effect)
    invoke(f.actor, bid_responses.answer_command, pk, body=body)
    return recorded(f, success, suggestions=[VIEW, PREVIEW])
