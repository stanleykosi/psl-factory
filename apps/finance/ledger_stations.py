"""The ledger line's later stations (FL2 boards, 14 Dec 2026): Trial balance, Business units and Review unit totals.

The reference check (stations 1 and 2) is the native ledger. These three follow it on records a person makes
(apps/finance/ledger_station_models): a supplied trial balance CSV or Excel file that Chidi reads and adds up, the person's decision on any
difference, the acceptance of the extract as a source, the month's transactions placed in business units, and the BU reviewer's
decision on the unit totals. Nothing here posts to QuickBooks or sets a rule. A figure the file or the policy does not give is None
("PSL to confirm" or "Not recorded" on the page), never 0.
"""
import base64
import binascii
import csv
import io
import json
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from adapters import upload_text
from apps.core.services import add_evidence, bump, event
from apps.identity.factory_access import finance_lead_membership, finance_lead_self_review
from apps.identity.services import can, require

from .ledger_station_models import LedgerStationRecord

MAX_CHARS = 100000
MAX_XLSX_CHARS = 400000
MAX_SHEET_ROWS = 20000
PERIOD = re.compile(r'^\d{4}-(0[1-9]|1[0-2])$')
SPLIT = re.compile(r'\s*(?:[;/|+&]|\band\b)\s*', re.I)


# --- reading an Excel export -------------------------------------------------------------------------------------------------
# QuickBooks exports .xlsx as well as CSV. Read with the standard library only (zipfile + xml, bounded by adapters.upload_text). The first
# sheet becomes CSV text row for row (a blank row stays blank, so "Row N" is the row number in Excel), and that text is what is kept.

def _column_number(ref):
    letters = re.match(r'[A-Z]+', ref or '')
    if letters is None:
        raise ValidationError('The spreadsheet has a cell without a position.')
    n = 0
    for ch in letters.group():
        n = n * 26 + ord(ch) - 64
    return n - 1


