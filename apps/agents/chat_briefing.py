"""Read the same queues that staff can act on. Do not turn an observation into an assignment."""
import re
from time import monotonic
from urllib.parse import urlencode

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.utils import timezone

from apps.core.presentation import workspace_name
from apps.core.read_budget import ReadLimit, limit_queries
from apps.core.read_observation import read_observation
from apps.core.workbench import granted
from apps.documents.contracts import digest
from apps.identity import role_work
from apps.identity.factory_access import PERSONA_ROLES, assistant_cases
from . import chat_assignment_list, chat_assignments, chat_client_payments, chat_invoice_readiness
from . import chat_issue_overview as issues, chat_payment_overview as payments, chat_project_overview as projects
from .chat_types import Reply, link, metric, money
from .department_context import work_definitions

OVERVIEWS = {'assignments': chat_assignment_list, 'issues': issues, 'balances': payments, 'projects': projects,
             'client_payments': chat_client_payments, 'invoice_readiness': chat_invoice_readiness}
NEXT = {'more', 'next', 'next items', 'show more', 'the rest', 'what else', 'show the rest'}
SIZE = 6


def first_name(actor):
    name = (actor.first_name or '').split()
    if name and len(name[0]) <= 32 and all(c.isalpha() or c in "’'-" for c in name[0]):
        return name[0]
    return ''


def _intent(question, previous, persona=''):
    q = ' '.join(re.sub(r"[^\w#]+", ' ', question.casefold()).split())
    if persona == 'chidi':
        from . import chat_report_intents as reports
        if reports.kind_for(q, {}) and reports.has(reports.MONTH + r'|20\d\d|this month|last month|next month', q):
            return ''
    if persona == 'chidi' and chat_client_payments.request(q, previous):
        return 'client_payments'
    if persona == 'chidi' and chat_invoice_readiness.request(q, previous):
        return 'invoice_readiness'
    if chat_assignment_list.request(q, previous):
        return 'assignments'
    if persona == 'tola' and issues.request(q, previous):
        return 'issues'
    if persona == 'chidi' and payments.request(q, previous):
        return 'balances'
    if projects.request(q, previous):
        return 'projects'
    if previous.get('pin') and q in NEXT:
        if previous.get('mode') == 'assignment':
            return 'work'
        return previous['mode'] if previous.get('mode') in OVERVIEWS else 'more'
    if re.fullmatch(r'(?:hi|hey|hello|good (?:morning|afternoon|evening)|thanks|thank you|help)'
                    r'(?: there| chidi| tola| so much)?', q):
        return 'hello'
    if re.search(r'\b(?:quick\s*books?|qbo|on (?:this |the )?(?:report|project)|work #?\d+|'
                 r'for (?:this |the )?project|report inputs?|invoice #?\d+)\b', q):
        return ''
    if re.search(r'\b(?:what (?:can|could|do) you (?:do|help|offer)|how can you help|'
                 r'(?:your|available) (?:tools|functions|capabilities)|who are you|help me get started)\b', q):
        return 'help'
    if re.search(r'\b(?:my (?:pending )?(?:approvals|reviews|decisions)|waiting (?:on|for) my (?:review|approval)|'
                 r'what (?:do i (?:have|need) to|can i|should i) (?:approve|review|decide)|needs? my (?:approval|decision))\b', q):
        return 'decisions'
    if re.search(r'\b(?:what(?: s| is) holding (?:us|me) (?:up|back)|(?:any|which) (?:projects|tasks|items|work) '
                 r'(?:(?:are|is|been) )?(?:at risk|blocked|overdue)|'
                 r'my (?:blockers|exceptions)|what(?: s| is) (?:blocked|stuck|blocking me)|'
                 r'(?:any|show|list|check)(?: me)?(?: the)? (?:blockers|exceptions))\b', q):
        return 'exceptions'
    if re.search(r'\b(?:what(?: s| is) waiting (?:on|for) (?:others|someone else)|'
                 r'(?:who|what) (?:am i|are we) waiting (?:on|for)|who needs (?:a )?follow up|waiting on others)\b', q):
        return 'waiting'
    if re.search(r'\b(?:dashboard|my (?:daily )?(?:briefing|brief|queue|to dos?|todo|priorities|tasks?|assignments|'
                 r'action items|workload|day|agenda|pending work|outstanding work|next steps)|brief me|'
                 r'any updates for me|on my desk|rundown of my (?:work|day)|what needs to move today|'
                 r'what (?:should my team|do you think we should) (?:focus on|do|act on|prioriti[sz]e)|'
                 r'how (?:is|s) my team doing|what(?: s| is) (?:the )?most (?:pressing|urgent) (?:thing|task|item)|'
                 r'what (?:do i|have i|else do i) (?:still )?(?:have|got|need)(?: left)?(?: to do| to work on| today| left)|'
                 r'what (?:should|can|must) i (?:do|focus on|prioriti[sz]e|work on|tackle)|'
                 r'what(?: s| is| remains| do i have)?(?: still)? (?:left|outstanding|pending|due|next) (?:for me|today|to do)|'
                 r'what(?: s| is) (?:on my plate|waiting (?:on|for) me|my (?:top )?priority)|'
                 r'(?:needs?|requires?) my (?:input|attention|action)|anything (?:pending|due|for me)|'
                 r'(?:tasks?|work|items) (?:assigned to me|do i have|on my plate)|bring me up to speed)\b', q):
        return 'work'
    if q in ('what s left', 'what is left', 'what s pending', 'any updates', 'daily briefing',
             'what do i have', 'what have i got', 'what s on today', 'what is on today', 'to do list'):
        return 'work'
    return ''


