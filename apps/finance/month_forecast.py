"""Chidi's cash forecast for the month, drafted from records the factory already holds.

The forecast on month M's hub starts on the first day of month M+1, from month M's closing balances, and covers three calendar months
(design engineer, Dec 2026). Opening cash is each Bank account in the month's stored QuickBooks read (never a new call). Money in is the
invoices issued and outstanding at that same close that the Finance Lead may read, on their due date. Money out is only what records show; the
factory holds none, so it is unknown, never 0. Everything goes through the forecast line's own validator and service
(`apps.finance.forecast.capture`); nothing here reviews, releases or moves money.

An invoice on the workspace itself is a `receivable` item, checked against the invoice by the forecast. An invoice on a project cannot be
(a receivable must be on the forecast's own case, and that check stays): it is other money in, named by its invoice, chosen with the same
project access as the receivables schedule (`report_register.project_scope`). Each issued invoice is one item.
"""
import json
import uuid
from copy import deepcopy
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Evidence
from apps.core.read_observation import observed_value
from apps.core.services import add_evidence, event
from apps.identity.services import require

from . import cash, intuit_connection, month_books, report_ledger, report_register, revenue, signed_billing
from .models import ForecastItemSupport, ForecastMatch, ForecastScenario, InvoiceIssue
from .report_calculations import period_after, period_start
from .report_models import ReportLedgerReading

MONTHS = 3
LIMIT = 100                      # the forecast's own limit on items and on opening accounts
ADDED_KIND = 'forecast_added_row'
INPUT_KIND = 'forecast_input'
NO_PAYMENTS = 'Chidi has no record of planned payments yet.'
ONLY_INVOICES = 'Money in covers invoices outstanding at the opening date. Later invoices and project receipts are outside this snapshot.'
DIRECTIONS = {'in': 'other_inflow', 'out': 'outflow'}


def number(value):
    """An amount without trailing zeros: the forecast keeps the text, and the page shows it in its input."""
    whole, _, fraction = format(value, 'f').partition('.')
    return (whole + '.' + fraction.rstrip('0')).rstrip('.')


def reference(period):
    return f'cash-forecast-{period}'


def start_day(period):
    return period_start(period_after(period_start(period), 1))


def months(period):
    return [period_after(period_start(period), n) for n in range(1, MONTHS + 1)]


def _day(value):
    return f'{value.day} {value:%B %Y}'


def basis_line(as_of):
    closing = as_of - timedelta(days=1)
    return f'From {_day(as_of)}, using the balances at {closing.day} {closing:%B}.'


def offer(actor, case, period):
    """Read only. None when Chidi has no usable read of the month's books; else {'ready': True, 'text'} or {'ready': False, 'text'}."""
    found = month_books.current(actor, case, period)
    starts = start_day(period)
    if not found:
        return None
    if starts > timezone.localdate():
        return {'ready': False, 'text': f'This forecast can start on {_day(starts)}, from the balances at the end of '
                                         f'{period_start(period):%B}.'}
    data = found[1].payload
    if not data['complete'] or data['through'] != (starts - timedelta(days=1)).isoformat():
        read_to = date.fromisoformat(data['through'])
        return {'ready': False, 'text': f'Chidi has read {period_start(period):%B} only up to {_day(read_to)}. Read the books again for '
                                         'the closing balances.'}
    if not any(a['type'] == 'Bank' for a in data['accounts']):
        return {'ready': False, 'text': 'The books Chidi read have no bank account, so there is no opening cash.'}
    return {'ready': True, 'text': basis_line(starts)}


def _outstanding_at(issue, cutoff):
    """Replay the same exclusive cutoff as the receivables report, including reversals only when already recorded."""
    return cash.open_amount(issue, cutoff=cutoff)


