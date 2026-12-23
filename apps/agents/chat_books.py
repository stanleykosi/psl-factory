"""Chidi's read-only company tools. Numbers come from pinned, dated QuickBooks reports."""
import calendar
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal, localcontext
import logging
import re
from threading import BoundedSemaphore, Thread

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from adapters import quickbooks_reports as qb
from apps.finance import book_observations as books
from apps.finance.report_layout import Layout
from apps.finance.revenue import ZONE
from .chat_types import Reply, link, metric
from .chat_report_book import ledger_accounts
from . import chat_book_analysis as analysis
from . import chat_book_balances as balances, chat_book_periods as book_periods, chat_book_questions as questions
from .chat_report_intents import has, ledger_query, text
from .chat_report_analysis import ledger_answer

# The row identity is Intuit's group, never a guessed account-name mapping.
GROUPS = {
    'ProfitAndLoss': [('Income', 'Income'), ('NetIncome', 'Net income'), ('Expenses', 'Operating expenses'),
                      ('COGS', 'Cost of sales'), ('GrossProfit', 'Gross profit'),
                      ('NetOperatingIncome', 'Operating income'), ('OtherIncome', 'Other income'),
                      ('OtherExpenses', 'Other expenses'), ('NetOtherIncome', 'Net other income')],
    'BalanceSheet': [('TotalAssets', 'Total assets'), ('TotalLiabilitiesAndEquity', 'Liabilities and equity'),
                     ('CurrentAssets', 'Current assets'), ('FixedAssets', 'Fixed assets'),
                     ('OtherAssets', 'Other assets'), ('Liabilities', 'Liabilities'), ('Equity', 'Equity')],
    'CashFlow': [('EndingCash', 'Closing cash'), ('BeginningCash', 'Opening cash'),
                 ('CashIncrease', 'Net change in cash'), ('OperatingActivities', 'Operating cash flow'),
                 ('InvestingActivities', 'Investing cash flow'), ('FinancingActivities', 'Financing cash flow')],
}
REPORT_INPUTS = {
    'accounts': ('ProfitAndLoss', 'BalanceSheet', 'CashFlow', 'TrialBalance'),
    'units': ('ProfitAndLoss',),
    'receivables': ('AgedReceivables', 'AgedReceivableDetail'),
    'forecast': ('CashFlow', 'AgedReceivables', 'AgedPayables'),
}
GAPS = {
    'accounts': 'The ledger alone cannot confirm PSL classifications, team pay, adjustments or budget targets.',
    'units': 'Company totals cannot establish unit performance. Finance still needs classified activity and approved allocation weights.',
    'receivables': 'Ageing is a control. Match opening debt, invoices, applied receipts and corrections before treating it as the invoice schedule.',
    'forecast': 'Book cash is historical. Confirm spendable balances, collection dates and planned payments for the five-month forecast.',
}
QB = r'quick[\s-]*books?(?: online)?|qbo|intuit'
RECEIVABLES_DETAIL = (r'(?:receivables?|a/?r) (?:details?|breakdown)|who (?:owes|still owes|is owing) (?:us|psl)|'
                      r'(?:which |what |list (?:the )?)?(?:customers?|clients?) (?:still )?(?:owe|owes|owing|with (?:debt|outstanding|unpaid))')
PAYABLES_DETAIL = (r'(?:payables?|a/?p) (?:details?|breakdown)|who (?:do (?:we|i)|does psl) (?:still )?owe|'
                   r'(?:which |what |list (?:the )?)?(?:vendors?|suppliers?) (?:we owe|do we owe|with (?:outstanding|unpaid))')
AGEING = (('AgedReceivables', 'AgedReceivableDetail'), ('AgedPayables', 'AgedPayableDetail'))
REPORT_TERMS = [
    ('AgedReceivableDetail', RECEIVABLES_DETAIL),
    ('AgedPayableDetail', PAYABLES_DETAIL),
    ('AgedReceivables', r'aged receivables?|(?:accounts? )?receivables?|a/?r|outstanding debt|owed to us|owing us|are we owed|debtors?'),
    ('AgedPayables', r'aged payables?|(?:accounts? )?payables?|a/?p|we owe|creditors?'),
    ('BalanceSheet', r'balance sheet|assets?|liabilities|equity|financial position'),
    ('CashFlow', r'cash[\s-]?flow|cash (?:position|balance|movement)|closing cash|opening cash|cash in the bank'),
    ('TrialBalance', r'trial balance|tb|debits? (?:and|vs) credits?'),
    ('GeneralLedger', r'general ledger|ledger detail'),
    ('TransactionList', r'transactions?|transaction list'),
    ('CustomerSales', r'(?:income|sales) by customer'),
    ('ItemSales', r'(?:sales|income) by (?:item|product)'),
    ('ProfitAndLoss', r'p\s*(?:&|and|n)\s*l|income|revenue|sales|profit\w*|loss(?:es)?|expenses?|costs?|earnings|earned|did we make'),
]
ENTITY_TERMS = [
    ('Attachable', r'attachments?|files?|documents?|workbooks?|pdfs?'),
    ('JournalEntry', r'journals?|journal entries'), ('PurchaseOrder', r'purchase orders?'),
    ('Purchase', r'purchases?'), ('Deposit', r'deposits?'), ('Transfer', r'transfers?'),
    ('PaymentMethod', r'payment methods?'), ('BillPayment', r'bill payments?'),
    ('Payment', r'payments?'), ('Invoice', r'invoices?'),
    ('CreditMemo', r'credit (?:memos?|notes?)'), ('SalesReceipt', r'sales receipts?'),
    ('RefundReceipt', r'refunds?'), ('Bill', r'bills?'), ('Estimate', r'estimates?'),
    ('Account', r'chart of accounts|accounts?|account codes?'), ('Class', r'classes|class'),
    ('Department', r'departments?'), ('Budget', r'budgets?'), ('Customer', r'customers?|clients?'),
    ('Vendor', r'suppliers?|vendors?'), ('Item', r'items?|products?|services?'),
    ('TaxRate', r'tax rates?'), ('TaxCode', r'tax codes?'),
    ('VendorCredit', r'(?:vendor|supplier) credits?'), ('Term', r'payment terms?'),
]
INSPECT = r'inspect|open|read|scan|summari[sz]\w*|what.s (?:in|inside)|inside|contents?|what do .+ (?:say|contain)'
REFRESH = r'refresh|check again|recheck|reload|pull again|force (?:a )?live'
TOP = r'top|largest|highest|biggest|what drove|break(?: it)? down|breakdown|explain|why|detail\w*|drivers?'
INVENTORY = r'inventory|what (?:can you see|is available|do we have|do you see|records|data|is in)|everything|all records|what.s (?:available|in)|connection|connected|access'
ADVICE = r'what (?:would you|should (?:we|i)|do you) (?:do|check|recommend|suggest|look at)|action plan|red flags?|risks?|what (?:stands|stood) out|what.s worrying|next steps?|where (?:should|do) (?:we|i) start|what does (?:that|this) mean|your (?:take|advice|view|recommendations?)|what about (?:these|those) numbers'
OVERVIEW = r'overview|summari[sz]\w*|summary|snapshot|how (?:did|are|is)|financial health|how.s|performance|headlines?|brief\w*|highlights?'


def can_read(conversation):
    try:
        books.access(conversation)
        return True
    except (PermissionDenied, ValidationError):
        return False


def evidence_current(conversation, pin):
    return books.current(conversation, pin)


def current(conversation, state):
    return conversation.persona == 'chidi' and (not state.get('pin') or evidence_current(conversation, state['pin']))


def refresh(conversation, state):
    return None