def matches(conversation, question, previous=None):
    return conversation.persona in ('chidi', 'tola') and bool(_intent(question, previous or {}, conversation.persona))


def _scope(conversation):
    case = conversation.case
    cases = assistant_cases(conversation.actor, conversation.persona).filter(
        tenant=case.tenant, synthetic=case.synthetic)
    return cases.filter(pk=case.pk) if conversation.scope == 'project' else cases


def _item(group, text, *, url='', action='', mine=False, kind=''):
    return dict(group=group, text=' '.join(text.split())[:350], url=url, action=action,
                mine=bool(mine), kind=kind)


@read_observation
def _settled_pmo_line(actor, work):
    """Avoid rendering a verified line when none of its remaining steps can be the reader's."""
    if work.status != 'verified' or work.definition not in ('planning/v1', 'engagement/v1', 'commercial/v1'):
        return False
    from apps.agents.factory_coordinator import pending
    from apps.workflows import factory, factory_engagement, factory_views

    # Even on a closed line the coordinator may have an unresolved provider response.
    if pending(work) is not None:
        return False
    if work.definition == 'planning/v1':
        from apps.pmo import planning
        planning.readable(actor, work.case)
        # Source changes on a verified planning handoff are notes in the queue.
        return True
    if work.definition == 'commercial/v1':
        from apps.pmo import sow_sent
        factory.access(actor, work.case, envelope=work.definition)
        # Verification of the SOW can precede the PM's client-response step.
        return work.cancel_requested or not sow_sent.client_step(actor, work)
    # Changed engagement handoffs can still call for a manager's review.
    if not factory_views.permitted(actor, work, 'factory.manage'):
        return True
    return not factory_engagement.projection(actor, work)['changed']


