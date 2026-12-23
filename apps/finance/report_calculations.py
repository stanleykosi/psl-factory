"""PSL's four workbook layouts, revision one. Amounts are signed NGN, never binary floats."""
import re
from datetime import datetime
from decimal import Decimal, localcontext

from django.core.exceptions import ValidationError

from .report_books import Book
from .rules import amount_text as money

POSITION_SUMS = {16:range(8,15), 23:[20,21], 33:range(26,32), 35:[23,33]}
CASH_SUMS = {8:[6,7],16:[8,11,12,13,14],21:[16,18,19],25:[21,23],34:[28,29,30,31,32],41:[37,38,39],
             43:[25,34,41],45:[43,44],51:[48,49]}

WORKBOOK_RULES = 'finance-workbook/v3'
TITLES = {'accounts': 'Management accounts', 'units': 'Business-unit financials',
          'receivables': 'Receivables', 'forecast': 'Cash forecast'}
PL = 'Income statement'
UNITS = 'Income stat'
PLAN = 'Sheet1'
THOUSAND = Decimal(1000)
# PSL's BU sheet heads the core-banking unit "Bank"; people see it as Core Banking (design engineer, 18 Dec 2026). The sheet label is still
# checked as "Bank".
SHOWN_UNITS = {'Bank': 'Core Banking'}


def add(values):
    return None if not values or None in values else sum(values)


def period_start(period):
    try:
        start = datetime.strptime(period, '%Y-%m').date()
        if start.strftime('%Y-%m') == period and 1900 <= start.year <= 9998:
            return start
    except (ValueError, TypeError):
        pass
    raise ValidationError('Choose a month and year.')


def period_after(start, offset):
    n = start.month - 1 + offset
    return f'{start.year + n//12}-{1+n%12:02d}'