def _date_styles(data):
    """The cell style numbers that show a date (built-in date formats or a custom one with day/month/year letters)."""
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    parts = dict(upload_text.xml_parts(data, lambda name: name == 'xl/styles.xml'))
    root = parts.get('xl/styles.xml')
    if root is None:
        return set()
    custom = {f.get('numFmtId'): f.get('formatCode', '') for f in root.iter(ns + 'numFmt')}
    def is_date(fmt_id):
        if fmt_id is None:
            return False
        if fmt_id in custom:
            return re.search(r'[dmy]', re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', '', custom[fmt_id]).lower()) is not None
        return fmt_id.isdigit() and (14 <= int(fmt_id) <= 22 or 45 <= int(fmt_id) <= 47)
    xfs = root.find(ns + 'cellXfs')
    return {str(i) for i, xf in enumerate(xfs if xfs is not None else []) if is_date(xf.get('numFmtId'))}


def _number(text):
    """A stored Excel number as written, with floating-point noise (2350000.0000000002) removed; anything else is left as it is."""
    try:
        value = Decimal(text)
    except InvalidOperation:
        return text
    if not value.is_finite():
        return text
    rounded = value.quantize(Decimal('0.01'))
    return format(rounded.normalize(), 'f') if abs(value - rounded) < Decimal('0.000001') else text


def xlsx_to_csv(data):
    """The first sheet of an .xlsx workbook as CSV text. Raises ValidationError when it cannot be read."""
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    sheets, strings = upload_text.excel_parts(data)
    if not sheets:
        raise ValidationError('The Excel file has no sheet to read.')
    dates = _date_styles(data)
    table = {}
    for row in sheets[0][1].iter(ns + 'row'):
        number = int(row.get('r') or len(table) + 1)
        if not 1 <= number <= MAX_SHEET_ROWS:
            raise ValidationError('The Excel file has too many rows.')
        cells = {}
        for cell in row.findall(ns + 'c'):
            value = upload_text.excel_value(cell, strings)
            if value and cell.get('t') in (None, 'n') and value.strip():
                value = (date(1899, 12, 30) + timedelta(days=int(Decimal(value)))).isoformat() if cell.get('s') in dates else _number(value)
            if value != '':
                cells[_column_number(cell.get('r'))] = value
        if cells:
            table[number] = [cells.get(i, '') for i in range(max(cells) + 1)]
    if not table:
        raise ValidationError('The Excel file has no rows to read.')
    out = io.StringIO()
    writer = csv.writer(out)
    for number in range(1, max(table) + 1):
        writer.writerow(table.get(number, []))
    return out.getvalue()


def file_text(filename, csv_text, xlsx):
    """(the CSV text to read and keep, the format, the fingerprint of an Excel original) for what the person added."""
    from hashlib import sha256
    if not isinstance(filename, str) or len(filename) > 200 or not filename.lower().endswith(('.csv', '.xlsx')):
        raise ValidationError('Choose the file as a CSV or Excel (.xlsx) export.')
    excel = filename.lower().endswith('.xlsx')
    if excel != (xlsx is not None) or (csv_text is not None) == excel:
        raise ValidationError('Send the Excel file or the CSV text that matches the file name.')
    if not excel:
        return csv_text, 'csv', None
    if not isinstance(xlsx, str) or not xlsx or len(xlsx) > MAX_XLSX_CHARS:
        raise ValidationError('Choose an Excel file of up to about 300 KB.')
    try:
        data = base64.b64decode(xlsx, validate=True)
    except (binascii.Error, ValueError):
        raise ValidationError('The Excel file could not be read.') from None
    return xlsx_to_csv(data), 'xlsx', sha256(data).hexdigest()


# --- reading a file ----------------------------------------------------------------------------------------------------------

def _rows(text):
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_CHARS:
        raise ValidationError('Use a nonempty CSV with at most 100,000 characters.')
    try:
        return [(n, [c.strip() for c in row]) for n, row in enumerate(csv.reader(io.StringIO(text.lstrip('﻿')), strict=True), 1) if any(c.strip() for c in row)]
    except csv.Error:
        raise ValidationError('The file is not a readable CSV.') from None


def _amount(cell):
    """None for a blank cell, a Decimal for a number, False for anything else (never 0 for an unknown)."""
    cell = cell.replace('₦', '').replace(',', '').replace(' ', '')
    if cell == '':
        return None
    negative = cell.startswith('(') and cell.endswith(')')
    try:
        value = Decimal(cell.strip('()'))
    except InvalidOperation:
        return False
    if not value.is_finite() or abs(value) >= Decimal('1e15') or value.as_tuple().exponent < -2:
        return False
    value = value.quantize(Decimal('0.01'))   # a whole number reads as 5.00, so a difference of nothing is always 0.00
    return -value if negative else value


def _column(header, *names):
    for i, cell in enumerate(header):
        if cell.lower() in names:
            return i
    return None


def read_trial_balance(text):
    """Chidi's read of a trial balance CSV: every row accepted or left out with the reason, the file's own totals, Chidi's sums and
    any adjacent rows that look like the same entry. Raises ValidationError when the Account, Debit and Credit columns are not found."""
    rows = _rows(text)
    at = next((i for i, (_, row) in enumerate(rows) if _column(row, 'debit', 'debits') is not None and _column(row, 'credit', 'credits') is not None), None)
    if at is None:
        raise ValidationError('Chidi could not find the Debit and Credit columns. Add the export with its column headings.')
    header = rows[at][1]
    account, debit, credit = _column(header, 'account', 'account no', 'account no.', 'account number', 'acct', 'code'), _column(header, 'debit', 'debits'), _column(header, 'credit', 'credits')
    if account is None:
        raise ValidationError('Chidi could not find the Account column. Add the export with its column headings.')
    name = next((i for i, cell in enumerate(header) if i != account and cell.lower() in ('name', 'account name', 'description', 'account description')), None)

    def cell(row, i):
        return row[i] if i is not None and i < len(row) else ''

    accepted, left_out, file_totals = [], [], None
    for number, row in rows[:at]:
        left_out.append({'row': number, 'why': 'Heading · no account number'})
    for number, row in rows[at + 1:]:
        label = cell(row, name) or cell(row, account)
        if cell(row, account) == '' or cell(row, account).lower().startswith('total'):
            if label.lower().startswith('total') or cell(row, account).lower().startswith('total'):
                file_totals = {'debit': _amount(cell(row, debit)), 'credit': _amount(cell(row, credit))}
                file_totals = {k: (None if v in (None, False) else str(v)) for k, v in file_totals.items()}
                left_out.append({'row': number, 'why': 'Total line · no account number'})
            else:
                left_out.append({'row': number, 'why': 'Heading · no account number'})
            continue
        d, c = _amount(cell(row, debit)), _amount(cell(row, credit))
        if d is False or c is False:
            left_out.append({'row': number, 'why': 'An amount that is not a number'})
        elif d is None and c is None:
            left_out.append({'row': number, 'why': 'No amount on the row'})
        else:
            accepted.append({'row': number, 'account': cell(row, account), 'name': cell(row, name), 'debit': None if d is None else str(d), 'credit': None if c is None else str(c)})
    suspects = [{'rows': [a['row'], b['row']], 'account': b['account'], 'name': b['name'], 'debit': b['debit'], 'credit': b['credit']}
                for a, b in zip(accepted, accepted[1:])
                if (a['account'], a['name'], a['debit'], a['credit']) == (b['account'], b['name'], b['debit'], b['credit']) and b['row'] == a['row'] + 1]
    return {'rows_total': len(rows) - 1, 'accepted': accepted, 'left_out': sorted(left_out, key=lambda r: r['row']), 'file_totals': file_totals, 'suspects': suspects}


def sums(accepted, skip=()):
    mine = [r for r in accepted if r['row'] not in skip]
    return {side: str(sum((Decimal(r[side]) for r in mine if r[side] is not None), Decimal('0'))) for side in ('debit', 'credit')}


def read_transactions(text, units=None):
    """The month's transactions as the file names them: date, supplier, optional account, amount and optional unit. A unit cell that is
    blank is 'none'; the word Shared is 'shared'; two names is 'two'; a name outside a known unit list is 'none' (with why)."""
    rows = _rows(text)
    header = rows[0][1]
    supplier, amount = _column(header, 'supplier', 'vendor', 'payee', 'name'), _column(header, 'amount', 'cost')
    if supplier is None or amount is None:
        raise ValidationError('Chidi could not find the Supplier and Amount columns. Add the export with its column headings.')
    date, account, unit = _column(header, 'date'), _column(header, 'account', 'account no', 'account number'), _column(header, 'unit', 'business unit', 'bu')
    out = []
    for number, row in rows[1:]:
        def at(i):
            return row[i] if i is not None and i < len(row) else ''
        value = _amount(at(amount))
        if value in (None, False):
            raise ValidationError(f'Row {number} has no readable amount. Chidi does not treat an unknown amount as 0.')
        cell_unit = at(unit)
        parts = [p for p in SPLIT.split(cell_unit) if p] if cell_unit else []
        kind, named, why = 'none', None, None
        if cell_unit.lower() == 'shared':
            kind = 'shared'
        elif len(parts) > 1:
            kind, why = 'two', 'Two units named'
        elif len(parts) == 1:
            if units is not None and parts[0] not in units:
                why = 'Not in the unit list'
            else:
                kind, named = 'direct', parts[0]
        out.append({'row': number, 'date': at(date), 'supplier': at(supplier) or 'No supplier', 'account': at(account), 'amount': str(value),
                    'kind': kind, 'unit': named, 'why': why})
    if not out:
        raise ValidationError('The file has no transactions.')
    return out


def suggestions(transactions):
    """For each transaction with no unit, the unit all of that supplier's other direct costs share (and how many they are), else None."""
    by_supplier = {}
    for t in transactions:
        if t['kind'] == 'direct':
            by_supplier.setdefault(t['supplier'], []).append(t['unit'])
    out = {}
    for t in transactions:
        if t['kind'] == 'none' and t['why'] is None:
            seen = by_supplier.get(t['supplier'], [])
            out[t['row']] = (seen[0], len(seen)) if seen and len(set(seen)) == 1 else None
    return out


# --- the records -------------------------------------------------------------------------------------------------------------

def latest(work, station):
    """The station's record for the source the line is on now. A month checked again after QuickBooks changed starts its later stations over;
    what was accepted for the earlier reading stays as history (24 Dec 2026)."""
    return (LedgerStationRecord.objects.filter(work=work, station=station, created_at__gte=work.source_head.created_at)
            .select_related('actor').order_by('-pk').first())


def name(user):
    return user.get_full_name() or user.get_username()


def current_trial(work):
    """The latest trial balance file, its decision and acceptance (each only when made on that very file)."""
    file = latest(work, 'trial_file')
    if file is None:
        return None, None, None
    decision, accept = latest(work, 'trial_decision'), latest(work, 'trial_accept')
    decision = decision if decision and decision.pk > file.pk else None
    accept = accept if accept and accept.pk > file.pk else None
    return file, decision, accept


def trial_figures(file, decision):
    from apps.core.models import Evidence
    return figures(Evidence.objects.get(pk=file.payload['evidence_id']).body, decision)


def figures(text, decision):
    read = read_trial_balance(text)
    skip = {decision.payload['row']} if decision and decision.payload['kind'] == 'leave_out' else set()
    mine = sums(read['accepted'], skip)
    totals = read['file_totals'] or {'debit': None, 'credit': None}
    diff = {side: None if totals[side] is None else str(Decimal(totals[side]) - Decimal(mine[side])) for side in ('debit', 'credit')}
    return read, skip, mine, totals, diff


def agreed(diff):
    return all(v is not None and Decimal(v) == 0 for v in diff.values())


def unbalanced(totals, mine):
    """How far debits are from credits, in the file's own totals and in Chidi's sums (None where both agree or a figure is unknown)."""
    for side in (totals, mine):
        if side['debit'] is not None and side['credit'] is not None and Decimal(side['debit']) != Decimal(side['credit']):
            return str(Decimal(side['debit']) - Decimal(side['credit']))
    return None


def accept_held(file, decision, diff, totals=None, mine=None):
    if file is None:
        return 'Add the trial balance first.'
    if decision and decision.payload['kind'] == 'new_export':
        return 'A new export was asked for. Add it to carry on.'
    if any(v is None for v in diff.values()):
        return 'The file has no total line to check Chidi’s sum against.'
    if not agreed(diff):
        return 'The totals don’t agree. PSL to confirm who may accept a difference; no limit is set.'
    gap = unbalanced(totals, mine) if totals and mine else None
    if gap is not None:
        return f'Debits and credits differ by {gap}. A trial balance must balance. PSL to confirm who may accept a difference; no limit is set.'
    return None


# --- the trial balance Chidi read from QuickBooks (20 Dec 2026) ----------------------------------------------------------------
# When the reference check was Chidi's whole-month QuickBooks read, the month's trial balance is already in that read: QuickBooks gave
# every account's closing debit or credit on the accrual basis, and the adapter checked them against QuickBooks' own total line when
# reading. The station opens with that read; the person checks it and accepts it, which records it as the file. An upload stays for a
# month Chidi could not read (QuickBooks not connected, the read failed, the month not over when read).

QUICKBOOKS = 'quickbooks'
TOTAL_LINE = 'Total line · no account number'


def quickbooks_month(work):
    """Chidi's QuickBooks read of the whole month this line checked, or None (a supplied single record, or a month not over when read)."""
    from apps.workflows import factory_ledger
    from . import month_books
    lineage = factory_ledger.lineage(work)
    reading = month_books.month_reading(lineage) if lineage else None
    return reading if reading and reading['complete'] else None


def quickbooks_name(reading):
    return f'QuickBooks trial balance · {reading["month"]}'


def quickbooks_trial_text(reading):
    """The read's trial balance as the CSV Chidi reads every trial balance as: each account with a closing balance and its debit or
    credit, then QuickBooks' total line (the sums the adapter checked against it). An account without a closing balance is not in the
    month's trial balance and is left out, never read as 0."""
    data = json.loads(reading['evidence'].body)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['Account', 'Name', 'Debit', 'Credit'])
    debit = credit = Decimal('0')
    for account in data['accounts']:
        if account.get('closing') in (None, ''):
            continue
        amount = Decimal(account['closing'])
        dr, cr = (amount, None) if amount >= 0 else (None, -amount)
        debit += dr or 0
        credit += cr or 0
        writer.writerow([account['key'], account['name'], '' if dr is None else f'{dr:.2f}', '' if cr is None else f'{cr:.2f}'])
    writer.writerow(['Total', '', f'{debit:.2f}', f'{credit:.2f}'])
    return out.getvalue()


