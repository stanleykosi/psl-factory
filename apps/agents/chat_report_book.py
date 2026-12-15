"""Private, passive workpapers. QuickBooks observations never become classified PSL postings."""
import calendar
from datetime import date
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError

from apps.core.presentation import workspace_name
from apps.finance.report_books import Book
from apps.finance.report_calculations import PL, TITLES, UNITS, period_start

from .chat_report_layout import STATEMENT_TABS, Workpaper

NEXT = {
    'sales': 'Match customer sales to the period earned, product and unit. Include quantity and price or a checked fee.',
    'costs': 'Classify account entries, including depreciation, other income and tax.',
    'pay': 'Ask HR for team totals, deductions and allowances. Exclude individual pay details.',
    'split': 'Supply agreed weights for each shared pool, month and unit.',
    'position': 'Reconcile opening and closing balances, including bank accounts and placements.',
    'cash': 'Check cash movements and adjustments for non-cash items against the closing bank position.',
    'budget': 'Supply the monthly targets for the full year using the same classifications as actuals.',
    'bills': 'Include each open invoice once, with its due date and tax. Identify linked Factory invoices.',
    'settlements': 'Link each receipt, credit, withholding and correction to its original invoice.',
    'control': 'Provide an independent closing receivables balance from the ledger.',
    'banks': 'Confirm how much is available to spend at the start of the forecast in each bank account.',
    'plan': 'Give expected dates, amounts and amounts already settled. Linked collections need approved prior receivables.',
}
HEADLINES = {
    'accounts': [('revenue', 'Core revenue'), ('profit', 'Profit before tax'), ('after_tax', 'Profit after tax'),
                 ('overhead', 'Overheads'), ('cash45', 'Closing cash')],
    'units': [('E12', 'BaaS profit'), ('J12', 'IT Services profit'), ('O12', 'SaaS profit'),
              ('T12', 'Bank profit'), ('X14', 'Total profit before tax')],
    'receivables': [('outstanding', 'Customer debt'), ('ledger', 'Ledger control')],
    'forecast': [('B34', 'Opening cash'), ('B15', 'Inflows'), ('B33', 'Outflows'),
                 ('B35', 'First closing balance'), ('F35', 'Final closing balance')],
}


def interim(kind, cutoff):
    if kind == 'forecast' or not cutoff:
        return False
    when = date.fromisoformat(cutoff)
    return when.day != calendar.monthrange(when.year, when.month)[1]


def covers_cutoff(kind, period, cutoff, evidence):
    """An interim snapshot needs the same first and last day as its source figures."""
    if not interim(kind, cutoff) or not any(evidence.get(k) for k in ('available', 'figures', 'accounts', 'statements')):
        return True
    start = period + '-01'
    if evidence.get('start') != start or evidence.get('end') != cutoff:
        return False
    ledger = evidence.get('accounts') or {}
    return all(item.get('start', start) == start and item.get('end', cutoff) == cutoff
               for item in [ledger, *evidence.get('figures', []), *evidence.get('statements', [])])


def headlines(kind, figures):
    by_key = {f['key']: f for f in figures}
    return [(label, by_key[key]) for key, label in HEADLINES[kind] if key in by_key]


def amount(figure):
    # Keep missing and non-finite values out of both chat and the numeric Excel column.
    try:
        value = Decimal(str(figure['amount']))
        if value.is_finite() and abs(value) < 10**22 and value.as_tuple().exponent >= -100:
            return value
    except (KeyError, InvalidOperation, TypeError, ValueError):
        pass
    return None


def observed(evidence):
    return [item for item in evidence.get('figures', []) if amount(item) is not None]


