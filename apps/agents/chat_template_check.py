"""Private comparison of a live company ledger with the authorised Finance reference.

A read can explain what fits and what is still unknown. It creates no Finance reading,
input subscription, classification, report edition or approval.
"""
from datetime import date, datetime
import calendar
import json
import re

from cryptography.fernet import InvalidToken
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from apps.core.presentation import workspace_name
from apps.core.services import event
from apps.documents.contracts import digest
from apps.finance import book_observations, generation, intuit_connection, ledger_layout, ledger_sales, report_ledger
from apps.finance.report_calculations import TITLES
from apps.finance.report_models import ReportLedgerReading
from apps.finance.revenue import ZONE
from . import chat_report_intents as language
from .chat_report_intents import has, month_label, text
from .chat_types import Reply, link, metric

ACTION = 'template_match'
OPEN = 'Match QuickBooks to the template'
REFRESH = 'Refresh the template match'
RECHECK = 'Check report inputs again'
BLOCKED = (Http404, PermissionDenied, ValidationError)
KINDS = ('accounts', 'units')
TERMS = r'quick[ -]?books?|qbo|the (?:company )?books|the (?:company )?ledger'
FOLLOW = {'show the template match', 'check the template match', 'check template coverage',
          'show template coverage', 'check the template', 'match the template', 'compare to the template',
          text(REFRESH), 'refresh template match', 'refresh the template check'}


def matches(question, previous=None):
    q = text(question)
    previous = previous or {}
    if previous.get('attachments') or re.fullmatch(language.CANCEL, q):
        return False
    if has('post|send|submit|upload|approve|publish|payroll|invoice|client report|contract|change request', q):
        return False
    if follow_up(question, previous):
        return True
    if q in FOLLOW:
        return True
    if previous.get('stage') == ACTION and q in ('refresh', 'recheck', 'check again', 'run it again'):
        return True
    if previous.get('action') == ACTION and previous.get('stage') in ('period', 'workspace'):
        if not has('draft|prepare|generate|inputs|show|explain|status|start|what|why', q):
            return True
    return bool(has(TERMS, q) and (
        has(r'templates?|reference (?:workbook|format)|workbook layout', q)
        and has(r'match|map|compare|check against|align|fit|line up|cross.?check|how much|how many|coverage', q)
        or has(r'can (?:we|you|i) (?:build|fill|complete|put together|produce)', q)
        and has(r'report|management accounts?|templates?|business.unit', q)
        and has(r'from|using|with', q)
    ))


def request_for(question, previous):
    scope = {k: previous[k] for k in ('kind', 'period', 'case_id', 'cutoff', 'day_explicit') if previous.get(k)}
    # "Compare to the template" has one period. Do not infer a second period from the last turn.
    request = language.intent(question, scope, template=True)
    request['action'] = ACTION
    request['kind'] = request.get('kind') or scope.get('kind') or 'accounts'
    return request


def _access(conversation, case):
    home, _, grant, access = book_observations.access(conversation)
    if home.pk != case.pk:
        raise PermissionDenied
    cfg, live, tag = report_ledger.grant(conversation.actor, case)
    if grant.generation != live.generation:
        raise PermissionDenied
    layout = report_ledger.layout_for(case, cfg)
    pin = digest(['chat/template/1', str(conversation.pk), conversation.scope, str(conversation.case_id),
                  str(case.pk), workspace_name(case), tag, access, layout.pk if layout else None])
    return pin, access, tag, layout, live


def current(conversation, case, state):
    from .chat_reports import _cached
    try:
        key = ('template_access', str(conversation.pk), str(case.pk))
        pin = _cached(conversation, key, lambda: _access(conversation, case)[0])
        return state.get('kind') in KINDS and state.get('template_scope') == pin
    except BLOCKED:
        return False


def _reading(actor, case, period, grant, payload):
    end = date.fromisoformat(payload['through'])
    if (payload.get('period') != period or payload.get('lane') != 'company'
            or end.strftime('%Y-%m') != period or payload['start'] != period + '-01'):
        raise ValidationError('The accounting dates changed.')
    return ReportLedgerReading(case=case, actor=actor, period=period, lane='company', payload=payload, grant=grant,
                               fingerprint=report_ledger.fingerprint(case, period, 'company', grant, payload))


