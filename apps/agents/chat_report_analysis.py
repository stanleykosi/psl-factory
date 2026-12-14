"""Explain a provisional report without inventing equivalence between accounting and PSL measures."""
from .chat_report_book import NEXT, amount, headlines, interim, ledger_coverage
from .chat_report_intents import has, ledger_query, text
from .chat_types import metric
from .report_answers import display

# These are lookup terms, not mappings that can populate or approve a Finance template.
TOPICS = (
    ('gross profit', ['Gross profit'], ['sales', 'costs']),
    ('net (?:income|profit)|profit|loss|earnings|bottom line', ['Net income', 'Operating income'], ['sales', 'costs', 'pay']),
    ('income|revenue|sales|earned', ['Income', 'Other income'], ['sales']),
    ('staff|hr|salaries|payroll|wages', [], ['pay']),
    ('expense|expenses|spending|costs?|overheads?', ['Operating expenses', 'Cost of sales'], ['costs', 'pay']),
    ('assets?|liabilities|equity|balance sheet', ['Total assets', 'Liabilities', 'Equity'], ['position']),
    ('receivables?|outstanding|debt|ageing|aging|overdue', ['Receivables'], ['bills', 'settlements', 'control']),
    ('liquidity|cash|bank|balance', ['Opening cash', 'Closing cash', 'Net change in cash'], ['banks', 'plan', 'cash']),
    ('budget|targets?', [], ['budget']),
)
LIMITS = {
    'accounts': 'The accounting totals still need Finance classification before they can support the management accounts.',
    'units': 'Company totals do not establish individual unit results. The split needs reviewed team assignments and weights.',
    'receivables': 'Ageing gives a balance to check. It cannot identify each opening invoice, correction and applied payment.',
    'forecast': 'Historical cash is a reference. Finance still needs available opening cash and dated plans to project the five months.',
}


def number(figure, value=None):
    value = amount(figure) if value is None else value
    if value is None:
        return 'Unknown'
    if figure['currency'] == 'NGN':
        return display(value)
    return f"{figure['currency']} {value:,.2f}"


def briefing(run, evidence, known, missing, differences, interim_day, concise=False):
    """Compose short talking points from two separate sets of figures. No inferred classifications."""
    lines = []
    if interim_day:
        lines.append(f'This is a partial month through {interim_day}. Monthly Finance totals are excluded.')
    else:
        facts = [f'{label} {display(entry["amount"])}' for label, entry in headlines(run.kind, run.result['figures'])
                 if entry['amount'] is not None]
        if facts:
            lines.append('Finance working figures · ' + ' · '.join(facts[:3]) + '.')
    if known:
        amounts = [f"{item['label']} {number(item)}" for item in known[:2 if concise else 4]]
        lines.append(evidence['note'] + '\n' + ' · '.join(amounts) + '.')
        # Mention a cash movement only when both ends came from the same currency.
        movement = next((s for s in evidence.get('insights', [])
                         if s.startswith(('Book cash ', 'Opening and closing book cash', 'The balance sheet has'))), '')
        if movement and not concise:
            lines.append(movement)
    elif evidence.get('note'):
        lines.append(evidence['note'] + ' There are no supported accounting amounts to quote.')
    if evidence:
        unknown = [item['label'].lower() for item in evidence.get('figures', []) if item['amount'] is None]
        if unknown:
            lines.append('QuickBooks left these figures blank · ' + ', '.join(unknown[:4]) + '. Don’t report them as zero.')
        elif len(evidence.get('gaps', [])) > 1:
            # The last item always describes the boundary between the ledger and the template.
            lines.append(evidence['gaps'][0])
    if missing:
        labels = ', '.join(item['title'] for item in missing[:3])
        extra = f' and {len(missing)-3} more' if len(missing) > 3 else ''
        noun = 'input still needs' if len(missing) == 1 else 'inputs still need'
        lines.append(f'{len(missing)} Finance {noun} confirmation' + ('.' if concise else f', including {labels}{extra}.'))
    if differences:
        check = differences[0]
        lines.append(f"{check['label']} has a difference of {display(check['difference'])}. {check['action']}")
    elif missing and not concise:
        first = missing[0]
        lines.append(NEXT[first['source']])
    elif not interim_day and not missing:
        lines.append('The required inputs are in. Prepare the report for review before sharing a final figure.')
    return '\n\n'.join(lines)


