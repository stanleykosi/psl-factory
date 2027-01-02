"""Chidi's report tools. All calculations, decisions and publications stay in Finance."""
import calendar
from datetime import date
import re
from urllib.parse import urlencode

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, F, OuterRef, Prefetch, Q
from django.http import Http404
from django.utils import timezone

from apps.core.presentation import workspace_name
from apps.core.services import event
from apps.finance import generation, preparation, report_export, report_inputs, reports, revenue
from apps.finance.report_calculations import TITLES, period_after, period_start
from apps.finance.report_models import ReportAction, ReportEdition, ReportInput, ReportPreparation
from apps.policy.organisation_rules import current_set

from . import chat_report_pack as pack
from . import chat_report_analysis as analysis, chat_report_book as workbook, chat_report_intents as language
from . import chat_report_corrections as corrections, chat_template_check as template_check
from . import chat_report_history as history, chat_report_ledger as ledger_review, chat_report_uploads as uploads
from . import chat_report_sources as sources_guide, report_answers
from .chat_report_intents import has, month_label, references_books, text
from .chat_types import Reply, link, metric

CHOICES = {
    'accounts': 'Revenue, expenses, profit and financial position',
    'units': 'Compare income and costs across business units',
    'receivables': 'Reconcile customer balances with the ledger',
    'forecast': 'Project cash receipts and spending over five months',
}
DECISIONS = {'submitted': 'Submit for review', 'approved': 'Approve this report',
             'returned': 'Return for changes', 'support': 'Support this figure'}
SAVED = {'draft': 'Draft', 'approved': 'Approved', 'submitted': 'Awaiting review', 'returned': 'Returned'}
PREVIEW = 'Generate the incomplete draft'
WATCH = 'Prepare when the records arrive'
REFRESH = 'Check report inputs again'
PRESS_AGAIN = 'To try again, use the report’s card on the monthly Finance page.'


def matches(conversation, question, previous=None):
    previous = previous or {}
    if conversation.persona != 'chidi':
        return False
    if (previous.get('attachments') or pack.matches(question, previous) or corrections.command(question, previous) or template_check.matches(question, previous)
            or sources_guide.matches(question, previous) or ledger_review.matches(question, previous)
            or history.matches(question, previous) or language.matches(question, previous)):
        return True
    if not previous and language.legacy_input(question):
        # A company projection or several workspaces need an explicit scope and a follow-up context.
        from .chat_books import can_read
        return conversation.scope == 'department' or can_read(conversation)
    return False


def _file_prompt(question, previous, action):
    if action in (*DECISIONS, 'note', 'confirm', 'confirm_prompt', 'cancel'):
        return False
    q = text(question)
    return (action == 'upload_workbook' or uploads.wants_prefill(question)
            or has(r'upload|attach|import|replace (?:the )?(?:records|file|input|extract)', q)
            or has(r'input template|blank template|column headings|file format', q)
            or previous.get('stage') == 'upload' and has(r'codes?|examples?|template|columns?|format|allowed values', q))


def needs_worker(conversation, question, previous, *, hint=None):
    """Release the conversation transaction before remote observations, publication or file access."""
    if conversation.persona != 'chidi':
        return False
    previous = previous or {}
    if previous.get('attachments'):
        return True
    if pack.matches(question, previous):
        return False
    if template_check.follow_up(question, previous):
        return False
    if template_check.matches(question, previous):
        request = template_check.request_for(question, previous)
        return bool(request.get('period') and request.get('kind') in template_check.KINDS)
    if corrections.command(question, previous) or sources_guide.matches(question, previous):
        return False
    if ledger_review.matches(question, previous):
        return ledger_review.needs_worker(question, previous)
    request = language.intent(question, previous, hint)
    if history.matches(question, previous) or request['action'] == history.ACTION:
        return True
    if _file_prompt(question, previous, request['action']):
        return False
    if request['action'] == 'download' and previous.get('stage') == 'comparison' and not request.get('time_explicit'):
        return False
    if request['action'] == 'confirm' and previous.get('review') == 'approved':
        return True
    if (request['action'] == 'compare' and request.get('kind') or previous.get('stage') == 'watch'
            and request['action'] not in ('status', 'cancel', 'list', 'watch', 'submitted', 'returned', 'approved')):
        from .chat_books import can_read
        return bool(can_read(conversation))
    if (not request.get('kind') or request['action'] not in
            ('readiness', 'summary', 'generate', 'preview', 'explain', 'download', 'watch', 'brief')):
        return False
    if not request.get('period') and not request.get('latest') and not (
            request['action'] in ('summary', 'download', 'explain') and
            has('show|open|read|fetch|download|summari[sz]e', text(question))):
        return False
    if request['action'] == 'watch' and not workbook.interim(request['kind'], request.get('cutoff')):
        return False
    if _reuse_books(previous, request, question):
        return False
    if (previous.get('edition') and request['action'] in ('summary', 'download', 'explain')
            and not has('workspace|project|switch', text(question))
            and not workbook.interim(request['kind'], request.get('cutoff'))
            and all(request.get(field) == previous.get(field) for field in ('kind', 'period'))):
        return False
    from .chat_books import can_read
    return bool(can_read(conversation))


def _cached(conversation, key, read):
    # This cache is attached only while projecting one authenticated history response.
    cache = getattr(conversation, '_chat_read_cache', None)
    if cache is None:
        return read()
    key = ('finance-report', conversation.actor_id, conversation.case_id, key)
    if key not in cache:
        cache[key] = read()
    return cache[key]


def _cases(conversation):
    if conversation.persona != 'chidi' or not conversation.actor.is_active:
        raise PermissionDenied
    home = conversation.case
    cases = revenue.finance_cases(conversation.actor).filter(tenant=home.tenant, synthetic=home.synthetic)
    if conversation.scope == 'project':
        return cases.filter(pk=home.pk)
    return cases


def _workspace(conversation, case_id):
    def read():
        case = _cases(conversation).filter(pk=case_id).first()
        if not case:
            raise PermissionDenied
        return case
    return _cached(conversation, ('workspace', str(case_id)), read)


def _home(conversation):
    anchor = conversation.case
    def read():
        rules = current_set(anchor.tenant, anchor.synthetic)
        return str(rules.home_id) if rules else ''
    return _cached(conversation, 'home', read)


def _label(case):
    return workspace_name(case) + (' · Sample' if case.synthetic else '')


def _url(state, edition=None):
    query = {'case': state['case_id'], 'period': state['period']}
    if edition:
        query['report'] = edition
    else:
        query['generate'] = state['kind']
    return '/finance/reports?' + urlencode(query)


def _month_url(state):
    return '/finance/reports?' + urlencode({'case': state['case_id'], 'period': state['period']})


def _source(state, edition=None):
    return {'label': f"{TITLES[state['kind']]} · {state['period']}" +
                     (f" · v{state['version']}" if edition else ' · Inputs'),
            'url': _url(state, edition),
            'record': {'field': 'chat_report' if edition else 'chat_report_inputs',
                       'pk': edition or state['case_id']}}


def _file(state, label):
    return link(label, f"/api/v1/assistant/turns/{state['key']}/download", True)


def _context(request, key, stage='', **extra):
    state = {field: request[field] for field in ('kind', 'period', 'cutoff', 'day_explicit', 'case_id', 'other', 'other_cutoff', 'action')
             if request.get(field)}
    if request.get('action') == history.ACTION and request.get('signed_version'):
        state['signed_version'] = request['signed_version']
    state.update(key=str(key), stage=stage, **extra)
    return state


def _choice(request, key):
    answers = [f'{i}. {TITLES[kind]} — {CHOICES[kind].lower()}.' for i, kind in enumerate(TITLES, 1)]
    when = ' for ' + month_label(request['period']) if request.get('period') else ''
    return Reply(f'Which report would you like{when}?\n\n' + '\n'.join(answers),
                 state=_context(request, key, 'kind'), title='Finance reports',
                 suggestions=list(TITLES.values()))


def _period(request, key):
    kind = request['kind']
    now = language.today_local()
    prompt = ('Which month should the five-month plan start in?' if kind == 'forecast'
              else 'Which period should I use? I can check this month so far, the last full month or an earlier month.')
    if request.get('invalid_date'):
        prompt = 'I need one valid calendar month or cutoff date. Try “November 2026” or “2026-11-20”.'
    suggestions = (['This month', 'Next month', 'Last month'] if kind == 'forecast'
                   else ['As of today', 'Last month', month_label(period_after(now, -2))])
    return Reply(prompt, state=_context(dict(request, period='', cutoff=''), key, 'period'),
                 title=TITLES[kind], suggestions=suggestions)