def _sealed(read, vault):
    body = json.dumps(read.payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    return vault.encrypt(body).decode('ascii')


def _failure(request, key, message):
    from . import chat_reports as chat
    state = chat._context(request, key, 'template_unavailable')
    return Reply(message, state=state, title='Template check', status='Needs attention',
                 suggestions=[REFRESH, RECHECK])


def _summary(read, layout, checklist, *, observed, cached):
    data = read.payload
    counts = data['counts']
    rows = data['accounts']
    matching = sum(ledger_layout.locate(layout, item, read.period)[0] is not None for item in rows)
    missing = [r['title'] for r in checklist if r['status'] != 'received']
    metrics = [metric('Trial balance', f"{counts['trial']:,}", 'Accounts at the cutoff')]
    stamp = 'Cached reading' if cached else 'Read from QuickBooks'
    lines = [f"{workspace_name(read.case)} · 1 January to {data['through']} · {stamp} {observed}"]
    if not data.get('complete'):
        lines.append('This period is still open. The figures can change before the close.')
    if layout:
        count = len(rows) - matching
        lines.append(f"I matched {matching:,} of {len(rows):,} accounts by number to the "
                     "April 2026 reference workbook. " + (
                         f"{count:,} need a closer look. The Account matches sheet lists each one." if count else
                         "Every match still needs a classification check."))
        metrics.append(metric('Template matches', f'{matching:,} of {len(rows):,}', 'Opening and closing accounts'))
    else:
        lines.append('I couldn’t find a company reference layout to match against. The workbook shows the '
                     'available ledger rows without assigning a template row.')
    checks = data.get('controls', {}).get('checks', {})
    if checks:
        good = sum(value is True for value in checks.values())
        metrics.append(metric('Checks agree', f'{good} of {len(checks)}', 'Balance sheet and cash flow'))
        lines.extend(report_ledger.control_summary(data)[:1])
        if good != len(checks):
            mismatches = sum(value is False for value in checks.values())
            lines.append(f'{mismatches} differences and {len(checks)-good-mismatches} unknown checks need review.')
    sales = ledger_sales.postings(read, layout)
    if sales:
        metrics.append(metric('Posted sales', f'{len(sales):,}', 'Year-to-date journal lines'))
        lines.append(f"I reconciled {len(sales):,} posted sales lines to the monthly books. Check the customer, "
                     'product, business unit and date earned before using any split. Posted income and checked '
                     'fees can cover the same sale.')
    elif data.get('sales'):
        lines.append('Some income accounts could not be matched to the sales rows. I left the split out.')
    elif 'sales' in data:
        lines.append('No sales postings were returned for this period. Confirm activity with Finance.')
    else:
        lines.append('I couldn’t verify the complete year-to-date sales list. I left it out of the workbook.')
    if counts.get('lines'):
        if counts.get('customer') == 0 and counts.get('classified') == 0:
            lines.append(f"None of the {counts['lines']:,} journal lines in {month_label(read.period)} "
                         "identifies a customer, class or department.")
    if data.get('issues'):
        lines.append('Some supporting QuickBooks records were unavailable. I’ve left those checks open.')
    if missing:
        lines.append(f"Finance still needs {len(missing)} inputs for this report. " + ' · '.join(missing) + '.')
    else:
        lines.append('Every required input is present. The report still needs its calculation and review checks.')
    lines.append('This is a private analysis. It hasn’t changed QuickBooks or any Finance records.')
    return '\n\n'.join(lines), metrics


def handle(conversation, case, request, question, key, *, cache_only=False):
    from . import chat_reports as chat
    actor, period, kind = conversation.actor, request['period'], request['kind']
    if kind not in KINDS:
        return Reply('The registered reference covers management accounts and business-unit financials. '
                     'I can check the other templates against their own supporting records.',
                     state=chat._context(request, key, 'ready'), title='Choose a report',
                     suggestions=[RECHECK, 'Management accounts', 'Business unit financials'])
    today = language.today_local()
    start = date.fromisoformat(period + '-01')
    through = min(today, start.replace(day=calendar.monthrange(start.year, start.month)[1]))
    if request.get('cutoff') and request['cutoff'] != through.isoformat():
        return Reply('For this comparison I need a full month or the current month through today. '
                     'A backdated working copy is available through the ordinary report check.',
                     title='Check the cutoff', state=chat._context(request, key, 'period'),
                     suggestions=[month_label(period), 'Last month'])
    try:
        scope, access, _, _, _ = _access(conversation, case)
        run = generation.Run(case, period, kind, actor).calculate()
        result = book_observations.observe(
            conversation, {'template': ('company_close', period, today.isoformat())},
            fresh=has('refresh|recheck|again|reload', text(question)), cache_only=cache_only)
        final_scope, current_access, tag, layout, grant = _access(conversation, case)
    except BLOCKED:
        return Reply('I can match the company books only for a current Finance Lead in the connected '
                     'workspace. I haven’t opened records from another workspace.',
                     title='Check access', status='Needs attention', suggestions=['Show my latest reports'])
    if (final_scope != scope or access != current_access or access != result['pin']
            or run.pin != generation.Run(case, period, kind, actor).pin):
        return chat._changed()
    data = result['data'].get('template')
    if not data:
        reason = result['errors'].get('template')
        message = ('Intuit is limiting reads. Wait at least a minute before trying again.'
                   if reason == 'rate_limit' else report_ledger.ERRORS.get(reason,
                   'I couldn’t verify the QuickBooks statements against the trial balance.'))
        return _failure(request, key, message)
    if data.get('through') != through.isoformat():
        return _failure(request, key, 'The dates returned by QuickBooks do not match the requested month.')
    read = _reading(actor, case, period, tag, data)
    observed = datetime.fromisoformat(result['as_of']).astimezone(ZONE).strftime('%d %b %Y · %H:%M WAT')
    answer, metrics = _summary(read, layout, run.checklist(), observed=observed, cached=result['cached'])
    if result['sample']:
        answer = 'QuickBooks sandbox · ' + answer
        observed = 'QuickBooks sandbox · ' + observed
    state = chat._context(request, key, ACTION, template_scope=scope, input_pin=run.pin, observed=observed,
                          reading=read.fingerprint, snapshot=_sealed(read, intuit_connection.vault(grant)))
    suggestions = [UNMATCHED, BREAKDOWN, CHECKS, RECHECK]
    if data.get('complete'):
        saved = report_ledger.latest(case, period, kind)
        if (report_ledger.usable(saved, tag) and saved.fingerprint == read.fingerprint
                and ledger_sales.postings(read, layout)):
            suggestions[2] = 'Review posted sales'
        else:
            answer += ('\n\nTo classify postings, ask for “Refresh ledger proposals”. '
                       'I’ll first show what Finance would prepare and ask for confirmation.')
    return Reply(answer, state=state, title=f'Template check · {month_label(period)}', status='Private analysis',
                 suggestions=suggestions, metrics=metrics, sources=[chat._source(state)],
                 links=[chat._file(state, 'Download template check'), link('Check inputs', chat._url(state))])


UNMATCHED = 'Show unmatched accounts'
BREAKDOWN = 'Show sales by month'
CHECKS = 'Which checks need attention?'


def follow_up(question, state):
    if state.get('stage') != ACTION:
        return ''
    q = text(question)
    if q in ('download', 'download it', 'download the template check', 'get the workbook', 'export',
             'download the workbook', 'give me the excel file', 'export to excel', 'download the analysis'):
        return 'download'
    if has(r'unmatched|missing|unmapped|left out|match|attention|review|closer look', q) and re.fullmatch(
            r'(?:(?:please|can you|could you) )?(?:(?:list|show|give|tell)(?: me)? )?(?:(?:the|which|what) )?'
                    r'(?:(?:gl|ledger|unmatched|missing|unmapped) )?(?:accounts?|ones?|rows?)'
                    r'(?: (?:are |were )?(?:unmatched|missing|unmapped|left out|did not match|didn.t match|'
                    r'do not match|don.t match|need (?:attention|review|a closer look)))?', q):
        return 'accounts'
    if q in (text(BREAKDOWN), 'show posted sales by month', 'sales by month', 'how much did we sell each month',
             'what were sales each month', 'show monthly sales', 'show monthly profit', 'show sales and profit by month',
             'break down the sales', 'show the monthly figures'):
        return 'monthly'
    if q in (text(CHECKS), 'which checks failed', 'what didn\'t balance', 'what failed', 'what needs attention',
             'what is missing', 'what\'s missing', 'what do we still need', 'what should i check next'):
        return 'checks'
    return ''


def _open(conversation, case, state):
    scope, _, tag, layout, grant = _access(conversation, case)
    actor, period, kind = conversation.actor, state['period'], state['kind']
    if kind not in KINDS or scope != state['template_scope']:
        raise PermissionDenied
    try:
        payload = json.loads(intuit_connection.vault(grant).decrypt(state['snapshot'].encode('ascii')))
    except (InvalidToken, ValueError, TypeError, KeyError):
        raise Http404 from None
    read = _reading(actor, case, period, tag, payload)
    # Validate input identity and native invoice permissions on every open.
    # Account matches and monthly totals already exist in the sealed reading.
    run = generation.Run(case, period, kind, actor)
    if read.fingerprint != state['reading'] or run.pin != state['input_pin']:
        raise Http404
    return read, layout, run


def detail(conversation, case, previous, key, action):
    from decimal import Decimal
    from . import chat_report_book as workbook, chat_reports as chat

    state = dict(previous, key=str(key))
    read, layout, run = _open(conversation, case, state)
    heading = f"{workspace_name(case)} · Through {read.payload['through']} · {state['observed']}"
    lines = [heading]
    suggestions = [UNMATCHED, BREAKDOWN, CHECKS, RECHECK]
    title = 'Template check'
    if action == 'accounts':
        title = 'Accounts to check'
        rows = read.payload['accounts']
        missing = [item for item in rows if not ledger_layout.locate(layout, item, read.period)[0]]
        if not layout:
            lines.append('The reference layout is unavailable. I can’t establish an account match.')
        elif not missing:
            lines.append(f'All {len(rows):,} accounts match a reference row by number. Confirm each classification separately.')
        else:
            lines.append(f'{len(missing):,} of {len(rows):,} accounts have no unique match in the reference.')
            for index, item in enumerate(missing[:10], 1):
                reason = ('number missing' if not item['number'] else
                          'duplicate number' if not item['unique'] else 'no matching row')
                label = ' · '.join(x for x in [item['number'], item['name'], reason] if x)
                lines.append(f'{index}. {label}')
            if len(missing) > 10:
                lines.append(f'Check the remaining {len(missing)-10:,} on the Account matches sheet.')
            lines.append('Confirm these numbers against the chart. A similar name cannot establish a match.')
        suggestions.remove(UNMATCHED)
    elif action == 'monthly':
        title = 'Monthly results'
        def value(amount):
            return f'₦{Decimal(amount):,.2f}' if amount is not None else 'unknown'
        lines.append('Sales · Profit for each month in the QuickBooks reading')
        for row in report_ledger.monthly_summary(read.payload):
            said = f" · {row['note']}" if row.get('note') else ''
            lines.append(f"{month_label(row['month'])} · {value(row['sales'])} · {value(row['profit'])}{said}")
        lines.append('Income follows the posting month. Finance still needs to check when each amount was earned.')
        if not read.payload['complete']:
            lines.append('The final month is still open.')
        suggestions.remove(BREAKDOWN)
    elif action == 'checks':
        title = 'Checks still open'
        controls = report_ledger.control_summary(read.payload)
        if controls:
            lines.extend(controls)
        else:
            lines.append('I couldn’t verify the balance sheet and cash flow checks.')
        gaps = [item for item in run.calculate().checklist() if item['status'] != 'received']
        if gaps:
            lines.append('Outstanding Finance inputs')
            for item in gaps:
                lines.append(f"• {item['title']} · {workbook.input_window(run, item)}. {workbook.NEXT[item['source']]}")
        else:
            lines.append('All required inputs are present. Confirm the remaining report checks before submission.')
        suggestions.remove(CHECKS)
    else:
        lines.append('Here is the same private analysis with the source checks and reference matches.')
    return Reply('\n'.join(lines), state=state, title=title, status='Private analysis',
                 suggestions=suggestions, sources=[chat._source(state)],
                 links=[chat._file(state, 'Download template check'), link('Check inputs', chat._url(state))])


def download(conversation, case, state):
    from .chat_template_workbook import render
    actor, period, kind = conversation.actor, state['period'], state['kind']
    read, layout, run = _open(conversation, case, state)
    data = render(read, layout, kind, run.calculate().checklist(), state['observed'])
    if (_access(conversation, case)[0] != state['template_scope']
            or generation.Run(case, period, kind, actor).pin != run.pin):
        raise Http404
    event(actor, case, 'finance.chat_template_check_exported', period=period, kind=kind, turn=state['key'],
          signature=read.fingerprint)
    return f'QuickBooks-{kind}-template-check-{period}.xlsx', data
