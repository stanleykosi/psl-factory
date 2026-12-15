"""Chidi's read-only client payment register. Received funds and applied amounts have separate sources."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, localcontext
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, F, OuterRef, Subquery
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.core.read_budget import ReadBudget, ReadLimit, limit_queries
from apps.core.read_observation import read_observation
from apps.core.workbench import granted
from apps.documents.contracts import digest
from apps.finance import cash, payments_overview as payments, signed_billing
from apps.finance.models import BillingCoverage, CashAssignment, CashReceipt, CashVerification
from apps.finance.psl_invoice_rules import RECEIPT_SOURCE
from . import chat_book_periods
from .chat_report_intents import MONTH
from .chat_types import Reply, link, metric, money


MODE = 'client_payments'
PAGE = 5
MORE = {'next', 'next payments', 'more payments', 'show more', 'next page', 'more'}
OTHER = re.compile(r'\b(?:quick books?|quickbooks?|qbo|intuit|payroll|salary|salaries|suppliers?|vendors?|'
                   r'overdue|unpaid|reminders?|invoices?|allocate|record|reverse|send|post|approve|match|'
                   r'apply|log|mark|capture|register|verify|validate|supply|confirm|cancel|attach|save|edit|'
                   r'reconcile|generate|draft|create|start|upload|download|reports?|forecast|expenses?)\b')
WHEN = re.compile(r'\b(?:today|yesterday|(?:this|last|previous|current|prior|next) (?:month|quarter|year)|'
                  r'month to date|year to date|mtd|ytd|q[1-4](?: 20\d\d)?|(?:' + MONTH + r')(?: 20\d\d)?|'
                  r'20\d\d(?: \d{1,2})?)\b')
PAYMENT = re.compile(
    r'(?:(?:how much|what) (?:did|has|have)|has|have|did|when did) (?P<who>.+?) '
    r'(?:pay|paid|send|sent|transfer|transferred)(?: us| psl)?(?: yet| so far| already)?'
    r'|(?:what|which) payments? (?:did|has|have) (?P<made_by>.+?) (?:make|made)'
    r'|(?:(?:how much )?(?:did we (?:get|receive)|have we received)(?: anything| any payments?| a payment)?'
    r'|(?:what |any |all |the |client |recorded |total ){0,6}(?:payments?|receipts?|payment history)'
    r'(?: received| made)?)(?: (?:from|for|by)(?: the client)? (?P<from_client>.+))?'
    r'|(?P<owner>.+?)(?: s)? (?:payments?|payment history|receipts?)'
    r'|(?P<payer>.+?) (?:has )?(?:paid|payments made)(?: us)?')
INTRO = re.compile(r'^(?:(?:chidi|please|can you|could you|would you|show me|show|check|tell me|give me|list) )+')
ASK = {'they', 'them', 'it', 'client', 'the client', 'a client', 'customer', 'the customer', 'a customer', 'this client', 'this customer'}


def _terms(q, previous):
    """Recognise only a payment enquiry, a bounded follow-up, or a reply to a client prompt."""
    active = previous.get('mode') == MODE
    if active and q in MORE:
        return '', '', 'next'
    if not q or len(q) > 280 or '#' in q or OTHER.search(q):
        return None
    q = INTRO.sub('', q).removesuffix(' please')
    if q in ('payment', 'a payment', 'bank payment', 'cash receipt', 'payment status'):
        return None
    when = ' '.join(WHEN.findall(q))
    body = ' '.join(WHEN.sub(' ', q).split())
    body = re.sub(r'^(?:in|for|during|s) | (?:for|in|during|on)(?: the month of)?$', '', body)
    match = PAYMENT.fullmatch(body)
    if match:
        term = next((v for v in match.groups() if v), '')
        if active and term in ('they', 'them', 'it') and previous.get('term'):
            return '', when, 'period'
        return ('' if term in ASK else term), when, 'ask'
    if active and when and body in ('', 'and', 'what about', 'how about', 'for', 'in'):
        return '', when, 'period'
    if (active and previous.get('choose') and 0 < len(body) <= 100 and len(body.split()) <= 12
            and not re.search(r'\b(?:what|why|how|where|which|who|can|help|yes|no|thanks|stop|dashboard|projects?|tasks?|assignments?)\b', body)):
        return body.removeprefix('from '), when, 'choice'
    return None


def request(q, previous):
    return _terms(q, previous) is not None


def _period(when, today, previous):
    from .chat_books import period_bounds

    if when in ('today', 'yesterday'):
        day = (today - timedelta(days=when == 'yesterday')).isoformat()
        return day, day
    when = re.sub(r'\b(20\d\d) (\d{1,2})\b', r'\1-\2', when)
    spans = chat_book_periods.bounds(when or 'this month', previous, today, period_bounds)
    if len(spans) != 1:
        raise ValueError
    return spans[0]


def _name(text):
    return ' '.join(re.sub(r'[\W_]+', ' ', text.casefold()).split())


def _clients(actor, scope, term, budget):
    """Treat customer keys as identities. A partial name can select only one distinct authorised key."""
    needle = max(term.split(), key=len)
    keys = BillingCoverage.objects.filter(customer__icontains=needle)
    reports = CashReceipt.objects.filter(payload__customer__icontains=needle)
    allowed = scope.filter(pk__in=granted(actor, ['finance.read'])).filter(
        Exists(keys.filter(case_id=OuterRef('pk'))) | Exists(reports.filter(case_id=OuterRef('pk'))))
    cases, scopes = {}, {}
    for case in budget.take(allowed.order_by('pk'), 20):
        try:
            scopes[case.pk] = payments.case_scope(actor, case, budget)
        except (PermissionDenied, ValidationError):
            continue
        cases[case.pk] = case
    pairs = budget.take(keys.filter(case_id__in=cases).values_list('case_id', 'customer').distinct(), 100)
    pairs += budget.take(reports.filter(case_id__in=cases).values_list('case_id', 'payload__customer').distinct(), 100)
    choices = defaultdict(list)
    for project, customer in sorted(set(pairs)):
        if customer and f' {term} ' in f' {_name(customer)} ':
            choices[customer].append(cases[project])
    exact = [key for key in choices if _name(key) == term]
    if len(exact) == 1:
        choices = {exact[0]: choices[exact[0]]}
    if not choices:
        raise PermissionDenied
    return choices, scopes


def _invoices(projects, customer, scopes, today, budget):
    rows, issued, stages = [], defaultdict(set), []
    doubtful = set()
    invoices = payments.invoice_rows(projects, '', None).filter(
        preparation__coverage__customer=customer).annotate(stage=F('preparation__snapshot__stage'))
    for invoice in budget.take(invoices, 50):
        observed = payments.observation(invoice, scopes[invoice.case_id], today, budget)
        if observed['key'] == 'voided':
            continue
        if observed['key'] == 'unknown':
            doubtful.add(invoice.case_id)
        if invoice.preparation.kind == signed_billing.KIND and observed['issue_id']:
            issued[invoice.case_id].add((invoice.preparation.coverage_id, invoice.stage))
        due = signed_billing.due(invoice, invoice.invoiceissue) if observed['issue_id'] else None
        rows.append(dict(observed, due=due))
    for case in projects:
        if case.pk in doubtful:
            continue
        coverage, terms = signed_billing.record(case)
        if (not coverage or coverage.customer != customer or coverage.evidence.case_id != case.pk
                or len(terms['stages']) > 40):
            continue
        following = next((s for s in signed_billing.stages(coverage, terms)
                          if (coverage.pk, s['position']) not in issued[case.pk]), None)
        if following:
            name = following['name']
            timing = f" · planned {following['plan_date']:%d %b %Y}" if following['plan_date'] else ''
            stage_amount = money(terms['currency'], following['amount'])
            stages.append(f"{terms['project']} · {name} · {stage_amount}{timing}")
        else:
            stages.append(f"{terms['project']} · all signed stages invoiced")
    return rows, stages


def _received(payload):
    try:
        stamp = parse_datetime(payload.get('received_at') or '')
    except (TypeError, ValueError):
        return None
    return timezone.localdate(stamp) if stamp and timezone.is_aware(stamp) else None


def _receipts(projects, customer, start, end, invoices, budget):
    from apps.core.factory_api.invoice_stations import PAID_DETAIL

    reports = CashReceipt.objects.filter(case__in=projects, payload__customer=customer)
    unchecked = reports.filter(~Exists(CashVerification.objects.filter(receipt_id=OuterRef('pk'))))
    pending = missing = 0
    for payload in budget.take(unchecked.values_list('payload', flat=True), 100):
        received = _received(payload)
        if not received:
            missing += 1
        elif start <= received <= end:
            pending += 1

    assignment = CashAssignment.objects.filter(receipt_id=OuterRef('receipt_id')).order_by('-pk')
    active = CashVerification.objects.filter(receipt__in=reports, cashreversal__isnull=True).select_related(
        'receipt__actor', 'successor', 'reported_amount').annotate(details=Subquery(assignment.values('reason')[:1]))
    lots = {}
    for lot in budget.take(active.order_by('pk'), 300):
        payload = cash.lot_payload(lot)
        received = _received(payload)
        if not received:
            missing += 1
        elif start <= received <= end:
            lots[lot.pk] = lot, payload, received

    invoices_by_issue = {row['issue_id']: row for row in invoices if row['issue_id']}
    amounts = defaultdict(Decimal)
    refs = defaultdict(dict)
    applied = cash.allocations().filter(lot_id__in=lots).order_by('pk')
    for lot_id, issue_id, amount in budget.take(applied.values_list('lot_id', 'issue_id', 'amount'), 600):
        invoice = invoices_by_issue.get(issue_id)
        if not invoice:
            raise ValidationError('The payment and invoice records require reconciliation.')
        amounts[lot_id] += amount
        refs[lot_id][invoice['reference']] = invoice['records']

    totals, rows = defaultdict(lambda: [Decimal(0), Decimal(0)]), []
    for pk, (lot, payload, received) in lots.items():
        if amounts[pk] > lot.amount:
            raise ValidationError('Allocations exceed the verified amount.')
        actor = lot.receipt.actor
        by = actor.get_full_name() or actor.get_username()
        currency = payload['currency']
        detail = PAID_DETAIL.search(lot.details or '') if lot.receipt.source == RECEIPT_SOURCE else None
        how = detail['how'] if detail else 'Method unavailable'
        reference = detail['reference'] if detail else payload['transaction_ref']
        group = totals[currency, payload['amount_basis']]
        group[0] += lot.amount
        group[1] += amounts[pk]
        linked = list(refs[pk])
        allocation = 'Unapplied'
        if linked:
            allocation = f"Applied {money(currency, amounts[pk])} to {', '.join(linked[:3])}"
            if len(linked) > 3:
                allocation += f' and {len(linked)-3} more'
        if linked and amounts[pk] < lot.amount:
            allocation += f' · {money(currency, lot.amount - amounts[pk])} unapplied'
        caption = (f'{received:%d %b %Y} · {money(currency, lot.amount)} · {how}\n'
                   f'Ref {reference} · recorded by {by} · receipt #{lot.receipt_id}\n{allocation}')
        url = next(iter(refs[pk].values()), f'/projects/{lot.receipt.case_id}/money')
        rows.append((received.isoformat(), pk, caption, url))
    return sorted(rows, reverse=True), totals, pending, missing


def _basis(key):
    return {'gross_including_tax': 'gross', 'net_exclusive': 'net', 'net_excluding_tax': 'net'}.get(key, 'basis unknown')


def _facts(projects, customer, scopes, start, end, today, budget):
    invoices, stages = _invoices(projects, customer, scopes, today, budget)
    rows, totals, pending, missing = _receipts(projects, customer, start, end, invoices, budget)
    received = []
    for (currency, basis), (amount, applied) in sorted(totals.items()):
        label = f' ({_basis(basis)})' if len(totals) > 1 else ''
        received.append(f'{money(currency, amount)} received{label} · {money(currency, applied)} applied to invoices')
    balances = list(payments.recorded_totals(invoices))
    owed = []
    for group in balances:
        currency, amount = group['currency'], group['owed']
        label = f" ({_basis(group['basis'])})" if len(balances) > 1 else ''
        owed.append((money(currency, amount) if amount is not None else f'{currency} unknown') + label)
    bills = []
    for row in invoices:
        if row['owed'] == 0:
            continue
        amount = money(row['currency'], row['owed']) if row['owed'] is not None else 'Balance unknown'
        due = f"due {row['due']:%d %b %Y}" if row['due'] else 'due date unavailable'
        bills.append((f"{row['reference']} · {amount} · {due}", row['records']))
    return dict(customer=customer, rows=rows, received=received, owed=owed, pending=pending, missing=missing,
                bills=bills, stages=stages, unknown=any(r['owed'] is None for r in invoices))


@read_observation
def _read(conversation, scope, term, start, end):
    today = timezone.localdate()
    actor, anchor = conversation.actor, conversation.case
    if (conversation.persona != 'chidi' or actor.pk != conversation.actor_id or not actor.is_active
            or not term or not start <= end <= today.isoformat()):
        raise PermissionDenied
    scope = scope.filter(tenant=anchor.tenant, synthetic=anchor.synthetic)
    if conversation.scope == 'project':
        scope = scope.filter(pk=anchor.pk)
    cache = getattr(conversation, '_chat_read_cache', {})
    key = (MODE, str(conversation.pk), actor.pk, str(anchor.pk), conversation.scope, today.isoformat(), term, start, end)
    if key in cache:
        return cache[key]
    budget = ReadBudget()
    with limit_queries(400), localcontext() as context:
        context.prec = 512
        choices, scopes = _clients(conversation.actor, scope, term, budget)
        if len(choices) > 1:
            data = dict(choices=sorted(choices))
        else:
            customer, projects = next(iter(choices.items()))
            data = _facts(projects, customer, scopes, date.fromisoformat(start), date.fromisoformat(end), today, budget)
    pin = digest([key, sorted(str(case_id) for case_id in scopes), data])
    cache[key] = (pin, data)
    return pin, data


def current(conversation, scope, state):
    if state.get('mode') != MODE or not state.get('pin'):
        return False
    try:
        return state['pin'] == _read(conversation, scope, state['term'], state['start'], state['end'])[0]
    except (KeyError, TypeError, ValueError, PermissionDenied, ValidationError, ReadLimit):
        return False


def _book_lookup(conversation, start, end):
    from .chat_books import can_read
    # A payment in the external ledger is independent of any PSL receipt.
    # The suggestion opens the company list, with no asserted customer match.
    if start == end or not can_read(conversation):
        return []
    return [f'List QuickBooks payments from {start} to {end}']


def _display(conversation, data, state):
    start, end = date.fromisoformat(state['start']), date.fromisoformat(state['end'])
    period = f'{start:%d %b %Y} – {end:%d %b %Y}' if start != end else f'{start:%d %b %Y}'
    if 'choices' in data:
        names = data['choices'][:5]
        state['choose'] = True
        return Reply(f'Which client did you mean for {period}? I found ' + ', '.join(names) + '.',
                     title='Choose a client', state=state, suggestions=names[:3])
    rows = data['rows']
    offset = state['offset']
    more = offset + PAGE < len(rows)
    lines = [f"{data['customer']} · {period}"]
    if rows:
        lines.extend(data['received'])
    else:
        lines.append('I found no verified Finance receipts for this period in the records you can see. '
                     'A payment could still be unrecorded.')
    if data['pending']:
        lines.append(f"Awaiting verification · {data['pending']} reported. I’ve left them out of the totals.")
    if data['missing']:
        lines.append(f"Missing a reliable receipt date · {data['missing']} excluded.")
    links = {}
    for i, (_, _, caption, url) in enumerate(rows[offset:offset+PAGE], offset+1):
        lines.append(f'{i}. {caption}')
        links.setdefault(url, link(f'View record {i}', url))
    if more or offset:
        lines.append(f'Showing {offset+1}–{min(offset+PAGE, len(rows))} of {len(rows)}. Totals cover the whole period.')
    balance = ', '.join(data['owed']) or 'unknown · no issued invoices available'
    lines.append(f'Still owed on issued invoices as of {timezone.localdate():%d %b %Y} · {balance}')
    for caption, url in data['bills'][:3]:
        lines.append(caption)
        links.setdefault(url, link(caption.split(' · ')[0], url))
    if len(data['bills']) > 3:
        lines.append(f"{len(data['bills'])-3} more open balances in Finance.")
    if data['stages']:
        lines.append('Next billing stage\n' + '\n'.join(data['stages'][:3]))
    else:
        lines.append('Next billing stage · no current signed schedule confirmed.')
    lines.append('I haven’t matched QuickBooks payments against these Finance receipts.')
    links.setdefault('/finance/payments', link('Payment register', '/finance/payments'))
    incomplete = data['unknown'] or data['pending'] or data['missing'] or not data['owed']
    return Reply('\n\n'.join(lines), title='Client payments', status='Partial check' if incomplete else 'Checked',
                 state=state, links=list(links.values())[:6],
                 metrics=[metric('Verified receipts', len(rows), 'In this period'),
                          metric('Still owed', balance, 'Current invoice balances')],
                 suggestions=[*(['Next payments'] if more else []), 'Last month',
                              *_book_lookup(conversation, state['start'], state['end'])])


def reply(conversation, scope, q, previous):
    parsed = _terms(q, previous)
    if not parsed or conversation.persona != 'chidi':
        return Reply('That isn’t available to you.')
    term, when, action = parsed
    prior = previous if previous.get('mode') == MODE else {}
    if action in ('next', 'period', 'choice') and prior.get('pin') and not current(conversation, scope, prior):
        return Reply('The payment records or your access changed. Please name the client again for a fresh check.')
    if action in ('next', 'period'):
        term = prior.get('term', '')
    try:
        if not when and action in ('choice', 'next'):
            start, end = prior['start'], prior['end']
        else:
            start, end = _period(when, timezone.localdate(), prior if action == 'period' else {})
    except (ValueError, KeyError):
        return Reply('Which single month should I check? Include the client and month, for example “April payments from Acme”.')
    term = _name(term)
    state = dict(mode=MODE, term=term, start=start, end=end, offset=0)
    if not term:
        return Reply('Which client should I check? Give me the name or the customer reference.',
                     title='Payment history', state=dict(state, choose=True))
    try:
        pin, data = _read(conversation, scope, term, start, end)
    except PermissionDenied:
        return Reply('I couldn’t verify that client in the PSL payment records you can access. '
                     'Check the name or give me the full customer reference.',
                     suggestions=[*_book_lookup(conversation, start, end), 'Show unpaid invoices'])
    except ReadLimit:
        return Reply('The register is too large for one check. Open the project or use the full client name.',
                     links=[link('Payment register', '/finance/payments')])
    except ValidationError:
        return Reply('The payment and invoice records need reconciliation before I can give you a total.',
                     links=[link('Payment register', '/finance/payments')])
    state['pin'] = pin
    if action == 'next' and 'rows' in data:
        state['offset'] = prior.get('offset', 0) + PAGE
        if state['offset'] >= len(data['rows']):
            return Reply('That was the last verified payment for the selected period.', state=prior)
    return _display(conversation, data, state)
