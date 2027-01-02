"""Deterministic generation from versioned inputs. No original report required."""
import hashlib
from collections import defaultdict
from decimal import Decimal, localcontext

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404

from adapters import case_uploads
from adapters.quickbooks_close import PROFIT
from apps.core.services import event
from apps.documents.contracts import digest
from . import report_gaps as gaps_rules, report_inputs as inputs, report_invoices, report_ledger, revenue
from .report_calculations import money, period_start, period_after, TITLES
from .report_layout import Layout
from .report_models import ReportEdition, RevenueEntry

ACTIVITY_RULES = 'service-sales/v3'
CLASSIFICATION_RULES = 'explicit-inventory/v3'
SPLIT_RULES = 'exact-pool/v2'


def label(code):
    return {'baas':'BaaS','saas':'SaaS','it':'IT Services'}.get(code,code.replace('_',' ').capitalize())


def sum_known(values):
    items = list(values)
    return None if not items or None in items else sum(items,Decimal(0))


def records(batch):
    return [r for r in batch.records if r['reference']!='none' and not r.get('population_complete')] if batch else []


def prior_debt(case, period, *, historical=False):
    from .reports import status
    month = period_after(period_start(period),-1)
    row = ReportEdition.objects.filter(case=case,period=month,kind='receivables').order_by('-version').first()
    if (row and status(row)=='approved' and 'debts' in row.result
            and not outdated(row,for_new_report=not historical)):
        return row
    return None


def active_inputs(case,period,kind,*,gap_rules=gaps_rules.RULES):
    if kind not in TITLES or not 2000<=period_start(period).year<=2099:
        raise ValidationError('Select a supported month and report.')
    batches = inputs.current(case,period)
    required = list(inputs.REQUIRED[kind])
    if gap_rules and kind in gaps_rules.KINDS and gaps_rules.POSTED in batches:
        # A fallback only speaks for the source and month of its own rows.
        covered = {s: {r['date'][:7] for r in batches[s].records} if batches.get(s) else set()
                   for s in ('sales', 'pay')}
        posted = batches[gaps_rules.POSTED]
        posted.records = [r for r in posted.records
                          if r['date'][:7] not in covered['pay' if r['code'] == 'staff_total' else 'sales']]
        if posted.records:
            required.append(gaps_rules.POSTED)
    if kind == 'units' and any(r['unit'].startswith('@') for s in ('costs', 'pay', gaps_rules.POSTED)
                               if s in required for r in records(batches.get(s))):
        required.append('split')
    return {k:batches.get(k) for k in required}