def _choose_workspace(conversation, request, previous, question, key):
    """Use a unique matching record, or the registered company home for a new company run."""
    q = text(question)
    explicit = re.search(
        r'\b(?:workspace|project named|(?:for|in|on|under|switch to|use) (?:the )?project)(?: named)?\s+'
        r'["“]?(.+?)["”]?(?:\s+(?:for|in|as of)\s+.*)?$', q)
    search = explicit[1] if explicit else ''
    if conversation.scope == 'project':
        target = _workspace(conversation, conversation.case_id)
        if search and search not in (text(target.title), text(workspace_name(target)), 'please', 'instead'):
            return Reply(f'This conversation is limited to {_label(target)}. Open the appropriate project or '
                         'use your department chat to choose another workspace.',
                         title='Check the workspace', status='No action taken')
        return target
    cases = _cases(conversation).order_by('title', 'pk')
    if previous.get('stage') == 'workspace':
        choices = previous.get('choices', [])
        selected = language.selection(q, len(choices))
        if selected is not None:
            return _workspace(conversation, choices[selected])
    switch = has(r'switch|different workspace|another workspace|change workspace|which workspace', q)
    if previous.get('stage') == 'workspace' and not search and not switch:
        search = re.sub(r'^(?:use|choose|pick)\s+(?:the )?', '', q)
    # Never silently substitute another case when a workspace was explicitly requested.
    if search and search not in ('please', 'instead'):
        filtered = cases.filter(Q(title__iexact=search) | Q(rfpcase__reference__iexact=search))
        matching = list(filtered[:2])
        if len(matching) == 1:
            return matching[0]
        cases = cases.filter(title__icontains=search)
    elif previous.get('case_id') and not switch and (
            references_books(question, previous) or not has('quickbooks|qbo|company home', q)):
        return _workspace(conversation, previous['case_id'])
    elif not switch:
        home_id = _home(conversation)
        if home_id and has('quickbooks|quick books|qbo|company home', q):
            return _workspace(conversation, home_id)
        month, kind = request['period'], request['kind']
        matching = cases.filter(
            Q(pk__in=ReportEdition.objects.filter(period=month, kind=kind).values('case_id')) |
            Q(pk__in=ReportPreparation.objects.filter(period=month, kind=kind).values('case_id')) |
            Q(pk__in=ReportInput.objects.filter(period=month, source__in=report_inputs.REQUIRED[kind]).values('case_id')))
        found = list(matching[:2])
        if len(found) == 1:
            return found[0]
        if found:
            cases = matching
        elif home_id:
            home = cases.filter(pk=home_id).first()
            if home:
                return home
    items = list(cases[:9])
    if not items and search:
        items = list(_cases(conversation).order_by('title', 'pk')[:9])
    elif len(items) == 1:
        return items[0]
    if not items:
        raise PermissionDenied
    shown = items[:8]
    choices = [str(c.pk) for c in shown]
    intro = ('I couldn’t match that workspace. ' if search else '') + 'Which Finance workspace should I use?'
    from apps.pmo.rfp_models import RFPCase
    bids = dict(RFPCase.objects.filter(case__in=shown).values_list('case_id', 'reference'))
    rows = [f'{i}. {_label(c)}' + (f' · {bids[c.pk]}' if bids.get(c.pk) else '')
            for i, c in enumerate(shown, 1)]
    note = '\n\nYou can also type a workspace name.' if len(items) > 8 else ''
    return Reply(intro + '\n\n' + '\n'.join(rows) + note, title=TITLES[request['kind']],
                 state=_context(request, key, 'workspace', choices=choices),
                 suggestions=[f'Workspace {i}' for i in range(1, min(4, len(shown)) + 1)])


def _editions(conversation, request, approved=False):
    newer = ReportEdition.objects.filter(case_id=OuterRef('case_id'), kind=OuterRef('kind'),
                                         period=OuterRef('period'), version__gt=OuterRef('version'))
    rows = ReportEdition.objects.filter(case__in=_cases(conversation))
    if not approved:
        rows = rows.filter(~Exists(newer))
    if request.get('period'):
        rows = rows.filter(period=request['period'])
    if request.get('kind'):
        rows = rows.filter(kind=request['kind'])
    if request.get('case_id'):
        rows = rows.filter(case_id=request['case_id'])
    if approved:
        rows = rows.filter(actions__action='approved')
    # The list needs labels and decision states only. Do not hydrate snapshots or decision notes.
    actions = Prefetch('actions', queryset=ReportAction.objects.only('edition_id', 'action'))
    return rows.annotate(protected=F('result__native')).defer('result').select_related('case').prefetch_related(
        actions).order_by('-period', '-pk')


def _visible(conversation, rows):
    from apps.finance.report_invoices import check_access
    for row in rows:
        try:
            check_access(conversation.actor, row.case, row.protected)
        except PermissionDenied:
            continue
        yield row


def _listing(conversation, request, question, key):
    approved = has('approved', text(question))
    saved = list(_visible(conversation, _editions(conversation, request, approved)[:7]))
    if not saved:
        if approved:
            return Reply('I found no matching approved versions in the Finance workspaces I can see. '
                         'Private previews and drafts do not count as approvals.',
                         state=_context(request, key, 'no_approval'), title='Approved reports',
                         suggestions=['Show my latest reports'])
        return Reply('I couldn’t find a matching saved report in your Finance workspaces. Which one should I check?',
                     state=_context(dict(request, action='generate'), key, 'kind'),
                     title='Finance reports', suggestions=list(TITLES.values()))
    options = []
    lines = ['Here are your latest saved versions. Choose a number to inspect the figures and the checks.']
    if approved:
        lines = ['These are approved versions by report month, including earlier editions. '
                 'Choose a number to retrieve the signed copy.']
    for i, row in enumerate(saved[:6], 1):
        status = reports.status(row)
        saved_as = SAVED[status] + (', provisional' if status == 'approved' and ReportAction.objects.filter(
            edition_id=row.pk, action='approved', payload__provisional=True).exists() else '')
        lines.append(f'{i}. {TITLES[row.kind]} · {month_label(row.period)} · {_label(row.case)} · v{row.version} · {saved_as}')
        options.append(dict(case_id=str(row.case_id), period=row.period, kind=row.kind, edition=row.pk, status=status))
    if len(saved) > 6:
        lines.append('I’m showing six. Ask for a specific month to narrow the list.')
    return Reply('\n'.join(lines), state=_context(dict(request, action='summary'), key, 'list', options=options, approved_only=approved),
                 title='Finance reports', suggestions=[f'Report {i}' for i in range(1, min(4, len(options)) + 1)])


def _view(conversation, state):
    def read():
        _workspace(conversation, state['case_id'])
        row = reports.source(conversation.actor, state['case_id'], state['edition'])
        if row.kind != state['kind'] or row.period != state['period']:
            raise PermissionDenied
        return row, reports.read(conversation.actor, row)
    return _cached(conversation, ('view', state['case_id'], state['kind'], state['period'], state['edition']), read)


def _anchor(state, view):
    return dict(state, edition=view['id'], version=view['version'], pin=view['pin'],
                status=view['state'], stale=view['stale'])


def _same(view, state):
    return (view['current'] and view['id'] == state.get('edition') and view['pin'] == state.get('pin')
            and view['state'] == state.get('status') and view['stale'] == state.get('stale'))


def current(conversation, state):
    """Recheck every protected scope, report edition, comparison, source pin and accounting grant."""
    try:
        if conversation.persona != 'chidi':
            return False
        if not _cached(conversation, 'access', lambda: _cases(conversation).filter(pk=conversation.case_id).exists()):
            return False
        choices = state.get('choices')
        if choices and _cases(conversation).filter(pk__in=choices).count() != len(choices):
            return False
        if state.get('options'):
            ids = [item['edition'] for item in state['options']]
            current_options = _editions(conversation, {}, state.get('approved_only', False)).filter(pk__in=ids)
            visible = {row.pk: (str(row.case_id), row.period, row.kind, reports.status(row))
                       for row in _visible(conversation, current_options)}
            if any(visible.get(o['edition']) != (o['case_id'], o['period'], o['kind'], o['status'])
                   for o in state['options']):
                return False
        if state.get('case_id'):
            case = _workspace(conversation, state['case_id'])
            if state.get('stage') == 'pack':
                return pack.current(conversation, case, state)
            if state.get('stage') == template_check.ACTION and not template_check.current(conversation, case, state):
                return False
            if state.get('stage') in (corrections.PROMPT, corrections.PENDING):
                return corrections.current(conversation, case, state)
            if state.get('stage') == history.ACTION:
                return history.current(conversation, case, state)
            if state.get('guide_pin'):
                check = dict(state, ledger_pin=state['guide_pin'])
                guide = ('guide', str(case.pk), state['guide_pin'])
                if not _cached(conversation, guide, lambda: ledger_review.current(conversation, case, check)):
                    return False
            if state.get('stage') == 'ledger':
                target = (str(case.pk), state.get('ledger_pin'), state.get('step') == 'saved',
                          state.get('batch'), state.get('reading'), state.get('grant'),
                          state.get('corrects'), state.get('version'))
                return _cached(conversation, ('ledger', target), lambda: ledger_review.current(conversation, case, state))
            if (state.get('stage') in ('coverage', 'workbook_offer')
                    or state.get('stage') == 'uploaded' and state.get('corrects')):
                if not uploads.current(conversation.actor, case, state):
                    return False
            if state.get('input_pin'):
                period, kind = state['period'], state['kind']
                def verify():
                    return generation.Run(case, period, kind, conversation.actor).pin
                if _cached(conversation, ('pin', str(case.pk), period, kind), verify) != state['input_pin']:
                    return False
            for target in (state, state.get('comparison', {})):
                if target.get('edition') and not _same(_view(conversation, target)[1], target):
                    return False
            if state.get('books') and not state.get('other_books') and not workbook.covers_cutoff(
                    state['kind'], state['period'], state.get('cutoff'), state['books']):
                return False
            for observation in (state.get('books'), state.get('other_books')):
                if not observation:
                    continue
                if not observation.get('pin'):
                    if any(observation.get(k) for k in ('available', 'figures', 'accounts', 'statements')):
                        return False
                    continue
                from .chat_books import evidence_current
                pin = observation['pin']
                if str(case.pk) != _home(conversation) or not _cached(
                        conversation, ('books', pin), lambda: evidence_current(conversation, pin)):
                    return False
        return True
    except (PermissionDenied, ValidationError, Http404, ValueError, KeyError):
        return False