def _invoices(actor, case, starts, ending):
    """Opening receivables, including projects whose later receipts are outside the workspace actuals ledger."""
    cutoff = datetime.combine(starts, time.min, revenue.ZONE)
    rows = InvoiceIssue.objects.filter(created_at__lt=cutoff, invoice__case__in=report_register.project_scope(actor, case)).select_related(
        'invoice__case', 'invoice__preparation__coverage', 'number').order_by('pk')
    owed, left = [], []
    for issue in rows:
        amount = _outstanding_at(issue, cutoff)
        if amount <= 0:
            continue
        invoice, named = issue.invoice, invoice_number(issue)
        due = signed_billing.due(invoice, issue)
        if invoice.currency != 'NGN':
            left.append(f'Invoice {named} is in {invoice.currency}. No currency is converted.')
        elif invoice.amount_basis != 'gross_including_tax':
            left.append(f'Invoice {named} does not give its amount with tax included.')
        elif due is None:
            left.append(f'Invoice {named} has no due date.')
        elif due >= ending:
            left.append(f'Invoice {named} is due on {_day(due)}, after this forecast ends.')
        else:
            owed.append((issue, amount, due))
    return owed, left


def invoice_number(issue):
    printed = getattr(issue, 'number', None)
    return printed.number if printed else issue.invoice.reference


def _omissions(lines):
    """The forecast keeps at most 100 short lines."""
    lines = [line[:500] for line in lines]
    return lines if len(lines) <= LIMIT else lines[:LIMIT - 1] + [f'{len(lines) - LIMIT + 1} more records are left out.']


def _opening(actor, case, read, starts):
    openings, left = [], []
    for account in read.payload['accounts']:
        if account['type'] != 'Bank':
            continue
        if account.get('currency') not in (None, 'NGN'):
            left.append(f'Bank account {account["name"]} is in {account["currency"]}. No currency is converted.')
            continue
        # The balance at the start of the first day is the closing balance of the day before. No balance stays unknown, never 0.
        body = {'account': month_books.account_key(account), 'amount': account['closing'], 'observed_on': starts.isoformat(),
                'cutoff': 'start_of_day'}
        proof = add_evidence(actor, case.pk, 'forecast_opening', json.dumps(body, sort_keys=True), month_books.origin(read))
        openings.append(dict(body, evidence_id=proof.pk))
    if not openings:
        raise ValidationError('The books Chidi read have no naira bank account, so there is no opening cash.')
    if len(openings) > LIMIT:
        raise ValidationError('The books have more bank accounts than one forecast holds.')
    return openings, left


def _existing(case, period, read):
    return ForecastScenario.objects.filter(case=case, reference=reference(period), evidence__source=month_books.origin(read)
                                           ).order_by('-number').first()


@transaction.atomic
def prepare(actor, case, period):
    """Chidi's forecast scenario for the month's stored read. One per read; the same one is returned when asked again."""
    from apps.core.models import Case
    from . import forecast

    case = Case.objects.select_for_update().get(pk=case.pk)
    require(actor, case, 'finance.forecast.capture')
    offered = offer(actor, case, period)
    if offered is None:
        raise ValidationError(f'Chidi has not read the books for {month_books.month_label(period)}, so it cannot start the forecast.')
    if not offered['ready']:
        raise ValidationError(offered['text'])
    _, read = month_books.current(actor, case, period)
    found = _existing(case, period, read)
    if found:
        return found
    starts, horizon = start_day(period), months(period)
    openings, left = _opening(actor, case, read, starts)
    owed, more = _invoices(actor, case, starts, period_start(period_after(period_start(horizon[-1]), 1)))
    if len(owed) > LIMIT:
        raise ValidationError('There are more unpaid invoices than one forecast holds (100).')
    items = []
    if owed:
        snapshot = add_evidence(actor, case.pk, 'forecast_receivables', json.dumps(
            [{'invoice': invoice_number(i), 'amount': number(amount), 'due': due.isoformat()} for i, amount, due in owed], sort_keys=True),
            month_books.origin(read))
    for issue, amount, due in owed:
        here = issue.invoice.case_id == case.pk
        items.append({'key': f'invoice-{issue.pk}', 'kind': 'receivable' if here else 'other_inflow', 'source_ref': f'invoice:{issue.pk}',
                      'owner': 'finance', 'amount': number(amount), 'expected_on': due.isoformat(), 'original_due': due.isoformat(),
                      'issue_id': issue.pk if here else None, 'evidence_id': snapshot.pk, 'commitment': 'forecast_only'})
    value = {'entity': 'books', 'currency': 'NGN', 'basis': 'gross_cash', 'as_of': starts.isoformat(), 'months': horizon,
             'coverage': {'accounts': [o['account'] for o in openings], 'inflows': 'partial' if items else 'unknown', 'outflows': 'unknown',
                          'omissions': _omissions([NO_PAYMENTS, ONLY_INVOICES, *left, *more])},
             'openings': openings, 'items': items, 'rollover': []}
    proof = add_evidence(actor, case.pk, INPUT_KIND, json.dumps(value, sort_keys=True), month_books.origin(read))
    case.refresh_from_db(fields=['revision'])
    return forecast.capture(actor, case.pk, reference(period), proof.pk, f'Drafted by Chidi from the books for '
                            f'{month_books.month_label(period)} and the unpaid invoices.', case.revision, month_opening=True)