def offered_trial(work):
    """(reading, text) when the line has no trial balance yet and Chidi read the whole month from QuickBooks; else None."""
    if latest(work, 'trial_file') is not None:
        return None
    reading = quickbooks_month(work)
    return (reading, quickbooks_trial_text(reading)) if reading else None


def _quickbooks_file(actor, work, case, case_revision, reading, text):
    accounts = len(read_trial_balance(text)['accepted'])
    evidence = add_evidence(actor, case.pk, 'ledger_trial_balance', text, f'psl:ledger-trial-balance/{work.pk}/quickbooks-{reading["period"]}', case_revision)
    return _record(actor, work, 'trial_file', {'filename': quickbooks_name(reading), 'format': QUICKBOOKS, 'company': reading['company'],
                                               'period': reading['period'], 'evidence_id': evidence.pk, 'sha256': evidence.sha256, 'rows': accounts,
                                               'reading_id': reading['evidence'].pk, 'read_at': reading['checked_at']}, evidence)


# --- business units from the account maps (20 Dec 2026) ----------------------------------------------------------------------------
# When the accepted trial balance is Chidi's QuickBooks read and the account maps are set for its month, the month's costs are already
# placed: each cost account's map says its business unit, a shared pool, or the company level. The station opens with those
# placements; the person places anything the maps don't, then sends the totals for review. An upload stays for any other month.