def ledger_accounts(report):
    """Keep only dated trial balance details. Account numbers require a provider identity match."""
    if not report or report.get('empty') or report.get('name') != 'TrialBalance':
        return {}
    columns = report.get('columns') or []
    names = [i for i, (title, kind) in enumerate(columns) if kind == 'Account']
    if not names and columns and columns[0][1] != 'Money' and columns[0][0].casefold() in ('', 'account'):
        names = [0]
    def money_columns(label):
        return [i for i, (title, kind) in enumerate(columns)
                if kind == 'Money' and title.casefold() in (label, label + 's')]
    debit, credit = money_columns('debit'), money_columns('credit')
    if any(len(indices) != 1 for indices in (names, debit, credit)):
        return {}
    slots = names[0], debit[0], credit[0]
    lines = []
    for row in report.get('rows', []):
        if row.get('total') or row.get('group') == 'GrandTotal':
            continue
        cells = row.get('cells', [])
        if len(cells) != len(columns):
            return {}
        label, left, right = (cells[i] for i in slots)
        # Preserve leading zeros and the supplied account name. Never derive a code
        # from a name, an internal ID, or the number of rows in the chart.
        code = row.get('account_code')
        values = [str(val) if amount({'amount': val}) is not None else None for val in (left, right)]
        lines.append([code if isinstance(code, str) and code.strip() else None, label or None, *values])
    if not lines:
        return {}
    return dict(rows=lines, currency=report['currency'], basis=report.get('basis', ''),
                start=report['start'], end=report['end'])


def ledger_coverage(evidence):
    rows = evidence.get('accounts', {}).get('rows', [])
    if not rows:
        return ''
    linked = sum(bool(row[0]) for row in rows)
    unit = 'line' if len(rows) == 1 else 'lines'
    return f'Account numbers are linked for {linked:,} of {len(rows):,} trial balance {unit}.'


STATEMENT_SCOPE = {
    'accounts': ('ProfitAndLoss', 'BalanceSheet', 'CashFlow'),
    'units': ('ProfitAndLoss',),
    'forecast': ('CashFlow',),
}


def statements(kind, evidence):
    """Return only unambiguous single-period company statements from this observation."""
    result = []
    for name in STATEMENT_SCOPE.get(kind, ()):
        candidates = [item for item in evidence.get('statements', []) if item.get('name') == name]
        if len(candidates) != 1:
            continue
        report = candidates[0]
        if (report.get('empty') or not report.get('currency') or not report.get('rows')
                or any(not report.get(key) or report[key] != evidence.get(key) for key in ('start', 'end'))):
            continue
        columns = report.get('columns') or []
        monetary = [i for i, (_, typ) in enumerate(columns) if typ == 'Money']
        if len(monetary) != 1 or monetary[0] == 0:
            continue
        if any(len(row.get('cells', [])) != len(columns) for row in report['rows']):
            continue
        rows = []
        for row in report['rows']:
            # Use only provider group/summary markers. Preserve nested sections and
            # the order supplied by QuickBooks, without summing or netting anything.
            group = row.get('group') or ''
            total = bool(row.get('total') or group)
            code = row.get('account_code')
            code = code if not total and isinstance(code, str) and code.strip() else None
            value = amount({'amount': row['cells'][monetary[0]]})
            rows.append([code, row['cells'][0] or None, None if total else value, value if total else None,
                         'Group' if total else 'Detail', group or row.get('section') or None,
                         row.get('parent') or None])
        result.append((STATEMENT_TABS[name], report, rows))
    return result


def has_observations(evidence, schedules=()):
    return bool(observed(evidence) or any(
        row[2] is not None or row[3] is not None for row in evidence.get('accounts', {}).get('rows', []))
        or any(r[2] is not None or r[3] is not None for _, _, rows in schedules for r in rows))


def _statements(layout, schedules, as_of, kind):
    scope = {'units': 'Whole company', 'forecast': 'Historical cash'}.get(kind, 'Company books')
    for tab, report, rows in schedules:
        currency = report['currency']
        layout.section(tab, 1, 'QuickBooks', tab.removeprefix('QuickBooks '), 'Private', 'Unapproved',
                       'Read on', as_of, scope)
        layout.row(tab, 2, ['From', report['start'], 'Through', report['end'], 'Basis',
                            report.get('basis') or 'Not supplied', currency])
        layout.note(tab, 3, 'Reading the lines',
                    'Group totals can include other groups and detail. Do not sum the columns. A missing amount stays unknown.')
        layout.section(tab, 4, 'Account number', 'Reported line', f'Detail ({currency})', f'Group ({currency})',
                       'Line type', 'Provider group', 'Parent')
        for n, row in enumerate(rows, 5):
            layout.row(tab, n, row)
            if row[4] == 'Group':
                layout.totals[tab].add(n)


def _verify_statements(book, schedules):
    for tab, report, rows in schedules:
        cells = book.read(tab)
        if (book.value(tab, 'B2') != report['start'] or book.value(tab, 'D2') != report['end']
                or book.value(tab, 'G2') != report['currency'] or any(formula for _, formula in cells.values())
                or any(book.value(tab, f'{col}{n}') != value for n, row in enumerate(rows, 5)
                       for col, value in zip('ABCDEFG', row))):
            raise ValidationError('I couldn’t verify the statement detail. Refresh the report inputs.')


