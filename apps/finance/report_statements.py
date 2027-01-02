"""April management and unit layouts. Signed postings use positive natural amounts."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from .generation import sum_known, label
from .report_inputs import NOTES, PRODUCTS, SALES, DIRECT, PAY, POSITION, CASH, UNITS
from .report_layout import col
from .report_calculations import CASH_SUMS, POSITION_SUMS, money
from . import report_gaps as gaps, revenue
from .ledger_schedules import account_words, identity, line_name

PL = 'Income statement'
BU = 'Income stat'
THOUSAND = Decimal(1000)
LINES = {
    7:('gross','Gross income'),9:('revenue','Core business revenue'),10:('direct_cost','Direct costs'),
    12:('net','Net revenue'),13:('revaluation','Revaluation'),14:('other_income','Other income'),
    15:('operating','Operating income'),17:('impairment','Impairment'),18:('after_provision','After provision'),
    20:('staff','Staff costs'),21:('depreciation','Depreciation and amortisation'),
    22:('expenses','Other operating expenses'),23:('overhead','Overheads'),25:('finance_cost','Finance charge'),
    27:('profit','Profit before tax'),28:('tax','Tax'),29:('after_tax','Profit after tax'),
}
UNIT_ROWS = {4:'Revenue',5:'Cost of sales',6:'Net revenue',7:'Staff cost',8:'After staff costs',
             9:'Other staff cost',10:'Shared services',11:'Operating expenses',12:'Unit profit before tax'}


def terms(*codes):
    return {k:1 for k in codes}


def combine(*parts):
    result = {}
    for part in parts:
        for k,s in part.items():
            result[k] = result.get(k,0)+s
    return result


def negative(*codes):
    return {k:-1 for k in codes}


RULES = {9:terms(*SALES),10:negative(*DIRECT),13:terms('revaluation'),14:terms('other_income','exchange_gain'),
         17:negative('impairment'),20:negative(*PAY),21:negative('depreciation','amortisation'),
         22:negative(*(NOTES[k] for k in range(46,59)),'shared_services'),25:negative('finance_charge'),28:negative('tax')}
STEPS = {7:(9,14),12:(9,10),15:(12,13,14),18:(15,17),23:(20,21,22),27:(18,23,25),29:(27,28)}
for target,part in STEPS.items():
    RULES[target] = combine(*(RULES[r] for r in part))


def signed(value, sign):
    return None if value is None else sign*value


def source(code):
    return 'sales' if code in SALES else 'pay' if code in PAY else 'costs'


# A total taken from the books (design engineer, 23 Dec 2026) stands for its whole group of classifications, never beside them.
GROUPS = (('@sales','sales',SALES,'sales_total'), ('@pay','pay',PAY,'staff_total'))
OTHER_INCOME = ('other_income','exchange_gain')
INCOME_SHORT = '@income_short'


def op_total(values,rule):
    rule, parts = dict(rule), []
    for key,_,codes,_ in GROUPS:
        if key in values and set(codes) <= set(rule):
            parts.append(signed(values[key],rule[codes[0]]))
            for code in codes:
                rule.pop(code)
    return sum_known(parts+[signed(values[k],v) for k,v in rule.items()])


def waits(values,rule,budget=False):
    """The inputs a line with no amount is waiting for."""
    if budget:
        return {'budget'}
    found = set()
    for code in rule:
        group = next((key for key,_,codes,_ in GROUPS if code in codes), None)
        if group in values:
            if values[group] is None:
                found.add(source(code))
        elif values.get(code) is None:
            # other income that is empty because the books' income total is, waits for the sales
            found.add('sales' if code in OTHER_INCOME and values.get(INCOME_SHORT) else source(code))
    return found


def transactions(run):
    known = {ref: words for link in run.ledger.values() for ref, words in account_words(link.reading).items()}
    linked = set()
    result = []
    for s in ('sales','costs','pay',gaps.POSTED):
        for r in run.rows.get(s,[]):
            m = r['date'][:7]
            if s=='sales':
                if r['activity']:
                    ref = r['activity'].upper()
                    entry = run.activity.get(ref)
                    issue = ('This activity is already counted. Use it once.' if ref in linked
                             else revenue.link_problem(entry,r))
                    if issue:
                        run.need(s,f"{r['reference']} · activity {ref}. {issue}")
                        run.coverage[s].discard(m)
                        continue
                    linked.add(ref)
                    value = Decimal(revenue.amount(entry))
                    if r.get('posting') and value!=Decimal(r['posted_amount']):
                        run.need(s,f"{r['reference']} · the checked activity and the share of posted sales differ.")
                        run.coverage[s].discard(m)
                        continue
                    run.fee_links.append((r,entry,value))
                    assignment = f"{entry.unit} · {entry.service} → {r['unit']} · {r['product']}"
                    if r.get('classification_ref'):
                        assignment += ' · '+r['classification_ref']
                    why = f"{entry.reference} · {assignment} · {entry.quantity} × {entry.rate}"
                elif r.get('posting'):
                    value = Decimal(r['posted_amount'])
                    why = (f"{r['customer']} · {r['unit']} · {r['product']} · "
                           f"journal {r['journal']} line {r['journal_line']} posted on {r['posted_date']}")
                else:
                    value = Decimal(money(Decimal(r['quantity'])*Decimal(r['rate'])))
                    why = r['customer']+' · '+r['quantity']+' × '+r['rate']
            else:
                value = Decimal(r['amount'])
                why = r.get('account',r['unit'])
                if s==gaps.POSTED:
                    r = dict(r,books=True)
                    why += ' · total from QuickBooks'
            ref, account = r['reference'], r['reference'].rsplit('-', 2)[0]
            if account in known:
                # Shown as the account and month; the stored record keeps its own reference.
                ref = f"{known[account]}, {gaps.months_text([m])}"
                said = [r['account'].split(' · ', 1)[1]] if ' · ' in r.get('account', '') else []
                why = ' · '.join(said + (['total from QuickBooks'] if s==gaps.POSTED else []))
            result.append((m,r,value,(ref,' · '.join(filter(None, (why, f"{money(value)} NGN"))))))
    run.result['matched_activity'] = bool(linked) and all(
        entry.reference in linked for entry in run.activity.values()
        if entry.day.isoformat()[:7]==run.period and getattr(getattr(entry,'decision',None),'accepted',False))
    return result


def classified(run, source_name, month, amounts):
    # A row proves its own classification only. A dated no-activity declaration
    # covers the entire source for that month, including each unit and product.
    if month not in run.coverage[source_name]:
        return None
    if month in run.no_activity[source_name]:
        return Decimal(0)
    amounts = list(amounts)
    if not amounts and source_name in run.complete_sources:
        return Decimal(0)
    return sum_known(amounts)


def bucket(rows,months,run,budget=False,books=True):
    monthly, booked = defaultdict(list), defaultdict(list)
    refs = defaultdict(list)
    for m,r,value,ref in rows:
        if m not in months:
            continue
        if not r.get('books'):
            monthly[m,r['code']].append(value)
        elif books and not budget:
            booked[m,r['code']].append((value,ref))
        else:
            continue
        refs[r['code']].append((m,ref,bool(r.get('books'))))
    detail = run.detail_months

    def month_value(code,m):
        if code in OTHER_INCOME and books and not budget and m in run.income_short and m not in detail.get('sales',()):
            return None   # the books' income total for the month is not worked out, so this part of it is not either
        name = 'budget' if budget else source(code)
        if budget or not books:
            return classified(run,name,m,monthly[m,code])
        if name in ('sales','pay') and m not in detail.get(name,()):
            # A line comes from the books only when every posted amount of the month names its line.
            if booked[m,code] and not booked[m,'sales_total']:
                return sum_known(v for v,_ in booked[m,code])
            return classified(run,name,m,monthly[m,code])
        value = classified(run,name,m,monthly[m,code])
        if code in OTHER_INCOME and m not in detail.get('sales',()) and booked[m,code] and value is not None:
            return value+sum_known(v for v,_ in booked[m,code])
        return value

    values = {code:sum_known(month_value(code,m) for m in months) for code in RULES[29]}
    if books and not budget and run.income_short & set(months)-detail.get('sales',set()):
        values[INCOME_SHORT] = True
    used = {code:[] for code in RULES[29]}
    for code,items in refs.items():
        if code in used:
            used[code] = [ref for m,ref,from_books in items
                          if not from_books or m not in detail.get('sales' if code in OTHER_INCOME else source(code),())]
    for key,name,codes,total in GROUPS:
        covered = [m for m in months if m not in detail.get(name,())
                   and any(booked[m,c] for c in (*codes,total))]
        if not covered:
            continue
        values[key] = sum_known(
            sum_known(v for c in (*codes,total) for v,_ in booked[m,c]) if m in covered
            else sum_known(classified(run,name,m,monthly[m,c]) for c in codes) for m in months)
        used[key] = [ref for m in covered for c in (*codes,total) for _,ref in booked[m,c]]
        run.from_books.add(name)
    return values,used


def income_state(run,tx):
    """The months with no income total from the books, and why, for a version made from a read that has income accounts."""
    run.income_short, run.income_why = set(), ''
    link = run.ledger.get('costs') or next(iter(run.ledger.values()), None)
    if not link or not any(a['type']=='Income' and a.get('monthly') for a in link.reading.payload['accounts']):
        return
    made = {m for m,r,_,_ in tx if r.get('books') and r['code']!='staff_total'}
    run.income_short = set(run.months) - made - run.detail_months.get('sales',set())
    if run.income_short:
        from .intuit_connection import options
        from .report_ledger import layout_for
        layout = layout_for(run.case, options())
        run.income_why = gaps.income_plan(link.reading, layout, run.period, gaps.year_rules(run.case,run.period)[0], run.batches)['why']


def statements(run):
    from .report_ledger import check_statement
    tx = transactions(run)
    income_state(run,tx)
    # Keep this as a comparison with customer evidence, never an extra source of sales.
    run.posted_comparison = bucket(tx,[run.period],run,books=False)[0]
    check_statement(run,tx)
    if run.kind=='units':
        units(run,tx)
        return
    layout = run.layout
    # Only a separately approved edition can surface these aggregates to leadership.
    # A service occurrence may also appear in the tracker. Never sum the two measures.
    daily = defaultdict(lambda:defaultdict(Decimal))
    for month,item,amount,_ in tx:
        if month==run.period and 'product' in item:
            daily[item['date']][item['unit']] += amount
    run.result['daily_sales'] = {d:{unit:money(v) for unit,v in entries.items()} for d,entries in daily.items()}
    layout.row(PL,1,['PSL management accounts',gaps.months_text([run.period])],True)
    layout.row(PL,5,['NGN in thousands','Notes','Year budget','YTD budget','Year to date','YTD vs budget',
                     'Month budget',gaps.months_text([run.period]),'Month vs budget','Previous month','Change'],True)
    plan = [(r['date'][:7],r,Decimal(r['amount']),(r['reference'],r['amount'])) for r in run.rows['budget']]
    data = {}
    for c,prefix,name,months in [('H','','Month',[run.period]),('E','ytd_','Year to date',run.months),
                                 ('J','previous_','Previous month',run.months[-2:-1]),
                                 ('C','annual_','Annual target',[run.period[:4]+f'-{m:02d}' for m in range(1,13)]),
                                 ('D','plan_ytd_','Year to date target',run.months),
                                 ('G','plan_','Month target',[run.period])]:
        if not months:
            continue
        values,refs = bucket(plan if c in 'CDG' else tx,months,run,c in 'CDG')
        totals = {r:op_total(values,rule) for r,rule in RULES.items()}
        data[c] = totals,values
        for n,(key,title) in LINES.items():
            layout.set(PL,'A'+str(n),title)
            why = ' + '.join(f'{LINES[r][1]} ({money(totals[r])})' for r in STEPS[n]) if n in STEPS else (
                'Signed amounts from '+', '.join(line_name(k) for k in RULES[n])+'.')
            # Show contributing classifications before inactive rows in the bounded trace.
            codes = sorted(RULES[n], key=lambda code: not values[code])
            group = {9:'@sales',20:'@pay'}.get(n)
            note = ''
            if totals[n] is not None and group in values and c not in 'CDG':
                note = gaps.TOTAL_NOTE
            if key=='depreciation' and totals[n] is not None and c not in 'CDG' and 'costs' in run.ledger and 'register' not in run.lines_in:
                note = gaps.REGISTER_NOTE
            elif key=='depreciation' and totals[n] is not None and c not in 'CDG' and 'costs' in run.ledger and gaps.BOOKS_ASSETS in run.lines_in:
                note = gaps.BOOKS_ASSET_NOTE
            run.figure(prefix+key,title,PL,c+str(n),totals[n],name,why,
                       (refs.get(group,[]) if group in values else []) + [ref for k in codes for ref in refs[k]],
                       THOUSAND,needs=waits(values,RULES[n],c in 'CDG'),subtotal=n in STEPS,note=note)
        if c in 'HE':
            tab = 'Notes 1-4'
            nc = 'G' if c=='H' else 'E'
            layout.set(tab,nc+'4',name)
            for n,code in NOTES.items():
                layout.set(tab,'B'+str(n),label(code))
                group = '@sales' if code in SALES else '@pay' if code in PAY else None
                run.figure(prefix+'note'+str(n),label(code),tab,nc+str(n),values[code],name+' notes',
                           'Sum by account classification.',refs[code],THOUSAND,
                           needs={'sales' if code in OTHER_INCOME and values.get(INCOME_SHORT) else source(code)},
                           note=gaps.TOTAL_NOTE if values[code] is not None and group in values else '')
            for n,target,sign in [(16,9,1),(22,10,-1),(25,12,1),(42,20,-1),(60,22,-1)]:
                layout.set(tab,'B'+str(n),LINES[target][1])
                layout.set(tab,nc+str(n),signed(totals[target],sign/THOUSAND))
            layout.set(tab,'B59','Shared services')
            layout.set(tab,nc+'59',signed(values['shared_services'],1/THOUSAND))
    for dest,a,b in [('F','E','D'),('I','H','G'),('K','H','J')]:
        if b not in data:
            continue
        for r in LINES:
            first,base = data[a][0][r],data[b][0][r]
            value = None if not base or first is None else (first/base-(1 if dest=='K' else 0))*100
            layout.set(PL,dest+str(r),'n.a.' if value is None else f'{value:.2f}%')
    variance = 'Variance Analyses (P&L)'
    layout.row(variance,1,['NGN','Actual','Target','Difference','Year to date','Target to date','Difference'],True)
    for r,(_,title) in LINES.items():
        a,b,c,d = (data[k][0][r] for k in 'HGED')
        layout.row(variance,r,[title,a,b,sum_known([a,signed(b,-1)]),c,d,sum_known([c,signed(d,-1)])])
    layout.row('INCOME LINE',2,['','Income lines'],True)
    for i,m in enumerate(run.months):
        c = col(43-len(run.months)+i+1)
        layout.set('INCOME LINE',c+'2',gaps.months_text([m]))
        total = []
        for j,product in enumerate(PRODUCTS):
            r = j+3 if j<12 else j+4
            rows = [(v,ref) for month,item,v,ref in tx if month==m and item.get('product')==product]
            value = classified(run,'sales',m,(v for v,_ in rows))
            total.append(value)
            layout.set('INCOME LINE','B'+str(r),label(product))
            if m==run.period:
                run.figure('driver'+str(r),label(product),'INCOME LINE',c+str(r),value,'Products',
                           'Sum of earned fees for this service.',[ref for _,ref in rows],
                           needs={'sales'})
            else:
                layout.set('INCOME LINE',c+str(r),value)
        layout.set('INCOME LINE','B15','All products')
        layout.set('INCOME LINE',c+'15',sum_known(total))
        if m==run.period:
            run.check('Products less company revenue',sum_known(total),data['H'][0][9],'Check the product assigned to each sale.',needs={'sales'})
    position(run,data['E'][0],data['E'][1],waits(data['E'][1],RULES[29]))


# The cash lines worked out from a change in a balance, and the balance line each takes its opening from.
USES_OPENING = {18:9, 19:21, 37:26, 38:27, 44:8}


def position(run,ytd,values,profit_waits):
    layout = run.layout
    sheet = 'BalanceSheet'
    layout.row(sheet,5,['NGN in thousands','','Closing','Opening','Change'],True)
    positions = {}
    from .ledger_schedules import OPENING_NOT_LISTED_WORDS
    known = {ref: words for link in run.ledger.values() for ref, words in account_words(link.reading).items()}

    def account_line(row):
        account = row['reference'].removesuffix('-'+row['basis'])
        if account == 'GL-prior-result':
            return row['account'], row['basis']
        if account not in known:
            return row['account'], row['reference']
        said = row['account'].split(' · ', 1)[1:]
        return known[account], ' · '.join([row['basis'], *said])
    # The balance lines that hold an opening QuickBooks did not list, so each figure that uses one says so.
    unlisted = [r['code'] for r in run.rows['position']
                if r['basis']=='opening' and r['account'].endswith(OPENING_NOT_LISTED_WORDS)]

    def opening_note(lines):
        codes = {POSITION.get(n) for n in lines} | ({'placements'} if 8 in lines else set())
        count = sum(code in codes for code in unlisted)
        return '' if not count else (f'Opening counted as ₦0 for {count} account{"s" if count != 1 else ""}: '
                                     f'{OPENING_NOT_LISTED_WORDS}')

    def under(n, rules):
        return {m for part in rules[n] for m in under(part, rules)} if n in rules else {n}
    for basis,column in [('opening','D'),('closing','C')]:
        rows = [r for r in run.rows['position'] if r['basis']==basis]
        missing = (set(POSITION.values()) | {'placements'}) - {r['code'] for r in rows}
        # A withheld closing extract cannot borrow the valid opening's coverage.
        covered = bool(rows) and 'position' in run.complete_sources
        if covered:
            missing.clear()
        # With no balances file at all, the one line that says so is enough.
        if missing and run.batches.get('position'):
            names = gaps.names_text([line_name(code) for code in (*POSITION.values(), 'placements') if code in missing], 99)
            run.need('position', f'{basis.title()} balances are missing for {names}. Choose the accounts in Connected books or supply '
                                 'the balances.')
        def amount(code):
            amounts = [Decimal(r['amount']) for r in rows if r['code']==code]
            if not amounts and covered:
                return Decimal(0)
            return sum_known(amounts)
        p = {i:amount(code) for i,code in POSITION.items()}
        p[8] = sum_known([amount('bank'),amount('placements')])
        p[29] = ytd[29] if basis=='closing' else (None if missing else Decimal(0))
        for n,parts in POSITION_SUMS.items():
            p[n] = sum_known(p[k] for k in parts)
        names = POSITION|{8:'cash_and_placements',16:'total_assets',23:'total_liabilities',29:'year_profit_after_tax',
                          33:'total_equity',35:'liabilities_and_equity'}
        for n,value in p.items():
            layout.set(sheet,'A'+str(n),label(names[n]))
            if basis=='closing':
                total = n in POSITION_SUMS or n==8
                waiting = set() if value is not None else profit_waits if n==29 else (
                    ({'position'} if missing else set()) | (profit_waits if total and p[29] is None else set()))
                run.figure('balance'+str(n),label(names[n]),sheet,column+str(n),value,'Financial position',
                           'Year to date profit after tax.' if n==29 else 'Closing accounts and applicable subtotals.',
                           [account_line(r) for r in rows if POSITION.get(n)==r['code']],THOUSAND,
                           needs=waiting,subtotal=total or n==29,
                           note='' if value is None or n==29 else opening_note(under(n, POSITION_SUMS)))
            else:
                layout.set(sheet,column+str(n),signed(value,1/THOUSAND))
        run.check(basis.title()+' assets less liabilities and equity',p[16],p[35],'Check the trial balance, equity and profit for this year.',
                  needs=({'position'} if missing else set()) | (profit_waits if basis=='closing' and p[29] is None else set()))
        positions[basis] = p
    from .report_ledger import check_position
    check_position(run,positions)
    change = {k:sum_known([v,signed(positions['opening'][k],-1)]) for k,v in positions['closing'].items()}
    for k,v in change.items():
        layout.set(sheet,'E'+str(k),signed(v,1/THOUSAND))
    sheet = 'Statement of Cashflows'
    layout.row(sheet,4,['Year to date in NGN thousands','',gaps.months_text([run.period])],True)
    # Cash adjustments are a YTD schedule. A dated declaration for the cutoff
    # covers an empty schedule, never a partially classified set of adjustments.
    no_cash = not run.rows['cash'] and run.period in run.no_activity['cash']
    cf = {k:Decimal(0) if no_cash else sum_known(
        Decimal(r['amount']) for r in run.rows['cash'] if r['code']==code) for k,code in CASH.items()}
    cf.update({6:ytd[29],7:signed(ytd[28],-1),12:values['depreciation'],14:values['amortisation'],
               18:signed(change[9],-1),19:change[21],37:change[26],38:change[27],
               44:positions['opening'][8],48:amount('bank'),49:amount('placements')})
    rules = CASH_SUMS
    for k,parts in rules.items():
        cf[k] = sum_known(cf[r] for r in parts)
    names = CASH|{6:'profit_after_tax',7:'tax_expense',8:'profit_before_tax',12:'depreciation',14:'amortisation',
                  16:'adjusted_profit',18:'decrease_in_other_assets',19:'increase_in_liabilities',21:'before_tax_paid',
                  25:'operating_cash',34:'investing_cash',37:'capital',38:'premium',41:'financing_cash',
                  43:'cash_change',44:'opening_cash',45:'closing_cash',48:'bank',49:'placements',51:'cash_components'}
    needs = {6:profit_waits, 7:{'costs'}, 12:{'costs'}, 14:{'costs'}, **{n:{'position'} for n in (18,19,37,38,44,48,49)},
             **{n:{'cash'} for n in CASH}}

    def cash_waits(n):
        if n not in rules:
            return needs.get(n,set())
        return set().union(*(cash_waits(i) for i in rules[n] if cf[i] is None))

    for n,v in cf.items():
        layout.set(sheet,'A'+str(n),label(names[n]))
        run.figure('cash'+str(n),label(names[n]),sheet,'C'+str(n),v,'Historical cash',
                   ' + '.join(label(names[i]) for i in rules[n]) if n in rules else 'From year earnings, balance changes or dated cash details.',
                   [(r['reference'],r['amount']) for r in run.rows['cash'] if r['code']==CASH.get(n)],THOUSAND,
                   needs=cash_waits(n),subtotal=n in rules,
                   note='' if v is None else opening_note({USES_OPENING.get(m) for m in under(n, rules)}))
    run.check('Historical closing cash less bank and placements',cf[45],cf[51],
              'Reconcile opening balances, tax, asset purchases and financing to closing bank records.',
              needs=cash_waits(45) | cash_waits(51))


def units(run,tx):
    layout = run.layout
    layout.row(BU,1,['PSL unit financials in NGN',gaps.months_text([run.period])],True)
    weights = defaultdict(dict)
    for r in run.rows.get('split',[]):
        key = r['date'][:7],r['pool']
        if r['unit'] in weights[key]:
            run.need('split',f"Remove duplicate weights for {gaps.pool_name(r['pool'])}, {gaps.months_text([key[0]])}.")
        weights[key][r['unit']] = Decimal(r['weight'])
    assigned = defaultdict(list)
    # Amounts no unit can be given: (code, amount, is it a shared amount that the unit lines holding it must wait for).
    unsplit = defaultdict(list)
    company_level = set()
    by_month = gaps.year_rules(run.case, run.period)[0]
    names = {'GL-'+identity(a): gaps.account_name(a) for link in run.ledger.values() for a in link.reading.payload['accounts']}
    # One line for each cause, with its months, not one for each amount.
    unassigned, pool_months, excluded = defaultdict(set), defaultdict(set), defaultdict(set)
    # (code, kobo left over) when shares are rounded: listed apart and never given to a unit (decided 2 Jan 2027, PSL to confirm).
    leftover = defaultdict(list)
    # The earlier months whose amounts took the reported month's units or percentages, and the accounts whose unit the maps chose.
    took_units, took_split = set(), set()
    mapped = {'GL-'+d['ref'] for link in run.ledger.values() for d in link.selection or () if 'monthly_units' in d}
    for n,(month,r,amount,ref) in enumerate(tx,2):
        unit = r['unit']
        if r.get('books') and month in run.detail_months.get('pay' if r['code']=='staff_total' else 'sales',()):
            continue
        if unit=='Company':
            company_level.add(month)
            continue
        unit = gaps.checked_unit(unit, r.get('account'), r['code'], run.pools[month])
        # A month with nothing in it holds no money: with no unit to hold it there is nothing to assign or split.
        if not amount and (unit==gaps.UNASSIGNED or unit.startswith('@') and not (weights.get((month, unit)) or run.setup_split.get((month, unit)))):
            continue
        if unit==gaps.UNASSIGNED:
            account = r['reference'].removesuffix('-'+month)
            unassigned[None if account in names and not by_month[month] else names.get(account, r['reference'])].add(month)
            unsplit[month].append((r['code'],amount,False))
            layout.row('Sheet2',n,[ref[0],*[None]*len(UNITS),amount,gaps.months_text([month]),gaps.UNSPLIT])
            continue
        if amount and month in run.carried[0] and (r.get('books') or r['reference'].rsplit('-',2)[0] in mapped):
            took_units.add(month)
        shares = {unit:Decimal(1)}
        if unit.startswith('@'):
            key = month, unit
            shares = weights.get(key) or run.setup_split.get(key, {})
            if run.excluded_units.get(key, set()).intersection(shares):
                excluded[unit].add(month)
                shares = {}
        total = sum_known(shares.values())
        split = ({u:(amount*w/total).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                  for u,w in shares.items()} if unit.startswith('@') and total else {unit:amount} if total else {})
        if not total:
            unsplit[month].append((r['code'],amount,True))
            if month not in excluded.get(unit, ()):
                pool_months[unit, gaps.split_step(run.pools[month], unit, month in run.detail_months.get('pay',()))].add(month)
            layout.row('Sheet2',n,[ref[0],*[None]*len(UNITS),amount,gaps.months_text([month]),gaps.pool_name(unit)])
            continue
        if amount and unit.startswith('@') and not weights.get(key) and key in run.carried[1]:
            took_split.add(month)
        rest = amount-sum_known(split.values())
        if rest:
            leftover[month].append((r['code'],rest))
            company_level.add(month)
        for u,value in split.items():
            # Retain the activity and Finance classification on direct sales.
            trace = ref if r.get('activity') or r.get('posting') or r.get('books') else (
                ref[0],f'{money(amount)} × {shares[u]} / {total} = {money(value)}')
            assigned[month,u].append((month,r,value,trace))
        layout.row('Sheet2',n,[ref[0],*[split.get(u) for u in UNITS],amount,gaps.months_text([month]),
                               gaps.pool_name(unit) if unit.startswith('@') else unit])
    where = 'Setup › Finance rules › Management accounts.'
    if None in unassigned:
        run.need('assignment', f'Account maps are missing for {gaps.months_text(unassigned.pop(None))}. Set them in {where}')
    for account, months in unassigned.items():
        run.need('assignment', f'{account} has no business unit for {gaps.months_text(months)}. Choose it in {where}')
    for (pool, step), months in pool_months.items():
        run.need('split', gaps.split_missing(pool, months, step=step))
    for pool, months in excluded.items():
        run.need('split', f'The split of {gaps.pool_name(pool)} gives a share to a business unit that Setup leaves out, for '
                          f'{gaps.months_text(months)}. Correct the split.')
    notes = gaps.month_notes(run.period, took_units, took_split)
    if notes:
        run.result['month_notes'] = notes
    layout.row('Sheet2',1,['Source',*UNITS,'Total','Month','Original unit or pool'],True)
    rules = {4:terms(*SALES),5:terms(*DIRECT),7:terms(*PAY[:4]),9:terms('allowances'),10:terms('shared_services'),
             11:terms(*(NOTES[j] for j in range(46,59)),'depreciation','amortisation','finance_charge','impairment')}
    for k,children in [(6,[4,5]),(8,[6,7]),(12,[8,9,10,11])]:
        rules[k] = combine(rules[children[0]],*({code:-sign for code,sign in rules[child].items()} for child in children[1:]))
    # No profit per unit while staff costs are not split or an amount belongs to no unit.
    short = run.period not in run.detail_months.get('pay',()) or bool(unsplit[run.period])
    names = UNIT_ROWS | ({6:'Income less direct costs'} if short else {})
    totals, compared = defaultdict(list), []
    year_needs = defaultdict(set)
    for idx,m in enumerate(run.months):
        # Preserve the four-column April presentation, extending each block for longer years.
        width = max(4,len(run.months))
        by_unit = defaultdict(list)
        blank = {code for code,_,shared in unsplit[m] if shared}
        for i,u in enumerate(UNITS):
            c = col(2+i*(width+1)+idx)
            layout.set(BU,col(2+i*(width+1))+'2',u)
            layout.set(BU,c+'3',gaps.months_text([m]))
            part = assigned[m,u]
            vals,refs = bucket(part,[m],run)
            for code in blank:
                vals[code] = None
                for key,_,codes,total in GROUPS:
                    if code in (*codes,total):
                        vals.pop(key,None)
            for k,rule in rules.items():
                held = any(code in blank for code in rule) or ('sales_total' in blank and SALES[0] in rule)
                value = None if held else op_total(vals,rule)
                by_unit[k].append(value)
                if short and k in (8,12):
                    continue
                layout.set(BU,'A'+str(k),names[k])
                if m==run.period:
                    note = ''
                    if value is not None and '@sales' in vals and SALES[0] in rule:
                        note = gaps.TOTAL_NOTE
                        if unsplit[m]:
                            note += '. '+gaps.MAPPED_NOTE
                    elif value is not None and any(code in rule for code,_,shared in unsplit[m] if not shared):
                        note = gaps.MAPPED_NOTE   # part of this cost belongs to no unit yet, so this is not all of it
                    waiting = waits(vals,rule)
                    if held:
                        waiting = {'split'} | waits(vals, {c: sign for c,sign in rule.items() if c not in blank})
                    run.figure('EJOT'[i]+str(k),u+' · '+names[k],BU,c+str(k),value,u,
                               'See Sheet2 for direct and shared costs. '+', '.join(map(line_name, rule)),
                               (refs.get('@sales',[]) if SALES[0] in rule else []) +
                               [ref for code in rule for ref in refs[code]],needs=waiting,subtotal=k in (6,8,12),note=note)
                else:
                    layout.set(BU,c+str(k),value)
        company = {k:sum_known(v) for k,v in by_unit.items()}
        values,_ = bucket(tx,[m],run)
        if unsplit[m] or m in company_level or None in company.values():
            # The company's figures come from every posted amount, not from units that each hold only part.
            company = {k:op_total(values,rule) for k,rule in rules.items() if k not in (8,12)}
            if '@pay' in values:
                company[7] = values['@pay']
                company[9] = None
            company[8] = sum_known([company[6],signed(company[7],-1)])
            company[12] = sum_known([company[8],*(signed(company[k],-1) for k in (9,10,11) if k!=9 or '@pay' not in values)])
            company = {k:company[k] for k in (4,5,6,7,8,9,10,11,12)}
        company[13] = sum_known(values[k] for k in ('other_income','exchange_gain','revaluation'))
        company[14] = sum_known([company[12],company[13]])
        c = col(5*width+1+idx) if width==4 else col(4*width+5+idx)
        layout.set(BU,c+'3','Total '+gaps.months_text([m]))
        for k,v in company.items():
            totals[k].append(v)
            name = (names|{13:'Company other income and revaluation',14:'Profit before tax'})[k]
            if k==7 and '@pay' in values:
                name = 'Staff costs, in total'
            layout.set(BU,'A'+str(k),name)
            waiting = waits(values,rules.get(k, RULES[27])) if v is None else set()
            if k==9 and '@pay' in values:
                waiting = {'pay'}
            year_needs[k].update(waiting)
            if m==run.period:
                run.figure('X'+str(k),name,BU,c+str(k),v,'Company',
                           'Company total.' if k<13 else 'Other income and revaluation counted once at company level.',
                           needs=waiting,subtotal=k in (6,8,12,14),
                           note=gaps.TOTAL_NOTE if v is not None and (
                               (k==4 and '@sales' in values) or (k==7 and '@pay' in values)) else '')
            else:
                layout.set(BU,c+str(k),v)
        if m==run.period:
            costs = [amount for code,amount,_ in unsplit[m] if code not in (*SALES,'sales_total')]
            income = [amount for code,amount,_ in unsplit[m] if code in (*SALES,'sales_total')]
            for row,key,name,amounts in [(16,'unsplit_cost','Shared costs · '+gaps.UNSPLIT,costs),
                                         (17,'unassigned_income','Income not given to a unit yet',income)]:
                if amounts:
                    layout.set(BU,'A'+str(row),name)
                    run.figure(key,name,BU,c+str(row),sum_known(amounts),'Company',
                               'Posted amounts that no business unit holds yet.')
            for row,key,name,wanted in [(18,'rounding','Shared costs · left over after rounding',False),
                                        (19,'rounding_income','Shared income · left over after rounding',True)]:
                rest = sum((v for code,v in leftover[m] if (code in (*SALES,'sales_total'))==wanted), Decimal(0))
                if rest:
                    layout.set(BU,'A'+str(row),name)
                    run.figure(key,name,BU,c+str(row),rest,'Company',
                               'Shares are rounded to the kobo. What is left over is listed here and given to no business unit.')
        compared.append((m, company[14], op_total(values,RULES[27]), waits(values,RULES[27])))
    run.check_months('unit profit less ledger profit', compared, 'Trace unit assignments and expense splits.')
    c = col(5*width+5)
    layout.set(BU,c+'3','Year to date')
    for k,items in totals.items():
        total = sum_known(items)
        run.figure('units_ytd_'+str(k),names.get(k,'Other income' if k==13 else 'Profit before tax'),BU,c+str(k),
                   total,'Year to date','Sum of company amounts from January through '+gaps.months_text([run.period])+'.',
                   needs=year_needs[k],subtotal=True)