MAPS = 'account_maps'
COST_LINES = ('direct_cost', 'staff_cost', 'opex')
COST_TYPES = ('Cost of Goods Sold', 'Expense')   # an unmapped account QuickBooks calls a cost still belongs on this station
NOT_MAPPED = 'Not in the account maps yet'


def maps_transactions(work):
    """(text, company_level) for the month's cost accounts as the account maps place them, or None (the trial balance was uploaded, or
    the maps are not set for its month). A mapped unit is direct, a pool is Shared and an unmapped cost has no unit; costs the maps
    keep at the company level are reported below unit profit and only counted. Amounts are the month's own (21 Dec 2026): the trial
    balance is year to date, so each cost is its figure for the month in QuickBooks' month-by-month profit and loss, which the read
    reconciled to the year to date and the ledger. A cost with no figure for the month had no activity in it and is left out."""
    from apps.core.models import Evidence
    from . import books_rules, business_units, month_books
    trial, _, accept = current_trial(work)
    if accept is None or trial.payload.get('format') != QUICKBOOKS:
        return None
    period = trial.payload['period']
    try:
        entity, maps = month_books.mapping_settings(work.case, period)
    except month_books.Held:
        return None
    units = {books_rules.unit_key(u): u for u in business_units.names(work.case) or ()}
    mapped = {m['account']: m for m in maps if m['entity'] == entity}
    data = json.loads(Evidence.objects.get(pk=trial.payload['reading_id']).body)
    month = month_figures(work.case, data)
    if month is None:
        return None
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['Date', 'Supplier', 'Account', 'Amount', 'Unit'])
    company = 0
    for account in data['accounts']:
        amount = month.get(account['key'])
        if amount in (None, ''):
            continue
        m = mapped.get(account['key'])
        if (m['report_line'] not in COST_LINES) if m else account.get('type') not in COST_TYPES:
            continue
        if m and m['treatment'] == 'company':
            company += 1
            continue
        unit = '' if m is None else 'Shared' if m['treatment'] == 'pool' else units.get(m['bu'], m['bu']) if m['bu'] else ''
        writer.writerow([data['through'], account['name'] or account['key'], account['key'], f'{Decimal(amount):.2f}', unit])
    return out.getvalue(), company