def selection_of(scenario):
    """The line's own start value for a scenario."""
    from apps.workflows.factory_forecast_sources import PROTOCOL
    payload = scenario.payload
    ids = sorted({scenario.evidence_id, *(row['evidence_id'] for row in payload['openings'] + payload['items'])})
    from .forecast_documents import template_for
    return {'value': {'protocol': PROTOCOL, 'scenario_id': scenario.pk, 'as_of': payload['as_of'], 'months': payload['months'],
                      'source_ids': ids, 'template_id': template_for(scenario.case), 'audience': 'internal'}}


def drafted(scenario):
    return month_books.made_by_chidi(scenario.evidence)


def period_of(scenario):
    """The monthly page a scenario belongs to. Chidi's draft starts the month after the page it was made on, so it belongs to the
    month before its first month; a supplied forecast belongs to the month it starts in. Every month lookup uses this."""
    first = (scenario.payload.get('months') or [''])[0]
    return period_after(period_start(first), -1) if first and drafted(scenario) else first


# --- months nothing is recorded for -------------------------------------------------------------------------------------------------------

def unrecorded(payload):
    """{'inflow': [months], 'outflow': [months]}: the months with no row in that direction while its coverage is not complete.

    Such a month is unknown, not 0 (a drafted forecast only: what a supplied file calculates is unchanged). Finance settles it with a row,
    of ₦0 when she expects nothing."""
    from .forecast import stored_month
    out = {}
    for direction in ('inflow', 'outflow'):
        dated = {stored_month(i['expected_on']) for i in payload['items']
                 if (i['kind'] == 'outflow') == (direction == 'outflow') and i['expected_on']}
        out[direction] = [] if payload['coverage'][direction + 's'] == 'complete' else [m for m in payload['months'] if m not in dated]
    return out


def _listed(values):
    names = [f'{period_start(value):%B %Y}' for value in values]
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def asks(payload, labels):
    """What Finance still has to say before every month can be known, in plain words."""
    from .forecast import stored_month
    out = []
    for item in payload['items']:
        on = item['expected_on']
        if on and date.fromisoformat(on) < date.fromisoformat(payload['as_of']) and stored_month(on) not in payload['months']:
            out.append(f'{labels.get(item["key"], item["key"])} was due on {_day(date.fromisoformat(on))}, before this forecast starts. '
                       'Give it a new expected date.')
    missing = unrecorded(payload)
    for direction, words, row in (('inflow', 'money in', 'a receipt'), ('outflow', 'money out', 'a payment')):
        if missing[direction]:
            several = len(missing[direction]) > 1
            out.append(f'No {words} recorded for {_listed(missing[direction])}. Add {row}{" for each" if several else ""}, or add ₦0 '
                       f'{"where" if several else "if"} you expect none.')
    return out


# --- the names the pages show -------------------------------------------------------------------------------------------------------------

def added_rows(scenario):
    """{item key: what Finance said it is} for the rows Finance added."""
    return deepcopy(observed_value(('forecast.added-rows', scenario.pk), lambda: _added_rows(scenario)))


def _added_rows(scenario):
    ids = {i['evidence_id']: i['key'] for i in scenario.payload['items']}
    out = {}
    for proof in Evidence.objects.filter(case=scenario.case, pk__in=ids, kind=ADDED_KIND):
        out[ids[proof.pk]] = json.loads(proof.body)
    return out


