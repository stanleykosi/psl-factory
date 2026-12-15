"""Browse active assignments in the reader's current department and project scope."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.documents.contracts import digest
from apps.identity import role_work
from apps.identity.factory_access import PERSONA_ROLES
from .chat_line_tools import cache_read
from .chat_types import Reply, link

MINE = 'Show my assignments'
TEAM = 'Show team assignments'
MORE = ('next assignments', 'more assignments', 'next', 'next items', 'next page', 'more', 'show more')
BACK = ('previous assignments', 'previous page', 'back')
LIST = re.compile(r'(?:(?:please|can you|could you|chidi|tola) )*(?:(?:show|list|read|check) (?:me )?)?'
                  r'(?:(?:my|our|the) )?(?:team(?: s)? )?(?:(?:active|open|pending|current) )?assignments?')
OWNED = ('what is assigned to me', 'what s assigned to me', 'what has been assigned to me', 'what am i assigned')


def request(q, previous):
    return bool(LIST.fullmatch(q) or q in OWNED or
                previous.get('mode') == 'assignments' and q in MORE + BACK)


def _page(conversation, scope, mine, page):
    def read():
        queue = role_work.assignment_page(
            conversation.actor, page, active_scope=(PERSONA_ROLES[conversation.persona], scope.values('pk')),
            mine=mine, size=3)
        records = []
        for row in queue['decisions'] + queue['team_decisions'] + queue['actions']:
            owner = '' if mine else ' · ' + row['owner']
            due = ' · due ' + timezone.localtime(row['due']).strftime('%d %b %Y') if row['due'] else ''
            label = ' '.join(row['title'].split())[:350]
            records.append((row['id'], f"{label} · {row['workspace']}{owner} · {row['state']}{due}"))
        pin = digest([mine, page, records, queue['has_next'], queue['limited']])
        return pin, records, queue['has_next'], queue['limited']
    return cache_read(conversation, ('assignment-page', mine, page), read)


def current(conversation, scope, state):
    if (state.get('mode') != 'assignments' or type(state.get('mine')) is not bool
            or type(state.get('page')) is not int or state['page'] < 1 or not state.get('pin')):
        return False
    try:
        return _page(conversation, scope, state['mine'], state['page'])[0] == state['pin']
    except (ValidationError, PermissionDenied):
        return False


def reply(conversation, scope, q, previous):
    mine, page = 'team' not in q.split() and 'our' not in q.split(), 1
    if previous.get('mode') == 'assignments' and q in MORE + BACK:
        if not current(conversation, scope, previous):
            return Reply('The assignments or your access changed. Check the list again before continuing.',
                         suggestions=[MINE, TEAM])
        mine, page = previous['mine'], previous['page']
        if q in BACK:
            page = max(1, page - 1)
        elif _page(conversation, scope, mine, page)[2]:
            page += 1
    pin, records, more, limited = _page(conversation, scope, mine, page)
    title = 'Your assignments' if mine else 'Team assignments'
    steps = []
    if more:
        steps.append('Next assignments')
    if page > 1:
        steps.append('Previous assignments')
    lines = [f'Assignment #{pk} · {text}' for pk, text in records]
    if limited:
        lines.append('I couldn’t check every decision on this page. Review the remaining decisions in My work.')
    elif not lines:
        if page > 1 or more:
            lines.append('No active assignment is visible on this page.')
        else:
            lines.append('I found no active assignments for you here.' if mine else
                         'I found no active assignments for other team members in the work you can see here.')
    if records:
        lines.append('Say “Open assignment #' + str(records[0][0]) + '” or use another number from the list.')
        steps.extend(f'Open assignment #{pk}' for pk, _ in records)
    steps.extend([TEAM if mine else MINE, 'What do I have left to do?'])
    return Reply('\n\n'.join(lines), title=title, status=('Partial check · ' if limited else '') + f'Page {page}',
                 state=dict(mode='assignments', pin=pin, page=page, mine=mine),
                 links=[link('My work', '/my-work')], suggestions=steps[:4])