def _reuse_books(previous, request, question):
    if (not previous.get('books') or not previous.get('case_id') or previous.get('other_books')
            or request.get('action') in ('generate', 'readiness')):
        return False
    return (all(previous.get(k, '') == request.get(k, '') for k in ('kind', 'period', 'cutoff')) and
            not has(r'refresh|recheck|again|reload|update|force (?:a )?live|workspace|project', text(question)))


def _books(conversation, state, previous, question, *, cache_only=False):
    if state['case_id'] != _home(conversation):
        return {}
    from .chat_books import can_read, evidence_current, report_evidence
    if not can_read(conversation):
        return {}
    if _reuse_books(previous, state, question) and previous['case_id'] == state['case_id']:
        evidence = previous['books']
        if evidence.get('pin') and evidence_current(conversation, evidence['pin']):
            return evidence
        if not any(evidence.get(k) for k in ('available', 'figures', 'accounts', 'statements')):
            return evidence
        return {'note': 'The QuickBooks connection changed. Ask me to refresh the inputs.', 'available': False}
    fresh = has(r'refresh|recheck|check (?:report inputs )?again|reload|force (?:a )?live', text(question))
    evidence = report_evidence(conversation, state['kind'], state['period'], cutoff=state.get('cutoff', ''),
                               fresh=fresh, cache_only=cache_only)
    if not evidence.get('pin') and any(evidence.get(k) for k in ('available', 'figures', 'accounts', 'statements')):
        return {'note': 'I couldn’t confirm the source of the QuickBooks figures.', 'available': False}
    return evidence


def _book_headlines(kind, evidence):
    if not evidence.get('available'):
        return []
    priority = {
        'accounts': ('Income', 'Net income', 'Closing cash', 'Operating expenses'),
        'units': ('Income', 'Cost of sales', 'Operating expenses', 'Net income'),
        'receivables': ('Receivables', 'Receivables · 91 and over', 'Receivables · Current'),
        'forecast': ('Closing cash', 'Receivables', 'Payables', 'Net change in cash'),
    }[kind]
    order = {label: index for index, label in enumerate(priority)}
    return sorted(workbook.observed(evidence), key=lambda f: order.get(f['label'], len(order)))


def _ready_metrics(run, evidence, *, interim):
    known = [] if interim else [
        (label, f) for label, f in workbook.headlines(run.kind, run.result['figures']) if f['amount'] is not None
    ]
    projected = _book_headlines(run.kind, evidence)
    metrics = [metric(label, report_answers.display(f['amount']), f"Finance · {f['source']}")
               for label, f in known[:2]]
    metrics.extend(metric(item['label'], analysis.number(item), 'QuickBooks · ' + item['source'])
                   for item in projected[:3 - len(metrics)])
    if not metrics:
        received = sum(item['status'] == 'received' for item in run.checklist())
        metrics.append(metric('Month-end inputs' if interim else 'Inputs complete', f'{received} of {len(run.batches)}',
                              'Whole-month coverage only' if interim else 'Selected reporting period'))
    return metrics


def _input_gap(run, item):
    if item['status'] == 'incomplete' and item['gaps']:
        return item['gaps'][0]
    return workbook.input_window(run, item)


def _readiness(conversation, case, request, key, run, *, evidence=None, preview=False, waiting=False, message=''):
    kind, month = run.kind, run.period
    evidence = evidence or {}
    questions = run.checklist()
    missing = [item for item in questions if item['status'] != 'received']
    cutoff = request.get('cutoff')
    interim = workbook.interim(kind, cutoff)
    differences = [] if interim else [c for c in run.result['checks']
                                      if c['difference'] is not None and not c['passed']]
    issues = bool(missing or differences or interim)
    state = _context(request, key, 'preview' if preview else 'gaps' if issues else 'ready',
                     input_pin=run.pin, as_of=timezone.localtime(timezone=language.ZONE).strftime('%Y-%m-%d %H:%M WAT'))
    # Reuse the typed checklist only while this exact input pin is current.
    # No file data, free text, item details or approval decisions enter model history.
    if not interim:
        state['readiness'] = dict(
            inputs=[[item['title'], item['status']] for item in questions],
            dependency=pack.dependency(run),
            unresolved_checks=len(differences),
        )
    if evidence:
        state['books'] = evidence
    metrics = _ready_metrics(run, evidence, interim=interim)
    focus = None if interim else next((f['key'] for _, f in workbook.headlines(kind, run.result['figures'])
                                       if f['amount'] is not None), None)
    if focus:
        state['figure'] = focus
    known = _book_headlines(kind, evidence)
    ledger = workbook.ledger_coverage(evidence) if kind == 'accounts' else ''
    schedules = workbook.statements(kind, evidence)
    observed = workbook.has_observations(evidence, schedules)
    data = bool(any(run.batches.values()) or observed)
    subject = TITLES[kind] + ' · ' + month_label(month)
    status = 'Inputs needed' if issues else 'Ready to prepare'
    links = []
    suggestions = []
    lines = [message] if message else []
    if preview:
        status = 'Incomplete draft' if data else 'Checklist only'
        if known:
            sources = len({f['source'] for f in known})
            coverage = f"{len(known)} reported {'figure' if len(known) == 1 else 'figures'}"
            records = f"{sources} QuickBooks {'report' if sources == 1 else 'reports'}"
            lines.append(f'I prepared a private Excel draft for {_label(case)} using {coverage} from {records}. '
                         'I kept the accounting checks separate and left unsupported template cells blank. '
                         'This draft hasn’t been submitted or approved.')
        elif data:
            lines.append(f'I prepared a private working copy for {_label(case)}. It’s incomplete and hasn’t been submitted or approved.')
        else:
            lines.append(f'I found no supported figures for {_label(case)}. I made an Excel checklist with the report layout and missing records.')
        links.append(_file(state, 'Download incomplete draft' if data else 'Download checklist'))
    else:
        count = len(questions) - len(missing)
        if observed and not count:
            lines.append(f'I can start the {month_label(month)} {TITLES[kind].lower()} for {_label(case)} '
                         f'with QuickBooks. The {len(questions)} Finance inputs still need confirmation.')
        else:
            lines.append(f'For {_label(case)}, {count} of {len(questions)} Finance inputs are complete for {month_label(month)}.')
    if interim:
        lines.append(f'You asked for figures through {date.fromisoformat(cutoff).strftime("%d %B %Y")}. '
                     'Only QuickBooks figures through that date can be shown. Month-end Finance amounts and '
                     'individual records are excluded. The input checklist covers the full month.')
    if not interim and any(run.batches.values()):
        received = [f"{r['title']} v{r['version']}" for r in questions if r['status'] == 'received']
        if received and missing:
            lines.append('Already in Finance · ' + ', '.join(received) + '.')
        figures = [m for m in metrics if m['detail'].startswith('Finance · ')]
        if figures:
            lines.append('Finance records show ' + ' and '.join(
                f"{m['label'].lower()} of {m['value']}" for m in figures) + '.')
    if evidence:
        if known:
            lines.append('QuickBooks shows ' + ' and '.join(
                f"{f['label'].lower()} of {analysis.number(f)}" for f in known[:2]) + '.')
        if evidence.get('note'):
            lines.append(evidence['note'])
        if schedules and preview:
            count = sum(len(rows) for _, _, rows in schedules)
            lines.append(f"The statement sheets show {count:,} QuickBooks {'line' if count == 1 else 'lines'} "
                         "with separate detail and group columns.")
        if ledger:
            lines.append(ledger + (' See the Ledger accounts sheet for debits and credits.' if preview else ''))
        insights = [x for x in evidence.get('insights', []) if 'left income blank' not in x.casefold()]
        if insights:
            lines.append(' '.join(insights[:2]))
        if evidence.get('gaps'):
            lines.append(' '.join(evidence['gaps'][:1 if preview and known else 3]))
    if missing:
        first = missing[0]
        if preview and known:
            lines.append(f"The Inputs and checks sheet lists {len(missing)} outstanding "
                         f"{'source' if len(missing) == 1 else 'sources'}. Start with {first['title'].lower()}. "
                         + workbook.NEXT[first['source']])
        else:
            lines.append('I still need these records\n' + '\n'.join(
                '• ' + row['title'] + ' — ' + (workbook.input_window(run, row) if interim else _input_gap(run, row))
                for row in missing))
            lines.append(workbook.NEXT[first['source']])
    if not interim and (dependency := state['readiness']['dependency']):
        lines.append(dependency + '.')
        if kind == 'forecast' and not run.debt:
            prior_month = month_label(period_after(run.start, -1))
            suggestions.append(f'Check report inputs for {prior_month} receivables')
    activity_prompt = ''
    if missing and kind in ('accounts', 'units'):
        from .chat_service_activity import preflight
        if not interim:
            guidance, activity_prompt = preflight(run, conversation.actor)
            if guidance:
                lines.append(guidance)
        candidates = uploads.sales_candidates(run, cutoff)
        if candidates:
            count = 'one checked fee' if len(candidates) == 1 else f'{len(candidates):,} checked fees'
            lines.append(f'I can start a sales input sheet from {count}. You choose which fees were earned and '
                         'provide the sales references and Finance classifications before uploading it.')
            activity_prompt = uploads.PREFILL
    if differences:
        lines.append('These checks don’t balance\n' + '\n'.join(
            f"• {item['label']} · {report_answers.display(item['difference'])}. {item['action']}"
            for item in differences[:3]))
    if waiting:
        lines.append('Finance preparation will resume automatically when updated records arrive.')
        status = 'Waiting for records'
    if issues and not preview:
        lines.append('Should I make an incomplete Excel draft with the available figures and mark the gaps?' if data
                     else 'I can prepare the Excel checklist now and leave unsupported figures blank.')
        suggestions.append(PREVIEW if data else 'Prepare the checklist anyway')
    if interim and month < language.today_local().strftime('%Y-%m'):
        suggestions.append('Check the full month')
    if activity_prompt:
        suggestions.append(activity_prompt)
    if (kind in template_check.KINDS and evidence.get('pin') and not interim and not waiting
            and request.get('action') != 'brief'):
        suggestions.append(template_check.OPEN)
    if (kind == 'receivables' and not interim and request.get('action') != 'brief'
            and ((conversation.scope == 'department') == (str(case.pk) == _home(conversation)))):
        from apps.finance import report_register
        if (revenue.finance_cases(conversation.actor, True).filter(pk=case.pk).exists()
                and report_register.issues(conversation.actor, case, month).exists()):
            lines.append('The PSL register has issued invoices for this period. Review the list before linking '
                         'individual invoices. Payment coverage is a separate check.')
            suggestions.append('Show the invoice register')
    ledger_prompt = ledger_review.preflight(conversation, case, run, cutoff)
    if ledger_prompt:
        suggestions.append(ledger_prompt)
    if evidence.get('available') and preview:
        suggestions.extend(['Explain the profit' if kind in ('accounts', 'units') else
                            'Explain the closing cash' if kind == 'forecast' else 'Explain the ageing',
                            'Compare with the previous month'])
    if ledger and preview:
        suggestions.append('Which accounts are missing numbers?' if any(not r[0] for r in evidence['accounts']['rows'])
                           else 'Explain the trial balance')
    if missing:
        if not preview and not waiting:
            suggestions.append(sources_guide.QUESTION)
        suggestions.append(f"Upload {missing[0]['title']}")
    if issues and not waiting and not interim:
        suggestions.append(WATCH)
    if missing:
        suggestions.extend([REFRESH, 'Upload a completed workbook'])
    elif not issues:
        suggestions.extend(['Generate it', REFRESH])
    elif preview:
        suggestions.append(REFRESH)
    if request.get('action') == 'brief' and not message:
        day = date.fromisoformat(cutoff).strftime('%d %B %Y') if interim else ''
        lines = [f'{_label(case)} · {subject} · Provisional',
                 analysis.briefing(run, evidence, known, missing, differences, day, request.get('concise', False))]
        if interim:
            metrics = [item for item in metrics if item['detail'].startswith('QuickBooks')]
        if not request.get('concise'):
            suggestions.insert(1, 'Give me the short version')
        subject = 'Finance briefing · ' + month_label(month)
    links.append(link('Check inputs', _url(state)))
    return Reply('\n\n'.join(lines), state=state, title=subject, status=status, metrics=metrics,
                 links=links, sources=[_source(state)], suggestions=suggestions[:4],
                 upload_case_id=state['case_id'])