def _day():
    return timezone.localdate(timezone=ZONE)


def period_bounds(month, cutoff=''):
    start = date.fromisoformat(month + '-01')
    last = start.replace(day=calendar.monthrange(start.year, start.month)[1])
    end = date.fromisoformat(cutoff) if cutoff else min(last, _day())
    if end < start or end > last or end > _day():
        raise ValueError('Choose a completed or current period.')
    return start.isoformat(), end.isoformat()


def _as_of(snapshot):
    return datetime.fromisoformat(snapshot['as_of']).astimezone(ZONE).strftime('%d %b %Y, %H:%M WAT')


def _reading_origin(snapshot):
    """Each requested input expires separately. The observation time is the earliest input."""
    reused = snapshot['cached']
    if not reused:
        return '', ''
    total = len(snapshot['data']) + len(snapshot['errors'])
    if reused < total:
        return 'Partly cached', f'I reused {reused} of {total} readings and rechecked the rest with QuickBooks.'
    return 'Cached reading', ''


def _money(number, currency='NGN'):
    if number is None:
        return 'Not reported'
    value = Decimal(number)
    prefix = '₦' if currency == 'NGN' else currency + ' '
    return ('−' if value < 0 else '') + prefix + f'{abs(value):,.2f}'


def _label(start, end):
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if first.year != last.year:
        return first.strftime('%d %b %Y') + ' – ' + last.strftime('%d %b %Y')
    if first.day == 1 and last.month == first.month and last.day == calendar.monthrange(last.year, last.month)[1]:
        return first.strftime('%B %Y')
    return first.strftime('%d %b') + ' – ' + last.strftime('%d %b %Y')


def _facts(report):
    if not report or report['empty']:
        return []
    name = report['name']
    def figure(label, value):
        return dict(label=label, amount=value, currency=report['currency'], source=qb.REPORTS[name], basis=report['basis'])
    rows = {row['group']: row for row in report['rows'] if row['group']}
    if name in GROUPS:
        return [figure(label, rows[group]['cells'][-1]) for group, label in GROUPS[name] if group in rows]
    if 'GrandTotal' not in rows:
        return []
    cells = rows['GrandTotal']['cells']
    if name in ('AgedReceivables', 'AgedPayables'):
        prefix = 'Receivables' if name == 'AgedReceivables' else 'Payables'
        return [figure(prefix, cells[-1])] + [figure(f'{prefix} · {column[0]}', cells[i])
                 for i, column in enumerate(report['columns'][1:-1], 1) if column[1] == 'Money']
    return [figure(column[0], cells[i]) for i, column in enumerate(report['columns']) if column[1] == 'Money']


def _missing(observation):
    warnings = []
    if observation['errors']:
        # Two months can fail for the same report. Combine labels without discarding either result.
        names = list(dict.fromkeys(qb.REPORTS.get(key.split('_', 1)[0], qb.ENTITIES.get(key, key))
                                   for key in observation['errors']))
        warnings.append('I couldn’t verify ' + ', '.join(names[:6]) + (' and other sources' if len(names) > 6 else '') + '.')
        errors = set(observation['errors'].values())
        if 'reconnect' in errors:
            warnings.append('Ask the organisation Admin to reconnect QuickBooks.')
        if errors.intersection({'timeout', 'transient', 'unavailable'}):
            message = 'QuickBooks didn’t return a complete reading. The missing records are unknown.'
            if errors <= {'timeout', 'transient', 'unavailable'}:
                message += ' Try again in a moment.'
            warnings.append(message)
        if 'rate_limit' in errors:
            warnings.append('Intuit is limiting reads. Try again in a minute.')
        if 'too_large' in errors:
            warnings.append('Choose a shorter period to see the full detail.')
        if 'period_mismatch' in errors:
            warnings.append('Intuit returned a different reporting period. I left it out.')
    return warnings


def _ageing_evidence(data):
    details = data.get('AgedReceivableDetail') or {}
    indices = [i for i, (name, kind) in enumerate(details.get('columns', []))
               if name.casefold() == 'transaction type' and kind == 'String']
    types = Counter()
    if len(indices) == 1:
        i = indices[0]
        types.update(row['cells'][i] for row in details.get('rows', []) if
                     not row['total'] and len(row['cells']) > i and row['cells'][i])
    words = []
    if data.get('Invoice') == 0:
        words.append('QuickBooks returned no invoice records. That does not establish a zero balance.')
    if types:
        words.append('The ageing detail includes ' + ', '.join(
            f'{label} ({n})' for label, n in types.most_common(4)) + '.')
    return words


def _link_accounts(reports, chart):
    if not chart:
        return
    for report in reports:
        for row in (report or {}).get('rows', []):
            if row.get('account_id'):
                row['account_code'] = chart.get(row['account_id'], '')


def _report_requests(kind, start, end):
    requests = {name: ('report', name, start, end) for name in REPORT_INPUTS[kind]}
    if kind in ('accounts', 'units', 'forecast'):
        requests['chart'] = ('chart',)
    for name in {'accounts': ['Budget'], 'units': ['Class', 'Department'], 'receivables': ['Invoice', 'Payment']}.get(kind, []):
        requests[name] = ('count', name)
    return requests


# A warm-up is disposable. Keep one per process and never queue speculative
# work behind another close. The ordinary reader handles misses and retries.
_warming = BoundedSemaphore()


def _warm_close(conversation_id, actor_id, period):
    from . import assistant
    from .assistant_models import AssistantConversation

    conversation = AssistantConversation.objects.select_related('actor', 'case').get(
        pk=conversation_id, actor_id=actor_id, persona='chidi', scope='department', archived_at=None)
    assistant.check(conversation.actor, conversation)
    start, end = period_bounds(period)
    # The next forecast opens from this same closing month. A single observation
    # deduplicates the reports and chart and batches the five inventory counts.
    requests = {}
    for kind in REPORT_INPUTS:
        requests.update(_report_requests(kind, start, end))
    books.observe(conversation, requests)


def warm_close(conversation, period):
    """Prime only the signed-in lead's short-lived encrypted cache after commit."""
    from django.db import connections, transaction

    if conversation.persona != 'chidi' or conversation.scope != 'department':
        return
    args = (conversation.pk, conversation.actor_id, period)

    def run():
        try:
            _warm_close(*args)
        except Exception as exc:
            # Provider and database errors may contain private text.
            logging.getLogger(__name__).info('Close warm-up skipped (%s)', type(exc).__name__)
        finally:
            _warming.release()
            connections.close_all()

    def schedule():
        if _warming.acquire(blocking=False):
            try:
                Thread(target=run, name='finance-close-read', daemon=True).start()
            except RuntimeError:
                _warming.release()

    transaction.on_commit(schedule, robust=True)


