"""Tola's read-only view of current public issue registers, independent of follow-up work."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Exists, F, OuterRef
from django.utils import timezone

from apps.core.navigation import project_tab
from apps.core.presentation import workspace_name
from apps.core.project_journey import issue_register_metadata, issue_register_row
from apps.core.workbench import granted
from apps.documents.contracts import digest
from apps.identity.factory_access import project_cases
from apps.pmo.issue_access import public_current_issues, public_states
from apps.pmo.issue_follow_up import DONE
from apps.pmo.issue_models import IssueState
from .chat_types import Reply, link, metric


PAGE = 6
ACTIVE = ('Open', 'In Progress')
MORE = ('next issues', 'more issues', 'next page', 'next', 'more', 'show more', 'next items',
        'the rest', 'what else', 'show the rest')
BACK = ('previous issues', 'previous page', 'back')


def request(q, previous):
    if previous.get('mode') == 'issues' and q in MORE + BACK:
        return True
    return bool(re.fullmatch(
        r'(?:(?:tola|please|could you|can you|would you|show me|show|list|check|give me|how many|'
        r'what|which|are there|do we have|do i have|any|all|our|my|the|pmo) )*'
        r'(?:(?:unresolved|open|outstanding) (?:project )?issues|issues (?:are |still )*(?:unresolved|open))'
        r'(?: do (?:i|we) have| are there| across (?:our |my |all )?projects)?(?: right now| today| please)?', q))


def _read(conversation, scope, page, open_only):
    actor = conversation.actor
    if conversation.persona != 'tola' or not actor.is_active:
        raise PermissionDenied
    cache = getattr(conversation, '_chat_read_cache', {})
    key = ('issues', actor.pk, conversation.pk, page, open_only)
    if key in cache:
        return cache[key]
    projects = project_cases(actor).filter(pk__in=scope.values('pk')).filter(
        pk__in=granted(actor, ['issue.read']).values('pk'))
    ids = list(projects.order_by('pk').values_list('pk', flat=True))
    if not ids:
        raise PermissionDenied
    # Correlate each state with its own project. Public proofs (including linked
    # proofs) must belong to that project even when both projects are readable.
    public = public_states(OuterRef('issue__case_id')).filter(pk=OuterRef('pk'))
    states = IssueState.objects.filter(Exists(public), issue__case_id__in=ids, issue__current_id=F('pk'))
    counts = dict(states.values('status').annotate(n=Count('pk')).values_list('status', 'n'))
    statuses = ('Open',) if open_only else ACTIVE
    total = sum(counts.get(status, 0) for status in statuses)
    page = min(page, max(0, (total - 1) // PAGE))
    selected = list(states.filter(status__in=statuses).order_by('-issue_id').values_list(
        'pk', 'issue__case_id')[page * PAGE:(page + 1) * PAGE])
    # Use the register's own team and follow-up labels for the displayed page.
    # A workbook coordinator needn't be the owner.
    rows, now = {}, timezone.now()
    for case in projects.filter(pk__in={cid for _, cid in selected}):
        url = project_tab(case.pk, 'registers')
        records = public_current_issues(case).filter(current_id__in=[pk for pk, cid in selected if cid == case.pk])
        for issue in issue_register_metadata(records, case):
            row = issue_register_row(issue, now, url)
            name = workspace_name(case) + (' · Sample' if case.synthetic else '')
            owner = 'Owner needed' if issue.follow_state == 'waiting_owner' else row['owner']
            facts = [row['state_code'], row['severity'] or 'Severity not set', owner or 'Owner needed', row['follow_up']]
            if row['age_days'] is not None:
                facts.append(f"{row['age_days']}d old")
            title = ' · '.join((name, row['reference'], row['detail']))
            text = ' '.join(title.split()) + '\n' + ' '.join(' · '.join(facts).split())
            rows[issue.current_id] = (text, url, name)
    if len(rows) != min(PAGE, total - page * PAGE):
        raise ValidationError('The register changed while I checked it.')
    shown = [rows[pk] for pk, _ in selected]
    pin = digest([actor.pk, str(conversation.pk), sorted(map(str, ids)), counts, page, open_only,
                  [pk for pk, _ in selected], shown])
    cache[key] = (pin, page, len(ids), counts, total, shown)
    return cache[key]


def current(conversation, scope, state):
    if (state.get('mode') != 'issues' or not state.get('pin') or type(state.get('open_only')) is not bool
            or type(state.get('page')) is not int or state['page'] < 0):
        return False
    try:
        return state['pin'] == _read(conversation, scope, state['page'], state['open_only'])[0]
    except (PermissionDenied, ValidationError):
        return False


def reply(conversation, scope, q, previous):
    page, open_only = 0, 'open' in q.split()
    if previous.get('mode') == 'issues' and q in MORE + BACK:
        if not current(conversation, scope, previous):
            return Reply('The register or your access changed. Ask for a fresh list before continuing.',
                         suggestions=['Show unresolved issues', 'Show open issues'])
        page = max(0, previous['page'] + (1 if q in MORE else -1))
        open_only = previous['open_only']
    try:
        pin, page, spaces, counts, total, rows = _read(conversation, scope, page, open_only)
    except PermissionDenied:
        return Reply('I need access to a project issue register in this chat to check that.',
                     suggestions=['Show projects'])
    except ValidationError:
        return Reply('The issue register changed while I checked it.', suggestions=['Show unresolved issues'])
    focus = 'open' if open_only else 'unresolved'
    intro = (f"I found {total} {focus} issue{'s' if total != 1 else ''} in "
             f"{spaces} project register{'s' if spaces != 1 else ''} you can read here. ")
    intro += ('In Progress is counted separately.' if open_only else 'That includes Open and In Progress.')
    unknown = sum(n for status, n in counts.items() if status not in ACTIVE + DONE)
    if unknown:
        intro += f' I excluded {unknown} with unrecognised statuses.'
    offset = page * PAGE
    if total > PAGE:
        intro += f' Showing {offset + 1}–{offset + len(rows)} of {total}, newest records first.'
    lines, links = [intro], {}
    for index, (text, url, name) in enumerate(rows, offset + 1):
        lines.append(f'{index}. {text}')
        links.setdefault(url, link(f'{index}. {name} register', url))
    ideas = ['Next issues'] if offset + len(rows) < total else []
    if page:
        ideas.append('Previous issues')
    ideas.extend(['Show unresolved issues' if open_only else 'Show open issues', 'Show issue progress', 'Log an issue'])
    return Reply('\n\n'.join(lines), title=f'{focus.capitalize()} issues', status='Partial check' if unknown else 'Checked',
                 state=dict(mode='issues', pin=pin, page=page, open_only=open_only), links=list(links.values()),
                 suggestions=ideas, metrics=[metric('Open', counts.get('Open', 0)),
                                             metric('In progress', counts.get('In Progress', 0)),
                                             metric('Resolved', counts.get('Resolved', 0), 'Awaiting closure')])
