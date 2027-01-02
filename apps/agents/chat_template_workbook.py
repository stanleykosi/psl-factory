"""Private Finance reference check. The authorised company reading stays entirely in memory."""
from calendar import monthrange
from datetime import date
from decimal import Decimal
from textwrap import wrap
from xml.etree import ElementTree as ET

from django.core.exceptions import ValidationError

from apps.core.presentation import workspace_name
from apps.finance import ledger_layout, ledger_sales, ledger_schedules, report_ledger
from apps.finance.report_books import Book, MAIN, xml
from apps.finance.report_calculations import TITLES
from apps.finance.report_export import pack
from apps.finance.report_layout import Layout, col

from .chat_report_intents import month_label

CHECK, ACCOUNTS, POSTINGS, MONTHS = 'Template check', 'Account matches', 'Posted sales', 'Monthly checks'
TABS = {
    CHECK: ('FF225772', (39, 20, 18, 20, 39)),
    ACCOUNTS: ('FF167965', (18, 38, 25, 23, 23, 23, 16, 22, 29, 44)),
    POSTINGS: ('FF167965', (20, 15, 18, 19, 37, 16, 21, 22)),
    MONTHS: ('FFD99737', (30, 25, 24, 62)),
}


def amount(value):
    if value is None:
        return None
    number = Decimal(value)
    # Excel rounds numeric cells beyond 15 significant digits. Keep the exact digits there too.
    return format(number, 'f') if len(number.normalize().as_tuple().digits) > 15 else number


class _Template(Layout):
    """Passive Finance writer with wide notes, filterable evidence rows and a verified round trip."""

    def __init__(self):
        super().__init__()
        self.lines = {}
        self.merged = set()

    def add(self, sheet, *values, header=False, span=False):
        rows = self.lines.setdefault(sheet, [])
        rows.append(values)
        self.row(sheet, len(rows), values, header)
        if span:
            self.merged.add((sheet, len(rows)))

    def note(self, sheet, message):
        for part in wrap(message, 113):
            self.add(sheet, part, span=True)

    def sheet_xml(self, name):
        root = xml(super().sheet_xml(name))
        colour, widths = TABS[name]
        last = col(len(widths))
        properties = ET.Element(MAIN + 'sheetPr')
        ET.SubElement(properties, MAIN + 'tabColor', rgb=colour)
        ET.SubElement(properties, MAIN + 'pageSetUpPr', fitToPage='1')
        root.insert(0, properties)
        view = root.find(MAIN + 'sheetViews/' + MAIN + 'sheetView')
        view.set('zoomScale', '85')
        for i, column in enumerate(root.find(MAIN + 'cols')):
            values = [row[i] for row in self.lines[name] if len(row) > 1 and i < len(row)]
            widest = max((len(str(v)) for v in values if v is not None), default=0) + 4
            column.set('width', str(max(widths[i], min(64, widest))))
        for line in root.find(MAIN + 'sheetData'):
            n = int(line.get('r'))
            line.set('ht', '28' if (name, n) in self.heading else '19')
        if name in (ACCOUNTS, POSTINGS):
            pane = view.find(MAIN + 'pane')
            pane.attrib.update(ySplit='4', topLeftCell='A5', activePane='bottomLeft')
            if len(self.lines[name]) > 4:
                ET.SubElement(root, MAIN + 'autoFilter', ref=f'A4:{last}{len(self.lines[name])}')
        merged = sorted(n for sheet, n in self.merged if sheet == name)
        spans = ET.SubElement(root, MAIN + 'mergeCells', count=str(len(merged)))
        for n in merged:
            ET.SubElement(spans, MAIN + 'mergeCell', ref=f'A{n}:{last}{n}')
        ET.SubElement(root, MAIN + 'pageMargins', left='.35', right='.35', top='.5', bottom='.5',
                      header='.2', footer='.2')
        ET.SubElement(root, MAIN + 'pageSetup', orientation='landscape', fitToWidth='1', fitToHeight='0')
        return pack(root)

    def checked(self):
        raw = self.render()
        book = Book(raw)
        if list(book.paths) != list(self.lines):
            raise ValidationError('Check the Finance workbook tabs.')
        for sheet, rows in self.lines.items():
            expected = {col(i) + str(n): (value, '') for n, row in enumerate(rows, 1)
                        for i, value in enumerate(row, 1) if value is not None}
            if book.read(sheet) != expected:
                raise ValidationError('The private workbook could not be verified. Run the check again.')
            book.cache.clear()
        return raw