def _progress(case, request, key, progress):
    stage = progress['state']
    state = _context(request, key, 'watch', revision=progress['revision'])
    live = stage in ('queued', 'running')
    message = progress['message']
    if live:
        status = 'Preparing' if stage == 'running' else 'Queued'
        message = ('I’ve asked Finance to check source coverage and reconcile the figures for ' + _label(case) +
                   '. I’ll show the result here as soon as it’s ready.')
    else:
        status = 'Needs attention' if stage == 'failed' else SAVED.get(stage, 'Waiting for records')
    pressed = progress.get('pressed')
    if pressed:
        message += ' ' + PRESS_AGAIN
    return Reply(message, state=state, title=f"{TITLES[state['kind']]} · {month_label(state['period'])}",
                 status=status, links=[link('Open the monthly page', _month_url(state)) if pressed else
                                       link('View preparation', _url(state) + '&prepare=1')],
                 suggestions=['Check report status'] if live or pressed else ['Retry preparation', REFRESH],
                 sources=[_source(state)], refresh=live, upload_case_id=state['case_id'] if live else '')


def _progress_reply(conversation, case, request, key, progress, *, refreshing=False):
    if progress['edition']:
        row = reports.source(conversation.actor, case.pk, progress['edition'])
        if (row.kind, row.period) != (request['kind'], request['period']):
            raise PermissionDenied
        answer = _edition(case, request, key, reports.read(conversation.actor, row), refreshing=refreshing)
        if progress.get('pressed'):   # why the press made no newer version, and no retry that is not the press
            answer.answer = f"{progress['message']} {PRESS_AGAIN}\n\n{answer.answer}"
            answer.suggestions = [s for s in answer.suggestions if s not in ('Retry preparation', REFRESH)]
        return answer
    if progress['state'] == 'waiting':
        run = generation.Run(case, request['period'], request['kind'], conversation.actor).calculate()
        return _readiness(conversation, case, request, key, run, waiting=True)
    return _progress(case, request, key, progress)


def refresh(conversation, state):
    """No provider work or writes while polling. Follow the original workspace, kind and period."""
    if state.get('stage') == corrections.PENDING and current(conversation, state):
        case = _workspace(conversation, state['case_id'])
        return corrections.refresh(conversation, case, state)
    if state.get('stage') != 'watch' or not current(conversation, state):
        return None
    case = _workspace(conversation, state['case_id'])
    progress = preparation.check(conversation.actor, case.pk, state['period'], state['kind'])
    if progress['state'] == 'idle' or progress['revision'] < state['revision']:
        return None
    return _progress_reply(conversation, case, state, state['key'], progress, refreshing=True)


def _focused(view, question, previous):
    q = text(question)
    figures = view['figures']
    if has(r'where (?:is |did )?(?:this|that|it)|(?:that|this) (?:figure|number|amount)|break it down', q):
        prior = next((f for f in figures if f['key'] == previous.get('figure')), None)
        if prior:
            return prior
    if view['kind'] == 'accounts':
        # Match the specific requested line before a generic token such as "revenue" or "tax".
        for pattern, key in [('verification|kyc', 'driver3'), ('after tax', 'after_tax'),
                             ('before tax', 'profit'), ('closing cash', 'cash45'), ('opening cash', 'cash44')]:
            if has(pattern, q):
                if key in ('profit', 'after_tax') and has('year.to.date|ytd', q):
                    key = 'ytd_' + key
                return next((f for f in figures if f['key'] == key), None)
    tokens = set(re.findall(r'\b[a-z][\w]*\b', q))
    for f in figures:
        if f['source'].casefold() in q or f['key'].casefold() in tokens:
            if f['key'] == 'profit' and has('after tax', q):
                continue
            if has(r'year.to.date|ytd', q) and not f['key'].startswith('ytd_'):
                continue
            return f
    mappings = {
        'accounts': [('after tax', 'after_tax'), ('revenue|sales', 'revenue'), ('profit', 'profit'),
                     ('staff costs?|payroll', 'staff'), ('verification|kyc', 'driver3'),
                     ('direct costs?', 'direct_cost'), ('depreciation', 'depreciation'),
                     ('overheads?', 'overhead'), ('expenses?', 'expenses')],
        'receivables': [('ledger', 'ledger'), ('customer debt|outstanding', 'outstanding')],
        'units': [('baas', 'E12'), ('it services', 'J12'), ('saas', 'O12'), ('bank', 'T12'), ('profit', 'X14')],
        'forecast': [('opening cash', 'B34'), ('closing cash', 'B35'), ('inflow', 'B15'), ('outflow', 'B33')],
    }
    for pattern, figure in mappings[view['kind']]:
        if has(pattern, q):
            if view['kind'] == 'accounts' and has(r'year.to.date|ytd', q):
                figure = 'ytd_' + figure
            if view['kind'] == 'units' and has('revenue|sales', q):
                figure = figure[0] + '4'
            return next((f for f in figures if f['key'] == figure), None)


def _findings(view, *, already_shown=''):
    comparison = report_answers.movement_note(view)
    failed = [c for c in view['checks'] if not c['passed']]
    missing = [f for f in view['figures'] if f['gap'] and (not f['support'] or f['amount'] is None)]
    absent = _not_in(view) if view.get('not_in') else ''
    if not failed and not missing and not absent:
        if comparison:
            if comparison in already_shown:
                return ''
            return 'The balance checks agree. Verify the bill references separately.\n' + comparison
        count = len(view['checks'])
        return f'All {count} checks passed on this version.' if count else 'There are no outstanding checks on this version.'
    issues = [comparison] if comparison and comparison not in already_shown else []
    if absent and 'Missing inputs:' not in already_shown:
        issues.append('Missing inputs: ' + absent + '.')
    if failed:
        issues.append(f"{len(failed)} of {len(view['checks'])} checks still need attention.")
        for check in failed[:2]:
            delta = ('I need both amounts.' if check['difference'] is None
                     else 'Difference ' + report_answers.display(check['difference']) + '.')
            issues.append(f"• {check['label']} · {delta} {check['action']}")
    if missing:
        issues.append(f"{len(missing)} figure{'s need' if len(missing) != 1 else ' needs'} support. "
                      f"{missing[0]['label']} · {missing[0]['gap']}")
    return '\n'.join(issues)


def _not_in(view):
    return '; '.join(f"{item['what']} ({item['who']} supplies it)" for item in view['not_in'])