def report_evidence(conversation, kind, period, *, cutoff='', fresh=False, cache_only=False):
    """Read a comparable control for the native template. Never fill a missing PSL classification."""
    empty = dict(available=False, pin='', figures=[], gaps=[], as_of='', note='')
    if kind not in REPORT_INPUTS:
        return empty
    try:
        if kind == 'forecast':
            last = min(_day(), date.fromisoformat(period + '-01') - timedelta(days=1))
            start, end = last.replace(day=1).isoformat(), last.isoformat()
        else:
            start, end = period_bounds(period, cutoff)
        requests = _report_requests(kind, start, end)
        result = books.observe(conversation, requests, fresh=fresh, cache_only=cache_only)
    except (ValueError, ValidationError, PermissionDenied):
        return dict(empty, note='I couldn’t verify the QuickBooks controls for this period.')
    data = result['data']
    _link_accounts((data.get(name) for name in REPORT_INPUTS[kind]), data.get('chart'))
    figures = [entry for name in REPORT_INPUTS[kind] for entry in _facts(data.get(name))]
    gaps = _missing(result)
    if kind == 'units' and data.get('Class') == 0 and data.get('Department') == 0:
        gaps.append('QuickBooks returned no active classes or departments for the split.')
    if kind == 'accounts' and data.get('Budget') == 0:
        gaps.append('QuickBooks returned no budget records.')
    if kind == 'receivables':
        gaps.extend(_ageing_evidence(data))
    if any(f['amount'] is None for f in figures):
        gaps.insert(0, 'QuickBooks left ' + ', '.join(f['label'].lower() for f in figures if f['amount'] is None)[:160] +
                    ' blank. I’ve left those figures unknown.')
    gaps.append(GAPS[kind])
    origin, detail = _reading_origin(result)
    stamp = _as_of(result)
    if origin:
        stamp = ('Oldest reading' if detail else origin) + ' · ' + stamp
    note = ('Sandbox' if result['sample'] else 'QuickBooks') + ' · ' + _label(start, end) + ' · ' + stamp + '.'
    if detail:
        note += ' ' + detail
    return dict(available=any(f['amount'] is not None for f in figures), pin=result['pin'], as_of=_as_of(result),
                note=note, figures=figures, gaps=gaps, start=start, end=end,
                accounts=ledger_accounts(data.get('TrialBalance')) if kind == 'accounts' else {},
                statements=[data[name] for name in REPORT_INPUTS[kind] if name in GROUPS and data.get(name)],
                insights=_insight({f['label']: f for f in figures}))


def matches(conversation, question, previous=None):
    if conversation.persona != 'chidi':
        return False
    q = text(question)
    if questions.direct(q, previous or {}):
        return True
    if has(QB, q) or has(RECEIVABLES_DETAIL + '|' + PAYABLES_DETAIL, q) or ledger_query(question):
        return True
    if previous and any(previous.get('view') in pair for pair in AGEING) and has(balances.FOLLOW_UP, q):
        return True
    if previous and previous.get('view') == 'Attachable' and has(INSPECT, q):
        return True
    if previous and q == 'show the current list':
        return True
    if previous and (has(TOP + '|' + ADVICE + '|' + book_periods.WHEN + '|' + REFRESH + '|' + book_periods.COMPARE +
                         r'|next page|more|excel|export|download|what about|drill down|which|how much|repeat|again|what else', q)
                     or any(has(phrase, q) for _, phrase in REPORT_TERMS + ENTITY_TERMS)):
        return True
    return has(r'(?:how (?:is the company|are we) doing|how did we do) (?:financially|this month|last month)|'
               r'financial (?:position|overview|health|snapshot)|who owes us|who do we owe|cash in the bank|'
               r'chart of accounts|general ledger|journal entries|trial balance|p\s*&\s*l|aged payables|'
               r'how much (?:did we (?:make|spend|earn)|do we owe|are we owed)|'
               r'(?:top|largest|biggest) (?:expenses?|costs?|income|revenue)|'
               r'(?:our|company|monthly|total) (?:expenses?|profits?|revenue|income)', q)


def _kind(q, previous, hint):
    if ledger_query(q):
        return 'TrialBalance'
    if has(r'files?|attachments?|documents?', q) or previous.get('view') == 'Attachable' and (
            has(INSPECT, q) and has('these|those|them|it|first|second|third|one|inside|contents?', q)):
        return 'Attachable'
    spoken = questions.direct(q, previous)
    if spoken:
        return spoken
    for name, pattern in REPORT_TERMS[:2]:
        if has(pattern, q):
            return name
    if has(r'chart of accounts|accounts? list|list (?:of |the )?accounts?|account codes?', q):
        return 'Account'
    if has(r'how many|count|list|show me (?:all |my |the )?|which', q):
        for entity, pattern in ENTITY_TERMS:
            if has(pattern, q) and not (entity == 'Account' and has('accounts? (?:receivables?|payables?)', q)):
                return entity
    names = [name for name, pattern in REPORT_TERMS if has(pattern, q)]
    if len(names) > 1 and not set(names) <= {'AgedReceivables', 'AgedReceivableDetail', 'AgedPayables', 'AgedPayableDetail'}:
        return 'summary'
    if names:
        return names[0]
    if any(previous.get('view') in pair for pair in AGEING) and has(balances.FOLLOW_UP, q):
        return previous['view']
    if previous.get('view') and has(book_periods.COMPARE, q) and has('how did (?:that|this|it)', q):
        return previous['view']
    if has(OVERVIEW, q):
        return 'summary'
    if has(ADVICE, q):
        return previous['view'] if previous.get('view') in qb.REPORTS else 'summary'
    if has(INVENTORY, q) and not has(book_periods.WHEN, q):
        return 'inventory'
    for name, pattern in ENTITY_TERMS:
        if has(pattern, q):
            return name
    if hint.get('report') in (*qb.REPORTS, *qb.ENTITIES, 'summary', 'inventory'):
        return hint['report']
    if previous and not has(QB, q):
        if previous.get('view') in ('inventory', 'activity') and has(book_periods.WHEN, q):
            return 'summary'
        return previous.get('view', 'summary')
    return 'summary' if has(book_periods.WHEN, q) else 'inventory'


def _bounds(q, previous):
    return book_periods.bounds(q, previous, _day(), period_bounds)


def _snapshot(conversation, requests, fresh, cache_only, *, deadline=None):
    try:
        return books.observe(conversation, requests, fresh=fresh, cache_only=cache_only, deadline=deadline)
    except PermissionDenied:
        return Reply('Company-wide QuickBooks figures require a Finance Lead conversation for this organisation. '
                     'I can still check the Finance work and reports in your scope.',
                     suggestions=['Show my work', 'Show my latest reports'])
    except ValidationError:
        return Reply('I couldn’t confirm a current QuickBooks connection. Ask the organisation Admin to check '
                     'Accounting connection in Setup. I can still work with the Finance records available here.',
                     suggestions=['Check QuickBooks again', 'Show my latest reports'])


def _reply(observation, key, state, title, lines, metrics, suggestions, *, comparison=None):
    stamp = _as_of(observation)
    state.update(pin=observation['pin'], as_of=stamp, sample=observation['sample'])
    origin, detail = _reading_origin(observation)
    if detail:
        state['reading_note'] = detail
    warnings = _missing(observation)
    status = 'Sandbox' if observation['sample'] else 'QuickBooks Online'
    if warnings:
        status += ' · Partial' if observation['data'] else ' · Unavailable'
    if origin:
        status += ' · ' + origin
    errors = set(observation['errors'].values())
    if errors and errors <= {'timeout', 'transient', 'unavailable'} and state.get('view') == 'inventory':
        suggestions = ['Try QuickBooks inventory again', *suggestions[:3]]
    lines += warnings
    source = f'{detail} Oldest reading · {stamp}.' if detail else f'QuickBooks · {stamp}.'
    lines.append(source + (' Say “Refresh” for a new reading.' if origin else ' Read only.'))
    url = f'/api/v1/assistant/turns/{key}/download'
    export = [link('Download Excel', url, True)] if observation['data'] else []
    sources = [dict(label=f'{title} · {stamp}', url=url, record={'field': 'qbo_observation', 'pk': key})] if export else []
    return Reply('\n\n'.join(filter(None, lines)), state=state, title=title, status=status, metrics=metrics[:4],
                 suggestions=suggestions, links=export, sources=sources, comparison=comparison or {})