def _ledger(layout, evidence):
    tab = 'Ledger accounts'
    source = evidence['accounts']
    layout.section(tab, 1, 'Trial balance', 'QuickBooks · Unapproved', 'Basis', source.get('basis') or 'Unknown',
                   'Read on', evidence['as_of'])
    layout.row(tab, 2, ['From', source['start'], 'Through', source['end'], 'Lines', str(len(source['rows']))])
    layout.note(tab, 3, 'Coverage', 'Account numbers need a matching QuickBooks ID. Blank amounts are unknown. Zeroes are explicit.')
    layout.section(tab, 4, 'Account number', 'QuickBooks account', 'Debit', 'Credit', 'Currency', 'Amounts supplied')
    for n, (code, label, left, right) in enumerate(source['rows'], 5):
        debit, credit = amount({'amount': left}), amount({'amount': right})
        supplied = 'Both' if debit is not None and credit is not None else (
            'Debit' if debit is not None else 'Credit' if credit is not None else 'Neither')
        layout.row(tab, n, [code, label, debit, credit, source['currency'], supplied])


def _verify_ledger(book, evidence):
    for n, (code, label, left, right) in enumerate(evidence['accounts']['rows'], 5):
        expected = code, label, amount({'amount': left}), amount({'amount': right})
        if any(book.value('Ledger accounts', f'{c}{n}') != value for c, value in zip('ABCD', expected)):
            raise ValidationError('The trial balance detail could not be verified. Refresh the report inputs.')


HIGHLIGHTS = {
    'accounts': ('Income', 'Gross profit', 'Operating expenses', 'Net income', 'Closing cash',
                 'Total assets', 'Liabilities and equity'),
    'units': ('Income', 'Cost of sales', 'Gross profit', 'Operating expenses', 'Net income'),
    'receivables': ('Receivables',),
    'forecast': ('Opening cash', 'Net change in cash', 'Closing cash', 'Receivables', 'Payables'),
}
BOUNDARIES = {
    'accounts': 'Reconcile earned sales, costs and HR totals before relying on the management accounts.',
    'units': 'Company totals cannot identify the unit that earned a sale or the agreed split of shared costs.',
    'receivables': 'Compare the ageing total with the independent ledger balance and customer schedule.',
    'forecast': 'Historical cash and ageing are context. Confirm available cash and future dates separately.',
}


def input_window(run, item):
    start = run.start
    end = start.replace(day=calendar.monthrange(start.year, start.month)[1])
    span = start.strftime('%b %Y') if start.month == 1 else f"Jan–{start.strftime('%b %Y')}"
    closing = end.strftime('%d %b %Y')
    return {
        'sales': span, 'pay': span, 'costs': span, 'split': 'Shared pools by month and unit',
        'position': f'1 Jan and {closing}', 'cash': span, 'budget': f'Jan–Dec {start.year}',
        'bills': 'One row per invoice', 'settlements': 'Applied to original invoices', 'control': closing,
        'banks': start.strftime('%d %b %Y'), 'plan': f"{start.strftime('%b %Y')}–{period_start(run.horizon[-1]).strftime('%b %Y')}",
    }[item['source']]


def highlights(kind, evidence):
    figures = evidence.get('figures', [])
    order = {label: n for n, label in enumerate(HIGHLIGHTS[kind])}
    return sorted(figures, key=lambda f: order.get(f['label'], len(order)))[:7]