def _edition(case, request, key, view, question='', previous=None, *, refreshing=False, message=''):
    kind = view['kind']
    state = _anchor(_context(request, key, 'edition'), view)
    title = f"{TITLES[kind]} · {month_label(view['period'])}"
    status = SAVED[view['state']] + (', provisional' if view.get('provisional') else '')
    if not view['current']:
        return Reply('A newer version is available. Ask for the latest figures before taking action.',
                     title=title, status='Superseded', suggestions=['Show my latest reports'])
    lines = [message] if message else []
    lines.append(f"{_label(case)} · {title} · v{view['version']} · {status}")
    suggest, links, metrics = [], [], []
    if view['stale']:
        lines.append(view['behind'] + ' I’ve withheld its figures.' if view.get('behind') else
                     'The records changed after this version was prepared. I’ve withheld its figures. '
                     'Check the latest inputs before using it.')
        status = 'Sources changed'
        if history.offered(view):
            lines.append('You can request the historical workbook Finance approved at the time.')
            suggest.append(f"Download signed copy v{view['version']}")
        if 'returned' in view['allowed']:
            suggest.append(DECISIONS['returned'])
        suggest.append(REFRESH)
    else:
        figures = workbook.headlines(kind, view['figures'])
        displayed = [(label, f) for label, f in figures if f['amount'] is not None]
        metrics = [metric(label, report_answers.display(f['amount']), f['source']) for label, f in displayed[:3]]
        if request.get('action') == 'explain' and question:
            focus = _focused(view, question, previous or {})
            if focus:
                state['figure'] = focus['key']
                metrics = [metric(focus['label'], report_answers.display(focus['amount']), focus['source'])]
            explanation = report_answers.reply(view, question, state.get('figure', ''))
            lines.append(explanation.partition('\n')[2] or explanation)
            if focus and focus['gap'] and focus['amount'] is not None and 'support' in view['allowed']:
                suggest.append(DECISIONS['support'])
        elif displayed:
            lines.append('\n'.join(f"{label} · {report_answers.display(f['amount'])} · {f['source']}"
                                   + (f" · {f['note']}" if f.get('note') else '') for label, f in displayed))
            state['figure'] = displayed[0][1]['key']
        else:
            lines.append('I couldn’t establish the headline figures from this version.')
        findings = _findings(view, already_shown='\n'.join(lines))
        if findings:
            lines.append(findings)
        if view['state'] == 'returned':
            decision = next((h for h in reversed(view['history']) if h['action'] == 'returned'), None)
            if decision:
                lines.append('Returned for changes · ' + decision['note'])
            suggest.append('Retry preparation')
        if view.get('provisional'):
            lines.append('Finance approved this version as provisional. Not in it: ' + _not_in(view)
                         + '. The download is that private copy.')
        elif view['state'] == 'approved':
            lines.append('The download is the private copy Finance approved.')
        else:
            lines.append('The download is a working copy. Approval is still outstanding.')
        label = 'Download approved Excel' if view['state'] == 'approved' else 'Download working copy'
        if refreshing:
            url = f"/api/v1/finance/reports/{case.pk}/edition/{view['id']}/file"
            links.append(link(label, url, True))
        else:
            links.append(_file(state, label))
        if view['pending'] or any(not check['passed'] for check in view['checks']):
            suggest.append('Which figures need support?')
        for action in ('approved', 'returned', 'submitted'):
            if action in view['allowed']:
                suggest.append(DECISIONS[action])
        suggest.extend(['Compare with the previous month', 'Explain this figure'])
    if view['state'] == 'approved':
        suggest.extend([corrections.RECHECK, corrections.DRAFT])
    links.append(link('View report', _url(state, view['id'])))
    return Reply('\n\n'.join(lines), state=state, title=title, status=status, metrics=metrics,
                 links=links, sources=[_source(state, view['id'])], suggestions=list(dict.fromkeys(suggest))[:4],
                 upload_case_id=state['case_id'] if view['state'] != 'submitted' else '')


def _compare(conversation, case, request, key, view):
    month = request['period']
    other = request.get('other') or period_after(period_start(month), -1)
    if other == month:
        other = period_after(period_start(month), -1)
    state = _anchor(_context(request, key, 'edition'), view)
    row = reports.active(case, other).get(request['kind'])
    if not row:
        return Reply(f"I found {TITLES[request['kind']].lower()} for {month_label(month)}, "
                     f'but no matching report in {_label(case)} for {month_label(other)}. '
                     'I can check the inputs for that month.',
                     state=state, title='Compare reports', status='One period missing',
                     sources=[_source(state, view['id'])], suggestions=[f'Check inputs for {month_label(other)}'])
    compare = reports.read(conversation.actor, row)
    state['comparison'] = _anchor(dict(case_id=str(case.pk), period=other, kind=request['kind']), compare)
    if view['stale'] or compare['stale']:
        return Reply('The records behind one of these versions changed. I need current versions before comparing them.',
                     state=state, title='Compare reports', status='Sources changed', suggestions=[REFRESH])
    earlier, later = sorted((view, compare), key=lambda v: v['period'])
    first = {f['key']: f for f in earlier['figures']}
    lines = [f"{_label(case)} · {TITLES[request['kind']]}\n"
             f"{month_label(earlier['period'])} (v{earlier['version']}, {earlier['state']}) to "
             f"{month_label(later['period'])} (v{later['version']}, {later['state']})"]
    for edition in (earlier, later):
        month_name = month_label(edition['period'])
        if edition.get('not_in'):
            lines.append(f"{month_name} · Not in yet: {_not_in(edition)}.")
        for label, figure in workbook.headlines(request['kind'], edition['figures']):
            if figure.get('note'):
                lines.append(f"{month_name} · {label} · {figure['note']}")
    metrics = []
    for label, figure in workbook.headlines(request['kind'], later['figures']):
        old, new = workbook.amount(first.get(figure['key'], {})), workbook.amount(figure)
        if old is None or new is None:
            lines.append(f'{label} · I’m missing one or both figures.')
            continue
        change = new - old
        direction = 'up ' if change > 0 else 'down '
        trend = direction + report_answers.display(abs(change)) if change else 'unchanged'
        lines.append(f"{label} · {report_answers.display(old)} → {report_answers.display(new)} · {trend}")
        metrics.append(metric(label, trend.capitalize(), f"{first[figure['key']]['source']} → {figure['source']}"))
    if request['kind'] == 'forecast':
        lines.append('Each forecast covers five months from its own start. These are changes between plans.')
    state['stage'] = 'comparison'
    sources = [_source(target, target['edition']) for target in (state, state['comparison'])]
    return Reply('\n'.join(lines), state=state, title='Month comparison', status='Saved reports', metrics=metrics[:3],
                 sources=sources, links=[_file(state, 'Download comparison'),
                                         *[link(item['label'], item['url']) for item in sources]],
                 suggestions=['Explain this figure', 'Show my latest reports'])


def _control_comparison(conversation, case, request, previous, question, key):
    """Use like-for-like company controls when one or both monthly Finance editions are missing."""
    if str(case.pk) != _home(conversation):
        return None
    month = request['period']
    other = request.get('other') or period_after(period_start(month), -1)
    if other == month:
        other = period_after(period_start(month), -1)
    cutoff = request.get('cutoff', '')
    today = language.today_local()
    if max(month, other) > today.strftime('%Y-%m') or min(month, other) < '2000-01':
        return None
    other_cutoff = request.get('other_cutoff', '')
    if request['kind'] != 'forecast':
        # Compare like date ranges. When only one cutoff is given, align the other month to it.
        explicit = [date.fromisoformat(s) for s in (cutoff, other_cutoff) if s]
        days = {d.day for d in explicit if workbook.interim(request['kind'], d.isoformat())}
        if len(days) > 1 or (days and len(explicit) == 2 and explicit[0].day != explicit[1].day):
            return None
        day = next(iter(days), None)
        if today.strftime('%Y-%m') in (month, other) and day is None and today.day < calendar.monthrange(today.year, today.month)[1]:
            day = today.day
        if day is not None:
            if any(day > calendar.monthrange(period_start(p).year, period_start(p).month)[1] for p in (month, other)):
                return None
            cutoff, other_cutoff = (f'{p}-{day:02}' for p in (month, other))
    first = _books(conversation, dict(request, cutoff=cutoff), previous, question)
    if not first.get('available') or not workbook.covers_cutoff(request['kind'], month, cutoff, first):
        return None
    second = _books(conversation, dict(request, period=other, cutoff=other_cutoff), previous, question)
    if (not second.get('available') or second.get('pin') != first['pin']
            or not workbook.covers_cutoff(request['kind'], other, other_cutoff, second)):
        return None
    earlier, later = sorted((first, second), key=lambda x: x['end'])
    pairs = analysis.movements(earlier, later)
    if not any(pair[3] is not None for pair in pairs):
        return None
    # Comparisons need only matching aggregate measures, not a second copy of each account.
    def summary(evidence):
        return {k: v for k, v in evidence.items() if k not in ('accounts', 'statements')}
    state = _context(request, key, 'comparison', books=summary(earlier), other_books=summary(later))
    lines = ['I matched the QuickBooks observations for these dates by measure, currency and accounting basis.',
             earlier['note'], later['note']]
    metrics = []
    for item, before, after, difference in pairs[:5]:
        trend = analysis.change_text(item, before, after, difference)
        a = 'Unknown' if before is None else analysis.number(item, before)
        b = 'Unknown' if after is None else analysis.number(item, after)
        lines.append(f"• {item['label']} · {a} → {b} · {trend}")
        metrics.append(metric(item['label'], trend, item['source']))
    lines.append(analysis.LIMITS[request['kind']])
    file = _file(state, 'Download comparison')
    evidence = {'label': 'QuickBooks · Dated comparison', 'url': file['url'],
                'record': {'field': 'qbo_report_comparison', 'pk': str(key)}}
    return Reply('\n'.join(lines), state=state, title='QuickBooks comparison', status='Unapproved observations',
                 metrics=metrics[:3], links=[file], sources=[evidence], suggestions=[REFRESH, 'Show my latest reports'])