def _inventory(conversation, key, fresh, cache_only):
    requests = {entity: ('count', entity) for entity in qb.ENTITIES}
    requests.update(all_accounts=('all_accounts',), files=('list', 'Attachable'))
    result = _snapshot(conversation, requests, fresh, cache_only)
    if isinstance(result, Reply):
        return result
    data = result['data']
    counts = {name: data.get(name) for name in qb.ENTITIES}
    counts['all_accounts'] = data.get('all_accounts')
    lines = []
    if data:
        lines.append(f'I checked {sum(n is not None for n in counts.values()) - int(counts["all_accounts"] is not None)} '
                     'QuickBooks record types across the company. These are record counts across all dates.')
        if counts['Account'] is not None and counts['all_accounts'] is not None:
            lines.append(f'The chart has {counts["Account"]:,} active accounts and {counts["all_accounts"]:,} including inactive accounts.')
        for title, group in [('Transactions', qb.TRANSACTIONS), ('Lists and files', qb.LISTS)]:
            items = [f'{n:,} {group[k].lower()}' for k, n in counts.items() if k in group and n and k != 'Account']
            if items:
                lines.append(title + '\n' + ' · '.join(items))
        if counts['Invoice'] == 0 and counts['Payment'] == 0:
            lines.append('I found no invoice or customer payment objects. Check receivables ageing for balances posted '
                         'through journals or deposits before concluding that nobody owes PSL.')
    metrics = [metric(label, f'{counts[k]:,}', 'All dates') for k, label in [
        ('JournalEntry', 'Journal entries'), ('Deposit', 'Deposits'), ('Purchase', 'Purchases'), ('Attachable', 'Files')]
        if counts[k] is not None]
    state = dict(view='inventory', counts=counts, items=data.get('files', []))
    return _reply(result, key, state, 'Company records', lines, metrics,
                  ['Summarise QuickBooks for last month', 'Show QuickBooks files', 'Check QuickBooks receivables'])


def _latest_dates(conversation, key, fresh, cache_only):
    """Read descending TxnDate pages. A transaction date does not establish bank-feed or reconciliation status."""
    entities = ('JournalEntry', 'Deposit', 'Purchase', 'Invoice', 'Payment', 'Bill')
    result = _snapshot(conversation, {e: ('list', e) for e in entities}, fresh, cache_only)
    if isinstance(result, Reply):
        return result
    readings = []
    for name in entities:
        page = result['data'].get(name)
        days = [item['day'] for item in page or []]
        if page is None:
            status = 'Not available'
        elif not days:
            status = 'No rows returned'
        elif days != sorted(days, reverse=True):
            status = 'Date order not verified'
        else:
            status = 'Future date' if days[0] > _day().isoformat() else 'Latest transaction date'
        day = days[0] if days and status != 'Date order not verified' else None
        readings.append((qb.TRANSACTIONS[name], day, status))
    lines = ['I checked six QuickBooks transaction types, newest dates first within each type.',
             '\n'.join(f'• {name} · {day or status}' + (' · Future date' if status == 'Future date' else '')
                       for name, day, status in readings),
             'These dates belong to transactions. They can’t tell us when a bank feed last synced or whether '
             'every payment is recorded. Check the bank statement through the reporting date.']
    metrics = [metric('Dated', sum(bool(r[1]) for r in readings), 'Of six types'),
               metric('No rows', sum(r[2] == 'No rows returned' for r in readings), 'Returned by QuickBooks')]
    return _reply(result, key, dict(view='activity', activity=readings), 'Latest transaction dates', lines, metrics,
                  ['List QuickBooks journal entries', 'Show QuickBooks inventory', 'Check management accounts for last month'])


def _item_line(entity, row):
    if entity == 'Attachable':
        kb = f"{row['size'] / 1024:,.0f} KB" if row.get('size') is not None else 'Size unavailable'
        return ' · '.join(filter(None, [row['name'], kb, row['updated'] or 'Date unavailable',
                                        ', '.join(row['linked']) or 'No linked record returned']))
    if entity in qb.TRANSACTIONS:
        details = [row['day'], row['reference'] or '#' + row['id']]
        if entity == 'JournalEntry':
            details.append(f"{row['lines']} posting lines")
        elif row.get('currency'):
            details.append(_money(row.get('amount'), row['currency']))
        if row.get('due'):
            details.append('Due ' + row['due'])
        return ' · '.join(details)
    return ' · '.join(filter(None, [row['code'], row['name'], row['type'], 'Inactive' if row.get('active') is False else '']))


def _inspect_files(conversation, key, previous, q, fresh, cache_only):
    from adapters.quickbooks_files import fingerprint, MAX_SELECTION

    page = previous.get('offset', 1) if previous.get('view') == 'Attachable' else 1
    pin = previous.get('file_page', '')
    if not pin and previous.get('view') in ('Attachable', 'inventory') and previous.get('items'):
        pin = fingerprint(previous['items'])
    selected = re.search(r'\b(?:file|attachment|document|number|no\.?)\s*#?\s*(\d{1,6})\b', q)
    word = re.search(r'\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\b', q)
    if selected:
        number = int(selected[1])
    elif word:
        number = page + 'first second third fourth fifth sixth seventh eighth ninth tenth'.split().index(word[1])
    else:
        number = 0
    if (selected or word) and not page <= number < page + qb.PAGE_SIZE:
        return Reply('Choose a file number from the current QuickBooks list.',
                     suggestions=['Show QuickBooks files'])
    first = number - page if number else previous.get('through', 0) if has('next|more', q) else 0
    count = 1 if number else MAX_SELECTION
    if first >= qb.PAGE_SIZE:
        return Reply('That is the end of this page. I can show the next page of attachments.',
                     state=previous, suggestions=['Next page', 'Show QuickBooks files'])
    result = _snapshot(conversation, {'files': ('files', page, first, count, pin)}, fresh, cache_only)
    if isinstance(result, Reply):
        return result
    observed = result['data'].get('files', {})
    if result['errors'].get('files') == 'file_changed':
        return Reply('The QuickBooks file list has changed. Check the current list before selecting a file.',
                     suggestions=['Show QuickBooks files'])
    items = observed.get('items', [])
    verified = sum(1 for item in items if not item['issue'])
    lines = []
    if not items and observed:
        lines.append('I found no file at that position in the current list. I can check the attachment list again.')
    if items:
        lines.append(f'I opened {verified} of {len(items)} selected QuickBooks files with readable content. '
                     'I looked for reporting clues without using any attachment as an approved figure.')
    for item in items:
        clues = [f"{item['position']}. {item['name']}"]
        if item.get('coverage'):
            clues.append(item['coverage'] + (' · sampled' if item.get('sampled') else ''))
        if item['issue']:
            clues.append(item['issue'])
        else:
            clues.append('Topics mentioned · ' + ', '.join(item['themes']) if item['themes']
                         else 'I couldn’t identify a financial topic in the text.')
            if item['years']:
                clues.append('Year references · ' + ', '.join(item['years']))
        lines.append('\n'.join(clues))
    if verified:
        lines.append('A year mentioned in a file does not establish its reporting period. '
                     'Use the dated ledger and verify the original document before relying on either.')
    through = first + len(items)
    suggestions = ['Show QuickBooks files', 'Summarise QuickBooks for last month', 'Generate a report']
    if through < observed.get('page_size', 0):
        suggestions.insert(0, 'Inspect next files')
    state = dict(view='Attachable', offset=page, through=through, items=items,
                 file_page=observed.get('fingerprint', ''), inspected=True)
    metrics = [metric('Readable files', f'{verified} of {len(items)}', 'Selected QuickBooks attachments')] if items else []
    return _reply(result, key, state, 'Inside the attachments', lines, metrics, suggestions)


