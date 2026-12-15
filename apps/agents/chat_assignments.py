"""Open one authorised work assignment and bind each change to its exact review."""
import re
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404

from apps.core.factory_api import role_work as api
from apps.documents.contracts import digest
from apps.identity import role_work
from apps.identity.factory_access import PERSONA_ROLES
from .chat_line_tools import Unavailable, cache_read, invoke
from .chat_types import Reply, link


ACTION = {'start': 'start', 'complete': 'completion', 'approve': 'approval', 'return': 'return', 'reject': 'rejection'}
COMMAND = re.compile(r'(?:please )?(open|show|read|review|start|complete|approve|return|reject|check)'
                     r' (?:my |the )?assignment (?:number |#\s*)?([1-9]\d{0,17})[.?!]?', re.I)
CONFIRM = re.compile(r'confirm (start|completion|approval|return|rejection) for assignment '
                     r'(?:number |#\s*)?([1-9]\d{0,17})[.!]?', re.I)
NOTE = re.compile(r'(?:my )?(?:note|reason)(?: is)?(?:\s*:\s*|\s+)(.+)', re.I | re.S)
CANCEL = {'cancel', 'stop', 'never mind', 'discard'}
OPEN = 'What do I have left to do?'
MAX_PACKET = 24000


def matches(question, previous):
    q = question.strip()
    return bool(COMMAND.fullmatch(q) or CONFIRM.fullmatch(q) or
                (previous.get('mode') == 'assignment' and
                 (q.casefold().rstrip('.!') in CANCEL or previous.get('action') and NOTE.fullmatch(q))))


def _read(conversation, pk):
    from .chat_briefing import _scope

    actor = conversation.actor
    role = PERSONA_ROLES[conversation.persona]
    if not role_work.scoped_rows(actor).filter(pk=pk, membership__role=role, case__in=_scope(conversation)).exists():
        raise PermissionDenied
    row = invoke(actor, api.detail, pk)
    if row['role'] != role or row['id'] != pk:
        raise PermissionDenied
    return row


def current(conversation, state):
    try:
        pk = state['assignment']
        row = cache_read(conversation, ('assignment', pk), lambda: _read(conversation, pk))
        return state['mode'] == 'assignment_receipt' or digest(row) == state['pin']
    except (PermissionDenied, ValidationError, Http404, Unavailable):
        return False


def _review(row):
    parts = [f"{row['title']} · {row['workspace']}", f"{row['state']} · {row['owner']}"]
    choices = list(row['operations'])
    if packet := row['review']:
        version = f" · version {packet['version']}" if packet['version'] is not None else ''
        parts.append(f"{packet['title']}{version} · {packet['role']}")
        for section in packet['sections']:
            parts.append(section['heading'] + '\n' + section['text'])
        choices = packet['verdicts']
    elif row['conclusion']:
        parts.append('Recorded outcome · ' + row['conclusion'])
    if not row['mine']:
        parts.append('Only the person assigned can act on this item.')
        choices = []
    if sum(map(len, parts)) > MAX_PACKET:
        return [parts[0], 'The review is too long to show in full here. Open the work to review it before deciding.'], []
    return parts, choices


def _submit(conversation, row, action, note):
    body = {'expected': row['revision'], 'case_expected': row['case_revision']}
    if action in ('start', 'complete'):
        body.update(operation=action, action_revision=row['action_revision'], reason=note)
        result = invoke(conversation.actor, api.action, row['id'], body=body)
        return 'The action is now ' + result['state'].replace('_', ' ') + '.'
    body.update(verdict=action, note=note, token=row['review']['token'])
    receipt = invoke(conversation.actor, api.decide, row['id'], body=body)
    return f"Recorded your decision to {receipt['verdict']} · review #{receipt['review_id']}."


def handle(conversation, question, previous):
    q = question.strip()
    if q.casefold().rstrip('.!') in CANCEL:
        return Reply('I set that assignment aside. Nothing changed.', suggestions=[OPEN])
    command, confirmed = COMMAND.fullmatch(q), CONFIRM.fullmatch(q)
    prior = previous if previous.get('mode') == 'assignment' else {}
    request = command or confirmed
    pk = int(request[2]) if request else prior['assignment']
    prompt = f'Open assignment #{pk}'
    retry = Reply('Open the current assignment and review it again. I haven’t applied a change.',
                  title='Review required', suggestions=[prompt, OPEN])
    try:
        row = _read(conversation, pk)
        state = {'mode': 'assignment', 'assignment': pk, 'pin': digest(row)}
        same = prior.get('pin') == state['pin'] and prior.get('assignment') == pk
        parts, choices = _review(row)
        title = f'Assignment #{pk}'
        steps = [f'{verb.capitalize()} assignment #{pk}' for verb in choices]
        if command:
            action = command[1].lower()
            if action not in ACTION or action not in choices or not same:
                if action in ACTION and action not in choices:
                    parts.append('That step isn’t available on this assignment.')
                elif choices:
                    parts.append('Review this item before choosing your next step.')
                return Reply('\n\n'.join(parts), state=state, title=title,
                             links=[link('My work', '/my-work')], suggestions=steps or [OPEN])
            state['action'] = action
            return Reply(f"To {action} assignment #{pk}, tell me what to record. Begin with “Note” and give "
                         'your reason in up to 1,000 characters. I’ll show you the change before applying it.',
                         state=state, title=title, suggestions=['Cancel'])
        action = prior.get('action')
        if not same or action not in choices:
            return retry
        confirmation = f'Confirm {ACTION[action]} for assignment #{pk}'
        if confirmed:
            if not prior.get('note') or confirmed[1].lower() != ACTION[action]:
                return retry
            # Both the role service and this turn are transactional. A stale
            # revision, moved assignee or changed packet cancels the command.
            with transaction.atomic():
                receipt = _submit(conversation, row, action, prior['note'])
            return Reply(receipt, title=title, status='Recorded', links=[link('My work', '/my-work')],
                         suggestions=[prompt, OPEN], state={'mode': 'assignment_receipt', 'assignment': pk})
        note = NOTE.fullmatch(q)[1].strip()
        if not 1 <= len(note) <= 1000:
            return Reply('Please give a note of 1 to 1,000 characters, starting with “Note”.',
                         title=title, state={**state, 'action': action}, suggestions=['Cancel'])
        state.update(action=action, note=note)
        parts.extend([f'Proposed step · {action.capitalize()} assignment #{pk}', 'Your note · ' + note,
                      'Nothing has changed yet. To record this exact step, reply “' + confirmation + '”.'])
        return Reply('\n\n'.join(parts), state=state, title=title, status='Awaiting your confirmation',
                     suggestions=[confirmation, 'Cancel'])
    except (PermissionDenied, ValidationError, Http404):
        return Reply('I can’t open or change that assignment in this workspace. Check your current work and role.',
                     suggestions=[OPEN])
    except Unavailable:
        return retry