def sources(case,period,kind,*,activity_rules=ACTIVITY_RULES,historical=False,classification_rules=CLASSIFICATION_RULES,
            gap_rules=gaps_rules.RULES, split_rules=SPLIT_RULES):
    start = period_start(period)
    active = active_inputs(case,period,kind,gap_rules=gap_rules)
    links = {k:v.sha256 if v else None for k,v in active.items()}
    if classification_rules and (kind != 'receivables' or classification_rules == CLASSIFICATION_RULES):
        links['classification_rules'] = classification_rules
    # Change the pin only for affected legacy work. A valid monthly extract
    # retains its original identity, as does a frozen historical approval.
    invalid = inputs.off_date_balances(active,start)
    if invalid and not historical:
        links['off_date_balances'] = invalid
    if kind == 'receivables' and not historical and period not in inputs.settlement_coverage(active.get('settlements')):
        links['settlement_coverage_missing'] = period
    ledger, marker, current = report_ledger.linkage(case,period,kind,active)
    if ledger:
        links['company_books'] = marker
        for name, item in ledger.items():
            active[name].confirmed_source = item
            active[name].current_reading = current[name]
    if gap_rules and kind in gaps_rules.KINDS:
        links['gap_rules'] = gap_rules
        if gap_rules in gaps_rules.MAPPED_RULES and ('costs' in ledger or gaps_rules.POSTED in ledger):
            from .ledger_schedules import assignments_current
            maps, pools = gaps_rules.year_rules(case, period, carry=gap_rules in gaps_rules.CARRY_RULES)
            links['account_maps'] = maps
            for source in ('costs', gaps_rules.POSTED):
                if source in ledger and not assignments_current(ledger[source], maps, pools=pools, rows=active[source].records):
                    active[source].current_reading = None
        if kind == 'units':
            links['setup_split'] = gaps_rules.split_mark(case, period, carry=gap_rules in gaps_rules.CARRY_RULES)
            units, split = gaps_rules.carried(case, period) if gap_rules in gaps_rules.CARRY_RULES else ((), ())
            if units or split:   # what the report says about its earlier months stays true, even when Finance sets the very same values
                links['carried'] = [sorted(units), sorted(map(list, split))]
            if 'split' in active and split_rules:
                # Drafts made under the previous pool aliases require recalculation before approval.
                links['split_rules'] = split_rules
        else:
            links['lines_in'] = gaps_rules.lines_in(case, period)
    checked = {}
    debt = None
    if kind in ('accounts','units'):
        candidates = RevenueEntry.objects.filter(case=case,day__gte=period[:4]+'-01-01',
                   day__lt=period_after(period_start(period),1)+'-01')
        if activity_rules == ACTIVITY_RULES and active['sales']:
            # A new fee from an unrelated earlier month must not invalidate a
            # draft. Current-month coverage and explicit YTD links still count.
            refs = {r['activity'].upper() for r in records(active['sales']) if r['activity']}
            candidates = candidates.filter(Q(reference__in=refs) |
                Q(day__gte=period+'-01',decision__accepted=True))
        checked = {r.reference:r for r in candidates.select_related('decision').order_by('pk')}
        links['activity'] = [[r.pk,getattr(getattr(r,'decision',None),'pk',None)] for r in checked.values()]
        if activity_rules and any(r['activity'] for r in records(active['sales'])):
            links['activity_rules'] = activity_rules
    if kind=='forecast' and any(r['invoice'] for r in records(active.get('plan'))):
        debt = prior_debt(case,period,historical=historical)
        links['approved_debt'] = debt.pk if debt else None
    native = report_invoices.native_selection(active.get('bills'))
    invoice_data = None
    if native:
        manual_numbers = {r['invoice'] for r in records(active['bills']) if r['type'] not in report_invoices.NATIVE}
        manual_numbers.update(r['invoice'] for r in records(active.get('settlements')))
        invoice_data = report_invoices.compiled(case,period,native,manual_numbers=manual_numbers)
        links['factory'] = digest(invoice_data)
    pin = digest(['finance-build/v1',str(case.pk),period,kind,links,
                  {k:v.pk for k,v in active.items() if v}])
    return active,checked,debt,pin,invoice_data


def outdated(row,*,for_new_report=False):
    if not row.result.get('source_pin'):
        return False
    from .reports import status
    approved = status(row)=='approved'
    rules = ACTIVITY_RULES
    if row.kind in ('accounts','units') and approved:
        rules = row.result.get('activity_rules')
    # Reading an old sign-off keeps its original evidence. A new forecast
    # must instead pass the current closing-date checks on the prior debt.
    current = sources(row.case,row.period,row.kind,activity_rules=rules,historical=approved and not for_new_report,
                      classification_rules=row.result.get('classification_rules') if approved and not for_new_report else CLASSIFICATION_RULES,
                      gap_rules=row.result.get('gap_rules') if approved and not for_new_report else gaps_rules.RULES,
                      split_rules=row.result.get('split_rules') if approved and not for_new_report else SPLIT_RULES)
    return row.result['source_pin']!=current[3]