def _checks(evidence):
    """Arithmetic within a single source, currency and basis. Missing terms stay unknown."""
    groups = {}
    for item in evidence['figures']:
        group = (item['source'], item['currency'], item.get('basis', ''))
        bucket = groups.setdefault(group, {})
        label = item['label']
        # Ambiguous duplicates cannot establish a control.
        bucket[label] = None if label in bucket else amount(item)
    for (source, currency, basis), values in groups.items():
        def pair(left, right):
            if left is None or right is None:
                return None
            return amount({'amount': left - right})
        if source == 'Profit and loss':
            name = 'Gross profit'
            lhs, rhs = pair(values.get('Income'), values.get('Cost of sales')), values.get('Gross profit')
            why = 'Reported income less cost of sales compared with reported gross profit.'
        elif source == 'Balance sheet':
            name = 'Financial position'
            lhs, rhs = values.get('Total assets'), values.get('Liabilities and equity')
            why = 'Total assets compared with total liabilities and equity.'
        elif source == 'Trial balance':
            name = 'Trial balance'
            lhs, rhs = values.get('Debit'), values.get('Credit')
            why = 'Total debits compared with total credits.'
        elif source == 'Cash flow':
            name = 'Cash movement'
            lhs, rhs = pair(values.get('Closing cash'), values.get('Opening cash')), values.get('Net change in cash')
            why = 'Closing cash less opening cash compared with the reported change in cash.'
        elif source in ('Receivables ageing', 'Payables ageing'):
            key = source.split()[0]
            name = key + ' bands'
            bands = [v for k, v in values.items() if k.startswith(key + ' · ')]
            lhs = amount({'amount': sum(bands)}) if bands and None not in bands else None
            rhs = values.get(key)
            why = 'Sum of the returned ageing bands compared with the reported total.'
        else:
            continue
        delta = pair(lhs, rhs)
        result = 'Incomplete' if delta is None else 'Difference' if delta else 'Agrees'
        yield [name, lhs, rhs, delta, currency, result], f"{source} · {basis or 'Basis unspecified'} · {why}"


def _observations(layout, evidence, period, cutoff):
    tab = 'QuickBooks observations'
    layout.section(tab, 1, 'QuickBooks', 'Read-only observations', 'As of', evidence.get('as_of', ''), 'Unapproved')
    layout.row(tab, 2, ['From', evidence.get('start', period), 'Through', evidence.get('end', cutoff or 'Month end')])
    layout.note(tab, 3, 'Coverage', 'Book totals may overlap Finance records. Never add the two sources together.')
    layout.section(tab, 4, 'Measure', 'Amount', 'Currency', 'Source', 'Accounting basis', 'Evidence')
    for n, f in enumerate(evidence['figures'], 5):
        value = amount(f)
        layout.row(tab, n, [f['label'], value, f['currency'], f['source'], f.get('basis') or 'Not supplied',
                            'Unknown' if value is None else 'Reported'])
    tab = 'QuickBooks checks'
    layout.section(tab, 1, 'Accounting checks', 'Left side', 'Right side', 'Difference', 'Currency', 'Finding')
    n = layout.note(tab, 2, 'Scope', evidence.get('note') or 'QuickBooks observations')
    n = layout.note(tab, n, 'Reading the checks', 'Difference is left less right. A blank means the calculation lacks a supported value.')
    n = layout.note(tab, n, 'Review', 'Agreement here checks arithmetic only. Finance still needs evidence and classification.')
    controls = {}
    for row, explanation in _checks(evidence):
        n += 1
        layout.row(tab, n, row)
        controls[n] = row
        n = layout.note(tab, n + 1, 'Method', explanation)
    n = layout.section(tab, n + 1, 'Coverage and next steps')
    for line in evidence.get('insights', []):
        n = layout.note(tab, n, 'Observation', line)
    for line in evidence.get('gaps', []):
        n = layout.note(tab, n, 'Follow up', line)
    return controls


def _guide(layout, run, *, partial):
    tab = 'Inputs and checks'
    layout.section(tab, 1, 'Month-end inputs' if partial else 'Finance preparation', 'Coverage', 'Status', 'Version', 'Records')
    n = layout.note(tab, 2, 'From chat', 'Choose an input below. Request its blank Excel template, then attach one complete extract per input.')
    n = layout.note(tab, n, 'Before saving', 'Confirm coverage for the listed dates and check any version the new file replaces.')
    source_gaps = set()
    for item in run.result['requirements']:
        source = item['source']
        n = layout.section(tab, n + 1, item['title'], input_window(run, item), item['status'].capitalize(),
                           f"v{item['version']}" if item['version'] else '—',
                           'Withheld' if partial else str(item['count']) if item['version'] else 'Unknown')
        n = layout.note(tab, n, 'Prepare', NEXT[source])
        n = layout.note(tab, n, 'Ask Chidi', 'Upload ' + item['title'].lower())
        n = layout.note(tab, n, 'Headings in order', ', '.join(item['columns']))
        if partial:
            continue
        for gap in item['gaps']:
            source_gaps.add(gap)
            if gap and gap != item['help'].split(' Codes — ')[0] and not gap.startswith('Use the reporting unit'):
                n = layout.note(tab, n, 'Check the source', gap)
    if partial:
        return
    findings = [c for c in run.result['checks'] if not c['passed'] and c['action'] not in source_gaps]
    if findings:
        n = layout.section(tab, n + 1, 'Check to resolve', 'Difference in NGN', 'Finding')
        for check in findings:
            delta = Decimal(check['difference']) if check['difference'] is not None else None
            layout.row(tab, n, [check['label'], delta, 'Inputs needed' if delta is None else 'Difference'])
            n = layout.note(tab, n + 1, 'Next step', check['action'])