class Calculation:
    def __init__(self, book, period):
        self.book = book
        self.start = period_start(period)
        self.period = period
        self.figures = []
        self.checks = []
        self.values = {}
        self.generated = {}
        self.unresolved = set()

    def require_label(self, sheet, cell, text):
        if text.casefold() not in self.book.label(sheet, cell).casefold():
            raise ValidationError(f'Check {sheet}!{cell}. Expected {text} in this layout.')

    def value(self, sheet, cell, scale=1):
        v = self.book.value(sheet, cell)
        if self.book.unresolved(sheet, cell):
            self.unresolved.add((sheet, cell))
        return v*scale if isinstance(v, Decimal) else None

    def check(self, label, a, b, action):
        delta = a - b if a is not None and b is not None else None
        self.checks.append(dict(label=label, difference=money(delta), passed=delta == 0,
                                action=action))

    def line(self, key, name, sheet, cell, scale=1, *, components=(), gap='', section='', expected=None):
        v = self.value(sheet, cell, scale)
        trace = self.book.trace(sheet, cell)
        basis = 'reported'
        if components:
            expected = add([self.values[k]*sign if self.values[k] is not None else None for k,sign in components])
            labels = {f['key']:f['label'] for f in self.figures}
            trace.insert(0, 'Calculation in naira ' + ' '.join(
                ('+' if sign>0 else '−') + ' ' + labels[k] for k,sign in components))
        if expected is not None and self.book.blank(sheet, cell):
            # Only fill absent outputs with complete operands. Never overwrite a supplied total.
            v = expected
            basis = 'generated'
            trace.insert(0, 'Generated from complete inputs. The source total was blank.')
        elif components or expected is not None:
            self.check(name+' compared with source', expected, v, 'Check the component amounts and the saved formula.')
            if expected is not None and self.checks[-1]['passed']:
                basis = 'recalculated'
        if v is None:
            basis = 'missing'
            if self.book.unresolved(sheet, cell):
                gap = f'{sheet}!{cell} has a formula without a saved numeric result. Supply a checked value.'
            gap = gap or 'Supply the amount or confirm why this row does not apply.'
        if scale != 1:
            trace.insert(0, f'Workbook in thousands. Multiply by {scale} for naira.')
        if basis == 'generated':
            self.generated.setdefault(sheet, {})[cell] = format(v/scale, 'f')
        self.values[key] = v
        self.figures.append(dict(key=key, label=name, amount=money(v), source=f'{sheet}!{cell}', section=section,
                                 basis=basis, trace=trace, gap=gap))
        return v

    def accounts(self):
        self.require_label(PL, 'A9', 'core business revenue')
        self.require_label(PL, 'A27', 'profit before tax')
        self.require_label(PL, 'A5', '000')
        self.require_label(PL, 'H5', self.start.strftime('%B %Y'))
        # An empty revaluation row is left visible. Only compare it as part of
        # the subtotal when Finance actually supplied a numeric revaluation.
        for col, prefix, section in [('H','','Month'), ('E','ytd_','Year to date')]:
            for r in (9,10,12,13,14,15,17,18,20,21,22,23,25,27,28,29,7):
                key = {9:'revenue',10:'direct_cost',12:'net',13:'revaluation',14:'other_income',15:'operating',
                       17:'impairment',18:'after_provision',20:'staff',21:'depreciation',22:'expenses',
                       23:'overhead',25:'finance_cost',27:'profit',28:'tax',29:'after_tax',7:'gross'}[r]
                parts = {12:['revenue','direct_cost'],15:['net','revaluation','other_income'],
                         18:['operating','impairment'],23:['staff','depreciation','expenses'],
                         27:['after_provision','overhead','finance_cost'],29:['profit','tax'],
                         7:['revenue','other_income']}.get(r, [])
                if r == 15 and self.value(PL, col+'13') is None:
                    parts = []
                self.line(prefix+key, self.book.label(PL,'A'+str(r)) or key.replace('_',' ').capitalize(), PL, col+str(r), THOUSAND,
                          section=section, components=[(prefix+p,1) for p in parts])
        for r in (9,10,11,12,13,14,18,19,20,21,28,29,31,36,37,38,39,40,46,47,48,49,50,51,52,53,54,55,56,57,58):
            self.line('note'+str(r), self.book.label('Notes 1-4','B'+str(r)) or f'Note row {r}', 'Notes 1-4',
                      'G'+str(r), THOUSAND, section='Income and costs')
        for title, rows, direction, target in [('Revenue', range(9,15),1,'revenue'),('Direct costs',range(18,22),-1,'direct_cost'),
                                                ('Staff',range(36,41),-1,'staff'),('Operating costs',range(46,59),-1,'expenses')]:
            self.check(title+' against notes', self.values[target], add([
                self.values['note'+str(r)]*direction if self.values['note'+str(r)] is not None else None for r in rows]),
                'Reconcile the income statement to Notes 1–4 and the trial balance.')
        self.require_label('INCOME LINE','AQ2',self.start.strftime("%b'%y"))
        for r in range(3,15):
            gap = {3:'Billable verification counts and dated customer rates.',
                   4:'Confirm which account openings earn a fee.',
                   5:'Chargeable QR activity and agreed fees.',
                   6:'Inward transfer volumes, exclusions and pricing.',
                   7:'Outward transfer volumes, reversals and pricing.',
                   8:'Interest statement and agreed lending share.',
                   9:'Point-of-sale settlement and commission calculation.',
                   11:'Support for the transfer between development and maintenance.',
                   12:'Support for the transfer between development and maintenance.'}.get(r,'')
            self.line('driver'+str(r), self.book.label('INCOME LINE','B'+str(r)) or f'Service {r}',
                      'INCOME LINE','AQ'+str(r),gap=gap,section='Products')
        self.line('products','Product detail total','INCOME LINE','AQ15',section='Products',
                  expected=add([self.values['driver'+str(n)] for n in range(3,15)]))
        self.check('Products less company revenue', self.values['products'], self.values['revenue'],
                   'Check the BaaS breakdown and the price or adjustment behind the difference.')
        for tab, group, prefix, rules in [
                ('BalanceSheet', 'Financial position', 'balance', POSITION_SUMS),
                ('Statement of Cashflows', 'Historical cash', 'cash', CASH_SUMS)]:
            rows = sorted(set(rules).union(*rules.values()))
            for r in rows:
                name = self.book.label(tab,'A'+str(r)) or self.book.label(tab,'B'+str(r)) or f'{group} row {r}'
                self.line(prefix+str(r), name, tab, 'C'+str(r), THOUSAND, section=group,
                          components=[(prefix+str(k), 1) for k in rules.get(r, ())])
        for label,a,b,action in [
                ('Closing cash against financial position','cash45','balance8','Check bank balances and placements.'),
                ('Cash flow earnings against income','cash6','ytd_after_tax','Check after-tax earnings.'),
                ('Cash flow earnings before tax','cash8','ytd_profit','Check the tax adjustment.'),
                ('Assets less liabilities and equity','balance16','balance35','Check balance sheet accounts.'),
                ('Historical closing cash less components','cash45','cash51','Reconcile bank and cash balances and check the period.'),
                ('Cumulative profit comparison','balance29','ytd_after_tax','Check opening equity and prior period entries.')]:
            self.check(label,self.values[a],self.values[b],action)

    def require_period(self, sheet, cell, expected):
        label = self.book.label(sheet, cell).upper().removeprefix('TOTAL ').strip()
        for pattern in ('%Y-%m', '%b %Y', '%B %Y', '%b-%Y', '%B-%Y', '%Y-%m-%d', '%d %B %Y', '%d/%m/%Y'):
            try:
                stamp = datetime.strptime(label, pattern)
            except ValueError:
                continue
            if stamp.strftime('%Y-%m') == expected:
                return
        raise ValidationError(f'Check {sheet}!{cell}. Include the month and year for {expected}.')

    def units(self):
        self.require_label(UNITS,'A4','revenue')
        self.require_period(UNITS,'X3',self.period)
        for col, first, name in [('E','B','BaaS'),('J','G','IT Services'),('O','L','SaaS'),('T','Q','Bank'),('X','X','Company')]:
            if col != 'X':
                self.require_label(UNITS, first+'2', name)
                self.require_period(UNITS, col+'3', self.period)
            for r in (4,5,6,7,8,9,10,11,12):
                key = col+str(r)
                parts = {6:[4,-5],8:[6,-7],12:[8,-9,-10,-11]}.get(r,[])
                gap = 'Confirm the allocation working for this cost pool.' if r in (7,9,10,11) and col!='X' else ''
                shown = SHOWN_UNITS.get(name, name)
                self.line(key, shown+' · '+(self.book.label(UNITS,'A'+str(r)) or 'After staff costs'),UNITS,key,
                          section=shown,components=[(col+str(abs(p)),1 if p>0 else -1) for p in parts],gap=gap)
        self.line('X13','Company other income',UNITS,'X13',section='Company')
        self.line('X14','Company profit before tax',UNITS,'X14',components=[('X12',1),('X13',1)],section='Company')
        for r in (4,5,7,9,10,11,12):
            self.check('Unit sum against '+(self.book.label(UNITS,'A'+str(r)) or str(r)),
                       add([self.values[c+str(r)] for c in 'EJOT']),self.values['X'+str(r)],
                       'Review business-unit totals and any unassigned entries.')
        if 'staff' in self.book.paths and self.book.label('staff','F1').lower()=='team':
            # Use only the presence of roster fields. Names and individual records do not enter report traces.
            roster = self.book.read('staff')
            rows = [a[1:] for a in roster if re.fullmatch(r'F\d+',a) and a!='F1' and roster[a][0]]
            missing = sum(not self.book.label('staff','E'+r) for r in rows)
            for figure in self.figures:
                if figure['key'] in ('E7','J7','O7','T7','X7'):
                    figure['trace'].append(f'Staff roster, columns E–F. {len(rows)} rows with teams, '
                                           f'{missing} without departments. No pay amounts in this roster.')
                    if figure['key']!='X7':
                        figure['gap']='Supply the payroll total and how it was assigned to this unit. A roster alone cannot establish pay.'
        if 'Sheet2' in self.book.paths and self.book.label('Sheet2','A5').lower()=='staff cost':
            for r in (3,4,5,7):
                label = self.book.label('Sheet2','A'+str(r)) or f'Cost pool {r}'
                self.line('pool'+str(r),label,'Sheet2','F'+str(r),section='Allocation working',
                          expected=add([self.value('Sheet2',c+str(r)) for c in 'BCDE']),
                          gap='Confirm which month and allocation basis this working covers. It is not added to unit costs.')
            if None not in (self.values['pool5'],self.values['X7']):
                delta = money(self.values['pool5']-self.values['X7'])
                next(f for f in self.figures if f['key']=='pool5')['trace'].insert(
                    0, f'Allocation working less monthly staff costs {delta} NGN. Confirm the period before using these amounts.')

    def receivables(self):
        self.require_label('SUMMARY','A168','total receivables')
        self.require_label('SUMMARY','A167',self.start.strftime("%b'%y"))
        self.require_label('GL','A1','transaction date')
        self.line('opening','Opening customer debt','GL','D3',section='Ledger')
        last = self.values['opening']
        last_date = None
        for r in range(4,221):
            try:
                when = datetime.strptime(self.book.label('GL','A'+str(r)), '%d/%m/%Y').date()
            except ValueError as exc:
                raise ValidationError(f'Check the transaction date in GL!A{r}.') from exc
            if when.year != self.start.year or when.month > self.start.month:
                raise ValidationError(f'GL!A{r} is outside the selected cutoff.')
            last_date = when
            last = add([last,self.value('GL','C'+str(r))])
            saved = self.value('GL','D'+str(r))
            if (last is None or (saved is None and r!=220) or
                    (saved is not None and last != saved)):
                self.check(f'Ledger row {r}',last,saved,'Check this entry and the previous running balance.')
                # Continue checking dates even if an earlier running total was wrong.
        if last_date and last_date.month != self.start.month:
            raise ValidationError('The ledger does not reach the chosen month.')
        if any(re.fullmatch('C[0-9]+', a) and int(a[1:])>220 and not self.book.blank('GL',a) for a in self.book.read('GL')):
            raise ValidationError('The ledger has additional rows. Check the end of this schedule before importing.')
        self.line('ledger','Ledger closing balance','GL','D220',expected=last,section='Ledger')
        self.figures[-1]['trace'].insert(0, 'Opening debt GL!D3 plus signed transactions GL!C4:C220.')
        for r in range(132,168):
            self.line('due'+str(r),self.book.label('SUMMARY','A'+str(r)) or f'Summary row {r}','SUMMARY','B'+str(r),
                      gap='Customer invoice batch behind the API amount.' if r==167 else '',section='Customer schedule')
        total = self.line('outstanding','Total customer schedule','SUMMARY','B168',section='Customer schedule',
                          components=[('due'+str(r),1) for r in range(132,168)])
        self.check('Ledger less customer schedule',self.values['ledger'],total,
                   'Match open invoices, receipts, adjustments and withholding evidence as at this date.')
        if 'BAAS ' in self.book.paths and self.book.label('BAAS ','IH1').upper()=='DUE TILL DATE':
            due = self.line('baas_due','BaaS customer balances','BAAS ','IH253',section='Customer checks')
            self.check('BaaS summary less customer balances',self.values['due132'],due,
                       'Check the cutoff and customer rows on the BaaS sheet before using this balance.')
        if 'Invoice Report' in self.book.paths:
            tab = 'Invoice Report'
            self.require_label(tab,'D1','calls')
            self.require_label(tab,'E1','cost per api')
            self.require_label(tab,'H1','gross')
            for key, col, title in [('invoice_net','F','Charges before tax'),('invoice_tax','G','Tax'),
                                    ('invoice_gross','H','Total including tax')]:
                values = [self.value(tab,col+str(r)) for r in range(2,130) if not self.book.blank(tab,col+str(r))]
                self.line(key,title,tab,col+'130',expected=add(values),section='Usage invoice working',
                          gap='Confirm the billing month and customer batch. This sheet is separate from the amount entered on the summary.')
            self.check('Usage charges and tax against gross',add([self.values['invoice_net'],self.values['invoice_tax']]),
                       self.values['invoice_gross'],'Reconcile charges, tax and the invoice batch total.')
            priced, unresolved = [], []
            for r in range(2,130):
                calls, price, fee = (self.value(tab,col+str(r)) for col in 'DEF')
                if all(self.book.blank(tab,col+str(r)) for col in 'DEF'):
                    continue
                if calls is None or price is None or fee is None or calls*price != fee:
                    self.check(f'Usage charge row {r}', None if calls is None or price is None else calls*price,
                               fee, 'Check calls, price and charge against the invoice batch.')
                    unresolved.append(str(r))
                else:
                    priced.append(r)
            line = next(f for f in self.figures if f['key']=='invoice_net')
            line['trace'].insert(0,f'Calls × unit price (D × E against F). {len(priced)} matched. '
                                 f'{len(unresolved)} need investigation. Rows '+', '.join(unresolved[:20]))
            extra = sum(self.value(tab,'D'+str(r)) is not None for r in range(132,153))
            if extra:
                line['gap'] += f' Check {extra} later call counts outside the total at row 130.'

    def forecast(self):
        self.require_label(PLAN,'A15','inflow')
        self.require_label(PLAN,'A33','outflow')
        previous = None
        for i,c in enumerate('BCDEF'):
            month = period_after(self.start,i)
            self.require_period(PLAN,c+'1',month)
            for r in [*range(3,16),*range(17,36)]:
                key = c+str(r)
                v = self.book.value(PLAN,key)
                if self.book.blank(PLAN,key) and r not in (15,33,34,35):
                    continue
                gap = ''
                if r==34 and i==0 and self.value(PLAN,'L24') is None:
                    gap = 'Opening bank amount at L24 is blank. Confirm available cash.'
                elif v is not None and not isinstance(v,Decimal):
                    gap = f'Check {PLAN}!{key}. A number is needed here.'
                parts = [(c+'34',1),(c+'15',1),(c+'33',-1)] if r==35 else []
                if r in (15,33):
                    # Excel SUM ignores empty lines. Require a numeric breakdown before accepting a total.
                    details = range(3,15) if r==15 else range(17,33)
                    parts = [(c+str(n),1) for n in details if c+str(n) in self.values]
                    if not parts:
                        gap = 'No itemised amounts. Confirm this total against the cash plan.'
                opening = previous if i else self.value(PLAN,'L24')
                label = 'Opening cash' if r==34 else self.book.label(PLAN,'A'+str(r)) or f'Cash plan row {r}'
                self.line(key, label, PLAN,key,section=month,components=parts,gap=gap,
                          expected=opening if r==34 else None)
                if r==34:
                    origin = 'L24' if not i else 'BCDEF'[i-1]+'35'
                    self.figures[-1]['trace'].insert(0, 'Carry forward Sheet1!'+origin+'.')
            if i:
                self.check(month+' opening less previous close',self.values[c+'34'],previous,
                           'Carry the previous closing balance forward once.')
            previous = self.values[c+'35']


def calculate(data, kind, period):
    if kind not in TITLES:
        raise ValidationError('Choose a report format.')
    with localcontext() as ctx:
        ctx.prec = 256
        run = Calculation(Book(data),period)
        getattr(run,kind)()
        traced = {f['source'] for f in run.figures}
        for sheet, cell in sorted(run.unresolved):
            if f'{sheet}!{cell}' not in traced:
                run.line(f'unresolved_{len(run.figures)}', 'Unresolved formula', sheet, cell, section='Source checks')
        return dict(figures=run.figures, checks=run.checks, sheets=list(run.book.paths), generated=run.generated,
                    workbook_rules=WORKBOOK_RULES)
