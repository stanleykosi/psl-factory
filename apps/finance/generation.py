"""Deterministic generation from versioned inputs. No original report required."""
import hashlib
from collections import defaultdict
from decimal import Decimal, localcontext

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404

from adapters import case_uploads
from apps.core.services import event
from apps.documents.contracts import digest
from . import report_inputs as inputs, report_invoices, revenue
from .report_calculations import money, period_start, period_after, TITLES
from .report_layout import Layout
from .report_models import ReportEdition, RevenueEntry


def label(code):
    return code.replace('_',' ').capitalize()


def sum_known(values):
    items = list(values)
    return None if None in items else sum(items,Decimal(0))


def records(batch):
    return [r for r in batch.records if r['reference']!='none'] if batch else []


def prior_debt(case, period):
    from .reports import status
    month = period_after(period_start(period),-1)
    row = ReportEdition.objects.filter(case=case,period=month,kind='receivables').order_by('-version').first()
    if row and status(row)=='approved' and 'debts' in row.result and not outdated(row):
        return row
    return None


def sources(case,period,kind):
    if kind not in TITLES or not 2000<=period_start(period).year<=2099:
        raise ValidationError('Select a supported month and report.')
    batches = inputs.current(case,period)
    required = list(inputs.REQUIRED[kind])
    if kind=='units' and any(d['unit'].startswith('@') for s in ('costs','pay') for d in records(batches.get(s))):
        required.append('split')
    active = {k:batches.get(k) for k in required}
    links = {k:v.sha256 if v else None for k,v in active.items()}
    checked = {}
    debt = None
    if kind in ('accounts','units'):
        checked = {r.reference:r for r in RevenueEntry.objects.filter(case=case,day__gte=period[:4]+'-01-01',
                   day__lt=period_after(period_start(period),1)+'-01').select_related('decision').order_by('pk')}
        links['activity'] = [[r.pk,getattr(getattr(r,'decision',None),'pk',None)] for r in checked.values()]
    if kind=='forecast' and any(r['invoice'] for r in records(batches.get('plan'))):
        debt = prior_debt(case,period)
        links['approved_debt'] = debt.pk if debt else None
    native = report_invoices.native_selection(active.get('bills'))
    invoice_data = None
    if native:
        invoice_data = report_invoices.compiled(case,period,native)
        links['factory'] = digest(invoice_data)
    pin = digest(['finance-build/v1',str(case.pk),period,kind,links,
                  {k:v.pk for k,v in active.items() if v}])
    return active,checked,debt,pin,invoice_data


def outdated(row):
    return bool(row.result.get('source_pin') and row.result['source_pin']!=sources(row.case,row.period,row.kind)[3])