def opening_changed(scenario):
    # Preserve the signed hash. A newer complete reading is independent evidence
    # that the opening source was corrected, even when no scenario was recaptured.
    if not drafted(scenario):
        return False
    pk = scenario.evidence.source[len(month_books.ORIGIN):].split(':', 1)[0]
    source = ReportLedgerReading.objects.filter(case=scenario.case, pk=int(pk), lane='company').first() if pk.isdigit() else None
    if not source:
        return True
    latest = ReportLedgerReading.objects.filter(case=scenario.case, period=source.period, lane='company', pk__gt=source.pk,
                                                  payload__complete=True).exclude(payload__has_key='error').order_by('-pk').first()
    if not latest:
        return False

    # Connecting the same QuickBooks company again is not a change in its books.
    if latest.grant != source.grant and not {latest.grant, source.grant} <= report_ledger.company_grants(scenario.case, intuit_connection.options()):
        return True
    # Every account that is a bank or owed account in either reading, by account id, so one QuickBooks reclassifies into those is
    # compared too. A new name, and an account with nothing in it, change no figure.
    chosen = {a['id'] for read in (source, latest) for a in read.payload['accounts'] if a['type'] == 'Bank' or _owed_side(a)}

    def balances(read):
        out = {}
        for a in read.payload['accounts']:
            closing = None if a.get('closing') in (None, '') else Decimal(a['closing'])
            if a['id'] in chosen and closing != 0:
                out[a['id']] = (a['type'], a.get('currency'), closing)
        return out

    return balances(latest) != balances(source)


def _accounts(scenario):
    """The accounts in the read Chidi drafted from; none for a supplied forecast."""
    if not drafted(scenario):
        return []
    pk = scenario.evidence.source[len(month_books.ORIGIN):].split(':', 1)[0]
    read = ReportLedgerReading.objects.filter(case=scenario.case, pk=int(pk)).first() if pk.isdigit() else None
    return read.payload.get('accounts', []) if read else []


def account_labels(scenario):
    """{account key: its name in the books}; empty for a supplied forecast."""
    return {month_books.account_key(a): a['name'] for a in _accounts(scenario) if a.get('name')}


# QuickBooks' own two types, and the side each sits on (debits are positive in the read).
OWED_TYPES = {'Accounts Receivable': 'in', 'Accounts Payable': 'out'}
OWED_NAMES = (('receivable', 'in'), ('payable', 'out'))


def _owed_side(account):
    name = account.get('name') or account.get('number') or month_books.account_key(account)
    return OWED_TYPES.get(account.get('type')) or next(
        (direction for word, direction in OWED_NAMES if word in name.casefold()), None)


def in_the_books(scenario):
    """What the books showed as owed to and owed by the company when the forecast starts, not placed in any month (24 Dec 2026, P75).

    Balances only: none is placed, totalled or netted, and no date is guessed. QuickBooks' receivable and payable accounts are listed as
    such; other accounts whose name says receivable or payable are listed to be checked. A nil balance is not listed.
    """
    invoices = sum(i['source_ref'].startswith('invoice:') for i in scenario.payload['items'])
    from .forecast import amount_sum, stored_month
    added = added_rows(scenario)
    placed = {}
    for item in scenario.payload['items']:
        key = added.get(item['key'], {}).get('book_key')
        if key and item['amount'] is not None and item['expected_on'] and stored_month(item['expected_on']) in scenario.payload['months']:
            direction = 'out' if item['kind'] == 'outflow' else 'in'
            placed.setdefault((key, direction), []).append(Decimal(item['amount']))
    out = []
    for account in _accounts(scenario):
        name = account.get('name') or account.get('number') or month_books.account_key(account)
        side = OWED_TYPES.get(account.get('type'))
        direction = _owed_side(account)
        if direction is None or account.get('type') == 'Bank' or account.get('closing') in (None, ''):
            continue
        balance = Decimal(account['closing'])
        if not balance:
            continue
        notes = []
        # A customer balance in credit, or a supplier balance in debit, is not money the usual way round.
        if (balance < 0) == (direction == 'in'):
            notes.append('The books show this the other way round, for example paid ahead.')
            direction = None
        if account.get('currency') not in (None, 'NGN'):
            notes.append(f'It is in {account["currency"]}. No currency is converted.')
            direction = None
        if side == 'in' and invoices:
            notes.append(f'It may include the {invoices} invoice{"" if invoices == 1 else "s"} already in this forecast. Check before you add it.')
        key = str(account['id'])
        allocated = amount_sum(placed.get((key, direction), ()))
        remaining = amount_sum([balance.copy_abs(), allocated.copy_negate()])
        excess = remaining < 0
        if excess:
            notes.append(f'The amount placed exceeds the book balance by ₦{number(remaining.copy_abs())}. Correct the linked rows.')
        out.append({'key': key, 'account': name, 'balance': number(balance.copy_abs()), 'direction': direction,
                    'remaining': number(max(remaining, Decimal(0))), 'excess': excess,
                    'group': 'owed' if side else 'check', 'note': ' '.join(notes) or None, 'added': remaining == 0})
    return out


