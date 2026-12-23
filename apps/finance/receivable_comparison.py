"""Advisory comparison of an authorised receivables schedule with signed book entries.

No candidate, including an exact one-to-one amount, changes a payment or an approval.
"""
from collections import Counter

from adapters.quickbooks_movements import mark
from .ledger_schedules import identity

SHEET = 'Book comparison'


def _pointers(data, selected, counts):
    """A pointer needs a selected debt line with no schedule entry of its own."""
    income, bank = set(), set()
    for group in data.get('movement_clues', ()):
        if any(key in selected and not counts[tag] for key, tag in group['controls']):
            income.update(group['income'])
            bank.update(group['bank'])
    return income, bank


def _analyse(run, link, ledger, complete):
    data = link.reading.payload
    keys = {item['ref'] for item in link.selection}
    ids = [row['id'] for row in data['accounts'] if identity(row) in keys]
    marks = data['movement_marks']
    if not ids or len(keys) != len(ids) or not all(key in marks for key in ids):
        return ('The books did not verify the full movement list for every selected account. '
                'Check the account statements before relying on individual entries.')
    if not complete:
        return ('The records are incomplete. Check the invoice list and applied payments '
                'before comparing individual entries.')
    # Only the control accounts a Finance Lead selected may supply candidates.
    posted = Counter(tag for key in ids for tag in marks[key])
    schedule = {}
    for number, (row, amount) in enumerate(ledger, 4):
        if row['type'] != 'opening' and data['start'] <= row['date'] <= data['through']:
            schedule[number] = mark(link.reading.grant, row['date'], amount)

    counts = Counter(schedule.values())
    unique = 0
    income, bank = _pointers(data, set(ids), counts)
    repeated, absent, sales_rows, bank_rows, untraced = [], [], [], [], []
    for sheet in list(run.layout.sheets):
        if sheet == 'GL' or sheet.startswith('GL '):
            run.layout.set(sheet, 'H1', 'Book comparison')
    for n in range(4, len(ledger) + 4):
        tag = schedule.get(n)
        if tag is None:
            label = 'Opening or earlier'
        elif not posted[tag]:
            absent.append(n)
            if tag in income:
                sales_rows.append(n)
            if tag in bank:
                bank_rows.append(n)
            if tag in income or tag in bank:
                label = 'Check sales and bank' if tag in income and tag in bank else (
                    'Check sales entry' if tag in income else 'Check bank entry')
            else:
                label = 'Check date or batch'
                untraced.append(n)
        elif posted[tag] == counts[tag] == 1:
            label = 'Possible match'
            unique += 1
        else:
            label = 'Repeated amount'
            repeated.append(n)
        run.layout.set('GL', 'H'+str(n), label)

    extra = sum((posted - counts).values())
    short = sum((counts - posted).values())
    book_count = sum(posted.values())
    lines = [
        ('Schedule entries', len(schedule), 'This month only. Opening debts are excluded.'),
        ('Book entries', book_count, 'Only the accounts selected by Finance.'),
        ('Possible matches', unique, 'One entry on each side for this date and signed amount.'),
        ('Repeated amounts', len(repeated), 'Check references. Do not assume which bill was paid.'),
        ('No candidate', len(absent), 'Check dates, combined entries and corrections on the GL sheet.'),
        ('Schedule excess', short, 'Extra occurrences in the schedule, including repeats.'),
        ('Book excess', extra, 'Extra occurrences in the books, including repeats.'),
    ]
    if sales_rows or bank_rows:
        lines.extend([
            ('Sales leads', len(sales_rows), 'Included in No candidate. Check the invoice against the income line.'),
            ('Bank leads', len(bank_rows), 'Included in No candidate. Check the receipt and deductions.'),
        ])
    run.layout.row(SHEET, 1, ['Movement check', 'Count', 'What to check'], True)
    for n, values in enumerate(lines, 2):
        run.layout.row(SHEET, n, values)
    notes = [f'For {run.period}, the customer schedule lists {len(schedule)} entries and the books list {book_count}.',
             f'Possible one-to-one matches total {unique}. After counting repeats, there are '
             f'{short} unmatched in the schedule and {extra} in the books.']
    if sales_rows or bank_rows:
        notes.append('Some unmatched amounts appear on the other side of a journal containing a debt entry. '
                     'These are leads only. A journal can cover several customers.')
    for numbers, reason in [
        (sales_rows, 'income lines and invoice breakdowns'),
        (bank_rows, 'bank entries and deductions'),
        (untraced, 'different dates or combined entries'),
        (repeated, 'repeated amounts'),
    ]:
        if numbers:
            rows = ', '.join('%s!%s' % run.layout.page('GL', n) for n in numbers[:6])
            suffix = ' and '+str(len(numbers)-6)+' more' if len(numbers)>6 else ''
            notes.append(f"Check GL row{'s' if len(numbers)>1 else ''} {rows}{suffix} for {reason}.")
    notes.append('See column H on GL. A matching date and amount cannot prove which bill was paid.')
    return ' '.join(notes)


def compare(run, ledger, complete):
    link = run.ledger.get('control')
    if not link or 'movement_marks' not in link.reading.payload:
        return ''
    message = _analyse(run, link, ledger, complete)
    if SHEET not in run.layout.sheets:
        run.layout.row(SHEET, 1, ['Movement check', 'Status'], True)
        run.layout.row(SHEET, 2, [run.period, 'Incomplete'])
        run.layout.row(SHEET, 3, ['Next step', 'Check the ledger control in the report.'])
    return message
