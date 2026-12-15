"""Read-only tie-out of QuickBooks ageing summaries and their open entries, by displayed name."""
from dataclasses import dataclass, field
from decimal import Decimal, localcontext

FOLLOW_UP = (r'offsets?|add up|tie (?:out|back)|open (?:entries|amounts)|positive balances?|negative (?:lines|entries)|'
             r'(?:show|explain|check|break down) (?:me )?(?:the |those |these )?(?:net |open )?balances?')


class MissingEvidence(ValueError):
    pass


@dataclass
class Entries:
    positive: Decimal = Decimal(0)
    negative: Decimal = Decimal(0)
    net: Decimal = Decimal(0)
    count: int = 0
    below_zero: int = 0
    above_zero: int = 0

    def add(self, amount):
        self.count += 1
        self.net += amount
        if amount < 0:
            self.negative += amount
            self.below_zero += 1
        elif amount > 0:
            self.positive += amount
            self.above_zero += 1


@dataclass
class Check:
    party: str
    currency: str
    date: str
    basis: str
    reported: Decimal
    expected: dict[str, Decimal]
    by_name: dict[str, Entries] = field(default_factory=dict)
    all: Entries = field(default_factory=Entries)

    @property
    def matches(self):
        with localcontext() as ctx:
            ctx.prec = 64
            return (self.reported == self.all.net == sum(self.expected.values())
                    and all(lines.net == self.expected[key] for key, lines in self.by_name.items()))

    def explanation(self, money, *, expand):
        if not self.matches:
            return ('The open entries and ageing summary disagree for the total or at least one name. '
                    'Check the differences in the Balance check sheet before any follow-up.')
        entries = self.all
        names = len(self.expected)
        note = (f'{entries.count:,} open {"entry" if entries.count == 1 else "entries"} '
                f'{"matches" if entries.count == 1 else "match"} the ageing summary for '
                f'{names:,} {self.party} {"name" if names == 1 else "names"}.')
        if not expand:
            return note
        parts = [note, 'As of ' + self.date]
        if entries.above_zero:
            parts.append(f'• Positive entries ({entries.above_zero:,})  {money(entries.positive, self.currency)}')
        if entries.below_zero:
            parts.append(f'• Negative entries ({entries.below_zero:,})  {money(entries.negative, self.currency)}')
        parts.append('• Net open balance  ' + money(entries.net, self.currency))
        positive = sum(v > 0 for v in self.expected.values())
        negative = sum(v < 0 for v in self.expected.values())
        parts.append(f'By name, {positive} positive, {names-positive-negative} at zero and {negative} negative.')
        if positive:
            largest = sorted(((amount, key) for key, amount in self.expected.items() if amount > 0), reverse=True)
            parts.append('Positive balances, largest first')
            parts.extend(f'• {key}  {money(value, self.currency)}' for value, key in largest[:5])
        parts.append('I matched displayed names and amounts only. Negative entries reduce the balance. '
                     'Check the underlying documents and allocations before treating them as payments.')
        if not self.basis:
            parts.append('QuickBooks did not specify an accounting basis on these two reports.')
        return '\n'.join(parts)

    def write(self, layout):
        with localcontext() as ctx:
            ctx.prec = 64
            self._write(layout)

    def _write(self, layout):
        tab = 'Balance check'
        layout.row(tab, 1, ['Open entries by displayed name', self.date, self.currency,
                            self.basis or 'Basis not supplied'], True)
        layout.row(tab, 2, ['Matches' if self.matches else 'Differences to check',
                            'Arithmetic only. Verify documents and allocations before acting.'])
        layout.row(tab, 4, [self.party.title(), 'Open entries', 'Positive entries', 'Negative entries',
                            'Net open', 'Ageing summary', 'Difference'], True)
        for n, (key, entries) in enumerate(sorted(self.by_name.items(), key=lambda item: -item[1].net), 5):
            amount = self.expected[key]
            layout.row(tab, n, [key, entries.count, entries.positive, entries.negative,
                                entries.net, amount, entries.net - amount])
        items = self.all
        layout.row(tab, len(self.expected) + 5, ['Total', items.count, items.positive, items.negative, items.net,
                                                self.reported, items.net - self.reported], True)


def _column(report, label, kind):
    found = [i for i, (title, field_type) in enumerate(report['columns'])
             if title.casefold() == label.casefold() and field_type == kind]
    if len(found) != 1:
        raise MissingEvidence(f'I need one unambiguous {label} column to check the open entries.')
    return found[0]


def _amount(row, column):
    value = row['cells'][column]
    if value is None:
        raise MissingEvidence('Some open balances are blank. I left them unknown and did not calculate a net amount.')
    return Decimal(value)


def check(summary, detail):
    if not summary or not detail or summary['empty'] or detail['empty']:
        raise MissingEvidence('I need rows from both the ageing summary and the detail to check the open entries.')
    party, label, name = ('customer', 'Customer', 'AgedReceivableDetail') if summary['name'] == 'AgedReceivables' else (
        'supplier', 'Vendor', 'AgedPayableDetail')
    if (summary['name'] not in ('AgedReceivables', 'AgedPayables') or detail['name'] != name
            or summary['columns'][0][1] != label
            or any(summary[key] != detail[key] for key in ('end', 'currency', 'basis'))):
        raise MissingEvidence('The ageing reports do not have the same scope. Check the dates, currency and basis.')
    total = _column(summary, 'Total', 'Money')
    amount = _column(detail, 'Open Balance', 'Money')
    index = _column(detail, label, 'String')
    grand = [r for r in summary['rows'] if r['total'] and r['group'] == 'GrandTotal']
    if len(grand) != 1:
        raise MissingEvidence('QuickBooks did not supply a single ageing total to check.')
    expected = {}
    for row in summary['rows']:
        if row['total']:
            continue
        key = row['cells'][0]
        if not key or key in expected:
            raise MissingEvidence(f'There are missing or repeated {party} names. I did not combine them.')
        expected[key] = _amount(row, total)
    result = Check(party, summary['currency'], summary['end'], summary['basis'], _amount(grand[0], total), expected)
    with localcontext() as context:
        context.prec = 64
        for row in detail['rows']:
            if row['total']:
                continue
            key = row['cells'][index]
            if key not in expected:
                raise MissingEvidence(f'I could not match every open entry to an exact {party} name.')
            balance = _amount(row, amount)
            result.by_name.setdefault(key, Entries()).add(balance)
            result.all.add(balance)
    if not expected or result.by_name.keys() != expected.keys():
        raise MissingEvidence(f'I need open entries for each {party} in the summary before checking the balance.')
    return result