def month_figures(case, data):
    """{account key: its figure for the read's month} from the stored read's month-by-month profit and loss, or None when the read
    has no month figures (the station then asks for an upload)."""
    from . import month_books
    from .report_models import ReportLedgerReading
    read = ReportLedgerReading.objects.filter(case=case, pk=data.get('reading_id')).first()
    if read is None:
        return None
    index = int(data['period'][5:7]) - 1
    figures = {month_books.account_key(a): (a.get('monthly') or [])[index] if index < len(a.get('monthly') or []) else None
               for a in read.payload['accounts']}
    return figures if any(v is not None for v in figures.values()) else None


def offered_units(work):
    """(text, company_level) when the line has no transactions file yet and the account maps place the month's costs; else None."""
    if latest(work, 'units_file') is not None:
        return None
    found = maps_transactions(work)
    return found if found and found[0].count('\n') > 1 else None


def _maps_file(actor, work, case, case_revision, text, company):
    trial, _, _ = current_trial(work)
    rows = read_transactions(text, unit_list(work, trial))
    evidence = add_evidence(actor, case.pk, 'ledger_transactions', text, f'psl:ledger-transactions/{work.pk}/account-maps-{trial.payload["period"]}', case_revision)
    return _record(actor, work, 'units_file', {'filename': f'Account maps · {trial.payload["period"]}', 'format': MAPS, 'evidence_id': evidence.pk,
                                               'sha256': evidence.sha256, 'rows': len(rows), 'company_level': company}, evidence)