def _lines(conversation, cases, items):
    from apps.core.design_views import discoverable_work
    from apps.core.factory_api.work import queue_observations, titled
    from apps.core.project_list import briefing_markers
    from apps.workflows import factory_views as factory

    actor = conversation.actor
    scope = discoverable_work(actor).filter(case__in=cases, definition__in=work_definitions(conversation.persona))
    # The staff queue closes an invoice line on verification. The payment register
    # below still checks outstanding balances, including invoices outside these 50.
    scope = scope.exclude(status='cancelled').exclude(status='verified', definition='pmo-finance/v1')
    work = list(queue_observations(scope, actor).order_by('-updated_at', '-pk')[:51])
    checked = 0
    # PMO combines meetings, weekly reports and delivery checks across projects.
    # Bound the whole read, keeping the per-line limit and partial-coverage notice.
    deadline = monotonic() + (8 if conversation.persona == 'tola' else 3)
    markers = briefing_markers(actor, work[:50])
    for row in work[:50]:
        try:
            with limit_queries(1400, deadline=deadline):
                if conversation.persona == 'tola' and _settled_pmo_line(actor, row):
                    checked += 1
                    continue
                view = factory.listed_presentation(actor, row, decision_marker=markers.get(row.case_id))
                mine = view['needs_me']
                if mine and row.status != 'verified' and factory.decision_inbox_row(view):
                    group = 'Review'
                elif factory.exception_inbox_row(view, row.status):
                    group = 'Blocked'
                elif mine:
                    group = 'Next'
                elif row.status in factory.WAITING_STATUSES or factory.bid_work_waits(row, actor):
                    group = 'Waiting'
                else:
                    group = ''
        except ReadLimit:
            break
        checked += 1
        if group:
            title = titled(row)
            case = workspace_name(row.case)
            description = title if case in title else f'{title} · {case}'
            items.append(_item(group, f"{description} (#{row.pk}) — {view['state']}", url=f'/work/{row.pk}',
                               action=f'Check progress on work #{row.pk}', mine=mine, kind='line'))
    return checked < len(work), checked


def _assignments(conversation, allowed, items):
    queue = role_work.assignment_page(conversation.actor, 1, active_scope=(PERSONA_ROLES[conversation.persona], allowed))
    for field in ('decisions', 'actions', 'team_decisions'):
        for card in queue[field]:
            if (card['role'] != PERSONA_ROLES[conversation.persona] or str(card['case_id']) not in allowed
                    or card['state'] in ('Completed', 'Cancelled', 'Rejected', 'Withdrawn')):
                continue
            group = ('Next' if field == 'actions' else 'Review') if card['mine'] else 'Team'
            due = card['due']
            timing = ' · due ' + due.strftime('%d %b %Y') if due else ''
            owner = '' if card['mine'] else f" · {card['owner']}"
            pk = card['id']
            items.append(_item(group, f"{card['title']} · {card['workspace']}{timing}{owner} · Assignment #{pk}",
                               url='/my-work', action=f'Open assignment #{pk}', mine=card['mine'], kind='assigned'))
    return queue['limited'] or queue['has_next']