def _comparison_file(conversation, case, state):
    if state.get('books'):
        early, late = state['books'], state['other_books']
        rows = [(item['label'], before, after, difference, item['currency'],
                 ' · '.join(filter(None, (item['source'], item.get('basis')))))
                for item, before, after, difference in analysis.movements(early, late)]
        labels = [f"{item['start']} – {item['end']}" for item in (early, late)]
        basis = f"QuickBooks · {early['as_of']} / {late['as_of']}"
        suffix = early['end'] + '-' + late['end']
    else:
        views = [_view(conversation, s)[1] for s in (state, state['comparison'])]
        early, late = sorted(views, key=lambda v: v['period'])
        prior = {f['key']: f for f in early['figures']}
        rows = []
        for label, figure in workbook.headlines(state['kind'], late['figures']):
            left = prior.get(figure['key'], {})
            before, after = workbook.amount(left), workbook.amount(figure)
            delta = after - before if before is not None and after is not None else None
            rows.append((label, before, after, delta, 'NGN', f"{left.get('source', 'Unknown')} → {figure['source']}"))
        labels = [f"{v['period']} · v{v['version']} · {v['state']}" for v in (early, late)]
        basis = 'Saved Finance reports'
        suffix = early['period'] + '-' + late['period']
    name = f"{state['kind']}-comparison-{suffix}.xlsx"
    return name, workbook.comparison(case, state['kind'], *labels, rows, basis)


def _changed():
    return Reply('The report or its supporting records changed. I did not make a decision. '
                 'Ask for the current version and review it before continuing.',
                 title='Review paused', status='Sources changed', suggestions=['Show my latest reports'])


def _review_info(view):
    """Answer permission and status questions without collecting a note or initiating a decision."""
    if view['state'] == 'approved':
        return ('Finance has already approved this version as provisional. Not in it: ' + _not_in(view) + '.'
                if view.get('provisional') else 'Finance has already approved this version.')
    allowed = set(view['allowed'])
    if 'approved' in allowed:
        return ('You can approve this version or return it for changes. I’ll ask for your reason and '
                'show the exact version for confirmation before recording a decision.')
    if 'submitted' in allowed:
        return ('You can submit this draft for Finance Lead review. Approval is a separate step once the '
                'supporting evidence and checks are complete.')
    if 'returned' in allowed:
        return ('You can return this submission for changes. Approval requires a current Finance Lead, '
                'complete evidence and passing checks on the submitted version.')
    if view['state'] == 'returned':
        return 'This version was returned. Correct the source and prepare a new version before submitting it.'
    return 'Your current access and this report’s status do not allow a review decision.'


def _review(conversation, case, request, previous, key, question, view):
    """Require an exact, version-bound second turn for each human decision, including self-review."""
    step = request['action']
    continuation = step in ('confirm', 'confirm_prompt', 'note')
    action = previous.get('review') if continuation else step
    if continuation and not _same(view, previous):
        return _changed()
    if not continuation and previous.get('edition') and not _same(view, previous) and previous.get('case_id') == str(case.pk):
        return _changed()
    if action not in view['allowed']:
        reason = ('Submit the current version for review first.' if action == 'approved' and view['state'] == 'draft'
                  else 'The current report controls or your Finance role don’t permit this action.')
        return _edition(case, request, key, view, message=reason)
    state = _anchor(_context(request, key, 'note', review=action), view)
    if action == 'support':
        figure = previous.get('figure')
        row = next((f for f in view['figures'] if f['key'] == figure and f['gap'] and f['amount'] is not None), None)
        if not row:
            return _edition(case, request, key, view, message='Ask about the exact existing figure first. '
                            'Supply a corrected input for a missing amount.')
        state['figure'] = figure
    if step == 'confirm':
        note = previous.get('note', '')
        if not note or not language.confirmed(text(question), action) or previous.get('stage') != 'confirm':
            return _changed()
        body = dict(action=action, note=note, pin=previous['pin'])
        if action == 'support':
            body['key'] = previous['figure']
        if action == 'approved':
            from .chat_operations import EXTERNAL_RESERVATION, begin_effect
            begin_effect(EXTERNAL_RESERVATION, case.pk)
        result = reports.act(conversation.actor, case.pk, previous['edition'], body)
        message = {'submitted': 'I’ve submitted this version for Finance Lead review.',
                   'approved': 'Your approval is recorded. I verified the private Excel copy.',
                   'returned': 'I returned this version with your note.',
                   'support': 'Your supporting reference is attached to the selected figure.'}[action]
        return _edition(case, dict(request, action='summary'), key, result, message=message)
    if step == 'note':
        note = question.strip()
    elif step == 'confirm_prompt':
        note = previous['note']
    else:
        supplied = re.search(r'\b(?:because|reason|note|with evidence|with reference)\b[\s:,-]+(.+)$', question, re.I)
        note = supplied[1].strip() if supplied else ''
    title = f"{TITLES[view['kind']]} · {month_label(view['period'])} · v{view['version']}"
    target = _label(case) + ' · ' + title
    if action == 'support':
        target += f"\n{row['label']} · {report_answers.display(row['amount'])} · {row['source']}"
    links = [link('Review this version', _url(state, view['id']))]
    sources = [_source(state, view['id'])]
    if not note or len(note) > 800 or text(note) in ('yes', 'confirm', 'ok', 'go ahead', 'no', 'sure', 'approve'):
        prompt = ('Which supporting record should I attach?' if action == 'support'
                  else 'What reason should I record? Give me a short note of up to 800 characters.')
        return Reply(f'{target}\n\n{DECISIONS[action]} · {prompt}\nI’ll show you the exact request before recording it.',
                     state=state, title=DECISIONS[action], status='Note needed', links=links,
                     sources=sources, suggestions=['Cancel'])
    state.update(stage='confirm', note=note)
    as_provisional = action == 'approved' and view.get('approve_as') == 'provisional'
    heading = 'Approve as provisional' if as_provisional else DECISIONS[action]
    metrics = [metric(label, report_answers.display(f['amount']), f['source'])
               for label, f in workbook.headlines(view['kind'], view['figures'])
               if f['amount'] is not None and not view['stale']][:3]
    phrase = language.CONFIRM[action]
    extra = '\nApproval will also save and verify a private Excel copy.' if action == 'approved' else ''
    if as_provisional:
        extra += '\nThis approves it as provisional. Not in yet: ' + _not_in(view) + '.'
    return Reply(f'{target}\n\n{_findings(view)}\n\nYour note · {note}{extra}\n\n'
                 f'Reply “{phrase}” to record this decision, or “Cancel” to leave the report unchanged.',
                 state=state, title=heading, status='Your confirmation', links=links,
                 sources=sources, metrics=metrics, suggestions=[phrase, 'Cancel'])


def _upload(conversation, previous, question, key):
    if not all(previous.get(field) for field in ('kind', 'period', 'case_id')):
        return Reply('Choose the report, month and Finance workspace first, then attach the records here.',
                     title='Finance extracts', suggestions=['Generate a report'])
    case = _workspace(conversation, previous['case_id'])
    state = _context(previous, key, 'upload')
    try:
        result = uploads.receive(conversation.actor, case, state, previous, question)
        if isinstance(result, ReportEdition):
            info = reports.read(conversation.actor, result)
            message = ('I saved the workbook as a Finance draft.' if previous.get('stage') == 'workbook_offer'
                       else 'This file already matches the saved version.')
            return _edition(case, dict(state, action='summary'), key, info, message=message)
        return result
    except (ValidationError, OSError) as exc:
        message = exc.messages[0] if isinstance(exc, ValidationError) else 'I couldn’t verify the private file.'
        return Reply(f'{message}\n\nNo report input was replaced. Check the file and attach it again.',
                     state=_context(previous, key, 'upload'), title='Check the extract',
                     status='Needs attention', upload_case_id=str(case.pk), suggestions=[REFRESH, 'Cancel'])


def cached_reply(conversation, question, previous, key):
    """Reuse an unexpired reading for the same report, period and authorised workspace."""
    if (previous.get('attachments') or previous.get('stage') not in (template_check.ACTION, 'pack') and not (
            previous.get('stage') in ('preview', 'gaps', 'ready') and
            (template_check.matches(question, previous) or previous.get('books') and
             language.intent(question, previous)['action'] == 'readiness'))):
        return None
    from apps.finance.book_observations import ReadRequired
    try:
        return handle(conversation, question, previous, key, cache_only=True)
    except ReadRequired:
        # Keep the saved turn queued. The worker rechecks the source and caller before reading Intuit.
        return None


