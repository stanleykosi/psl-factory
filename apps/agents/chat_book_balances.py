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


# QuickBooks labels. Neither invoice dates nor the Total column identify a past due band.
_BANDS = {'1 - 30': '1–30', '31 - 60': '31–60', '61 - 90': '61–90', '91 and over': '91+'}


@dataclass
class Overdue:
    balance: Check
    bands: tuple[str, ...]
    rows: dict[str, tuple[Decimal | None, ...]]

    @property
    def groups(self):
        positive, negative, zero, unknown = [], [], [], []
        for key, values in self.rows.items():
            known = [v for v in values if v is not None]
            if not known:
                unknown.append(key)
            elif not any(known):
                zero.append(key)
            else:
                if max(known) > 0:
                    positive.append(key)
                if min(known) < 0:
                    negative.append(key)
        return positive, negative, zero, unknown

    def metrics(self, money):
        from .chat_types import metric
        positive, negative, zero, unknown = self.groups
        scope = '91+ days only' if self.bands == ('91+',) else 'By displayed name'
        result = [metric('Positive', len(positive), scope), metric('Negative', len(negative), scope),
                  metric('Zero only', len(zero), 'Among supplied amounts')]
        if unknown:
            result.append(metric('Unknown', len(unknown), 'All requested bands blank'))
        else:
            key = max(self.balance.expected, key=self.balance.expected.get)
            if self.balance.expected[key] > 0:
                result.append(metric('Largest open balance', money(self.balance.expected[key], self.balance.currency), key))
        return result

    def explanation(self, money):
        check = self.balance
        positive, negative, zero, unknown = groups = self.groups
        scope = '91+ days past due' if self.bands == ('91+',) else 'past due'
        if positive:
            names = check.party if len(positive) == 1 else check.party + 's'
            lead = f'QuickBooks shows positive amounts {scope} for {len(positive)} {names}.'
        elif len(unknown) == len(self.rows):
            lead = f'QuickBooks left all requested {scope} amounts blank for every {check.party}.'
        else:
            lead = f'QuickBooks shows no positive amounts in the supplied {scope} bands for {check.party}s.'
        lines = [f'{check.date} · {lead}',
                 f'By name · {len(positive)} positive · {len(negative)} negative · '
                 f'{len(zero)} with only zeros shown · {len(unknown)} unknown']
        # Preserve an example of each sign even if the first page is all positive.
        shown = {items[0] for items in groups if items}
        for key in self.rows:
            if len(shown) >= 8:
                break
            shown.add(key)
        for key, values in self.rows.items():
            if key in shown:
                amounts = [f'{band} days {money(v, check.currency)}'
                           for band, v in zip(self.bands, values) if v is not None]
                lines.append(f'• {key}  ' + (' · '.join(amounts) or 'Unknown'))
        if len(shown) < len(self.rows):
            lines.append(f'The Overdue by name sheet includes all {len(self.rows):,} names.')
        if any(None in values for values in self.rows.values()):
            supplied = [b for i, b in enumerate(self.bands) if any(row[i] is not None for row in self.rows.values())]
            prefix = f'QuickBooks reports amounts for {", ".join(supplied)} days. ' if supplied else ''
            lines.append(prefix + 'Blank bands are unknown.')
        if negative:
            note = 'Negative amounts may be credits or offsets.'
            if set(negative).intersection(positive):
                note += ' A name with both signs is counted in both groups.'
            lines.append(note)
        lines.append('Open balances match the detail by displayed name. Check individual invoices and allocations '
                     'to establish their status.')
        return '\n'.join(lines)

    def write(self, layout):
        tab = 'Overdue by name'
        check = self.balance
        layout.row(tab, 1, ['QuickBooks ageing', 'As of ' + check.date, check.currency,
                            check.basis or 'Basis not supplied'], True)
        layout.row(tab, 2, ['Past due by name', 'Open balance includes all ages. Blank bands are unknown.'])
        layout.row(tab, 3, ['Scope', 'Negative values can be credits or offsets. Verify individual invoices separately.'])
        layout.row(tab, 4, [check.party.title(), 'Open balance', *(f'{b} days' for b in self.bands), 'Bands supplied'], True)
        for i, (key, amounts) in enumerate(self.rows.items(), 5):
            supplied = ', '.join(b for b, v in zip(self.bands, amounts) if v is not None)
            layout.row(tab, i, [key, check.expected[key], *amounts, supplied or 'Unknown'])


def overdue(summary, detail, *, over_90=False):
    """Project the existing matched pair only. No balance is allocated into a missing band."""
    balance = check(summary, detail)
    if not balance.matches:
        raise MissingEvidence('The ageing summary and open entries disagree. Check the balances before using past due amounts.')
    columns = {}
    for i, (title, kind) in enumerate(summary['columns'][1:], 1):
        label = title.casefold()
        if kind != 'Money' or label in columns or label not in (*_BANDS, 'current', 'total'):
            raise MissingEvidence('I need unambiguous QuickBooks ageing bands to identify past due amounts.')
        columns[label] = i
    selected = {k: v for k, v in _BANDS.items() if not over_90 or v == '91+'}
    if not selected.keys() & columns.keys():
        raise MissingEvidence('QuickBooks did not supply the requested past due bands. An open total is not an ageing band.')

    rows = {}
    with localcontext() as ctx:
        ctx.prec = 64
        for row in summary['rows']:
            if row['total']:
                continue
            key = row['cells'][0]
            values = {k: Decimal(row['cells'][i]) for k, i in columns.items() if row['cells'][i] is not None}
            # Check a complete split, without imputing any difference when Current or another band is missing.
            if all(k in values for k in ('current', *_BANDS)):
                if values['current'] + sum(values[k] for k in _BANDS) != balance.expected[key]:
                    raise MissingEvidence('A full set of ageing bands differs from its open balance. Check the source report.')
            rows[key] = tuple(values.get(k) for k in selected)

        # Verify only fully populated columns against the provider's own subtotal. Keep signs separate in the result.
        grand = next(r['cells'] for r in summary['rows'] if r['total'] and r['group'] == 'GrandTotal')
        for i, label in enumerate(selected):
            reported = grand[columns[label]] if label in columns else None
            if reported is not None and all(row[i] is not None for row in rows.values()):
                if sum(row[i] for row in rows.values()) != Decimal(reported):
                    raise MissingEvidence('The named past due amounts disagree with the QuickBooks band total.')

    def order(item):
        key, amounts = item
        values = [v for v in amounts if v is not None]
        if not values:
            return (3, 0, key)
        if max(values) > 0:
            return (0, -max(values), key)
        return (1 if min(values) < 0 else 2, min(values), key)

    return Overdue(balance, tuple(selected.values()), dict(sorted(rows.items(), key=order)))