def _record_counts(conversation, key, entity, periods, fresh, cache_only):
    """Both counts use Intuit's transaction dates, never a sum of the first page."""
    title = qb.TRANSACTIONS[entity]
    labels = [_label(*span) for span in periods]
    requests = {label: ('count', entity, *span) for label, span in zip(labels, periods)}
    result = _snapshot(conversation, requests, fresh, cache_only)
    if isinstance(result, Reply):
        return result
    counts = [result['data'].get(label) for label in labels]
    metrics, lines, chart = [], [], {}
    for label, count in zip(labels, counts):
        shown = f'{count:,}' if count is not None else 'Unknown'
        lines.append(f'{label} · {shown}')
        metrics.append(metric(label, shown, title))
    if None not in counts:
        difference = counts[0] - counts[1]
        change = (f'{abs(difference):,} {"more" if difference > 0 else "fewer"}'
                  if difference else 'the same number of')
        lines.insert(0, f'{title} · QuickBooks shows {change} records in {labels[0]} compared with {labels[1]}.')
        chart = _comparison(labels, [(title, difference, None, *counts)])
    else:
        lines.insert(0, f'{title} · I need both counts to measure a change.')
    lines.append('This compares numbers of transactions by date. It does not measure money received or spent.')
    suggestions = [f'List QuickBooks {title.lower()} from {a} to {b}' for a, b in periods]
    state = dict(view=entity, start=periods[0][0], end=periods[0][1], windows=periods, dated_counts=counts)
    return _reply(result, key, state, title, lines, metrics, suggestions, comparison=chart)


def _listing(conversation, key, entity, periods, previous, q, fresh, cache_only):
    if len(periods) == 2:
        if entity not in qb.TRANSACTIONS or has('all time|all dates|ever|on file', q):
            return Reply(f'I can show the current {qb.ENTITIES[entity].lower()} list or compare two dated '
                         'transaction counts. Which would help?', state={'view': entity},
                         suggestions=['Show the current list', 'Compare QuickBooks journal entries this month and last month'])
        return _record_counts(conversation, key, entity, periods, fresh, cache_only)
    start, end = periods[0]
    if entity not in qb.TRANSACTIONS or has('all time|all dates|ever|on file', q) or (
            not has(book_periods.WHEN + '|recent', q) and
            not (previous.get('start') and previous.get('view') == entity)):
        start = end = ''
    offset = previous.get('offset', 1) if previous.get('view') == entity else 1
    if has('next page|show more|more records', q):
        offset += qb.PAGE_SIZE
    elif not has(REFRESH, q):
        offset = 1
    include_all = entity == 'Account' and (has('inactive|all accounts', q) or
                                          previous.get('all') and has('next page|more records', q))
    # Match the inventory keys for the same all-date count and initial file page.
    if include_all:
        requests = dict(total=('all_accounts',), items=('all_account_rows', offset))
    else:
        requests = dict(total=('count', entity, start, end) if start else ('count', entity),
                        items=('list', entity, start, end, offset) if start or offset != 1 else ('list', entity))
    result = _snapshot(conversation, requests, fresh, cache_only)
    if isinstance(result, Reply):
        return result
    rows = result['data'].get('items', [])
    n = result['data'].get('total')
    title = qb.ENTITIES[entity]
    label = _label(start, end) if start else ('All dates' if entity in qb.TRANSACTIONS else 'Company list')
    lines = []
    if n is not None:
        lines.append(f'{title} · {n:,} found · {label}.' + (' Including inactive accounts.' if include_all else ''))
    if rows:
        lines.append('\n'.join((f'{i}. ' if entity == 'Attachable' else '• ') + _item_line(entity, row)
                               for i, row in enumerate(rows[:8], offset)))
        if len(rows) > 8 or offset > 1:
            lines.append(f'Excel includes records {offset:,}–{offset+len(rows)-1:,} in this view.')
    if entity not in qb.TRANSACTIONS and has(book_periods.WHEN, q):
        lines.append('QuickBooks supplies a current company list here. No transaction date filter applies.')
    if entity == 'Attachable':
        lines.append('These are file details from QuickBooks. A file’s presence does not verify its contents or reporting period.')
    if entity in ('Invoice', 'Payment') and n == 0:
        lines.append('A zero record count does not settle a balance. I can check the dated ageing report and its underlying entries.')
    if entity == 'JournalEntry' and rows:
        lines.append('I counted postings without treating journal totals as revenue. Use the trial balance to compare debits and credits.')
    suggestions = ['Check QuickBooks receivables', 'Show QuickBooks summary'] if entity in ('Invoice', 'Payment') else [
        'QuickBooks trial balance', 'Show QuickBooks inventory']
    if entity == 'Attachable' and rows:
        suggestions = ['Inspect QuickBooks files', f'Read file {offset}', 'Summarise QuickBooks for last month']
    if n is not None and offset + len(rows) <= n and len(rows) == qb.PAGE_SIZE:
        suggestions.insert(0, 'Next page')
    state = dict(view=entity, items=rows, offset=offset, start=start, end=end, total=n, all=bool(include_all))
    return _reply(result, key, state, title, lines, [metric(title, f'{n:,}', label)] if n is not None else [], suggestions)


def _number(fact):
    return _money(fact['amount'], fact['currency'])


def _movements(now, prior):
    def identity(row):
        return row['source'], row['basis'], row['label'], row['currency']
    here, there = Counter(map(identity, now)), Counter(map(identity, prior))
    old = {identity(row): row['amount'] for row in prior}
    differences = []
    with localcontext() as ctx:
        ctx.prec = 64
        for item in now:
            key = identity(item)
            before = old.get(key)
            if here[key] == there[key] == 1 and item['amount'] is not None and before is not None:
                value, base = Decimal(item['amount']), Decimal(before)
                differences.append((item['label'], value - base, item['currency'], value, base))
    return differences


def _comparison(titles, changes):
    """Use exact source amounts, and one zero-based scale per matched pair. Keep money out of JS arithmetic."""
    rows = []
    for label, change, currency, current, prior in changes:
        extent = max(abs(current), abs(prior))
        def bar(n):
            return round(1000 * n / extent) if extent else 0
        def display(n):
            return _money(n, currency) if currency is not None else f'{n:,}'
        rows.append(dict(label=label, current=display(current), previous=display(prior),
                         change=('+' if change > 0 else '') + display(change) if change else 'Unchanged',
                         current_bar=bar(current), previous_bar=bar(prior)))
    return dict(current=titles[0], previous=titles[1], rows=rows)


def _drivers(reports, periods, *, section=''):
    """Rank matched account changes only. A line that disappears is not a zero amount."""
    statements = [report for report in reports if report['name'] == 'ProfitAndLoss' and not report['empty']]
    if len(statements) != 2 or len(periods) != 2:
        return ''
    now, prior = statements
    if (now['currency'] != prior['currency'] or not now['basis'] or now['basis'] != prior['basis']
            or any(r['columns'][-1][1] != 'Money' for r in statements)):
        return ''
    def accounts(report):
        found = {}
        for row in report['rows']:
            if not row.get('account_id') or row['total'] or row['section'] not in ('Income', 'COGS', 'Expenses'):
                continue
            if section and row['section'] != section:
                continue
            key = row['section'], row['account_id']
            found[key] = None if key in found else row
        return found
    current, before = accounts(now), accounts(prior)
    changes = []
    for key, row in current.items():
        previous = before.get(key)
        if not row or not previous or not row['label']:
            continue
        left, right = row['cells'][-1], previous['cells'][-1]
        if left is None or right is None:
            continue
        move = Decimal(left) - Decimal(right)
        if move:
            group = {'Expenses': 'Expense', 'Income': 'Income', 'COGS': 'Cost of sales'}[key[0]]
            changes.append((move, row['label'], group))
    changes.sort(key=lambda item: abs(item[0]), reverse=True)
    if not changes:
        return ''
    lines = ['Largest movements on matched accounts']
    for delta, label, group in changes[:4]:
        direction = 'up' if delta > 0 else 'down'
        lines.append(f"• {group} · {label} · {direction} {_money(abs(delta), now['currency'])}")
    lines.append('I compared only accounts with a reported figure and the same identity in both periods.')
    return '\n'.join(lines)


