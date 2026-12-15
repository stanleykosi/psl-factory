"""A paged reading of the staff project list inside the active assistant's scope."""
import re

from apps.core.presentation import workspace_name
from apps.core.project_list import summaries
from apps.core.read_observation import read_observation
from apps.core.workbench import project_listing
from apps.documents.contracts import digest
from apps.identity.factory_access import project_cases
from .chat_types import Reply, link, metric


PAGE = 6
MORE = ('next projects', 'next page', 'next', 'more projects', 'more', 'show more')
BACK = ('previous projects', 'previous page', 'back')


def request(q, previous):
    if previous.get('mode') == 'projects' and q in MORE + BACK:
        return True
    return bool(re.fullmatch(
        r'(?:(?:chidi|tola|please|can you|could you|would you) )*'
        r'(?:(?:show|give|list|check|bring up|pull up)(?: me)? (?:a )?(?:list of |overview of )?|'
        r'what |which |how many |how are )?'
        r'(?:all )?(?:the |my |our |pmo |finance )?projects'
        r'(?: am i (?:working on|assigned to|managing)| do (?:we|i) have| can i see| doing| please)?'
        r'|(?:my |our |the )?project (?:overview|list|portfolio)'
        r'|(?:show (?:me )?|what are )?(?:our |my |the )?(?:next |upcoming )?(?:project )?milestones', q))


@read_observation
def _read(conversation, scope, page):
    """Share repeated policy and role reads only while observing this page."""
    cache = getattr(conversation, '_chat_read_cache', {})
    key = ('projects', conversation.pk, page)
    if key in cache:
        return cache[key]
    actor = conversation.actor
    cases = project_cases(actor).filter(pk__in=scope.values('pk'))
    query = project_listing(actor, cases).order_by('-created_at', '-pk')
    total = query.count()
    rows = summaries(actor, list(query[page * PAGE:(page + 1) * PAGE]))
    shown = []
    for row in rows:
        case = row['case']
        title = workspace_name(case) + (' · Sample' if case.synthetic else '')
        facts = [value for value in (row['lifecycle'], row['phase'], row['state']) if value]
        if row['manager']:
            facts.append('PM ' + row['manager'])
        if row['reviews'] is not None:
            facts.append(f"{row['reviews']} to review")
        if row['exceptions'] is not None:
            facts.append(f"{row['exceptions']} flagged")
        if row['milestone']:
            step = row['milestone']
            due = step.get('due')
            facts.append('Next milestone · ' + step['name'] + (' · due ' + due.strftime('%d %b %Y') if due else ''))
        content = ' · '.join(facts) or 'No further details available in this view.'
        shown.append((str(case.pk), ' '.join(title.split()), ' '.join(content.split())))
    pin = digest([conversation.actor_id, str(conversation.pk), page, total, shown])
    cache[key] = (pin, total, shown)
    return cache[key]


def current(conversation, scope, state):
    return _read(conversation, scope, state['page'])[0] == state['pin']


def reply(conversation, scope, q, previous):
    page = 0
    if previous.get('mode') == 'projects' and q in MORE + BACK:
        if not current(conversation, scope, previous):
            return Reply('The project list or your access changed. Check the latest list before continuing.',
                         suggestions=['Show my projects'])
        page = max(0, previous['page'] + (1 if q in MORE else -1))
    pin, total, rows = _read(conversation, scope, page)
    if not rows and page:
        return Reply('That’s the end of the projects I can see here.', suggestions=['Show my projects'])
    start = page * PAGE
    if not rows:
        intro = 'I don’t see any projects in this chat. The organisation’s home is separate.'
    elif total == 1:
        intro = 'I can see one project in this chat.'
    else:
        intro = (f'Here are projects {start+1}–{start+len(rows)} of {total}, newest first. '
                 'I’ve included the next milestone where I can verify it.')
    lines, links = [intro], []
    for index, (uid, title, facts) in enumerate(rows, start+1):
        lines.append(f'{index}. {title}\n{facts}')
        links.append(link(f'Open project {index}', f'/projects/{uid}'))
    if rows:
        lines.append('I’ve left out details I couldn’t verify. Ask for your priorities to see assignments.')
    ideas = ['Next projects'] if start + len(rows) < total else []
    if page:
        ideas.append('Previous projects')
    return Reply('\n\n'.join(lines), state=dict(pin=pin, page=page, mode='projects'), title='Project overview',
                 status='Checked', metrics=[metric('Visible projects', total, 'In this chat')],
                 links=links, suggestions=[*ideas, 'What needs my approval?', 'What do I have left to do?'])