def handle(conversation, question, previous, key, *, hint=None, cache_only=False):
    """Handle one authenticated message, with compact, server-owned context for the next question."""
    previous = previous or {}
    if conversation.persona != 'chidi' or not (matches(conversation, question, previous) or hint):
        return None
    actor = conversation.actor
    if not _cases(conversation).filter(pk=conversation.case_id).exists():
        raise PermissionDenied
    if not hint and not previous.get('attachments') and pack.matches(question, previous):
        return None if cache_only else pack.handle(conversation, question, previous, key)
    if previous.get('stage') == corrections.PENDING and text(question) in (
            'check report status', 'status', 'check status', 'any update', 'is it ready'):
        if not current(conversation, previous):
            return _changed()
        case = _workspace(conversation, previous['case_id'])
        return corrections.refresh(conversation, case, dict(previous, key=str(key)), polling=False)
    if previous.get('stage') in ('watch', corrections.PENDING):
        # The read-only polling endpoint shows the result without rewriting the original turn.
        updated = refresh(conversation, previous)
        if updated and not updated.refresh:
            previous = dict(updated.state, **({'attachments': previous['attachments']}
                                             if previous.get('attachments') else {}))
    q = text(question)
    request = language.intent(question, previous, hint)
    action = request['action']
    if action == 'cancel':
        return Reply('I’ve left the report unchanged. Any preparation already running will continue.',
                     state={'stage': 'cancelled'}, title='Request dismissed', suggestions=['Generate a report'])
    if previous.get('attachments'):
        return _upload(conversation, previous, question, key)
    if not hint and (focus := template_check.follow_up(question, previous)):
        # Opening the snapshot rechecks the company, consent, layout, sources
        # and invoice access. Do not perform the identical read twice here.
        try:
            return template_check.detail(conversation, _workspace(conversation, previous['case_id']), previous, key, focus)
        except (PermissionDenied, ValidationError, Http404, ValueError, KeyError):
            return _changed()
    if sources_guide.matches(question, previous):
        return sources_guide.guide(conversation, previous, key)
    match = template_check.matches(question, previous) and not hint
    change = corrections.command(question, previous) if not hint else ''
    ledger_command = ledger_review.matches(question, previous)
    if match:
        request = template_check.request_for(question, previous)
        action = template_check.ACTION
    elif change:
        if previous.get('stage') == corrections.PROMPT and has('confirm|proceed|yes|go ahead|do it|ok|okay', q):
            request = _context(previous, key)
        request['action'] = action = change
    elif ledger_command:
        scope = {k: previous[k] for k in ('case_id', 'period', 'kind', 'cutoff', 'day_explicit') if previous.get(k)}
        request = language.intent(question, scope) if ledger_review.START.match(q) else scope
        request['action'] = action = ledger_review.command(question)
    elif history.matches(question, previous):
        scope = {k: previous[k] for k in ('case_id', 'period', 'kind', 'cutoff', 'day_explicit') if previous.get(k)}
        request = language.intent(question, scope)
        request['action'] = action = history.ACTION
    if cache_only:
        if previous.get('stage') == 'pack':
            # Use only a selected pack member. Scope is checked again after workspace selection.
            if action not in ('preview', 'readiness') or not any(
                    row['kind'] == request.get('kind') and row['period'] == request.get('period')
                    for row in previous.get('pack_rows', ())):
                return None
        elif action not in ('preview', 'readiness', template_check.ACTION) or not all(
                request.get(field, '') == previous.get(field, '') for field in ('kind', 'period', 'cutoff')):
            return None
        if has(r'workspace|project|switch|refresh|recheck|again|reload|update|live', q):
            return None
    if action == history.ACTION:
        try:
            request['signed_version'] = history.version(question, previous, request)
        except ValidationError as exc:
            return Reply(exc.messages[0], title='Choose a signed copy', status='Version needed',
                         state=_context(dict(request, action='summary'), key, 'ready'),
                         suggestions=['Show my latest reports'])
    if previous.get('stage') == history.ACTION and action in (*DECISIONS, 'note', 'confirm', 'confirm_prompt'):
        return Reply('A signed copy is read-only. Open the current report before taking a review decision.',
                     title='Historical signed copy', status='No decision taken', suggestions=['Show my latest reports'])
    ledger_action = action in ('ledger_review', 'ledger_refresh')
    if ledger_action and not ledger_review.available():
        return ledger_review.unavailable()
    if action == 'ledger':
        if not current(conversation, previous):
            return _changed()
        result = analysis.ledger_answer(previous['books'], question)
        if result is None:
            return _changed()
        answer, metrics = result
        state = dict(previous, key=str(key))
        preview = state['stage'] == 'preview'
        file = _file(state, 'Download incomplete draft')
        source = {'label': 'QuickBooks · Trial balance', 'url': file['url'],
                  'record': {'field': 'qbo_report_accounts', 'pk': str(key)}}
        prompts = ['Explain the trial balance', 'Which accounts are missing numbers?', 'Show the ledger accounts']
        suggestions = ['Download the draft' if preview else PREVIEW,
                       *(p for p in prompts if text(p) != q), REFRESH]
        return Reply(answer, title='Trial balance · ' + month_label(state['period']), status='QuickBooks observation',
                     state=state, metrics=metrics, links=[file] if preview else [], sources=[source] if preview else [],
                     suggestions=suggestions[:4], upload_case_id=state['case_id'])
    if (action == 'download' and previous.get('stage') == 'comparison' and not request.get('time_explicit')
            and request.get('kind') == previous.get('kind')):
        if not current(conversation, previous):
            return _changed()
        state = dict(previous, key=str(key))
        return Reply('Here is the Excel comparison with the source, dates and change for each figure.',
                     title=TITLES[state['kind']], status='Comparison', state=state,
                     links=[_file(state, 'Download comparison')], suggestions=[REFRESH, 'Show my latest reports'])
    if action in ('confirm', 'note', 'confirm_prompt'):
        request = dict(previous, action=action)
    if previous.get('stage') == 'list':
        options = previous['options']
        index = language.selection(q, len(options))
        if index is not None:
            chosen = options[index]
            if previous.get('approved_only'):
                case = _workspace(conversation, chosen['case_id'])
                row = reports.source(conversation.actor, case.pk, chosen['edition'])
                return history.handle(conversation, case, dict(chosen, signed_version=row.version), key)
            row, view = _view(conversation, chosen)
            if not view['current'] or view['state'] != chosen['status']:
                return _changed()
            return _edition(row.case, dict(chosen, action='summary'), key, view)
    if action == 'list':
        return _listing(conversation, request, question, key)
    if not request.get('kind'):
        return _choice(request, key)
    if request.get('invalid_date'):
        return _period(request, key)
    kind = request['kind']
    if not request.get('period'):
        if request.get('latest') or (action in ('summary', 'download', 'explain', 'status', 'compare')
                                     and has(r'show|open|read|fetch|download|compare|latest|summari[sz]e', q)):
            latest = next(_visible(conversation, _editions(conversation, request, approved=has('approved', q))[:7]), None)
            if latest:
                request['period'] = latest.period
        if not request.get('period'):
            return _period(request, key)
    period = request['period']
    today = language.today_local()
    if kind != 'forecast' and (period > today.strftime('%Y-%m') or request.get('cutoff', '') > today.isoformat()):
        return _period(dict(request, invalid_date=True), key)
    if (match and conversation.scope == 'department' and previous.get('stage') != 'workspace'
            and not has('workspace|project|switch', q) and (previous.get('case_id') or _home(conversation))):
        target = _workspace(conversation, previous.get('case_id') or _home(conversation))
    elif ledger_action and previous.get('stage') == 'ledger' and not ledger_review.START.match(q):
        # Never interpret account numbers or text in a review note as navigation.
        target = _workspace(conversation, previous['case_id'])
    elif (ledger_action and conversation.scope == 'department' and previous.get('stage') != 'workspace'
          and not has(r'workspace|project|switch', q) and (previous.get('case_id') or _home(conversation))):
        target = _workspace(conversation, previous.get('case_id') or _home(conversation))
    else:
        target = _choose_workspace(conversation, request, previous, question, key)
    if isinstance(target, Reply):
        return target
    case = target
    request['case_id'] = str(case.pk)
    if cache_only and previous.get('case_id') != request['case_id']:
        return None
    if match:
        return template_check.handle(conversation, case, request, question, key, cache_only=cache_only)
    if change:
        return corrections.handle(conversation, case, request, previous, question, key)
    if action == history.ACTION:
        if request.get('day_explicit') and workbook.interim(kind, request.get('cutoff')):
            return Reply('Signed copies cover a full calendar month. Choose the month of the original approval.',
                         title=TITLES[kind], status='Month needed',
                         state=_context(dict(request, period='', cutoff='', day_explicit=False), key, 'period'),
                         suggestions=[month_label(period), 'Show my latest reports'])
        return history.handle(conversation, case, request, key)
    if ledger_action:
        return ledger_review.handle(conversation, case, request, question, previous, key)
    if _file_prompt(question, previous, action):
        state = _context(request, key)
        if (previous.get('stage') == 'upload' and previous.get('kind') == kind
                and has(r'codes?|examples?|columns?|format|template|allowed values', q)):
            state['selected_source'] = previous.get('selected_source', '')
        if kind in ('accounts', 'units') and uploads.wants_prefill(question):
            offer = uploads.prefill(state, actor, case)
        else:
            offer = uploads.ask(state, question)
        if offer.state.get('selected_source'):
            label = 'Download incomplete sales input' if offer.state.get('sales_candidates') else 'Download blank Excel template'
            offer.links.append(_file(offer.state, label))
        return offer
    current_rows = reports.active(case, period)
    row = current_rows.get(kind)
    view = reports.read(actor, row, rows=current_rows) if row else None
    # A dated preview is a different object from a saved monthly edition, even
    # when the person repeats the month, cutoff or a reason in the next message.
    same_report = all(previous.get(k) == request.get(k) for k in ('kind', 'period', 'case_id'))
    private = same_report and previous.get('stage') in ('gaps', 'preview', 'interim', template_check.ACTION)
    proposal = same_report and previous.get('stage') == 'ledger'
    interim = workbook.interim(kind, request.get('cutoff'))
    if action == 'saved':
        if not (private or proposal) or not view or request['version'] and request['version'] != view['version']:
            return Reply('I couldn’t match that saved version to the current report. Choose a current version first.',
                         title=TITLES[kind], status='No decision taken', state=dict(previous, key=str(key)),
                         suggestions=['Show my latest reports', REFRESH])
        return _edition(case, dict(request, action='summary'), key, view,
                        message='I opened the separate saved monthly report for review.')
    review = action in (*DECISIONS, 'confirm', 'note', 'confirm_prompt', 'review_info')
    if (private or proposal or (interim and request.get('day_explicit'))) and (
            review or has(r'confirm (?:approval|submission|return|support)', q)):
        state = (dict(previous, key=str(key)) if private or proposal else
                 _context(dict(request, action='summary'), key, 'interim'))
        suggestions = [REFRESH, 'Show my latest reports']
        note = 'Finance needs a saved version prepared from the required records before review.'
        if view:
            suggestions.insert(0, f"Open saved report v{view['version']}")
            note = (f"There is a separate saved report for {month_label(period)}, v{view['version']}. "
                    "Open that version to review its figures and available decisions.")
        if proposal:
            reason = 'A ledger schedule is a Finance input. Report decisions require a separate saved version.'
            if state.get('step') == 'confirm':
                state.update(step='edit')
                state.pop('note', None)
                state.pop('confirmation', None)
        elif state['stage'] == 'interim':
            day = date.fromisoformat(state['cutoff']).strftime('%d %B %Y')
            reason = f'Your cutoff is {day}. Finance review applies to a full calendar month.'
        else:
            reason = 'This private working copy cannot be submitted or approved.'
        return Reply(reason + ' ' + note,
                     state=state, title=TITLES[kind], status='No decision taken',
                     links=[_file(state, 'Download working copy')] if state['stage'] == 'preview' else [],
                     suggestions=suggestions, upload_case_id=state['case_id'])
    if review:
        if not view:
            return Reply('There is no saved version to decide on. An incomplete chat preview cannot be approved.',
                         state=_context(request, key, 'ready'), title=TITLES[kind],
                         status='No reviewable version', suggestions=[REFRESH, 'Generate it'])
        if action == 'review_info':
            return _edition(case, request, key, view, message=_review_info(view))
        return _review(conversation, case, request, previous, key, question, view)
    if (view and not interim and action == 'readiness' and previous.get('edition') == view['id']
            and has(r'what.s missing|what is missing|what.s still missing|which figures|support|gaps', q)
            and not has(r'input|inputs|records|files|again|refresh', q)):
        return _edition(case, dict(request, action='explain'), key, view, question, previous)
    if action == 'compare':
        partial = interim or workbook.interim(kind, request.get('other_cutoff'))
        if view and not partial:
            result = _compare(conversation, case, request, key, view)
            if result.status != 'One period missing':
                return result
        projected = _control_comparison(conversation, case, request, previous, question, key)
        if projected:
            return projected
        if partial:
            return Reply('I couldn’t match the same number of days, currency and accounting basis in both periods. '
                         'The saved Finance versions cover full months. Choose two closed months or matching cutoff days.',
                         state=_context(request, key, 'ready'), title='Comparison unavailable',
                         suggestions=['Show my latest reports', REFRESH])
        if view:
            return result
        return Reply(f"I can’t compare {month_label(period)} yet. {_label(case)} has no saved {TITLES[kind].lower()} "
                     'for that period.', state=_context(request, key, 'ready'), title='Comparison unavailable',
                     suggestions=[REFRESH, 'Show my latest reports'])
    if action == 'status':
        if interim:
            day = date.fromisoformat(request['cutoff']).strftime('%d %B %Y')
            suggestions = [REFRESH]
            if view:
                suggestions.insert(0, f"Open saved report v{view['version']}")
            if period < today.strftime('%Y-%m'):
                suggestions.append('Check the full month')
            return Reply(f'The cutoff is {day}. Finance tracks preparation and approval for the full calendar month. '
                         'The dated check has no separate approval status.',
                         state=_context(request, key, 'interim'), title=TITLES[kind], status='Interim check',
                         suggestions=suggestions)
        progress = preparation.check(actor, case.pk, period, kind)
        if progress['state'] != 'idle':
            return _progress_reply(conversation, case, request, key, progress)
        if view:
            return _edition(case, request, key, view)
        return Reply(f"There’s no active preparation for {_label(case)} in {month_label(period)}.",
                     state=_context(request, key, 'ready'), title=TITLES[kind], suggestions=['Generate it', REFRESH])
    if view and not interim and (
            not private and action in ('explain', 'summary', 'download', 'brief') or
            action in ('generate', 'watch') and (view['state'] in ('approved', 'submitted') or
                                                view['state'] == 'draft' and not view['stale'])):
        return _edition(case, request, key, view, question, previous)
    if action == 'watch' and not interim:
        progress = preparation.request_run(actor, case.pk, period, kind)
        return _progress_reply(conversation, case, request, key, progress)
    run = generation.Run(case, period, kind, actor).calculate()
    missing = any(item['status'] != 'received' for item in run.checklist())
    if not missing and not interim and action == 'generate':
        progress = preparation.request_run(actor, case.pk, period, kind)
        return _progress_reply(conversation, case, request, key, progress)
    evidence = _books(conversation, request, previous, question, cache_only=cache_only) if missing or interim else {}
    if not workbook.covers_cutoff(kind, period, request.get('cutoff'), evidence):
        evidence = {'note': 'The QuickBooks dates do not match this cutoff. Ask me to refresh the inputs.'}
    if (missing or interim) and not evidence and has(r'quick[\s-]*books?|qbo', q):
        evidence = {'note': 'I couldn’t use company-wide QuickBooks records for this workspace. '
                            'They require Finance Lead access in the connected organisation home.'}
    preview = action == 'preview' or (private and previous['stage'] == 'preview'
                                      and action in ('download', 'explain', 'summary', 'brief'))
    changed = preview and (previous.get('input_pin') != run.pin or previous.get('case_id') != str(case.pk)
                           or previous.get('cutoff', '') != request.get('cutoff', ''))
    answer = _readiness(conversation, case, request, key, run, evidence=evidence, preview=preview and not changed,
                        message='The source selection changed. Please check these inputs first.' if changed else '')
    if action == 'explain' and not changed:
        focus = None if interim else _focused(dict(kind=kind, figures=run.result['figures']), question, previous)
        explanation, metrics = analysis.explain(run, evidence, question, focus)
        if interim:
            day = date.fromisoformat(request['cutoff']).strftime('%d %B %Y')
            explanation = f'Through {day} · Full-month Finance figures are excluded.\n' + explanation
        if focus:
            answer.state['figure'] = focus['key']
        answer.answer = f'{_label(case)} · {answer.title} · {answer.status}\n\n{explanation}'
        answer.metrics = metrics
        suggestions = ['Download the draft'] if preview else answer.suggestions[:1]
        if evidence.get('available'):
            suggestions.append('Compare with the previous month')
        answer.suggestions = list(dict.fromkeys([*suggestions, REFRESH, *answer.suggestions]))[:4]
    return answer