def _overview(book, read, kind, checklist, observed, matches, sales, layout):
    data = read.payload
    period = month_label(read.period)
    coverage = 'Month complete' if data['complete'] else 'Open month · refresh after close'
    book.add(CHECK, f'{TITLES[kind]}   /   {period}     •     Private evidence · Unapproved', header=True, span=True)
    book.note(CHECK, f"QuickBooks through {data['through']}   •   {coverage}   •   Accrual · NGN")
    book.note(CHECK, f'Read in Lagos time · {observed}')
    ready = sum(item['status'] == 'received' for item in checklist)
    linked = sum(bool(row) for row, _ in matches)
    book.add(CHECK, 'Finance inputs', 'GL matches', 'Posted lines', 'Period', 'Reference workbook', header=True)
    inputs = f'{ready} of {len(checklist)} received' if checklist else 'No checklist supplied'
    lines = str(len(sales)) if sales or data.get('sales') == [] else 'Unavailable'
    book.add(CHECK, inputs, f'{linked} of {len(matches)}' if layout else 'Unavailable', lines, read.period,
             'April 2026' if layout else 'No template loaded')
    book.note(CHECK, 'This snapshot cannot be imported, submitted or approved. Only reviewed Finance records feed a draft.')
    book.add(CHECK, 'Reporting input', 'Coverage', 'Version', 'Input rows', 'Evidence still needed', header=True)
    for item in checklist:
        supplied = item['status'] != 'missing'
        gaps = len(item['gaps'])
        need = f'{gaps} open' if gaps else 'No open checks' if supplied else 'Supply input'
        book.add(CHECK, item['title'], item['status'].capitalize(), f"v{item['version']}" if supplied else None,
                 str(item['count']) if supplied else None, need)
    if any(item['gaps'] for item in checklist):
        book.add(CHECK, 'Open checks   /   Resolve these in Finance', header=True, span=True)
        for item in checklist:
            for gap in item['gaps']:
                book.note(CHECK, f"{item['title']} · {gap}")
    counts = data['counts']
    book.add(CHECK, 'QuickBooks evidence   /   ' + (workspace_name(read.case) or 'Finance'), header=True, span=True)
    book.note(CHECK, f"{counts['trial']} accounts in the closing trial balance. The match list includes opening records.")
    if layout:
        book.note(CHECK, 'Only unique GL numbers locate template rows. A row match alone cannot establish a classification.')
    else:
        book.note(CHECK, 'Supply the April 2026 management reference to match rows. Account names cannot establish a match.')
    if sales:
        book.note(CHECK, 'Journal sales reconcile by account and month. Check the customer, product, unit and earning date separately.')
    elif data.get('sales'):
        book.note(CHECK, 'Sales were withheld because the reference could not map every posting to a sales line.')
    elif data.get('sales') == []:
        book.note(CHECK, 'No sales postings were returned. Confirm activity and any unposted fees with Finance.')
    else:
        book.note(CHECK, 'The sales schedule could not be verified. Check the sales breakdown and any unposted fees.')
    for key, label in (('JournalEntry', 'journal entries'), ('lines', 'journal lines'),
                       ('customer', 'lines identifying a customer'), ('classified', 'lines with a class or department')):
        if key in counts:
            book.note(CHECK, f"{data['start']} to {data['through']} · {counts[key]} {label}.")
    if data.get('issues'):
        book.note(CHECK, 'Some supporting records were unavailable. No missing value has been counted as zero.')
    book.note(CHECK, 'Blanks mean no stated value. Parentheses mark negatives. Amounts over 15 significant digits use exact text.')


def _account_rows(book, read, matches, layout):
    data = read.payload
    book.add(ACCOUNTS, f"Trial balance   /   Through {data['through']}   •   Private · NGN", header=True, span=True)
    book.note(ACCOUNTS, 'Opening is the prior year end. Closing is the date above. Debits are positive and credits are negative.')
    book.note(ACCOUNTS, 'Month P&L covers this month only. Reference codes describe template rows and require Finance review.')
    book.add(ACCOUNTS, 'GL number', 'QuickBooks account', 'Account type', 'Opening NGN', 'Closing NGN',
             'Month P&L NGN', 'TB row', 'Reference code', 'Reference check', 'About the opening', header=True)
    openings, figures = ledger_schedules.openings(data), ledger_schedules.monthly_figures(data)
    for account, (row, comparison) in zip(data['accounts'], matches):
        code = ledger_layout.INCOME_ROWS.get(row) or ledger_layout.POSITION_ROWS.get(row)
        if not account['number']:
            status = 'Missing number'
        elif not account['unique']:
            status = 'Duplicate number'
        elif not layout:
            status = 'No reference'
        elif not row:
            status = 'No matching row'
        elif row in (85, 86) and account['type'] == 'Long Term Liability':
            status = 'Check debt vs equity'
        elif comparison and data['complete']:
            status = 'April balance matches' if comparison == 'matches' else 'April balance differs'
        else:
            status = 'Number matched'
        month, quiet = figures[account['id']][-1] if figures[account['id']] else (None, '')
        if quiet:
            status += f' · {quiet}'
        book.add(ACCOUNTS, account['number'] or None, account['name'], account['type'],
                 amount(openings[account['id']][0]), amount(account['closing']), amount(month), str(row) if row else None, code, status,
                 openings[account['id']][2] or None)