class Run:
    def __init__(self,case,period,kind,actor):
        self.batches,self.activity,self.debt,self.pin,native = sources(case,period,kind)
        protected = bool(native or (self.debt and self.debt.result.get('native')))
        projects = report_invoices.project_ids(self.batches.get('bills'))
        if self.debt:
            projects.update(self.debt.result.get('invoice_projects', ()))
        report_invoices.check_access(actor, case, protected, projects)
        self.kind,self.period,self.case = kind,period,case
        self.start = period_start(period)
        self.months = [period[:4]+f'-{m:02d}' for m in range(1,self.start.month+1)]
        self.horizon = [period_after(self.start,i) for i in range(5)]
        self.missing = defaultdict(list)
        self.rows = {s:records(b) for s,b in self.batches.items()}
        for source in inputs.off_date_balances(self.batches,self.start):
            self.need(source,f'Replace this extract with all closing balances dated {inputs.closing_date(self.start)}.')
            # Retain the batch identity for replacement and the valid January opening.
            self.rows[source] = [row for row in self.rows[source] if row.get('basis')=='opening']
        self.coverage = {}
        self.no_activity = defaultdict(set)
        self.result = dict(figures=[],checks=[],generated={},source_pin=self.pin,native=protected,
                           input_ids={s:b.pk for s,b in self.batches.items() if b})
        if projects:
            self.result['invoice_projects'] = sorted(projects)
        self.fee_links = []
        self.result['classification_rules'] = CLASSIFICATION_RULES
        self.from_books = set()
        self.setup_split = {}
        if kind in ('accounts','units'):
            self.result['gap_rules'] = gaps_rules.RULES
            if kind == 'units':
                if 'split' in self.batches:
                    self.result['split_rules'] = SPLIT_RULES
                self.setup_split, self.excluded_units, self.pools = gaps_rules.split_policy(case, self.months)
                self.result['setup_split'] = gaps_rules.split_mark(case, period)
                self.carried = gaps_rules.carried(case, period)
                self.lines_in = []
            else:
                self.lines_in = gaps_rules.lines_in(case, period)
            self.result['activity_rules'] = ACTIVITY_RULES
            if self.activity and not self.batches.get('sales'):
                # Checked fees can supply a price. They cannot attest that the
                # sale was earned or that the full period is covered.
                available = [entry.reference for entry in self.activity.values()
                             if getattr(getattr(entry,'decision',None),'accepted',False)]
                if available:
                    refs = ', '.join(available[:3])
                    count = 'one checked fee' if len(available)==1 else f'{len(available)} checked fees'
                    self.need('sales',f'Found {count} through {gaps_rules.months_text([period])}, including {refs}. '
                              'Supply the sales record showing which fees were earned and in which reporting unit.')
        self.layout = Layout()
        self.posted_comparison = None
        self.ledger = {}
        self.withheld_ledger = set()
        for source,batch in self.batches.items():
            link = getattr(batch,'confirmed_source',None)
            if not link:
                continue
            if batch.current_reading != link.reading.fingerprint:
                # Retain the input ID for replacement, but its amounts, coverage and
                # evidence must not be presented as verified against another reading.
                self.withheld_ledger.add(source)
                self.rows[source] = []
                self.need(source,'The connected books changed or could not be checked. Review the updated schedule.')
                continue
            self.ledger[source] = link
        from .ledger_schedules import complete_inventory
        self.complete_sources = {s for s,link in self.ledger.items() if complete_inventory(link,s)}
        if self.kind in gaps_rules.KINDS and 'costs' in self.ledger:
            # A month QuickBooks gives no figure for is listed on the saved version too, never left out of a total unsaid.
            payload = self.ledger['costs'].reading.payload
            reason = gaps_rules.no_figure(payload, [a for a in payload['accounts'] if a['type'] in PROFIT and a['monthly']], self.months)
            if reason:
                self.need('costs', reason)
        if self.ledger:
            self.result['ledger_sources'] = {source:dict(reading=link.reading_id,review=link.pk,
                through=link.reading.payload['through'],fingerprint=link.reading.fingerprint)
                for source,link in self.ledger.items()}
        settlements = self.batches.get('settlements')
        if settlements:
            bound = settlements.records[0].get('registered_for')
            if bound and bound != getattr(self.batches.get('bills'), 'pk', None):
                self.need('settlements', 'The invoice list changed. Confirm payment coverage again or supply a payment file.')
        if native:
            bills,events,problems = native
            manual = [r for r in self.rows['bills'] if r['type'] not in report_invoices.NATIVE]
            self.rows['bills'] = manual+bills
            self.rows['settlements'].extend(events)
            for issue in problems:
                self.need('bills',issue)
        # Months a supplied or confirmed file speaks for. The books' totals are used only outside them.
        self.detail_months = {s:{r['date'][:7] for r in b.records} if b else set() for s,b in self.batches.items()}
        for s,b in self.batches.items():
            if s in self.withheld_ledger:
                self.coverage[s] = set()
                continue
            if s == 'settlements':
                months = inputs.settlement_coverage(b)
            else:
                months = {r['date'][:7] for r in b.records} if b else set()
            self.coverage[s] = months
            if b:
                self.no_activity[s] = {r['date'][:7] for r in b.records if r['reference']=='none'}
            if s in ('sales','costs','pay','plan','budget'):
                target = self.horizon if s=='plan' else ([period[:4]+f'-{m:02d}' for m in range(1,13)]
                                                       if s=='budget' else self.months)
                absent = sorted(set(target)-months)
                if absent:
                    self.need(s,'Supply records or confirm no activity for '+gaps_rules.months_text(absent)+'.')
            elif s == 'settlements' and period not in months:
                self.need(s, f'Confirm all settlements through {gaps_rules.months_text([period])} with a month-end complete row or confirm no activity.')
            elif s == 'bills' and b and not self.rows[s] and period not in self.no_activity[s]:
                self.need(s, f'Confirm invoice coverage for {gaps_rules.months_text([period])}.')
            elif s == 'split':
                continue
            elif not b:
                self.need(s,inputs.SPECS[s][2])

    def need(self,source,message):
        gaps = self.missing[source]
        if message not in gaps and len(gaps)<12:
            gaps.append(message)

    def figure(self,key,title,sheet,addr,value,section,explanation,refs=(),scale=1,gap='',note='',needs=(),subtotal=False):
        trace = [explanation]
        if refs:
            trace.extend(f"{s} · {r}" for s,r in refs[:30])
            if len(refs)>30:
                trace.append(f'{len(refs)} records. See the source schedules for the full list.')
        if scale!=1:
            trace.append('Excel displays thousands of naira. The amount here is in naira.')
        if value is None and needs:
            self.result.setdefault('figure_inputs', {})[key] = sorted(needs)
            gap = gaps_rules.waiting_for(needs, total=subtotal)
        if value is None:
            gap = gap or 'Complete the source records for '+title+'.'
        self.result['figures'].append(dict(key=key,label=title,section=section,source=sheet+'!'+addr,
            amount=money(value),basis='generated' if value is not None else 'missing',trace=trace,gap=gap,
            **({'note':note} if note else {})))
        self.layout.set(sheet,addr,value/scale if value is not None else None)

    def check(self,title,left,right,action,*,needs=()):
        if needs and (left is None or right is None):
            self.result.setdefault('check_inputs', {})[title] = sorted(needs)
        delta = left - right if left is not None and right is not None else None
        self.result['checks'].append(dict(label=title,difference=money(delta),
            passed=delta == 0,action=action))

    def check_months(self, ending, compared, action):
        """[(month, left, right, needs)]: a line for each month with something to compare, one line together for those without."""
        blank = [row for row in compared if row[1] is None or row[2] is None]
        for month, left, right, needs in compared:
            if left is not None and right is not None:
                self.check(f'{gaps_rules.months_text([month])} {ending}', left, right, action, needs=needs)
        if blank:
            title = f'{gaps_rules.months_text(row[0] for row in blank)} {ending}'
            self.check(title, None, None, action, needs=set().union(*(row[3] for row in blank)))
            return title

    def calculate(self):
        from .report_statements import statements
        from .report_collections import receivables, forecast
        with localcontext() as context:
            context.prec = 48
            {'accounts':statements,'units':statements,'receivables':receivables,'forecast':forecast}[self.kind](self)
        def input_label(key):
            return (inputs.SPECS.get(key) or gaps_rules.WORDS[key])[0]

        for k,items in self.missing.items():
            for message in items:
                self.check(input_label(k),None,None,message,needs={k})
        self.result['requirements'] = self.checklist()
        if self.kind in gaps_rules.KINDS:
            quiet = self.quiet_months()
            if quiet:   # said once, apart from what is not in: these months are ₦0, not missing
                self.result['no_postings'] = quiet
            # Invalid inputs and unresolved unit assignments or splits always hold approval.
            self.result['problems'] = [input_label(k) for k,items in self.missing.items()
                                       if items and (self.batches.get(k) or k in ('assignment', 'split'))]
            keys = {s for s,messages in self.missing.items() if messages}
            if self.kind == 'accounts':
                keys |= set(gaps_rules.LINE_INPUTS) - set(self.lines_in)
            bank = any(f['key'] == 'cash48' and f['amount'] is not None for f in self.result['figures'])
            self.result['not_in'] = gaps_rules.missing_items(keys, used=self.from_books,
                bank=('books' if 'position' in self.ledger else 'file') if bank else None)
        return self

    def quiet_months(self):
        """The accounts and months this version counts as ₦0 because QuickBooks had nothing posted."""
        from .ledger_schedules import identity
        from .month_books import NO_POSTINGS_WORDS
        months = defaultdict(set)
        for source in ('costs', gaps_rules.POSTED):
            if source not in self.ledger:
                continue
            accounts = {'GL-'+identity(a): a for a in self.ledger[source].reading.payload['accounts']}
            for row in self.rows.get(source, []):
                ref, month = row['reference'].rsplit('-', 2)[0], row['date'][:7]
                if row.get('account', '').endswith(NO_POSTINGS_WORDS) and ref in accounts:
                    a = accounts[ref]
                    months[' '.join(filter(None, (a['number'], a['name'])))].add(month)
        return [dict(account=name, months=gaps_rules.months_text(found)) for name, found in sorted(months.items())]

    def checklist(self):
        return [dict(source=s,title=inputs.SPECS[s][0],help=inputs.guide(s),columns=inputs.columns(s),
                prior=str(b.pk if b else 0),version=b.version if b else 0,count=len(self.rows[s]),
                status='missing' if not b else 'incomplete' if self.missing.get(s) else 'received',
                gaps=self.missing.get(s,[])) for s,b in self.batches.items()]

    def render(self):
        if not any(self.batches.values()):
            raise ValidationError('Supply at least one input to prepare a draft.')
        for s,b in self.batches.items():
            if not b or s in self.withheld_ledger:
                continue
            names, source_rows = report_invoices.source_rows(s,b,inputs.columns(s),self.rows[s])
            if s=='sales' and s in self.ledger:
                names = names + ['journal','journal_line','posted_date','posted_amount']
            for index,r in enumerate(source_rows):
                page,offset = divmod(index,3500 if len(names)>11 else 5000)
                n = offset+3
                if not offset:
                    sheet = 'Source '+s+(' '+str(page+1) if page else '')
                    self.layout.row(sheet,1,[inputs.SPECS[s][0],f'v{b.version}',b.sha256],True)
                    self.layout.row(sheet,2,names,True)
                self.layout.row(sheet,n,[Decimal(r[k]) if r.get(k) and k in ('amount','tax','quantity','rate','received','weight','issued_gross','posted_amount')
                                         else r.get(k,'') for k in names])
        # The linked amount is already included in sales. Keep its calculation
        # and the two classifications on a supporting sheet for the reviewer.
        for index,(sale,entry,amount) in enumerate(self.fee_links):
            page,offset = divmod(index,5000)
            sheet = 'Service checks'+(' '+str(page+1) if page else '')
            if not offset:
                self.layout.row(sheet,1,['Sale','Activity','Team','Service','Quantity','Unit price',
                                         'Included in sales (NGN)','Fee review','Reporting unit','Product',
                                         'Classification reference'],True)
            self.layout.row(sheet,offset+2,[sale['reference'],entry.reference,entry.unit,entry.service,
                entry.quantity,format(entry.rate,'f'),amount,str(entry.decision.pk),sale['unit'],sale['product'],
                sale.get('classification_ref','')])
        if self.ledger:
            self.layout.row('Accounting evidence',1,['Schedule','Source version','Through','Finance review',
                'Verified source fingerprint'],True)
            for n,(source,link) in enumerate(sorted(self.ledger.items()),2):
                self.layout.row('Accounting evidence',n,[inputs.SPECS[source][0],link.reading_id,
                    link.reading.payload['through'],link.pk,link.reading.fingerprint])
        self.result['sheets'] = list(self.layout.sheets)
        return self.layout.render()