def _review_steps(view, facts, failures):
    """Turn known controls into concrete verification tasks without prescribing a decision."""
    steps = []
    if failures:
        steps.append('Recheck the unavailable sources before relying on this reading.')
    for key in ('Income', 'Net income', 'Closing cash', 'Receivables'):
        if key in facts and facts[key]['amount'] is None:
            steps.append(f'{key} is blank. Trace the underlying postings before using a total or percentage.')
    def positive(name):
        figure = facts.get(name)
        return figure and figure['amount'] is not None and Decimal(figure['amount']) > 0
    if positive('Receivables · 91 and over'):
        steps.append('Match the oldest receivables to journal entries, deposits and payment allocations. '
                     'Confirm the remaining customer balance before sending a reminder.')
    if positive('Payables · 91 and over') or positive('Payables · 91 and Over'):
        steps.append('Reconcile the oldest supplier balances against approved bills and settled payments.')
    if positive('Operating expenses'):
        steps.append('Check the largest expense lines against their supporting records and classifications.')
    if view == 'CashFlow' or 'Closing cash' in facts:
        steps.append('Compare the closing cash figure with bank evidence and any restrictions on those funds.')
    if view in ('TrialBalance', 'BalanceSheet'):
        steps.append('Review unnumbered accounts and unusual balances before mapping them to the Finance template.')
    if view in ('AgedReceivables', 'AgedReceivableDetail') and not steps:
        steps.append('Match each open entry to the customer ledger, receipts and any credits before following up.')
    if not steps:
        steps.append('Check the dates and classifications on the underlying records before using this in a report.')
    return 'What I’d check next\n' + '\n'.join(f'{i}. {step}' for i, step in enumerate(steps[:4], 1))


def _detail(report, q, *, group=''):
    if not report or report['empty']:
        return ''
    rows = [r for r in report['rows'] if not r['total'] and r['cells']]
    name = report['name']
    if name == 'ProfitAndLoss':
        section = 'Expenses' if has(r'costs?|expenses?|spend\w*', q) else 'Income' if has(r'income|sales|revenue', q) else ''
        rows = [r for r in rows if r['section'] in ([section] if section else ['Income', 'Expenses', 'COGS'])]
    columns, currency = report['columns'], report['currency']
    if name not in ('TrialBalance', 'GeneralLedger', 'TransactionList'):
        rows = [r for r in rows if r['cells'][-1] is not None]
        if columns[-1][1] == 'Money':
            rows.sort(key=lambda r: abs(Decimal(r['cells'][-1])), reverse=True)
    if not rows:
        return ''
    items = []
    for row in rows[:5]:
        cells = row['cells']
        if name == 'TrialBalance':
            pieces = [cells[0]] + [f'{c[0]} {_money(cells[i], currency)}'
                                    for i, c in enumerate(columns) if c[1] == 'Money' and cells[i] is not None]
        elif name in ('GeneralLedger', 'TransactionList'):
            pieces = [cells[0], cells[1], row['parent']] + [_money(cells[i], currency) for i, c in
                      enumerate(columns) if c[0] == 'Amount' and c[1] == 'Money']
        elif name in ('AgedReceivableDetail', 'AgedPayableDetail'):
            # Read identified columns only. The vendor and customer layouts differ.
            named = {c[0].casefold(): cells[i] for i, c in enumerate(columns)}
            pieces = [named.get('customer') or named.get('vendor'), named.get('transaction type'), named.get('date'),
                      _money(named.get('open balance'), currency)]
        else:
            pieces = [cells[0], _money(cells[-1], currency) if columns[-1][1] == 'Money' else '']
        items.append('• ' + ' · '.join(filter(None, pieces)))
    qualifier = ('Rows in report order' if name in ('TrialBalance', 'GeneralLedger', 'TransactionList')
                 else 'Largest lines by absolute amount')
    if group:
        qualifier = f'Open balances by {group}'
    elif name in ('AgedReceivableDetail', 'AgedPayableDetail'):
        qualifier = 'Largest open entries by absolute amount'
    return f'{qualifier} · {len(items)} of {len(rows)}\n' + '\n'.join(items)


def _insight(by_label):
    def value(name):
        amount = by_label.get(name, {}).get('amount')
        return Decimal(amount) if amount is not None else None
    def pair(a, b):
        return (value(a) is not None and value(b) is not None and
                by_label[a]['currency'] == by_label[b]['currency'])
    lines = []
    if pair('Debit', 'Credit'):
        diff = value('Debit') - value('Credit')
        lines.append('The trial balance debits and credits agree.' if not diff else
                     'The debit less credit difference is ' + _money(diff, by_label['Debit']['currency']) + '.')
    if pair('Total assets', 'Liabilities and equity'):
        diff = value('Total assets') - value('Liabilities and equity')
        lines.append('Total assets match liabilities and equity.' if not diff else
                     'The balance sheet has a difference of ' + _money(diff, by_label['Total assets']['currency']) + '.')
    if pair('Opening cash', 'Closing cash'):
        change = value('Closing cash') - value('Opening cash')
        direction = 'rose' if change > 0 else 'fell'
        lines.append(f'Book cash {direction} by {_money(abs(change), by_label["Closing cash"]["currency"])}.'
                     if change else 'Opening and closing book cash were equal.')
    if pair('Receivables', 'Receivables · 91 and over') and value('Receivables · 91 and over') > 0:
        lines.append(_number(by_label['Receivables · 91 and over']) +
                     ' sits in the 91-day-and-over bucket. Check the underlying entries before following up.')
    if 'Income' in by_label and value('Income') is None:
        lines.append('QuickBooks left income blank. I can show the reported net result, but I can’t treat missing income as zero.')
    return lines


