"""Cutoff-based customer debt and a five-month cash plan, in naira."""
import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal

from .generation import sum_known
from .receivable_comparison import compare
from .report_calculations import money
from .report_inputs import IN, OUT


def receivables(run):
    layout = run.layout
    end = run.start.replace(day=calendar.monthrange(run.start.year,run.start.month)[1])
    layout.paginate('Open invoices', 9)
    layout.paginate('Invoice Report', 8)
    layout.paginate('GL', 8, headers=3)
    layout.paginate('SUMMARY', 7, headers=3)
    layout.row('SUMMARY',1,['Customer debt',end.isoformat(),'NGN'],True)
    layout.row('SUMMARY',3,['Customer','Outstanding','Current','1–30 days','31–60 days','61–90 days','Over 90 days'],True)
    layout.row('GL',1,['Transaction date','Reference','Amount','Running balance','Customer','Invoice','Type'],True)
    layout.row('Open invoices',1,['Customer','Invoice','Due','Billed or opening','Applied cash','Withholding',
                                  'Signed corrections','Outstanding','Days overdue'],True)
    layout.row('Invoice Report',1,['Date','Customer','Invoice','Reference','Type','Net','Tax','Gross'],True)
    ledger = []
    bills = {}
    refs = set()
    for row in sorted(run.rows['bills'],key=lambda r:r['date']):
        key = row['customer'],row['invoice']
        if key in bills:
            run.need('bills','Duplicate opening debt or invoice '+row['invoice']+'. Use one amount.')
            continue
        refs.add(row['reference'].casefold())
        gross = Decimal(row['amount'])+Decimal(row['tax'])
        bills[key] = dict(gross=gross,paid=Decimal(0),held=Decimal(0),adjust=Decimal(0),row=row)
        ledger.append((row,gross))
        detail = [Decimal(row['amount']),Decimal(row['tax'])] if row['type']=='invoice' else [None,None]
        breakdown = row.get('breakdown')
        if breakdown and breakdown['basis']=='itemised':
            detail = [Decimal(breakdown['net']), Decimal(breakdown['tax'])]
        layout.row('Invoice Report',len(bills)+1,[row['date'],*key,row['reference'],row['type'],*detail,gross])
    for row in sorted(run.rows['settlements'],key=lambda r:r['date']):
        key = row['customer'],row['invoice']
        item = bills.get(key)
        kind = row['type']
        amount = Decimal(row['amount'])
        if row['reference'].casefold() in refs or not item or item['row']['date']>row['date']:
            run.need('settlements','Check the date, invoice, customer and unique reference on '+row['reference']+'.')
            continue
        if kind in ('receipt','reversal'):
            item['paid'] += amount if kind=='receipt' else -amount
        elif kind=='withholding':
            item['held'] += amount
        else:
            item['adjust'] += amount if kind=='debit' else -amount
        left = item['gross']-item['paid']-item['held']+item['adjust']
        if left<0 or item['paid']<0 or (kind=='void' and left!=0):
            run.need('settlements','Check unapplied cash, reversal or void on '+row['reference']+'.')
        ledger.append((row,amount if kind in ('debit','reversal') else -amount))
    if run.period not in run.coverage.get('settlements', set()):
        from .month_books import month_label
        run.need('settlements', f'Confirm that all payments for {month_label(run.period)} are in.')
    complete = all(run.batches[s] and not run.missing.get(s) for s in ('bills','settlements'))
    groups = defaultdict(lambda:[Decimal(0)]*6)
    debt = []
    invoice_refs = defaultdict(list)
    for n,((customer,bill),item) in enumerate(sorted(bills.items()),2):
        gross,paid,held,adjust = (item[k] for k in ('gross','paid','held','adjust'))
        outstanding = gross-paid-held+adjust
        due = item['row']['due']
        days = max(0,(end-date.fromisoformat(due)).days)
        group = groups[customer]
        group[0] += outstanding
        group[1+sum(days>limit for limit in (0,30,60,90))] += outstanding
        if not complete:
            paid = held = adjust = outstanding = None
        layout.row('Open invoices',n,[customer,bill,due,gross,paid,held,adjust,outstanding,days])
        debt.append(dict(customer=customer,invoice=bill,due=due,amount=money(outstanding)))
        invoice_refs[customer].append(('Invoice '+bill,
            f'{money(gross)} less paid {money(paid)}, withheld {money(held)}, plus corrections {money(adjust)} = {money(outstanding)} NGN'))
    run.result['debts'] = debt
    balance = Decimal(0)
    ledger.sort(key=lambda item:item[0]['date'])
    for i,(row,value) in enumerate(ledger,4):
        balance += value
        layout.row('GL',i,[row['date'],row['reference'],value,balance if complete else None,row['customer'],row['invoice'],row['type']])
    for i,(customer,group) in enumerate(sorted(groups.items()),4):
        layout.row('SUMMARY',i,[customer,*(group if complete else [None]*6)])
        tab, n = layout.page('SUMMARY', i)
        run.figure('customer'+str(i),customer,tab,f'B{n}',group[0] if complete else None,'Customers',
                   'Original debt plus debits less payments, credits, withholding and approved reductions.',
                   invoice_refs[customer])
    total_row = max(168,len(groups)+5)
    total = sum_known(g[0] for g in groups.values()) if complete else None
    if complete and not groups and run.period in run.no_activity['bills']:
        total = Decimal(0)
    control = sum_known(Decimal(r['amount']) for r in run.rows['control']) if run.rows['control'] else None
    layout.set('SUMMARY','A'+str(total_row),'Total receivables')
    layout.set('SUMMARY','A'+str(total_row+1),'Ledger control')
    tab, n = layout.page('SUMMARY', total_row)
    run.figure('outstanding','Total customer debt',tab,f'B{n}',total,'Customer schedule',
               'Sum of the outstanding amounts by customer. See Open invoices for each calculation.')
    explanation = 'Sum of the independent closing account balances.'
    comparison = compare(run, ledger, complete)
    if comparison:
        explanation += ' ' + comparison
    tab, n = layout.page('SUMMARY', total_row+1)
    run.figure('ledger','Ledger control',tab,f'B{n}',control,'Ledger',
               explanation,[(r['account'],r['reference']) for r in run.rows['control']])
    run.check('Ledger less customer schedule',control,total,'Match invoices, credits, withholding and applied receipts at '+end.isoformat()+'.')
    run.check('Running balance less customer debt',balance if complete else None,total,'Review the signed entries on GL.')