def plan(actor,case_id,period,kind):
    case = get_object_or_404(revenue.finance_cases(actor),pk=case_id)
    run = Run(case,period,kind,actor).calculate()
    result = dict(pin=run.pin,inputs=run.result['requirements'],checks=run.result['checks'])
    from . import reports
    current = ReportEdition.objects.filter(case=case,period=period,kind=kind).order_by('-version').first()
    if current and reports.status(current)=='approved' and revenue.finance_cases(actor,True).filter(pk=case.pk).exists():
        reports.read(actor,current)
        result['corrects'] = str(current.pk)
    books = report_ledger.present(actor,case,period,kind,run.batches,earned=run.posted_comparison)
    if books:
        result['books'] = books
    if kind=='receivables':
        from .report_register import issues
        if issues(actor,case,period).exists():
            result['register'] = True
    return result


def workbook_key(case_id, pin, sha):
    return digest(['finance-generation/v1',str(case_id),pin,sha])


@transaction.atomic
def generate(actor,case_id,period,kind,body):
    from .reports import status
    case = get_object_or_404(revenue.finance_cases(actor).select_for_update(),pk=case_id)
    run = Run(case,period,kind,actor)
    old = ReportEdition.objects.filter(case=case,period=period,kind=kind).order_by('-version').first()
    if run.pin!=body['pin']:
        raise ValidationError('STALE_VERSION: The inputs changed. Check the latest records.')
    if (old and old.result.get('source_pin')==run.pin and status(old)!='returned'
            and (status(old)!='approved' or old.result.get('classification_rules')==CLASSIFICATION_RULES)):
        return old
    if str(old.pk if old else 0)!=body['prior'] or (old and status(old)=='submitted'):
        raise ValidationError('STALE_VERSION: Reload the month or return the current review first.')
    from .reports import authorize_successor
    authorize_successor(actor, case, old)
    raw = run.calculate().render()
    sha = hashlib.sha256(raw).hexdigest()
    key = workbook_key(case.pk,run.pin,sha)
    try:
        case_uploads.put(key,raw)
    except OSError as exc:
        raise ValidationError('Private storage is unavailable. Retry this generation.') from exc
    report = ReportEdition.objects.create(case=case,actor=actor,period=period,kind=kind,
        name=TITLES[kind]+' '+period+'.xlsx',version=old.version+1 if old else 1,
        key=key,sha256=sha,size=len(raw),result=run.result)
    event(actor,case,'finance.report_generated',edition=report.pk,kind=kind,period=period,
          sources=run.result['input_ids'],pin=run.pin,sha256=sha,linked_fees=len(run.fee_links),
          activity_rules=run.result.get('activity_rules'))
    # Keep an explicit partial preview attached so later inputs can replace it,
    # but never subscribe a different person's manual draft to this request.
    from .report_models import ReportPreparation
    ReportPreparation.objects.filter(case=case,period=period,kind=kind,actor=actor,
        state__in=['queued','waiting','draft','returned']).update(edition=report)
    return report