def _finance(conversation, cases, allowed, items):
    from apps.finance import payments_overview, preparation, reports, revenue
    from apps.finance.report_calculations import TITLES
    from apps.finance.report_models import ReportPreparation

    actor = conversation.actor
    inbox = reports.inbox(actor)
    limited = inbox['more']
    for edition in inbox['items']:
        if edition['case_id'] not in allowed:
            continue
        verb = {'draft': 'Check the draft', 'submitted': 'Review the submission', 'returned': 'Address the return note'}
        query = urlencode(dict(case=edition['case_id'], period=edition['period'], report=edition['edition']))
        items.append(_item('Review', f"{verb[edition['state']]} · {edition['title']} · {edition['period']} "
                          f"v{edition['version']} · {edition['workspace']}", url='/finance/reports?' + query,
                          action=f"Show {edition['title']} for {edition['period']}", mine=True, kind='report'))
    jobs = list(ReportPreparation.objects.filter(case__in=cases.filter(pk__in=revenue.finance_cases(actor)),
                state__in=('queued', 'running', 'waiting', 'failed')).select_related('case').order_by('-pk')[:26])
    limited |= len(jobs) > 25
    for job in jobs[:25]:
        try:
            status = preparation.check(actor, job.case_id, job.period, job.kind)
        except (PermissionDenied, ValidationError, Http404):
            limited = True
            continue
        state = status['state']
        note = {'waiting': 'Waiting for records', 'failed': 'Preparation stopped',
                'queued': 'Queued for preparation', 'running': 'Checking inputs'}.get(state)
        if not note:
            continue
        query = urlencode(dict(case=job.case_id, period=job.period, generate=job.kind))
        items.append(_item('Blocked' if state in ('waiting', 'failed') else 'Waiting',
                           f"{TITLES[job.kind]} · {job.period} · {workspace_name(job.case)} — {note}",
                           url='/finance/reports?' + query, action=f"Check {TITLES[job.kind]} inputs for {job.period}",
                           kind='report'))
    stages, incomplete = chat_invoice_readiness.available(conversation, cases)
    limited |= incomplete
    for stage in stages:
        items.append(_item('Next', 'Ready to prepare an invoice · ' + stage['text'],
                           url=f"/projects/{stage['case_id']}/money", action=chat_invoice_readiness.QUESTION,
                           kind='invoice_ready'))
    invoices, _, cursor, partial = payments_overview.page(
        actor, cases.filter(pk__in=granted(actor, ['finance.read'])), '', '', None, timezone.localdate())
    for row in invoices:
        if row['key'] in ('paid', 'voided'):
            continue
        if row['key'] == 'unknown':
            status = 'Verify the balance'
        elif row['age_days']:
            status = f"{row['age_days']} day{'s' if row['age_days'] != 1 else ''} overdue"
        else:
            status = row['state']
        if row['key'] != 'unknown' and row['owed'] is not None:
            status += ' · ' + money(row['currency'], row['owed']) + ' outstanding'
        items.append(_item('Blocked' if row['key'] == 'unknown' or row['age_days'] else 'Waiting',
                           f"Invoice {row['reference']} · {row['workspace']} — {status}",
                           url=row['records'], action='Show overdue invoices' if row['age_days'] else 'Show unpaid invoices',
                           kind='invoice'))
    return limited or partial or cursor is not None


def _bids(conversation, allowed, items):
    from apps.pmo import rfp_assignment_queue

    try:
        queue = rfp_assignment_queue.page(conversation.actor)
    except (PermissionDenied, ValidationError):
        return False
    for bid in queue['rows']:
        if str(bid.case_id) in allowed:
            items.append(_item('Next', f'Assign a project manager · {workspace_name(bid.case)} (bid #{bid.pk})',
                               url=f'/received-bids/{bid.case_id}', mine=True, kind='bid'))
    return bool(queue['next_cursor'])


def _month_check(conversation, allowed):
    """An optional check for the last complete month. It is never a new assignment or a close deadline."""
    from apps.finance import report_inputs, revenue
    from apps.finance.report_calculations import period_after
    from apps.finance.report_models import ReportEdition, ReportInput, ReportPreparation
    from apps.policy.organisation_rules import current_set
    from .chat_report_intents import today_local

    case = conversation.case
    rules = current_set(case.tenant, case.synthetic)
    if not rules or str(rules.home_id) not in allowed or not revenue.finance_cases(
            conversation.actor, lead=True).filter(pk=rules.home_id).exists():
        return None
    period = period_after(today_local(), -1)
    scope = dict(case_id=rules.home_id, period=period, kind='accounts')
    if ReportEdition.objects.filter(**scope).exists() or ReportPreparation.objects.filter(**scope).exists():
        return None
    required = report_inputs.REQUIRED['accounts']
    recorded = set(ReportInput.objects.filter(case_id=rules.home_id, period=period, source__in=required)
                   .values_list('source', flat=True).distinct())
    missing = [report_inputs.SPECS[key][0] for key in required if key not in recorded]
    if missing:
        return dict(period=period, missing=missing, total=len(required))


def check_prompt(period):
    from .chat_report_intents import month_label
    return f'Check management accounts inputs for {month_label(period)} at the company home'