def _summarise(conversation, key, view, periods, q, fresh, cache_only, *, original='', focus='', deadline=None):
    names = ('ProfitAndLoss', 'BalanceSheet', 'CashFlow', 'AgedReceivables', 'AgedPayables', 'TrialBalance') if (
        view == 'summary') else (view,)
    # A customer or supplier question needs the net balance and the entries behind it.
    ageing = next((pair for pair in AGEING if view in pair), None)
    if ageing:
        names = ageing
    requests = {f'{n}_{i}': ('report', n, a, b) for i, (a, b) in enumerate(periods) for n in names}
    if view in ('summary', 'TrialBalance'):
        requests['chart'] = ('chart',)
    if view in ('AgedReceivables', 'AgedReceivableDetail'):
        requests['Invoice'] = ('count', 'Invoice')
    result = _snapshot(conversation, requests, fresh, cache_only, deadline=deadline)
    if isinstance(result, Reply):
        return result
    metrics, lines, details, lists, titles = [], [], [], [], []
    balance_check = late_check = None
    oldest = has(questions.OLDEST, q)
    past_due = bool(ageing and len(periods) == 1 and (oldest or has(questions.LATE, q)))
    expand = bool(ageing and len(periods) == 1 and not past_due and has(balances.FOLLOW_UP, q))
    start, end = periods[0]
    for i, (first, last) in enumerate(periods):
        label = _label(first, last)
        titles.append(label)
        reports = {name: result['data'].get(f'{name}_{i}') for name in names}
        _link_accounts(reports.values(), result['data'].get('chart'))
        figures = [fact for name in names for fact in _facts(reports[name])]
        if view == 'TrialBalance' and len(periods) == 1 and reports.get('TrialBalance'):
            evidence = {'accounts': ledger_accounts(reports['TrialBalance']), 'figures': figures, 'note': label}
            explanation = ledger_answer(evidence, original or q)
            if explanation:
                reply, metrics = explanation
                state = dict(view=view, start=start, end=end, reports=[reports['TrialBalance']])
                return _reply(result, key, state, qb.REPORTS[view], [reply], metrics, [
                    'Which account is missing a number?', 'Show ledger accounts', 'Compare with the previous month'])
        by_label = {f['label']: f for f in figures}
        lists.append(figures)
        skipped = [qb.REPORTS[n] for n in names if reports[n] and reports[n]['empty']]
        if skipped:
            lines.append(f'{label} · QuickBooks returned no report rows for ' + ', '.join(skipped) + '.')
        if not i:
            if view == 'summary':
                metric_names = ['Income', 'Net income', 'Closing cash', 'Receivables']
            elif view == 'ProfitAndLoss':
                metric_names = ['Income', 'Gross profit', 'Operating expenses', 'Net income']
            else:
                metric_names = list(by_label)[:4]
            metrics = [metric(name, _number(by_label[name]), label) for name in metric_names if name in by_label]
        if view == 'summary':
            order = ['Income', 'Operating expenses', 'Net income', 'Closing cash', 'Receivables', 'Payables', 'Total assets']
            shown = [by_label[name] for name in order if name in by_label]
        else:
            shown = figures
        if shown and not expand and not past_due:
            basis = sorted({r['basis'] for r in reports.values() if r and r['basis']})
            lines.append(label + (' · ' + ', '.join(basis) if basis else '') + '\n' +
                         '\n'.join('• ' + f['label'] + '  ' + _number(f) for f in shown))
        if not i:
            if len(periods) == 1:
                lead = questions.answer(q, view, label, by_label, _money)
                if lead:
                    lines.insert(0, lead)
            lines.extend(_insight(by_label))
            if view in ('AgedReceivables', 'AgedReceivableDetail'):
                if has('invoices?', q):
                    lines.insert(0, 'I checked customer ageing. Balances may include entries besides invoices. '
                                 'Check transaction types and any credits in the detail sheet.')
                lines.extend(_ageing_evidence({**reports, 'Invoice': result['data'].get('Invoice')}))
            if ageing:
                totals, entries = ageing
                subject = 'customer' if totals == 'AgedReceivables' else 'supplier'
                if len(periods) == 1:
                    try:
                        if past_due:
                            late_check = balances.overdue(reports[totals], reports[entries], over_90=oldest)
                            balance_check = late_check.balance
                            lines.insert(0, late_check.explanation(_money))
                            metrics = late_check.metrics(_money)
                        else:
                            balance_check = balances.check(reports[totals], reports[entries])
                            lines.insert(0, balance_check.explanation(_money, expand=expand))
                        if expand and balance_check.matches:
                            amounts = balance_check.all
                            metrics = [metric('Net open', _money(amounts.net, balance_check.currency),
                                              'As of ' + balance_check.date),
                                       metric('Positive entries', str(amounts.above_zero), 'By open amount'),
                                       metric('Negative entries', str(amounts.below_zero), 'By open amount'),
                                       metric('Names matched', str(len(balance_check.expected)), 'Summary and detail')]
                    except balances.MissingEvidence as exc:
                        lines.insert(0, str(exc))
                if past_due and not late_check:
                    metrics = []
                if not past_due and not (expand and balance_check and balance_check.matches):
                    lines.append(_detail(reports[totals], q, group=subject))
                    if view == entries or has(TOP, q) or not reports[totals]:
                        lines.append(_detail(reports[entries], q))
            elif view in reports and (not figures or has(TOP, q)):
                lines.append(_detail(reports[view], q))
        for report in reports.values():
            if report:
                details.append(report)
    chart = None
    if len(lists) == 2:
        diffs = _movements(*lists)
        if diffs:
            selected = sorted(diffs, key=lambda item: item[0] not in
                              ('Income', 'Net income', 'Operating expenses', 'Closing cash', 'Receivables'))[:5]
            chart = _comparison(titles, selected)
            section = 'Expenses' if focus and has('expenses?', q) else 'Income' if focus and has('revenues?', q) else ''
            drivers = _drivers(details, periods, section=section)
            if section and not drivers:
                lines.insert(0, 'I found no changes on matched ' + section.lower() + ' accounts with amounts in both periods.')
            if drivers:
                lines.insert(0, drivers)
            comparison = [f'{label} ' + (('rose by ' if value > 0 else 'fell by ') + _money(abs(value), currency)
                                         if value else 'was unchanged') for label, value, currency, _, _ in selected]
            lines.insert(0, f'{titles[0]} compared with {titles[1]}\n' + '\n'.join('• ' + line for line in comparison))
        else:
            lines.append('I couldn’t match reported amounts in the same currency for both periods.')
    if focus:
        lines.insert(0, analysis.explain(focus, lists, titles, _money))
    if has(ADVICE, q) and lists and lists[0]:
        lines.insert(0, _review_steps(view, {f['label']: f for f in lists[0]}, bool(result['errors'])))
    status_title = qb.REPORTS.get(view, 'Financial overview')
    state = dict(view=view, start=start, end=end, reports=details, windows=periods)
    suggestions = ['Compare with the previous month', 'Show my biggest expenses', 'Generate management accounts for ' + start[:7]]
    if ageing:
        suggestions = ['QuickBooks payables detail', 'Compare with the previous month', 'Show QuickBooks cash flow']
        if view in AGEING[0]:
            suggestions = ['QuickBooks receivables detail', 'Prepare receivables for ' + start[:7], 'Show QuickBooks cash flow']
    if not start.endswith('-01') or start[:7] != end[:7]:
        suggestions = ['Compare with the same period last year', 'Show my biggest expenses', 'QuickBooks this month']
    if has(book_periods.QUARTER, q):
        lines.insert(0, 'I used calendar quarters. ' + ' compared with '.join(titles) + '.')
    if view == 'ProfitAndLoss':
        if focus:
            state['analysis'] = focus
        suggestions = ['Which expenses drove that change?', 'What was our net margin?', 'And gross margin?'] if (
            len(periods) == 2) else ['Compare with the previous month', 'What was our net margin?', 'Show my biggest expenses']
    if balance_check:
        state['balance_check'] = True
        if not expand and balance_check.matches:
            suggestions.insert(0, 'Show entries and offsets')
        if late_check:
            state['overdue'] = '91+' if oldest else 'all'
            status_title = 'Past due by ' + balance_check.party
        if balance_check.matches and not (late_check and oldest):
            suggestions.insert(1, 'Which ' + balance_check.party + 's are over 90 days late?')
    if view == 'summary':
        if len(periods) == 1 and details and start.endswith('-01') and start[:7] == end[:7]:
            suggestions[1] = 'What should I tell the CEO?'
        if not has(ADVICE, q):
            suggestions.insert(1, 'What stands out in these numbers?')
        lines.append('These are the company’s accounting reports. Finance has not verified a PSL close through this chat.')
    return _reply(result, key, state, status_title, lines, metrics, suggestions, comparison=chart)


def cached_reply(conversation, question, previous, key):
    """Only return an immediate answer when no network read is needed."""
    try:
        return handle(conversation, question, previous, key, cache_only=True)
    except books.ReadRequired:
        return None