def ready_for_stations(work, actor):
    """The reference check is finished: only then do the later stations open."""
    from apps.workflows import factory_ledger
    try:
        return factory_ledger.report(work, actor)['stage'] == 'complete'
    except (ValidationError, PermissionDenied):
        return False


def prepares(actor, case):
    return all(can(actor, case, a) for a in ('case.read', 'finance.read', 'ledger.read', 'ledger.verify', 'evidence.add'))


def reviews_units(actor, case):
    return all(can(actor, case, a) for a in ('case.read', 'bu.read', 'bu.review'))


def unit_list(work, trial_file):
    """The business units PSL Group has set in Setup (the same list the Business-unit report uses), or None until there is a trial
    balance to place the month's transactions against."""
    from . import business_units
    if trial_file is None:
        return None
    return business_units.names(work.case)


def units_state(work):
    """(file record, proposal, review) where each is the current one for the file in force."""
    file = latest(work, 'units_file')
    if file is None:
        return None, None, None
    proposal = latest(work, 'units_proposal')
    proposal = proposal if proposal and proposal.pk > file.pk else None
    review = latest(work, 'units_review')
    review = review if proposal and review and review.payload['proposal'] == proposal.pk else None
    return file, proposal, review


def flags(work):
    """Which of the three stations are done, for the line's station row."""
    trial, _, accept = current_trial(work)
    _, proposal, review = units_state(work)
    verdict = review.payload['verdict'] if review else None
    return {'trial': accept is not None, 'units': proposal is not None and verdict != 'return', 'unitreview': verdict == 'approve'}


def acts(actor, work):
    """The stations on which this reader's own turn is."""
    if not work.pk:
        return set()
    out, done = set(), flags(work)
    if prepares(actor, work.case):
        if not done['trial']:
            out.add('trial')
        elif not done['units']:
            out.add('units')
    if done['units'] and not done['unitreview'] and reviews_units(actor, work.case):
        _, proposal, _ = units_state(work)
        if proposal.actor_id != actor.pk or finance_lead_membership(actor, work.case):
            out.add('unitreview')
    return out


# --- the writes --------------------------------------------------------------------------------------------------------------

def _record(actor, work, station, payload, evidence=None):
    row = LedgerStationRecord.objects.create(case=work.case, work=work, station=station, payload=payload, evidence=evidence, actor=actor)
    event(actor, work.case, 'ledger.station', work=work.pk, station=station, record=row.pk)
    bump(work.case)
    return row


def _prepare(actor, work, case_revision):
    from apps.core.services import lock_case
    case = lock_case(actor, work.case_id, 'ledger.verify', case_revision)
    work.case = case
    if not prepares(actor, case):
        raise PermissionDenied
    if not ready_for_stations(work, actor):
        raise ValidationError('The reference check has to be finished first.')
    return case


def _text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValidationError('Fill in every field.')
    return value.strip()


@transaction.atomic
def add_trial_balance(actor, work, case_revision, filename, csv_text, company, period, xlsx=None):
    case = _prepare(actor, work, case_revision)
    text, form, original = file_text(filename, csv_text, xlsx)
    company = _text(company, 100)
    if not isinstance(period, str) or not PERIOD.fullmatch(period):
        raise ValidationError('Give the month as YYYY-MM.')
    rows = read_trial_balance(text)['rows_total']
    evidence = add_evidence(actor, case.pk, 'ledger_trial_balance', text, f'psl:ledger-trial-balance/{work.pk}/{filename[:120]}', case_revision)
    return _record(actor, work, 'trial_file', {'filename': filename, 'format': form, 'company': company, 'period': period, 'evidence_id': evidence.pk,
                                               'sha256': original or evidence.sha256, 'rows': rows}, evidence)