def forecast(run):
    sheet = 'Sheet1'
    layout = run.layout
    layout.row(sheet,1,['Cash forecast in NGN',*run.horizon],True)
    for r,v in ({2:'INFLOW',15:'Total inflow',16:'OUTFLOW',33:'Total outflow',34:'Opening cash',35:'Balance'}|IN|OUT).items():
        layout.set(sheet,'A'+str(r),v)
    opening = sum_known(Decimal(r['amount']) for r in run.rows['banks']) if run.rows['banks'] else None
    layout.set(sheet,'L23','Opening bank balances')
    layout.set(sheet,'L24',opening)
    remaining = {(x['customer'],x['invoice']):Decimal(x['amount']) for x in run.debt.result['debts']} if run.debt else {}
    linked = set()
    amounts = defaultdict(list)
    refs = defaultdict(list)
    for row in run.rows['plan']:
        k = row['date'][:7],int(row['line'])
        source = row['reference']+' '+row['description']
        if row['invoice']:
            pair = row['customer'],row['invoice']
            expected = remaining.get(pair) if pair not in linked else None
            linked.add(pair)
            if expected is None:
                run.need('plan','Check '+row['invoice']+' against the previous approved receivables. Schedule each invoice once.')
            else:
                source += f" · {row['invoice']} from approved receivables v{run.debt.version}"
        else:
            expected = Decimal(row['amount'])
        paid = Decimal(row['received'])
        if expected is not None and abs(expected)<paid:
            run.need('plan','Already settled exceeds the planned amount on '+row['reference']+'.')
            expected = None
        # The supplied forecast shows net BaaS after deductions on the inflow
        # side. A net loss reduces cash. Settlement reduces its magnitude.
        if expected is not None and expected<0:
            amounts[k].append(expected+paid)
            refs[k].append((source,f'{money(expected)} net BaaS plus {money(paid)} already paid from opening cash'))
        else:
            amounts[k].append(expected-paid if expected is not None else None)
            refs[k].append((source,f'{money(expected)} less {money(paid)} already settled'))
    for i,(month,c) in enumerate(zip(run.horizon,'BCDEF')):
        covered = month in run.coverage['plan']
        totals = []
        for detail,row,name in ((IN,15,'Inflow'),(OUT,33,'Outflow')):
            pieces = []
            for line,title in detail.items():
                vals = amounts[month,line]
                if vals:
                    part = sum_known(vals)
                    pieces.append(part)
                    run.figure(c+str(line),title,sheet,c+str(line),part,month,
                               'Expected amount less settlements already reflected in opening cash.',refs[month,line])
            subtotal = sum_known(pieces) if covered else None
            if covered and month in run.no_activity['plan']:
                subtotal = Decimal(0)
            totals.append(subtotal)
            run.figure(c+str(row),name,sheet,c+str(row),subtotal,month,
                       'Sum of the dated '+name.lower()+' records for '+month+'.')
        run.figure(c+'34','Opening cash',sheet,c+'34',opening,month,
                   'Opening bank total at Sheet1!L24.' if not i else 'Previous closing balance at Sheet1!'+'BCDE'[i-1]+'35.',
                   [(r['account'],r['reference']) for r in run.rows['banks']] if not i else [])
        inflow,outflow = totals
        closing = sum_known([opening,inflow,-outflow if outflow is not None else None])
        run.figure(c+'35','Closing cash',sheet,c+'35',closing,month,
                   f'Opening cash {money(opening)} plus inflows {money(inflow)} less outflows {money(outflow)}.')
        if i:
            run.check(month+' opening less previous close',opening,previous,'Confirm the preceding month and its inputs.')
        previous = closing
        opening = closing