def _posted(book, read, matches, sales):
    data = read.payload
    book.add(POSTINGS, f"Posted sales   /   1 January to {data['through']}   •   Private · NGN", header=True, span=True)
    book.note(POSTINGS, 'Credits are positive. Reversals retain their sign. Check earned income and cash receipts separately.')
    book.note(POSTINGS, 'Evidence only. Use the separate Finance sales review sheet to classify the postings.')
    book.add(POSTINGS, 'Journal', 'Line', 'Posted date', 'GL number', 'QuickBooks account', 'TB row', 'Report line',
             'Posted NGN', header=True)
    by_id = {account['id']: (account, row) for account, (row, _) in zip(data['accounts'], matches)}
    for item in sales:
        account, row = by_id[item['account']]
        book.add(POSTINGS, item['journal'], item['line'], item['date'], account['number'], account['name'],
                 str(row), item['code'], amount(item['amount']))


def _monthly(book, data):
    book.add(MONTHS, f"Company results   /   Through {data['through']}   •   Accrual · NGN", header=True, span=True)
    book.note(MONTHS, 'QuickBooks income and profit use reporting signs. Both stay blank where no income value was returned.')
    book.add(MONTHS, 'Month', 'Sales NGN', 'Profit NGN', 'Coverage', header=True)
    for row in report_ledger.monthly_summary(data):
        status = 'No reported income value' if row['sales'] is None else 'Income reported'
        if row.get('note'):
            status = row['note']
        if row['month'] == data['period'] and not data['complete']:
            status += ' · Open month'
        book.add(MONTHS, row['month'], amount(row['sales']), amount(row['profit']), status)
    controls = data.get('controls') or {}
    values, checks = controls.get('values', {}), controls.get('checks', {})
    if not (checks or values):
        book.note(MONTHS, 'Balance sheet and cash flow checks are unavailable.')
        return
    book.add(MONTHS, 'Year to date', 'Amount NGN', 'Result', 'Comparison', header=True)
    for key, title, check, basis in (
            ('assets', 'Total assets', 'assets', 'Trial balance assets'),
            ('other_side', 'Liabilities and equity', 'balanced', 'Total assets'),
            ('banks', 'Bank accounts', 'banks', 'Closing bank ledger'),
            ('result', 'Balance sheet earnings', 'result', 'Ledger profit'),
            ('earnings', 'Cash flow earnings', 'earnings', 'Ledger profit'),
            ('opening', 'Opening cash', 'opening', 'Prior year bank ledger'),
            ('operating', 'Operating cash flow', '', ''),
            ('investing', 'Investing cash flow', '', ''),
            ('financing', 'Financing cash flow', '', ''),
            ('movement', 'Net cash movement', 'movement', 'Operating, investing and financing movements'),
            ('closing', 'Closing cash', 'closing', 'Closing bank ledger'),
            ('closing', 'Closing cash bridge', 'bridge', 'Opening cash plus net movement')):
        status = {True: 'Agrees', False: 'Differs', None: 'Unavailable'}[checks.get(check)] if check else None
        book.add(MONTHS, title, amount(values.get(key)), status, basis or None)
    book.note(MONTHS, 'Cash movements are historical. Confirm available cash and placements separately for any forecast.')


def render(read, layout, kind, checklist, observed) -> bytes:
    """Render only an already authorised native company capture. No storage, provider calls or approvals."""
    data = read.payload
    if (kind not in ('accounts', 'units') or read.lane != 'company' or data.get('lane') != 'company'
            or data.get('period') != read.period or data.get('start') != read.period + '-01'
            or not report_ledger.usable(read, read.grant) or layout and layout.case_id != read.case_id):
        raise ValidationError('Open the current company records and their matching Finance template.')
    try:
        through = date.fromisoformat(data['through'])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationError('Check the date of the ledger reading.') from exc
    if (through.strftime('%Y-%m') != read.period
            or data['complete'] and through.day != monthrange(through.year, through.month)[1]
            or any(a['monthly'] and len(a['monthly']) != through.month for a in data['accounts'])):
        raise ValidationError('Check the period covered by the ledger and monthly figures.')
    matches = [ledger_layout.locate(layout, account, read.period) for account in data['accounts']]
    sales = ledger_sales.postings(read, layout)
    book = _Template()
    _overview(book, read, kind, checklist, observed, matches, sales, layout)
    _account_rows(book, read, matches, layout)
    if sales:
        _posted(book, read, matches, sales)
    _monthly(book, data)
    return book.checked()