def follow_up(question, state):
    """Use the date of the displayed briefing for a question about its gaps. Never infer an action."""
    period = state.get('month_check')
    if not period or not re.fullmatch(r'20\d\d-(?:0[1-9]|1[0-2])', period):
        return ''
    q = ' '.join(re.sub(r"[^\w]+", ' ', question.casefold()).split())
    if re.fullmatch(r'(?:(?:ok|yes|please|chidi|can you|could you) )*(?:'
                    r'(?:show|list|check|explain|review)(?: me)? (?:the |those |these |that |my )?(?:missing )?'
                    r'(?:gaps?|files?|inputs?|records?|missing inputs?|missing records?|checklist|what s missing)|'
                    r'what (?:s|is|else is) missing|which (?:ones|files|inputs|records) (?:are missing|do you need)|'
                    r'what (?:records|files|inputs) do (?:you|we|i) (?:still )?need)(?: please)?', q):
        return check_prompt(period)
    return ''


@read_observation
def _snapshot(conversation):
    cases = _scope(conversation)
    ids = {str(pk) for pk in cases.values_list('pk', flat=True)}
    items = []
    limited, checked = _lines(conversation, cases, items)
    limited |= _assignments(conversation, ids, items)
    if conversation.persona == 'chidi':
        limited |= _finance(conversation, cases, ids, items)
    else:
        limited |= _bids(conversation, ids, items)
    items.sort(key=lambda r: (not r['mine'], ('Review', 'Blocked', 'Next', 'Waiting', 'Team').index(r['group'])))
    optional = _month_check(conversation, ids) if conversation.persona == 'chidi' and not items and not limited else None
    values = [str(timezone.localdate()), sorted(ids), items, checked, bool(limited)]
    if optional:
        values.append(optional)
    return digest(values), items, checked, bool(limited), len(ids), optional


def current(conversation, state):
    if state.get('mode') in ('assignment', 'assignment_receipt'):
        return chat_assignments.current(conversation, state)
    if not state.get('pin'):
        return True
    if view := OVERVIEWS.get(state.get('mode')):
        return view.current(conversation, _scope(conversation), state)
    cache = getattr(conversation, '_chat_read_cache', {})
    if 'briefing' not in cache:
        cache['briefing'] = _snapshot(conversation)[0]
    return cache['briefing'] == state['pin']


def _ideas(conversation):
    if conversation.persona == 'tola':
        return ['What can I start?', 'Show project actions', 'Start a weekly client report']
    from .chat_books import can_read
    ideas = ['Generate a report', 'Show my invoices', 'What can I start?']
    if can_read(conversation):
        ideas.insert(1, 'Summarize QuickBooks for this month')
    return ideas