def ledger_answer(evidence, question):
    """Answer a dated read from exact ledger rows. Never reconstruct one side from the other."""
    query = ledger_query(question)
    ledger = evidence.get('accounts') or {}
    rows = ledger.get('rows') or []
    if not query or not rows:
        return None
    basis = ledger.get('basis') or 'Basis not supplied'
    currency = ledger['currency']
    def money(raw):
        return number({'amount': raw, 'currency': currency})
    note = evidence.get('note') or f"QuickBooks · {ledger['start']} – {ledger['end']}"
    lines = [f"{note.rstrip('.')} · {basis} · {currency}"]
    metrics = []
    mode = query['mode']
    if mode == 'balance':
        def control(label):
            values = [amount(item) for item in evidence.get('figures', [])
                      if item['source'] == 'Trial balance' and item['label'].casefold() == label
                      and item['currency'] == currency and item.get('basis', '') == ledger.get('basis', '')]
            return values[0] if len(values) == 1 else None
        debit, credit = control('debit'), control('credit')
        lines.append(f'Reported debits · {money(debit)}\nReported credits · {money(credit)}')
        metrics = [metric('Debits', money(debit), 'Trial balance'), metric('Credits', money(credit), 'Trial balance')]
        if debit is None or credit is None:
            lines.append('I need both reported totals to check whether they balance.')
        else:
            delta = debit - credit
            if delta:
                direction = 'Debits exceed credits' if delta > 0 else 'Credits exceed debits'
                lines.append(f'{direction} by {money(abs(delta))}. Check the source postings before using this statement.')
            else:
                lines.append('The reported debits and credits agree. Finance still needs to verify how the entries are classified.')
            metrics.append(metric('Difference', money(delta), 'Debits less credits'))
        lines.append(ledger_coverage(evidence))
        return '\n\n'.join(lines), metrics
    if mode == 'number':
        selected = [row for row in rows if row[0] == query['code']]
        if not selected:
            lines.append(f"I found no line linked to account {query['code']} in this trial balance. "
                         "Check the exact code, including leading zeros. An absent line doesn’t establish a zero balance.")
            return '\n\n'.join(lines), metrics
    else:
        lines.append(ledger_coverage(evidence))
        selected = [row for row in rows if not row[0]] if mode == 'missing' else rows
        if not selected:
            lines.append('Every returned trial balance line has a linked account number.')
            return '\n\n'.join(lines), metrics
    if len(selected) == 1:
        code, name, debit, credit = selected[0]
        metrics = [metric('Debit', money(debit), name or 'Trial balance'),
                   metric('Credit', money(credit), name or 'Trial balance')]
    if len(selected) > 6:
        lines.append(f'Showing the first 6 of {len(selected):,} matching lines in statement order.')
    lines.append('\n'.join(
        f"• {code or 'No linked number'} · {name or 'Unnamed account'} · Debit {money(left)} · Credit {money(right)}"
        for code, name, left, right in selected[:6]))
    if mode == 'missing':
        lines.append('Check the account number and record ID in the QuickBooks chart. I left unmatched numbers blank.')
    return '\n\n'.join(lines), metrics


def explain(run, evidence, question, focus):
    """Cite exact saved sources, and answer a small follow-up from the already observed controls."""
    q = text(question)
    metrics, lines = [], []
    if focus and focus['amount'] is not None:
        formatted = display(focus['amount'])
        lines.append(f"Finance · {focus['label']} is {formatted} in {focus['source']}.")
        lines.extend(str(note).replace('(None)', '(unknown)') for note in focus['trace'][:3] if 'None' not in str(note))
        metrics.append(metric(focus['label'], formatted, focus['source']))
    figures = evidence.get('figures', []) if evidence.get('available') or evidence.get('pin') else []
    labels, sources = next(((wanted, missing) for pattern, wanted, missing in TOPICS if has(pattern, q)),
                           ([f['label'] for f in figures[:3]], []))
    selected = [f for f in figures if f['label'] in labels]
    if run.kind == 'receivables' and has('ageing|aging|overdue', q):
        selected = [f for f in figures if f['label'].startswith('Receivables')][:7]
    if selected:
        lines.append(evidence['note'])
        for f in selected:
            source = ' · '.join(filter(None, (f['source'], f.get('basis'))))
            lines.append(f"• {f['label']} · {number(f)} · {source}")
            metrics.append(metric(f['label'], number(f), 'QuickBooks · ' + source))
        if any(f['label'] == 'Income' and amount(f) is None for f in selected):
            lines.append('QuickBooks left the Income line blank. It did not explain why. I can’t infer sales, '
                         'a margin or zero income from the reported net result. Check the income accounts for the period.')
    if focus and focus['amount'] is None:
        lines.append(f"{focus['label']} is still unknown in {focus['source']}.")
    if not lines:
        lines.append('I couldn’t establish that figure from the available records.')
    if selected or not focus or focus['amount'] is None:
        lines.append(LIMITS[run.kind])
    keys = [item['source'] for item in run.checklist() if item['status'] != 'received']
    first = next((s for s in sources if s in keys), keys[0] if keys else None)
    if first:
        lines.append('Next step · ' + NEXT[first])
    return '\n'.join(lines), metrics[:3]


def movements(first, last):
    """Do not compare unlike bases, currencies or incomplete ranges as whole months."""
    if not first.get('available') or not last.get('available'):
        return []
    a, b = first['end'], last['end']
    if a >= b or not (a[8:] == b[8:] or not interim('accounts', a) and not interim('accounts', b)):
        return []
    def identity(f):
        return f['source'], f['label'], f['currency'], f.get('basis', '')
    earlier = {identity(f): f for f in first['figures']}
    result = []
    for item in last['figures']:
        old = earlier.get(identity(item))
        if not old:
            continue
        if not item.get('basis') and item['source'] not in ('Receivables ageing', 'Payables ageing'):
            continue
        start, end = amount(old), amount(item)
        change = end - start if start is not None and end is not None else None
        result.append((item, start, end, change))
    return result


def change_text(item, start, end, change):
    if change is None:
        return 'Unknown'
    if not change:
        return 'Unchanged'
    return ('Up ' if change > 0 else 'Down ') + number(item, abs(change))