@transaction.atomic
def decide_difference(actor, work, case_revision, kind, row):
    _prepare(actor, work, case_revision)
    file, decision, accept = current_trial(work)
    if file is None or accept is not None:
        raise ValidationError('There is no trial balance waiting for a decision.')
    read = trial_figures(file, None)[0]
    pair = next((s['rows'] for s in read['suspects'] if kind != 'new_export' and s['rows'][1] == row), None)
    if kind == 'new_export':
        row = None
    elif kind not in ('keep_both', 'leave_out') or pair is None:
        raise ValidationError('Choose one of the rows Chidi pointed out.')
    return _record(actor, work, 'trial_decision', {'kind': kind, 'row': row})


@transaction.atomic
def accept_trial_balance(actor, work, case_revision):
    case = _prepare(actor, work, case_revision)
    file, decision, accept = current_trial(work)
    if accept is not None:
        raise ValidationError('This trial balance is already accepted.')
    if file is None:
        # 20 Dec 2026: accepting Chidi's QuickBooks read records it as the file first, in the same step.
        offered = offered_trial(work)
        if offered is not None:
            file, decision = _quickbooks_file(actor, work, case, case_revision, *offered), None
    _, skip, mine, totals, diff = trial_figures(file, decision) if file else (None, set(), None, None, {})
    held = accept_held(file, decision, diff, totals, mine)
    if held:
        raise ValidationError(held)
    return _record(actor, work, 'trial_accept', {'file': file.pk, 'sha256': file.payload['sha256'], 'left_out_by_decision': sorted(skip), 'debit': mine['debit'], 'credit': mine['credit']})


@transaction.atomic
def add_transactions(actor, work, case_revision, filename, csv_text, xlsx=None):
    case = _prepare(actor, work, case_revision)
    file, _, accept = current_trial(work)
    if accept is None:
        raise ValidationError('Accept the trial balance first.')
    text, form, original = file_text(filename, csv_text, xlsx)
    rows = read_transactions(text, unit_list(work, file))
    evidence = add_evidence(actor, case.pk, 'ledger_transactions', text, f'psl:ledger-transactions/{work.pk}/{filename[:120]}', case_revision)
    return _record(actor, work, 'units_file', {'filename': filename, 'format': form, 'evidence_id': evidence.pk, 'sha256': original or evidence.sha256, 'rows': len(rows)}, evidence)


def units_figures(work, choices=None, row_units=None, text=None):
    """What the units station shows for the file in force, with the person's choices applied: each unit's direct cost, shared cost,
    what is left without a unit and why, the suggestions by supplier, and whether the units add up to the ledger."""
    from apps.core.models import Evidence
    trial, _, _ = current_trial(work)
    units = unit_list(work, trial)
    if text is None:
        text = Evidence.objects.get(pk=latest(work, 'units_file').payload['evidence_id']).body
    rows = read_transactions(text, units)
    ideas = suggestions(rows)
    choices, row_units = choices or {}, row_units or {}
    groups, no_unit, placed, shared, placed_rows = {}, [], {}, Decimal('0'), []
    for t in rows:
        value = Decimal(t['amount'])
        unit = t['unit'] if t['kind'] == 'direct' else None
        if t['kind'] == 'shared':
            shared += value
            placed_rows.append({'supplier': t['supplier'], 'unit': 'Shared', 'amount': t['amount']})
            continue
        if t['kind'] == 'none' and ideas.get(t['row']):
            g = groups.setdefault(t['supplier'], {'supplier': t['supplier'], 'rows': [], 'amount': Decimal('0'), 'suggested': ideas[t['row']][0], 'others': ideas[t['row']][1]})
            g['rows'].append(t['row'])
            g['amount'] += value
            unit = choices.get(t['supplier'], g['suggested'])
        elif t['row'] in row_units or str(t['row']) in row_units:
            unit = row_units.get(t['row'], row_units.get(str(t['row'])))
        if unit is None:
            no_unit.append({'row': t['row'], 'supplier': t['supplier'], 'amount': t['amount'], 'why': t['why'] or 'No unit and nothing to suggest one from'})
        else:
            placed[unit] = placed.get(unit, Decimal('0')) + value
            placed_rows.append({'supplier': t['supplier'], 'unit': unit, 'amount': t['amount']})
    # a compact list of what is placed: by unit (A to Z), the shared pool last (21 Dec 2026)
    placed_rows.sort(key=lambda r: (r['unit'] == 'Shared', r['unit'], r['supplier']))
    ledger = sum((Decimal(t['amount']) for t in rows), Decimal('0'))
    gap = sum((Decimal(n['amount']) for n in no_unit), Decimal('0'))
    return {'units': units, 'transactions': len(rows), 'counts': {k: sum(1 for t in rows if t['kind'] == k) for k in ('direct', 'shared', 'none', 'two')},
            'groups': [{**g, 'amount': str(g['amount'])} for g in groups.values()], 'no_unit': no_unit, 'placed_rows': placed_rows, 'placed': {k: str(v) for k, v in sorted(placed.items())},
            'shared': str(shared), 'in_units': str(sum(placed.values(), Decimal('0'))), 'gap': str(gap), 'ledger': str(ledger)}