def download(conversation, state):
    """Verify ownership, current grants, native source versions and any pinned external observation."""
    if not current(conversation, state) or state.get('stage') not in (
            'preview', 'edition', 'comparison', 'upload', 'ledger', history.ACTION, template_check.ACTION):
        raise PermissionDenied
    actor = conversation.actor
    case = _workspace(conversation, state['case_id'])
    stem = f"{state['kind']}-{state['period']}"
    if state['stage'] == template_check.ACTION:
        return template_check.download(conversation, case, state)
    if state['stage'] == history.ACTION:
        result = history.download(conversation, case, state)
        event(actor, case, 'finance.report_signed_copy_exported', edition=state['edition'], turn=state['key'],
              approval=state['approval'], version=state['version'])
        return result
    if state['stage'] == 'ledger':
        result = ledger_review.download(conversation, case, state)
        event(actor, case, 'finance.ledger_proposal_downloaded', source=state['source'],
              reading=state['reading'], period=state['period'], turn=state['key'])
        return result
    if state['stage'] == 'upload':
        result = uploads.template(state, actor=actor, case=case)
        if state.get('sales_candidates') and not current(conversation, state):
            raise PermissionDenied
        event(actor, case, 'finance.report_input_template_exported', period=state['period'],
              source=state['selected_source'], turn=state['key'], checked_fees=state.get('sales_candidates', 0),
              source_pin=state.get('input_pin', ''))
        return result
    if state['stage'] == 'comparison':
        output = _comparison_file(conversation, case, state)
        if not current(conversation, state):
            raise PermissionDenied
        event(actor, case, 'finance.report_comparison_exported', turn=state['key'], kind=state['kind'])
        return output
    if state['stage'] == 'preview':
        run = generation.Run(case, state['period'], state['kind'], actor).calculate()
        if run.pin != state.get('input_pin'):
            raise ValidationError('The report inputs changed. Request a fresh draft.')
        data = workbook.preview(run, case, state)
        evidence = state.get('books', {})
        observed = workbook.has_observations(evidence, workbook.statements(run.kind, evidence))
        suffix = 'incomplete' if any(run.batches.values()) or observed else 'checklist'
        if not current(conversation, state):
            raise PermissionDenied
        event(actor, case, 'finance.report_chat_preview_exported', period=run.period, kind=run.kind,
              pin=run.pin, observation=state.get('books', {}).get('pin', ''), turn=state['key'], state=suffix)
        return f'{stem}-{suffix}.xlsx', data
    row, view = _view(conversation, state)
    if not _same(view, state) or view['stale']:
        raise ValidationError('This version needs another check. Request the current report.')
    try:
        data = report_export.snapshot(row, view)
    except OSError as exc:
        raise ValidationError('Private storage is unavailable. Retry this report download.') from exc
    if not current(conversation, state):
        raise PermissionDenied
    event(actor, case, 'finance.report_exported', edition=row.pk, pin=view['pin'], state=view['state'],
          turn=state['key'])
    return f"{stem}-v{row.version}-{view['state']}.xlsx", data