def handle(conversation, question, previous, key, *, hint=None):
    if chat_assignments.matches(question, previous):
        return chat_assignments.handle(conversation, question, previous)
    mode = _intent(question, previous, conversation.persona) or 'work'
    if view := OVERVIEWS.get(mode):
        q = ' '.join(re.sub(r"[^\w#]+", ' ', question.casefold()).split())
        if q in NEXT and previous.get('mode') == mode:
            q = 'next'
        return view.reply(conversation, _scope(conversation), q, previous)
    name = first_name(conversation.actor)
    finance = conversation.persona == 'chidi'
    unit = 'Finance' if finance else 'PMO'
    ideas = _ideas(conversation)
    if mode in ('hello', 'help'):
        message = ('I can check your invoice and payment records, find gaps in a monthly report, '
                   'and prepare a workbook you can download.' if finance else
                   'I can take a new issue, plan a project, find decisions waiting for you, or start a weekly client report.')
        if finance and any('QuickBooks' in i for i in ideas):
            message += ' I can also read QuickBooks and compare months.'
        hello = ('Hello' + (', ' + name if name else '') + '. ') if mode == 'hello' else ''
        if question.lower().startswith('thank'):
            hello = 'You’re welcome' + (', ' + name if name else '') + '. '
        return Reply(hello + message + ' Tell me what you want to do, and I’ll ask for any missing details.',
                     title=f'Your {unit} assistant', suggestions=['What do I have left to do?', *ideas[:3]])
    pin, items, checked, limited, spaces, optional = _snapshot(conversation)
    if mode not in ('work', 'more'):
        optional = None
    more = mode == 'more' and pin == previous.get('pin')
    if mode == 'more':
        mode = previous['mode']
    headings = {'decisions': 'Reviews for you', 'exceptions': 'Blocked and overdue', 'waiting': 'Waiting on others',
                'work': f'Your {unit} briefing'}
    visible = [r for r in items if mode == 'work' or (
        mode == 'decisions' and r['group'] == 'Review' or mode == 'exceptions' and r['group'] == 'Blocked' or
        mode == 'waiting' and r['group'] in ('Waiting', 'Team'))]
    offset = previous.get('offset', 0) + SIZE if more else 0
    if offset >= len(visible):
        offset = 0
    page = visible[offset:offset + SIZE]
    personal = sum(r['mine'] for r in items)
    blocked = sum(r['group'] == 'Blocked' for r in items)
    waiting = sum(r['group'] in ('Waiting', 'Team') for r in items)
    if not visible:
        lead = {'work': 'I found no open actions, decisions or holds in the queues I checked.',
                'decisions': 'I didn’t find a review waiting for you in the queues I checked.',
                'exceptions': 'I didn’t find a blocker or overdue invoice in this check.' if finance else
                              'I didn’t find a blocker in this check.',
                'waiting': 'I didn’t find anything waiting on others in this check.'}[mode]
        if mode == 'work' and finance and not optional and any('QuickBooks' in i for i in ideas):
            lead += ' I can check the books for this month separately, including any missing figures.'
    elif offset:
        lead = f'Here are items {offset + 1}–{offset + len(page)} of {len(visible)} from the same check.'
    elif mode == 'work':
        lead = ('I’d start with the first item below. It needs your attention.' if personal else
                'These are worth tracking. I didn’t find a step assigned to you in this check.')
    else:
        lead = {'decisions': 'These are ready for your review.', 'exceptions': 'Here’s what needs a closer look.',
                'waiting': 'Here’s what’s still in progress.'}[mode]
    if name:
        lead = name + ', ' + (lead if lead.startswith('I') else lead[0].lower() + lead[1:])
    lines = [lead]
    links, suggestions = [], []
    if optional:
        from .chat_report_intents import month_label
        missing, period, total = optional['missing'], optional['period'], optional['total']
        start = ' and '.join(missing[:2]).lower().replace('from hr', 'from HR')
        lines.append(f'One useful check for {month_label(period)} · the company workspace is missing '
                     f'{len(missing)} of {total} inputs for management accounts. I’d start with {start}. '
                     'Ask “What’s missing?” for the full checklist.')
        suggestions.append(check_prompt(period))
    for index, row in enumerate(page, offset + 1):
        lines.append(f"{index}. {row['group']} · {row['text']}")
        if row['action'] and row['action'] not in suggestions:
            suggestions.append(row['action'])
        if row['url'] and not any(k['url'] == row['url'] for k in links):
            links.append(link(f'Open item {index}', row['url']))
    if len(visible) > offset + SIZE:
        suggestions.insert(0, 'Next items')
    coverage = f"{spaces} workspace{'s' if spaces != 1 else ''} · {checked} line{'s' if checked != 1 else ''} checked"
    lines.append(coverage + (' · Partial results. My work has the full queues.' if limited else
        (' · Assignments, reports and invoice records checked.' if finance else ' · Assignments and bids checked.')))
    if any(row['kind'] == 'assigned' for row in items) and limited:
        lines.append('For separate lists, ask “Show my assignments” or “Show team assignments”.')
    if not links or limited:
        links.append(link('My work', '/my-work'))
    state = dict(pin=pin, mode=mode, offset=offset)
    if optional:
        state['month_check'] = optional['period']
    return Reply('\n\n'.join(lines), state=state,
                 title=headings[mode], status='Partial check' if limited else 'Checked',
                 metrics=[metric('For you', personal), metric('Blocked or overdue', blocked), metric('Waiting', waiting)],
                 links=links[:6], suggestions=list(dict.fromkeys([*suggestions, *ideas]))[:4])