def _blank_month(layout, run, cutoff):
    """Keep the primary template's headings, never its monthly calculations or transaction sheets."""
    tab, headers = {'accounts': (PL, (5,)), 'units': (UNITS, (2, 3)), 'receivables': ('SUMMARY', (3,))}[run.kind]
    layout.row(tab, 1, [TITLES[run.kind], 'Through', cutoff, 'Month-end figures withheld'], True)
    rows = run.layout.sheets[tab]
    for n in headers:
        for column, value in rows[n].items():
            layout.set(tab, f'{column}{n}', value)
        if (tab, n) in run.layout.heading:
            layout.heading.add((tab, n))
    if run.kind != 'receivables':
        # Statement column A is a fixed measure label. In receivables it can be a customer name.
        for n, row in rows.items():
            if n > max(headers) and 'A' in row:
                layout.set(tab, f'A{n}', row['A'])


def preview(run, case, state):
    """Render pinned Finance calculations and accounting observations without a network or ledger write."""
    evidence = state.get('books', {})
    cutoff = state.get('cutoff', '')
    partial = interim(run.kind, cutoff)
    if not covers_cutoff(run.kind, run.period, cutoff, evidence):
        raise ValidationError('The QuickBooks dates have changed. Ask for a fresh reading through the requested date.')
    sheet = 'Draft and coverage'
    layout = Workpaper()
    schedules = statements(run.kind, evidence)
    only_checklist = not any(run.batches.values()) and not has_observations(evidence, schedules)
    title = 'Input checklist' if only_checklist else 'Incomplete working draft'
    layout.section(sheet, 1, 'PSL Finance', TITLES[run.kind], title, run.period, 'Private · Unapproved')
    n = layout.note(sheet, 2, 'Workspace', workspace_name(case) + (' · Sample' if case.synthetic else ''))
    layout.row(sheet, n, ['Prepared', state['as_of'], 'Requested date', cutoff or 'Calendar month'])
    requirements = run.result['requirements']
    received = sum(row['status'] == 'received' for row in requirements)
    n = layout.note(sheet, n + 1, f'{received} of {len(requirements)} inputs complete', BOUNDARIES[run.kind])
    if partial:
        n = layout.note(sheet, n, 'Interim read', 'Only dated QuickBooks observations are shown. The input checklist covers '
                        'the full month. Month-end calculations and transaction details are withheld.')
    controls = {}
    ledger = ledger_coverage(evidence) if run.kind == 'accounts' else ''
    if evidence.get('available') or ledger or schedules:
        n = layout.section(sheet, n + 1, 'QuickBooks highlights', 'Amount', 'Currency', 'Source', 'Evidence')
        n = layout.note(sheet, n, 'Observed', evidence.get('note', ''))
        for f in highlights(run.kind, evidence):
            value = amount(f)
            layout.row(sheet, n, [f['label'], value, f['currency'], f['source'],
                                  'Reported' if value is not None else 'Unknown'])
            n += 1
        n = layout.note(sheet, n, 'Use separately', 'These figures may overlap the Finance schedules. Do not add them together.')
        controls = _observations(layout, evidence, run.period, cutoff)
        if schedules:
            _statements(layout, schedules, evidence.get('as_of', ''), run.kind)
            detail = ', '.join(f'{tab} ({len(rows):,} lines)' for tab, _, rows in schedules)
            n = layout.note(sheet, n, 'Statement detail', detail + '. Amounts are in the currencies shown on those sheets.')
        if ledger:
            _ledger(layout, evidence)
            n = layout.note(sheet, n, 'Ledger accounts', ledger + ' Filter the sheet by account or amount.')
        if controls:
            known = [r for r in controls.values() if r[3] is not None]
            diff = sum(bool(r[3]) for r in known)
            status = f'{len(known) - diff} agree · {diff} differences · {len(controls) - len(known)} incomplete'
            n = layout.note(sheet, n, 'QuickBooks checks', status + '. See the checks sheet for the arithmetic.')
        for insight in evidence.get('insights', [])[:2]:
            n = layout.note(sheet, n, 'Finding', insight)
    elif evidence.get('note'):
        n = layout.note(sheet, n + 1, 'QuickBooks', evidence['note'])
        for gap in evidence.get('gaps', [])[:2]:
            n = layout.note(sheet, n, 'Follow up', gap)
    n = layout.section(sheet, n + 1, 'Month-end inputs' if partial else 'Finance inputs', 'Coverage', 'State', 'Records', 'Version')
    for item in requirements:
        layout.row(sheet, n, [item['title'], input_window(run, item), item['status'].capitalize(),
                              'Withheld' if partial else str(item['count']) if item['version'] else 'Unknown',
                              f"v{item['version']}" if item['version'] else '—'])
        n += 1
    first = next((i for i in requirements if i['status'] != 'received'), None)
    if first:
        n = layout.note(sheet, n, 'Start here', NEXT[first['source']])
    n = layout.note(sheet, n, 'In chat', 'See Inputs and checks for precise headings, coverage dates and the next request to make.')
    n = layout.section(sheet, n + 1, 'Finance template', 'Amount in NGN', 'Source cell', 'Basis')
    for label, figure in headlines(run.kind, run.result['figures']):
        if partial:
            layout.row(sheet, n, [label, None, None, 'Month-end only'])
        else:
            layout.row(sheet, n, [label, amount(figure), figure['source'],
                                  'Awaiting evidence' if figure['amount'] is None else figure['basis'].capitalize()])
        n += 1
    n = layout.note(sheet, n, 'Amounts', 'A blank means unknown. The Finance template may display figures in thousands of naira.')
    layout.note(sheet, n, 'Approval', 'Resolve outstanding checks and run Finance preparation before submitting a version for review.')
    _guide(layout, run, partial=partial)

    if partial:
        _blank_month(layout, run, cutoff)
    else:
        # Do not produce speculative payments or open bills from incomplete linked data.
        if run.kind == 'receivables' and any(x['source'] in ('bills', 'settlements')
                                             and x['status'] != 'received' for x in requirements):
            for name in ('GL', 'Open invoices'):
                run.layout.sheets.pop(name, None)
        if run.kind == 'accounts' and not run.batches['position']:
            run.layout.set('BalanceSheet', 'D29', None)
        layout.sheets.update(run.layout.sheets)
        layout.heading.update(run.layout.heading)
    data = layout.render()
    check = Book(data)
    if check.label(sheet, 'C1') != title:
        raise ValidationError('The draft could not be verified. Check the source versions and try again.')
    for n, row in controls.items():
        if any(check.value('QuickBooks checks', f'{column}{n}') != value for column, value in zip('BCD', row[1:4])):
            raise ValidationError('I couldn’t verify the source checks. Ask me to refresh the figures.')
    if ledger:
        _verify_ledger(check, evidence)
    _verify_statements(check, schedules)
    if evidence.get('available') or ledger or schedules:
        for n, f in enumerate(evidence.get('figures', []), 5):
            if check.value('QuickBooks observations', f'B{n}') != amount(f):
                raise ValidationError('The QuickBooks schedule needs a fresh read.')
    return data


def comparison(case, kind, left, right, items, basis):
    """A separate, non-authoritative comparison. Blanks and negative movements preserve their meaning."""
    tab = 'Comparison'
    layout = Workpaper()
    layout.row(tab, 1, ['PSL Finance', TITLES[kind], 'Private comparison', 'For analysis only'], True)
    layout.row(tab, 2, ['Workspace', workspace_name(case), 'Basis', basis])
    layout.note(tab, 3, 'Interpretation', 'Change equals the later amount less the earlier amount. Blank means unknown.')
    layout.row(tab, 4, ['Measure', left, right, 'Change', 'Currency', 'Source'], True)
    for n, item in enumerate(items, 5):
        layout.row(tab, n, item)
    raw = layout.render()
    check = Book(raw)
    for n, item in enumerate(items, 5):
        if any(check.value(tab, f'{col}{n}') != value for col, value in zip('BCD', item[1:4])):
            raise ValidationError('I couldn’t verify the comparison. Check both reporting periods.')
    return raw