def handle(conversation, question, previous, key, *, hint=None, cache_only=False):
    if conversation.persona != 'chidi':
        return None
    q = text(question)
    if has(r'write to|post (?:a|an|to|this)|sync to|delete|void|send to|edit|alter|modify|pay (?:a|the)|'
           r'create (?:a |an )?(?:invoice|transaction|account|journal|payment)|record (?:a |an )?(?:payment|journal)', q):
        return Reply('I have read-only access to QuickBooks. I can inspect the ledger or start a governed Finance task here.',
                     suggestions=['What can I start?', 'Show QuickBooks inventory'])
    view = _kind(q, previous, hint or {})
    if view == 'choose_party':
        return Reply('Which side should I check first? I keep customer and supplier balances separate.',
                     suggestions=['Which customers are overdue?', 'Which suppliers are overdue?'])
    fresh = has(REFRESH, q)
    if cache_only and fresh:
        return None
    if view == 'inventory':
        return _inventory(conversation, key, fresh, cache_only)
    if view == 'activity':
        return _latest_dates(conversation, key, fresh, cache_only)
    if view == 'Attachable' and has(INSPECT, q) and not has('list|file names|filenames|details only', q):
        return _inspect_files(conversation, key, previous, q, fresh, cache_only)
    focus = analysis.focus(q, previous) if view == 'ProfitAndLoss' else ''
    if view == 'ProfitAndLoss' and previous.get('view') == view and previous.get('analysis') and (
            has(REFRESH + '|' + book_periods.COMPARE + '|' + book_periods.WHEN, q)
            and not has(TOP + '|' + ADVICE + r'|profit\w*|loss|income|revenue|expenses?|costs?', q)):
        focus = focus or previous['analysis']
    try:
        if (focus and previous.get('view') in ('ProfitAndLoss', 'summary') and len(previous.get('windows', [])) == 2
                and not has(book_periods.WHEN + '|latest|now|previous period', q)):
            periods = previous['windows']
        elif (fresh and previous.get('view') == view and previous.get('windows')
                and not has(book_periods.WHEN + '|' + book_periods.COMPARE + '|all dates|all time|latest|now', q)):
            periods = previous['windows']
        else:
            if focus and (focus == 'movement' or has(analysis.MOVEMENT, q)) and not has(book_periods.COMPARE, q):
                q += ' compare'
            # A newly named month is the subject of its own movement. Only an explicit
            # comparison against that month should keep the preceding subject.
            independent = (focus == 'movement' and has(book_periods.MONTH + r'|20\d\d-\d\d|last month|this month', q)
                           and not has(r'compared? (?:with|to)|versus|vs|against|relative to', q))
            periods = _bounds(q, {} if independent else previous)
    except ValueError:
        return Reply('Which dates should I check? Give me a month or an exact range, such as “from 2026-10-05 to 2026-10-18”. '
                     'For a fiscal period, use its actual start and end dates.',
                     state={'view': view}, suggestions=['This month', 'Last month', 'Last calendar quarter'])
    if view in qb.ENTITIES:
        return _listing(conversation, key, view, periods, previous, q, fresh, cache_only)
    if fresh and previous.get('overdue') and view == previous.get('view') and not has(questions.LATE, q):
        q += ' over 90 days late' if previous['overdue'] == '91+' else ' past due'
    return _summarise(conversation, key, view, periods, q, fresh, cache_only, original=question, focus=focus)


def download(conversation, state):
    from apps.core.services import event
    if not state.get('pin') or not current(conversation, state):
        raise PermissionDenied
    layout = Layout()
    sheet = 'QuickBooks'
    layout.row(sheet, 1, ['PSL Finance', 'Sandbox' if state['sample'] else 'QuickBooks Online',
                          'Private accounting observation'], True)
    note = state.get('reading_note', '')
    layout.row(sheet, 2, ['Oldest reading' if note else 'Read on', state['as_of'],
                          'Figures are not an approved PSL report.', *([note] if note else [])])
    layout.row(sheet, 3, ['Coverage', 'Blank cells mean unknown. No amounts have been inferred.'])
    start, end = state.get('start'), state.get('end')
    if start and 'dated_counts' not in state:
        layout.row(sheet, 4, ['Period', start, end])
    if 'dated_counts' in state:
        layout.row(sheet, 4, ['Record type', 'From', 'Through', 'Transaction count'], True)
        for i, ((a, b), n) in enumerate(zip(state['windows'], state['dated_counts']), 5):
            layout.row(sheet, i, [qb.TRANSACTIONS[state['view']], a, b, n])
    if 'counts' in state:
        layout.row(sheet, 5, ['Record type', 'Count', 'Coverage'], True)
        for i, (name, n) in enumerate(state['counts'].items(), 6):
            label = qb.ENTITIES.get(name, 'Accounts including inactive')
            layout.row(sheet, i, [label, n, 'All dates' if name in qb.TRANSACTIONS else 'Company list'])
    if state.get('activity'):
        layout.row(sheet, 4, ['Transaction dates cannot confirm bank feed or reconciliation status.'])
        layout.row(sheet, 5, ['Record type', 'Transaction date', 'Coverage'], True)
        for i, reading in enumerate(state['activity'], 6):
            layout.row(sheet, i, reading)
    if state.get('items'):
        rows = state['items']
        fields = list(rows[0])
        layout.row('Records', 1, [s.title() for s in fields], True)
        for i, row in enumerate(rows, 2):
            def cell(field):
                value = row.get(field)
                if isinstance(value, list):
                    return ', '.join(value)
                if type(value) is bool:
                    return 'Yes' if value else 'No'
                if field in ('amount', 'balance') and value is not None:
                    return Decimal(value)
                return value
            layout.row('Records', i, [cell(k) for k in fields])
    for n, report in enumerate(state.get('reports', []), 1):
        name = qb.REPORTS[report['name']]
        tab = f'{n} {name}'[:31]
        layout.row(tab, 1, [name, report['start'] or 'As of', report['end'], report['currency'], report['basis']], True)
        numbered = report['name'] == 'TrialBalance' or any(row.get('account_code') for row in report['rows'])
        labels = ['Section', 'Account number'] if numbered else ['Section']
        layout.row(tab, 2, labels + [s or 'Account' for s, _ in report['columns']], True)
        if report['empty']:
            layout.row(tab, 3, ['No report rows returned'])
        for i, row in enumerate(report['rows'], 3):
            cells = [Decimal(v) if v is not None and report['columns'][j][1] == 'Money' else v
                     for j, v in enumerate(row['cells'])]
            prefix = [row['parent'] or row['section']]
            if numbered:
                prefix.append(row.get('account_code') or None)
            layout.row(tab, i, [*prefix, *cells], row['total'])
        layout.row(sheet, 5 + n, [name, report['start'] or 'As of', report['end'], report['currency'],
                                  'No data' if report['empty'] else str(len(report['rows'])) + ' lines'])
    if state.get('balance_check') and len(state.get('reports', [])) == 2:
        # Rebuild from the exact two authorised reports used on the turn, never a newer balance.
        balances.check(*state['reports']).write(layout)
        if state.get('overdue'):
            balances.overdue(*state['reports'], over_90=state['overdue'] == '91+').write(layout)
    blob = layout.render()
    if not current(conversation, state):
        raise PermissionDenied
    event(conversation.actor, conversation.case, 'finance.quickbooks_chat_export',
          view=state['view'], read_at=state['as_of'], period=end or '')
    return f'QuickBooks-{state["view"]}-{end or "inventory"}.xlsx', blob
