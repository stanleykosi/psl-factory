"""Explain the current QuickBooks P&L from named controls, without inferred zeroes."""
from decimal import Decimal, localcontext

from .chat_report_intents import has


MARGIN = r'(?:(?:gross|net|operating) )?(?:profit )?margins?'
MOVEMENT = (r'why|what (?:drove|caused|explains?|changed|happened to)|drivers?|drove|behind|'
            r'increase\w*|decrease\w*|drop\w*|declin\w*|fall|fell|rise|rose|grow|grew|go (?:up|down)|'
            r'change\w*|movement\w*|swing|worse|better|higher|lower|improve\w*|shrink|shrank')
RESULT = r'profits?|loss(?:es)?|income|net result|bottom line|earnings|revenues?|expenses?|cost of sales'
CONTEXT = (r'^(?:why|how come|why is that|why was that|what happened|what changed|'
           r'(?:what|which accounts?) (?:drove|caused|explains?) (?:it|that|this|the (?:change|drop|difference|increase))'
           r'|explain (?:the |that )?(?:change|difference|movement)|break (?:that|it) down)$')


def focus(q, previous):
    if has(r'assets?|loan|cash|collections?|customers?|suppliers?|equity|by (?:unit|department|client)|'
           r'(?:business|per) unit|per project|invoices?|receivables?|payables?|by product|targets?|'
           r'projects?|forecast\w*|budget|plan\w*|bids?|pricing|mark[ -]?up|what is a|what does .+ mean|how (?:can|do) i', q):
        return ''
    if has(MARGIN, q):
        if has(r'gross', q):
            return 'Gross profit'
        if has(r'operating', q):
            return 'Operating income'
        return 'Net income'
    if has(MOVEMENT, q) and has(RESULT, q):
        return 'movement'
    if previous.get('view') == 'ProfitAndLoss' and has(CONTEXT, q):
        return previous.get('analysis') or 'movement'
    return ''


def _value(rows, name):
    values = [r['amount'] for r in rows if r['label'] == name]
    if len(values) == 1 and values[0] is not None:
        return Decimal(values[0])


def _margin(kind, periods, titles):
    title = {'Gross profit': 'Gross', 'Operating income': 'Operating', 'Net income': 'Net'}[kind]
    rates, lines = [], []
    for rows, label in zip(periods, titles):
        income, result = _value(rows, 'Income'), _value(rows, kind)
        if income is None or income <= 0 or result is None:
            reason = ('income is missing' if income is None else 'income is zero or negative' if income <= 0
                      else f'{kind.lower()} is missing')
            lines.append(f'{label} · I can’t quote a {title.lower()} margin because {reason}.')
            continue
        rate = result * 100 / income
        rates.append(rate)
        lines.append(f'{label} · {title} margin was {rate:,.2f}% ({kind.lower()} divided by income).')
    if len(rates) == 2:
        difference = rates[0] - rates[1]
        if abs(difference) >= Decimal('0.005'):
            direction = 'higher' if difference > 0 else 'lower'
            lines.insert(0, f'{title} margin was {abs(difference):,.2f} percentage points {direction} '
                         f'in {titles[0]} than in {titles[1]}.')
        else:
            lines.insert(0, 'The two margins agree within 0.005 percentage points.')
    return '\n'.join(lines)


def _bridge(periods, titles, money, currency):
    def movement(label):
        now, before = (_value(rows, label) for rows in periods)
        if now is not None and before is not None:
            return now - before
    net = movement('Net income')
    if net is None:
        return 'I need net income for both periods to explain the change in profit.'
    lead = f'Net income was unchanged in {titles[0]} compared with {titles[1]}.'
    if net:
        direction = 'higher' if net > 0 else 'lower'
        lead = f'Net income was {money(abs(net), currency)} {direction} in {titles[0]} than in {titles[1]}.'
    impacts, missing = [], []
    for name, sign in [('Income', 1), ('Cost of sales', -1), ('Operating expenses', -1), ('Net other income', 1)]:
        delta = movement(name)
        if delta is None:
            missing.append(name.lower())
        elif delta:
            impacts.append((delta * sign, name, delta))
    lines = [lead]
    for effect, name, delta in sorted(impacts, key=lambda x: abs(x[0]), reverse=True):
        direction = 'Higher' if delta > 0 else 'Lower'
        impact = 'increased profit by' if effect > 0 else 'reduced profit by'
        lines.append(f'• {direction} {name.lower()} {impact} {money(abs(effect), currency)}.')
    remainder = net - sum(value for value, _, _ in impacts)
    if remainder:
        direction = 'increase' if remainder > 0 else 'decrease'
        lines.append(f'That leaves a net {direction} of {money(abs(remainder), currency)} unexplained.')
    if missing:
        lines.append('I couldn’t compare ' + ', '.join(missing) + '. I left those amounts unknown.')
    if impacts or remainder:
        lines.append('Check the postings and their dates before attributing these movements to a business event.')
    return '\n'.join(lines)


def explain(kind, periods, titles, money):
    if not kind:
        return ''
    identities = {(r['source'], r['basis'], r['currency']) for rows in periods for r in rows}
    if len(identities) != 1 or not all(next(iter(identities))):
        return 'I need a consistent reporting basis and currency to analyse these figures.'
    with localcontext() as ctx:
        ctx.prec = 64
        if kind != 'movement':
            return _margin(kind, periods, titles)
        if len(periods) != 2:
            return 'Which other period should I check to explain the movement?'
        return _bridge(periods, titles, money, next(iter(identities))[2])