@transaction.atomic
def send_units(actor, work, case_revision, choices, row_units):
    case = _prepare(actor, work, case_revision)
    trial, _, accept = current_trial(work)
    file, proposal, review = units_state(work)
    if accept is not None and file is None:
        # 20 Dec 2026: sending the placements the account maps made records them as the month's transactions first, in the same step.
        offered = offered_units(work)
        if offered is not None:
            _maps_file(actor, work, case, case_revision, *offered)
            file, proposal, review = units_state(work)
    if accept is None or file is None:
        raise ValidationError('Add the month’s transactions first.')
    if proposal is not None and not (review and review.payload['verdict'] == 'return'):
        raise ValidationError('The unit proposals are already with the reviewer.')
    units = unit_list(work, trial)
    if units is None:
        raise ValidationError('PSL to confirm the business units. Nothing is sent until the unit list is set.')
    if not isinstance(choices, dict) or not isinstance(row_units, dict):
        raise ValidationError('Choose a unit for each suggestion you change.')
    figures = units_figures(work)
    known = {g['supplier'] for g in figures['groups']}
    open_rows = {str(n['row']) for n in figures['no_unit']}
    if any(s not in known or u not in units for s, u in choices.items()) or any(str(r) not in open_rows or u not in units for r, u in row_units.items()):
        raise ValidationError('Choose a unit from the list.')
    changes = [{'supplier': g['supplier'], 'was': g['suggested'], 'now': choices[g['supplier']]} for g in figures['groups'] if choices.get(g['supplier'], g['suggested']) != g['suggested']]
    final = units_figures(work, choices, row_units)
    return _record(actor, work, 'units_proposal', {'file': file.pk, 'choices': choices, 'row_units': {str(k): v for k, v in row_units.items()}, 'changes': changes,
                                                  'placed': final['placed'], 'in_units': final['in_units'], 'gap': final['gap'], 'ledger': final['ledger'], 'shared': final['shared'],
                                                  'no_unit_rows': len(final['no_unit'])})


def review_held(proposal_payload):
    if proposal_payload['no_unit_rows'] > 0:
        return 'PSL to confirm whether totals can be approved with transactions still without a unit. Not set.'
    return None


@transaction.atomic
def review_units(actor, work, case_revision, verdict, note):
    from apps.core.services import lock_case
    case = lock_case(actor, work.case_id, 'bu.review', case_revision)
    work.case = case
    require(actor, case, 'case.read')
    require(actor, case, 'bu.read')
    if not reviews_units(actor, case):
        raise PermissionDenied
    if not ready_for_stations(work, actor):
        raise ValidationError('The reference check has to be finished first.')
    _, proposal, review = units_state(work)
    if proposal is None or review is not None:
        raise ValidationError('There are no unit totals waiting for review.')
    # 19 Dec 2026: the current Finance Lead may review unit totals she sent; the review records it.
    own = finance_lead_self_review(actor, case, [proposal.actor_id], True, 'The person who sent the proposals cannot review them.')
    note = (note or '').strip()
    if verdict not in ('approve', 'return') or len(note) > 2000:
        raise ValidationError('Approve or send back, with a reason of at most 2,000 characters.')
    if verdict == 'return' and not note:
        raise ValidationError('Tell the preparer what to change.')
    if verdict == 'approve' and review_held(proposal.payload):
        raise ValidationError(review_held(proposal.payload))
    return _record(actor, work, 'units_review', {'proposal': proposal.pk, 'verdict': verdict, 'note': note or None, **own})