def item_labels(actor, scenario):
    """{item key: plain name}. An invoice is named only to a reader who may read its project."""
    labels = {key: body['what'] for key, body in added_rows(scenario).items()}
    if not drafted(scenario):
        return labels
    issues = {i['key']: int(i['source_ref'].split(':', 1)[1]) for i in scenario.payload['items'] if i['source_ref'].startswith('invoice:')}
    try:
        projects = report_register.project_scope(actor, scenario.case)
        rows = {r.pk: r for r in InvoiceIssue.objects.filter(pk__in=issues.values(), invoice__case__in=projects).select_related(
            'invoice__preparation__coverage', 'number')}
    except (PermissionDenied, ValidationError):
        rows = {}
    for key, pk in issues.items():
        issue = rows.get(pk)
        if issue is None:
            labels[key] = 'An invoice on a project you can’t open'
        else:
            customer = issue.invoice.preparation.coverage.customer
            labels[key] = f'Invoice {invoice_number(issue)}' + (f' · {customer}' if customer else '')
    return labels


# --- the rows Finance adds ----------------------------------------------------------------------------------------------------------------

def _row_body(row):
    return {k: row[k] for k in ('direction', 'what', 'amount', 'expected_on', 'why', 'book_key') if k in row}


def apply_inputs(actor, work, scenario, inputs, opening):
    """A new version of the work's forecast with Finance's added rows, and the dates she gave items that had none inside it.

    The calculation reads only the scenario (the database checks a calculation's items against it), so these go into a new version of the
    same forecast through `forecast.capture`; earlier versions stay. `rows` is the whole list of added rows, or None to keep them as they
    are; `scheduled` is {item key: new expected date}. Returns True when a new version was made."""
    from apps.workflows import factory_forecast as flow
    from . import forecast

    case = work.case
    from apps.workflows.finance_forecast_records import original, overlaid
    from .forecast_documents import template_for
    current = added_rows(scenario)
    rows = inputs.get('added')
    scheduled = {r['key']: r['expected_on'] for r in inputs.get('scheduled', [])}
    payload = overlaid(original(work, scenario), inputs, opening)
    for body, field, key in ((inputs, 'items', 'key'), (opening, 'openings', 'account')):
        before = {}
        for row in payload[field]:
            if 'was' in row:
                before[row[key]] = row.pop('was')
                row.pop('why')
                if field == 'openings':
                    before[row[key]]['evidence_id'] = row['evidence_id']
        body['original'] = before
    base = [i for i in payload['items'] if i['key'] not in current]
    kept = [i for i in payload['items'] if i['key'] in current]
    wanted = [_row_body(current[i['key']]) | {'key': i['key']} for i in kept] if rows is None else rows
    unchanged = [i['key'] for i in kept] == [r.get('key') for r in wanted] and all(
        _row_body(current[r['key']]) == _row_body(r) for r in wanted if r.get('key') in current)
    _, selected = flow.source(work, actor, False)
    template = selected['template_id']
    if template is None and selected['audience'] != 'group':
        template = template_for(case)
    old_openings = {o['account']: o for o in scenario.payload['openings']}
    for o in payload['openings']:
        old = old_openings[o['account']]
        if old['amount'] == o['amount']:
            o['evidence_id'] = old['evidence_id']
    unchanged = unchanged and not scheduled and payload == scenario.payload
    if unchanged and template == selected['template_id']:
        return False
    if work.status == 'verified' or (work.lease_until and work.lease_until > timezone.now()):
        raise ValidationError('This forecast can’t take new rows now. Refresh and try again when Chidi has finished.')
    from apps.documents.models import PublicationJob
    if PublicationJob.objects.filter(publication__factory_work=work, status__in=['pending', 'unknown', 'leased', 'held']).exists():
        raise ValidationError('Finish the delivery of this forecast before changing its rows.')
    flow.require_settled_planning(work)
    if unchanged:
        # Only the report selection changed. Keep the root, matches and
        # support, but pin a new calculation for the new report selection.
        work.source_head = flow.capture(actor, case, dict(selected, template_id=template), 'factory.forecast_source')
        event(actor, case, forecast.TEMPLATE_SELECTED, scenario=scenario.pk, template=template, source=work.source_head_id)
        work.status, work.finding = 'ready', ''
        case.refresh_from_db(fields=['revision'])
        work.case = case
        return True
    root = forecast.root_of(scenario)
    if (scenario.parent_id or payload.get('workbook_chain') or ForecastMatch.objects.filter(root=root).exists()
            or ForecastItemSupport.objects.filter(root=root).exists()):
        raise ValidationError('This forecast already has recorded history on its rows, so new rows go in the next forecast.')
    for o in payload['openings']:
        if o['amount'] == old_openings[o['account']]['amount'] or o['account'] not in opening['original']:
            continue
        if 'evidence_id' in o.get('boundary', {}):
            raise ValidationError('Supply a corrected opening snapshot and its boundary declaration together.')
        snapshot = {k: v for k, v in o.items() if k != 'evidence_id'}
        o['evidence_id'] = add_evidence(actor, case.pk, 'forecast_opening', json.dumps(snapshot, sort_keys=True),
                                        'psl:forecast-opening-adjustment').pk
    items = [dict(i, expected_on=scheduled[i['key']]) if i['key'] in scheduled else i for i in base]
    taken = max([int(k.rsplit('-', 1)[1]) for k in current if k.startswith('added-')], default=0)
    for row in wanted:
        old = next((i for i in kept if i['key'] == row.get('key')), None)
        if old and _row_body(current[old['key']]) == _row_body(row):
            items.append(old)
            continue
        taken += 1
        proof = add_evidence(actor, case.pk, ADDED_KIND, json.dumps(_row_body(row), sort_keys=True), 'psl:forecast-added-row')
        items.append({'key': row.get('key') or f'added-{taken}', 'kind': DIRECTIONS[row['direction']], 'source_ref': f'added:{uuid.uuid4().hex}',
                      'owner': 'finance', 'amount': row['amount'], 'expected_on': row['expected_on'], 'original_due': row['expected_on'],
                      'issue_id': None, 'evidence_id': proof.pk, 'commitment': 'forecast_only'})
    if len(items) > LIMIT:
        raise ValidationError('A forecast holds at most 100 rows.')
    value = dict(payload, items=items)
    proof = add_evidence(actor, case.pk, INPUT_KIND, json.dumps(value, sort_keys=True), scenario.evidence.source)
    case.refresh_from_db(fields=['revision'])
    made = forecast.capture(actor, case.pk, scenario.reference, proof.pk, 'Rows changed by Finance on the forecast page.', case.revision,
                            month_opening=drafted(scenario))
    case.refresh_from_db(fields=['revision'])
    fresh = selection_of(made)['value']
    chosen = dict(selected, scenario_id=made.pk, source_ids=fresh['source_ids'],
                  template_id=template)
    work.source_head = flow.capture(actor, case, chosen, 'factory.forecast_source')
    work.status, work.finding = 'ready', ''
    case.refresh_from_db(fields=['revision'])
    work.case = case
    return True