class Run:
    def __init__(self,case,period,kind,actor):
        self.batches,self.activity,self.debt,self.pin,native = sources(case,period,kind)
        protected = bool(native or (self.debt and self.debt.result.get('native')))
        report_invoices.check_access(actor,case,protected)
        self.kind,self.period = kind,period
        self.start = period_start(period)
        self.months = [period[:4]+f'-{m:02d}' for m in range(1,self.start.month+1)]
        self.horizon = [period_after(self.start,i) for i in range(5)]
        self.missing = defaultdict(list)
        self.rows = {s:records(b) for s,b in self.batches.items()}
        self.coverage = {}
        self.result = dict(figures=[],checks=[],generated={},source_pin=self.pin,native=protected,
                           input_ids={s:b.pk for s,b in self.batches.items() if b})
        self.layout = Layout()
        if native:
            bills,events,problems = native
            refs = {r['invoice'] for r in report_invoices.native_selection(self.batches['bills'])}
            manual = [r for r in self.rows['bills'] if r['type']!='factory']
            if any(r['invoice'] in refs for r in manual+self.rows['settlements']):
                self.need('bills','Remove manual entries for Factory invoices. Applied payments and corrections are already included.')
            self.rows['bills'] = manual+bills
            self.rows['settlements'].extend(events)
            for issue in problems:
                self.need('bills',issue)
        for s,b in self.batches.items():
            months = {r['date'][:7] for r in b.records} if b else set()
            self.coverage[s] = months
            if s in ('sales','costs','pay','plan','budget'):
                target = self.horizon if s=='plan' else ([period[:4]+f'-{m:02d}' for m in range(1,13)]
                                                       if s=='budget' else self.months)
                absent = sorted(set(target)-months)
                if absent:
                    self.need(s,'Supply records or confirm no activity for '+', '.join(absent)+'.')
            elif not b:
                self.need(s,inputs.SPECS[s][2])

    def need(self,source,message):
        gaps = self.missing[source]
        if message not in gaps and len(gaps)<12:
            gaps.append(message)

    def figure(self,key,title,sheet,addr,value,section,explanation,refs=(),scale=1,gap=''):
        trace = [explanation]
        if refs:
            trace.extend(f"{s} · {r}" for s,r in refs[:30])
            if len(refs)>30:
                trace.append(f'{len(refs)} records. See the source schedules for the full list.')
        if scale!=1:
            trace.append('Excel displays thousands of naira. The amount here is in naira.')
        if value is None:
            gap = gap or 'Complete the source records for '+title+'.'
        self.result['figures'].append(dict(key=key,label=title,section=section,source=sheet+'!'+addr,
            amount=money(value),basis='generated' if value is not None else 'missing',trace=trace,gap=gap))
        self.layout.set(sheet,addr,value/scale if value is not None else None)

    def check(self,title,left,right,action):
        delta = money(left-right) if left is not None and right is not None else None
        self.result['checks'].append(dict(label=title,difference=delta,
            passed=delta is not None and not Decimal(delta),action=action))

    def calculate(self):
        from .report_statements import statements
        from .report_collections import receivables, forecast
        with localcontext() as context:
            context.prec = 48
            {'accounts':statements,'units':statements,'receivables':receivables,'forecast':forecast}[self.kind](self)
        for k,items in self.missing.items():
            for message in items:
                self.check(inputs.SPECS[k][0],None,None,message)
        self.result['requirements'] = self.checklist()
        return self

    def checklist(self):
        return [dict(source=s,title=inputs.SPECS[s][0],help=inputs.guide(s),columns=inputs.columns(s),
                prior=str(b.pk if b else 0),version=b.version if b else 0,count=len(self.rows[s]),
                status='missing' if not b else 'incomplete' if self.missing.get(s) else 'received',
                gaps=self.missing.get(s,[])) for s,b in self.batches.items()]

    def render(self):
        if not any(self.batches.values()):
            raise ValidationError('Supply at least one input to prepare a draft.')
        for s,b in self.batches.items():
            if not b:
                continue
            names = inputs.columns(s)
            for index,r in enumerate(b.records):
                page,offset = divmod(index,5000)
                n = offset+3
                if not offset:
                    sheet = 'Source '+s+(' '+str(page+1) if page else '')
                    self.layout.row(sheet,1,[inputs.SPECS[s][0],f'v{b.version}',b.sha256],True)
                    self.layout.row(sheet,2,names,True)
                self.layout.row(sheet,n,[Decimal(r[k]) if r[k] and k in ('amount','tax','quantity','rate','received','weight')
                                         else r[k] for k in names])
        self.result['sheets'] = list(self.layout.sheets)
        return self.layout.render()


def plan(actor,case_id,period,kind):
    case = get_object_or_404(revenue.finance_cases(actor),pk=case_id)
    run = Run(case,period,kind,actor).calculate()
    return dict(pin=run.pin,inputs=run.result['requirements'],checks=run.result['checks'])


@transaction.atomic
def generate(actor,case_id,period,kind,body):
    from .reports import status
    case = get_object_or_404(revenue.finance_cases(actor).select_for_update(),pk=case_id)
    run = Run(case,period,kind,actor)
    old = ReportEdition.objects.filter(case=case,period=period,kind=kind).order_by('-version').first()
    if run.pin!=body['pin']:
        raise ValidationError('STALE_VERSION: The inputs changed. Check the latest records.')
    if old and old.result.get('source_pin')==run.pin and status(old)!='returned':
        return old
    if str(old.pk if old else 0)!=body['prior'] or (old and status(old)=='submitted'):
        raise ValidationError('STALE_VERSION: Reload the month or return the current review first.')
    if old and old.actor_id!=actor.pk and not revenue.finance_cases(actor,True).filter(pk=case.pk).exists():
        raise PermissionDenied()
    raw = run.calculate().render()
    sha = hashlib.sha256(raw).hexdigest()
    key = digest(['finance-generation/v1',str(case.pk),run.pin,sha])
    try:
        case_uploads.put(key,raw)
    except OSError as exc:
        raise ValidationError('Private storage is unavailable. Retry this generation.') from exc
    report = ReportEdition.objects.create(case=case,actor=actor,period=period,kind=kind,
        name=TITLES[kind]+' '+period+'.xlsx',version=old.version+1 if old else 1,
        key=key,sha256=sha,size=len(raw),result=run.result)
    event(actor,case,'finance.report_generated',edition=report.pk,kind=kind,period=period,
          sources=run.result['input_ids'],pin=run.pin,sha256=sha)
    return report
