"""Accounting records through the regular Finance services. All rows here are synthetic.

No token exchange, provider or language model is used by these isolated assertions.
The Railway read-only diagnostic covers the real Intuit response separately.
"""
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from adapters import quickbooks_close as reader, quickbooks_reports as qb
from apps.core.models import Audit, Case
from apps.finance import intuit_connection as oauth, ledger_schedules, report_ledger as ledger
from apps.finance.report_models import ReportInput, ReportLedgerReading, ReportLedgerSource
from apps.policy import organisation_rules
from . import test_finance_generation as fixtures, test_intuit_connection as grants


def account(key, category, closing, opening=None, months=()):
    return dict(id=key, name='Private account '+key, number=key, unique=True, type=category,
                closing=closing, opening=opening, monthly=list(months), journal=None)


def sample(lane):
    common = dict(start='2026-01-01', through='2026-01-31', complete=True, lane=lane,
                  issues={}, counts=dict(trial=5, JournalEntry=2, lines=8, customer=0,
                                          classified=0, Invoice=0, Payment=0, Budget=0))
    if lane=='receivables':
        return dict(common, period='2026-01', accounts=[account('306','Other Current Asset','650.00')])
    if lane=='forecast':
        return dict(common, period='2026-02', accounts=[account('301','Bank','150.00')])
    common['counts']['profit'] = 4
    return dict(common, period='2026-01', accounts=[
        account('301','Bank','650.00','0.00'), account('401','Income','-1000.00',months=['-1000.00']),
        account('501','Cost of Goods Sold','100.00',months=['100.00']),
        account('502','Expense','50.00',months=['50.00']),
        account('503','Expense','200.00',months=['200.00'])])


class Controls(SimpleTestCase):
    def test_unassigned_is_reserved_for_unallocated_rows(self):
        from apps.policy.finance_validators import validate_reference
        rule = dict(key='rent', entity='company', from_period='2026-01', to_period='2026-12',
                    pool='unassigned', metric='opex', method='fixed_weights',
                    weights=[dict(bu='BaaS', weight='1')], excluded_bu_keys=[], excluded_accounts=[])
        target = SimpleNamespace(schema_ref='schema:psl/finance-pool/v1', content=rule)
        with self.assertRaisesMessage(ValidationError, 'unassigned'):
            validate_reference('D07.allocation_pool_rules', target, None)
        rule['pool'] = 'unassigned-costs'
        validate_reference('D07.allocation_pool_rules', target, None)

    def test_manual_pool_exclusion_only_withholds_the_affected_month(self):
        rent = account('502', 'Expense', '110.00', months=['50.00', '60.00'])
        read = SimpleNamespace(period='2026-02', payload=dict(accounts=[rent], complete=True, through='2026-02-28'))
        choices = [dict(ref=ledger_schedules.identity(rent), code='rent', unit='@rent')]
        maps = {'2026-01': {}, '2026-02': {}}
        pools = {'2026-01': {}, '2026-02': {'rent': dict(metric='opex', excluded_accounts=['502'])}}
        raw, selection = ledger_schedules.materialise(read, 'costs', choices, by_month=maps, pools=pools)
        self.assertIn(b',rent,@rent,50.00', raw)
        self.assertIn(b',rent,@unassigned,60.00', raw)
        self.assertEqual(selection[0]['unit'], '@rent')

    def test_structural_zero_requires_complete_reviewed_inventory(self):
        data = sample('company')
        read = SimpleNamespace(payload=data,period=data['period'])
        bank = data['accounts'][0]
        link = SimpleNamespace(reading=read,selection=[dict(ref=ledger_schedules.identity(bank))])
        self.assertTrue(ledger_schedules.complete_inventory(link,'position'))
        data['counts']['trial'] += 1
        self.assertFalse(ledger_schedules.complete_inventory(link,'position'))
        data['counts']['trial'] -= 1
        bank['opening'] = None
        self.assertFalse(ledger_schedules.complete_inventory(link,'position'))
        bank['opening'] = bank['closing'] = '0.00'
        self.assertTrue(ledger_schedules.schedule(bank,'position'))
        self.assertFalse(ledger_schedules.complete_inventory(link,'position'))

    def test_exact_trial_totals_and_duplicates(self):
        columns = [{'ColType':'Account'}, {'ColType':'Money','ColTitle':'Debit'}, {'ColType':'Money','ColTitle':'Credit'}]
        def line(key,left,right):
            return {'type':'Data','ColData':[{'id':key},{'value':left},{'value':right}]}
        rows = [line('1','100.50',''),line('2','','100.50'),
                {'type':'Section','group':'GrandTotal','Summary':line('total','100.50','100.50')}]
        trial = {'Columns':{'Column':columns},'Rows':{'Row':rows}}
        self.assertEqual(reader.trial_balance(trial),{'1':Decimal('100.50'),'2':Decimal('-100.50')})
        for invalid in [line('2','99.00',''),line('1','','100.50'),line('2','','100.501'),line('2','','')]:
            rows[1]=invalid
            with self.assertRaises(qb.Unavailable):
                reader.trial_balance(trial)

    def test_blank_income_is_unknown_and_totals_are_signed(self):
        data=sample('company')
        self.assertEqual(ledger.monthly_summary(data)[0],dict(month='2026-01',sales='1000.00',profit='650.00'))
        data['accounts'][1]['monthly']=[None]
        self.assertIsNone(ledger.monthly_summary(data)[0]['sales'])
        self.assertIsNone(ledger.monthly_summary(data)[0]['profit'])
        self.assertIn("No posted sales were found for 2026-01", ledger.advice(
            SimpleNamespace(payload=data), "accounts")["sales"])
        data['accounts'][1]['monthly']=['0.00']
        self.assertEqual(ledger.monthly_summary(data)[0]['sales'],'0.00')
        self.assertEqual(ledger.monthly_summary(data)[0]['profit'],'-350.00')

    def test_cash_and_balance_controls_respect_missing_amounts_and_exclude_placements(self):
        def statement(**totals):
            rows = [dict(group=k, Summary={'ColData':[{}, {'value':v}]}) for k,v in totals.items()]
            return {'Columns':{'Column':[{'ColType':'Account'},{'ColType':'Money'}]},'Rows':{'Row':rows}}
        reports = {
            'cash':statement(BeginningCash='80.00',OperatingActivities='40',InvestingActivities='-10',
                             FinancingActivities='0',CashIncrease='30',EndingCash='110',NetIncome='50'),
            'balance':statement(TotalAssets='210',TotalLiabilitiesAndEquity='210',BankAccounts='110',NetIncome='50')}
        chart = {str(i):{'type':t} for i,t in enumerate(('Bank','Other Current Asset','Equity','Income'))}
        close = {'0':Decimal('110'),'1':Decimal('100'),'2':Decimal('-160'),'3':Decimal('-50')}
        start = {'0':Decimal('80')}
        control = reader.controls(reports,chart,close,start)
        self.assertEqual(len(control['checks']),9)
        self.assertTrue(all(control['checks'].values()))
        self.assertIn('closing ₦110.00',' '.join(ledger.control_summary({'controls':control})))
        reports['cash']['Rows']['Row'][1]['Summary']['ColData'][1]['value']=''
        control = reader.controls(reports,chart,close,{'0':Decimal('79')})
        self.assertIsNone(control['checks']['movement'])
        self.assertIs(control['checks']['opening'],False)
        self.assertIn('opening bank balances',' '.join(ledger.control_summary({'controls':control})))
        reports['cash']['Rows']['Row'].append(reports['cash']['Rows']['Row'][0])
        with self.assertRaises(qb.Unavailable):
            reader.controls(reports,chart,close,start)

    def test_income_split_checks_signed_month_without_promoting_missing_amounts(self):
        def line(row,value,category='Income'):
            return dict(template=row,category=category,months=['-20.00',value])
        items=[line(90,'-150.00'),line(95,None),line(96,'0.00'),line(None,'-100.00'),
               line(99,'100.00','Expense'),line(100,'-80.00','Other Income')]
        values={'baas':Decimal('145.00'),'pos_finance':Decimal('80.00'),'maintenance':Decimal('0.00')}
        detail=ledger.sales_lines(items,'2026-02',values)
        self.assertEqual(len(detail),6)
        self.assertEqual(detail[0],dict(title='BaaS',code='baas',notes=9,template=90,
                                      posted='150.00',earned='145.00',difference='5.00'))
        self.assertIsNone(detail[1]['posted'])
        self.assertIsNone(detail[1]['difference'])
        self.assertEqual(detail[3]['difference'],'0.00')
        self.assertIsNone(detail[4]['template'])
        self.assertIsNone(ledger.sales_lines(items,'2026-02',None)[0]['difference'])

    def test_debt_equity_disagreement_requires_explicit_template_backed_choice_each_time(self):
        from apps.finance import ledger_layout
        data=sample('company')
        debt=account('409','Long Term Liability','-50.00','-50.00')
        data['accounts']=[data['accounts'][0],debt]
        read=SimpleNamespace(payload=data,period=data['period'])
        salt='b'*40
        layout=SimpleNamespace(rows={'salt':salt,'rows':{ledger_layout.tag(salt,'409'):[85,'']}})
        pick=[dict(ref=ledger_schedules.identity(r),code=k,unit='')
              for r,k in zip(data['accounts'],['bank','capital'])]
        with self.assertRaises(ValidationError):
            ledger_schedules.materialise(read,'position',pick)
        raw,selection=ledger_schedules.materialise(read,'position',pick,layout=layout)
        self.assertIn(b'capital,50.00',raw)
        previous={v['ref']:v for v in selection}
        self.assertEqual(previous[pick[1]['ref']]['reviewed_template_row'],85)
        item=ledger_schedules.projection(read,layout,'accounts',{'position':previous})[-1]
        self.assertFalse(item['reused'])
        self.assertEqual(item['code'],'')
        self.assertNotIn('premium',item['options'])
        debt['unique']=False
        with self.assertRaises(ValidationError):
            ledger_schedules.materialise(read,'position',pick,layout=layout)

    def test_closed_period_and_single_selection(self):
        reading=SimpleNamespace(period='2026-02',payload=sample('forecast'))
        picked=dict(ref=ledger_schedules.identity(reading.payload['accounts'][0]),code='',unit='')
        for rows in [[],[picked,picked],[dict(picked,unit='Bank')],[dict(picked,ref='deadbeef')]]:
            with self.assertRaises(ValidationError):
                ledger_schedules.materialise(reading,'banks',rows)
        reading.payload['complete']=False
        with self.assertRaises(ValidationError):
            ledger_schedules.materialise(reading,'banks',[picked])


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class LedgerReportCase(TestCase):
    fixtures_class = fixtures.GenerationTests
    setUpTestData = classmethod(fixtures_class.setUpTestData.__func__)
    post = fixtures_class.post
    supply = fixtures_class.supply
    finances = fixtures_class.finances
    operating = fixtures_class.operating
    cash_plan = fixtures_class.cash_plan
    bills = fixtures_class.bills
    url = fixtures_class.url
    generate = fixtures_class.generate
    review = fixtures_class.review

    def setUp(self):
        self.fixtures_class.setUp(self)
        self.enterContext(patch.dict('os.environ',dict(grants.CFG,PSL_QBO_TENANT=self.case.tenant)))
        organisation_rules.register(self.admin,self.case,self.admin)
        self.consent = oauth.IntuitConnection.objects.create(home=self.case,status='connected',
            configuration=oauth.fingerprint(oauth.options()),refresh_until=timezone.now()+timedelta(days=2))
        self.client.force_login(self.lead)
        self.tag = ledger.grant(self.lead,self.case)[2]

    def reading(self,lane,*,changed=False):
        data = sample(lane)
        period = data['period']
        if changed:
            data['counts']['JournalEntry'] += 1
        return ReportLedgerReading.objects.create(case=self.case,actor=self.lead,period=period,
            lane=lane,grant=self.tag,payload=data,fingerprint=ledger.fingerprint(self.case,period,lane,self.tag,data))

    def choices(self,kind,source,period='2026-01'):
        pending = self.client.get(self.url(kind,period)).json()
        view = pending['books']
        self.assertEqual(view['state'],'ready')
        rows=[r for r in view['rows'] if r['source']==source]
        decisions={'301':('bank',''),'501':('baas_cost','BaaS'),'502':('rent','SaaS'),'503':('payroll','')}
        def choose(r):
            code,unit=decisions[r['number']] if source in ('costs','position') else ('','')
            return dict(ref=r['ref'],code=code,unit=unit)
        previous = next(i['prior'] for i in pending['inputs'] if i['source']==source)
        return self.url(kind,period).replace('/generate/','/ledger/'),dict(source=source,
            pin=view['pin'],prior=previous,selection=[choose(r) for r in rows],confirmed=True,note='Checked the statement')

    def confirm(self,*args):
        path, body=self.choices(*args)
        response=self.post(path,**body)
        self.assertEqual(response.status_code,201,response.content[:200])
        self.assertEqual(self.post(path,**body).status_code,409)
        return ReportInput.objects.get(pk=response.json()['id'])


class LedgerReports(LedgerReportCase):
    def test_pool_key_limit_in_policy_ledger_api_and_import(self):
        from jsonschema import Draft202012Validator
        from apps.policy.finance_validators import SCHEMAS
        pool = Draft202012Validator(SCHEMAS['D07.allocation_pool_rules'][1]['properties']['pool'])
        self.reading('company')
        for length in (60, 80, 81, 100, 101):
            with self.subTest(length=length):
                key = 'p' * length
                self.assertEqual(pool.is_valid(key), length <= 100)
                path, body = self.choices('accounts', 'costs')
                rent = next(r for r in body['selection'] if r['code'] == 'rent')
                rent['unit'] = '@' + key
                response = self.post(path, **body)
                if length > 100:
                    self.assertIn(response.status_code, (400, 422))
                    continue
                self.assertEqual(response.status_code, 201, response.content[:300])
                records = ReportInput.objects.get(pk=response.json()['id']).records
                self.assertEqual(next(r for r in records if r['code'] == 'rent')['unit'], '@' + key)

    def test_unrelated_maps_preserve_manual_units_on_automatic_refresh(self):
        self.reading('company')
        self.confirm('accounts', 'costs')
        read = self.reading('company', changed=True)
        past = ledger.previous_choices(self.case, read.period, self.tag, ['costs'])
        maps = {'501': ('direct', 'IT Services', 'direct_cost')}
        rows = ledger_schedules.projection(read, None, 'accounts', past, maps=maps)
        decisions = [r for r in rows if r['source'] == 'costs']
        raw, selected = ledger_schedules.materialise(read, 'costs', decisions, by_month={read.period: maps})
        self.assertIn(b',rent,SaaS,', raw)
        self.assertIn(b',baas_cost,IT Services,', raw)
        self.assertNotIn('monthly_units', next(r for r in selected if r['code'] == 'rent'))

    def test_waiting_run_sees_new_grant_once_and_respects_actor(self):
        from apps.finance import preparation
        from apps.finance.report_models import ReportPreparation

        job = ReportPreparation.objects.create(actor=self.lead,case=self.case,period='2026-01',
            kind='accounts',state='waiting',revision=1,available=timezone.now())
        def start():
            return preparation.request_run(self.lead,self.case.pk,job.period,job.kind)
        self.assertFalse(ledger.needs_check(self.member,self.case,job.period,job.kind))
        self.assertEqual(start()['state'],'queued')
        self.assertEqual(start()['revision'],2)
        ReportPreparation.objects.filter(pk=job.pk).update(state='waiting')
        self.reading('company')
        self.assertEqual(start()['state'],'waiting')
        self.assertEqual(start()['revision'],2)
        self.assertEqual(preparation.request_run(self.lead,self.case.pk,job.period,job.kind,
                                                refresh_books=True)['revision'],3)

    def test_chidi_cites_the_current_authorised_reading_before_a_draft(self):
        from apps.agents.report_answers import for_chat
        self.reading('company')
        question='What inputs are missing for January 2026 management accounts?'
        def answer(actor):
            conversation = SimpleNamespace(persona='chidi',scope='project',actor=actor,case=self.case,case_id=self.case.pk)
            return for_chat(conversation,question)
        reply,refs=answer(self.lead)
        self.assertIn('Posted sales ₦1,000.00',reply)
        self.assertIn('Net result ₦650.00',reply)
        self.assertIn('No budget was returned',reply)
        self.assertNotIn('Private account',reply)
        self.assertNotIn('Posted sales',answer(self.member)[0])
        self.reading('company',changed=True)
        self.assertNotEqual(answer(self.lead)[1],refs)
        self.consent.status='disconnected'
        self.consent.save()
        reply,new_refs=answer(self.lead)
        self.assertNotEqual(new_refs,refs)
        self.assertNotIn('Posted sales',reply)

    def test_lead_only_and_no_grant_crossover(self):
        self.reading('company')
        self.assertEqual(self.client.get('/api/v1/finance/reports').json()['company']['id'],str(self.case.pk))
        another=Case.objects.create(kind='project',title='Other project',tenant=self.case.tenant,synthetic=True)
        self.assertIsNone(ledger.inspect_current(self.lead,another,'2026-01','accounts'))
        path,body=self.choices('accounts','costs')
        self.client.force_login(self.member)
        self.assertNotIn('books',self.client.get(self.url('accounts')).json())
        self.assertNotIn('company',self.client.get('/api/v1/finance/reports').json())
        self.assertEqual(self.post(path,**body).status_code,403)
        self.client.force_login(self.lead)
        self.consent.status='disconnected'
        self.consent.save()
        self.assertNotIn('books',self.client.get(self.url('accounts')).json())
        self.assertIn(self.post(path,**body).status_code,(403,409,422))
        self.assertFalse(ReportLedgerSource.objects.exists())

    def test_statement_mismatch_holds_the_affected_mapping_only(self):
        data = sample('company')
        data['controls'] = {'checks':{'banks':False, 'earnings':True},'values':{}}
        ReportLedgerReading.objects.create(case=self.case,actor=self.lead,period=data['period'],
            lane='company',grant=self.tag,payload=data,
            fingerprint=ledger.fingerprint(self.case,data['period'],'company',self.tag,data))
        path,body = self.choices('accounts','position')
        self.assertEqual(self.post(path,**body).status_code,422)
        self.assertFalse(ReportLedgerSource.objects.exists())
        self.confirm('accounts','costs')

    def test_finance_can_replace_synthetic_file_with_a_confirmed_schedule(self):
        self.finances()
        self.reading('company')
        path,body=self.choices('accounts','costs')
        for bad in [dict(confirmed=False),dict(note=' '),dict(selection=body['selection'][:-1])]:
            self.assertIn(self.post(path,**{**body,**bad}).status_code,(400,422))
        costs=self.confirm('accounts','costs')
        self.assertEqual(costs.version,2)
        self.assertEqual(len(costs.records),2)  # payroll is supplied by HR, once
        self.assertNotIn('Private account',str(costs.records))
        self.confirm('accounts','position')
        self.assertEqual(Audit.objects.filter(action='finance.ledger_schedule_confirmed').count(),2)
        units=self.client.get(self.url('units')).json()['books']
        self.assertTrue(units['schedules'][0]['accepted'])
        self.assertTrue(all(r['reused'] for r in units['rows'] if r['source']=='costs'))
        self.client.force_login(self.member)
        for kind in ('accounts','units'):
            report=self.generate(kind)
            # income and cost accounts are named in the traces; a balance sheet account (here the bank) never is
            self.assertNotIn('Private account 301',str(report))
            labels = ['earned sales less ledger', 'profit after tax less ledger', 'payroll less ledger']
            if kind == 'units':
                labels.append('unit profit less ledger profit')
            self.assertCountEqual(
                [(c['label'], c['difference']) for c in report['checks'] if 'less ledger' in c['label']],
                [('January 2026 ' + label, '0.00') for label in labels],
            )
            self.review(report)

    def test_collections_and_cash_share_only_their_reviewed_inputs(self):
        self.bills()
        self.cash_plan()
        self.reading('receivables')
        self.reading('forecast')
        debt=self.confirm('receivables','control')
        self.assertEqual(debt.records[0]['amount'],'650.00')
        self.client.force_login(self.member)
        self.review(self.generate('receivables'))
        self.client.force_login(self.lead)
        banks=self.confirm('forecast','banks','2026-02')
        self.assertEqual(banks.records[0]['amount'],'150.00')
        self.assertEqual(banks.records[0]['date'],'2026-02-01')
        self.client.force_login(self.member)
        self.review(self.generate('forecast','2026-02'))

    def test_refresh_invalidates_stale_schedule_and_pending_approval(self):
        self.bills()
        self.reading('receivables')
        self.confirm('receivables','control')
        url,body=self.choices('receivables','control')
        result=self.generate('receivables')
        base=self.base+'/edition/'+str(result['id'])
        before=self.post(base,action='submitted',pin=result['pin'],note='Checked').json()
        self.reading('receivables',changed=True)
        self.assertEqual(self.post(url,**body).status_code,409)
        self.assertNotEqual(self.post(base,action='approved',pin=before['pin'],note='Previous read').status_code,200)
        data=self.client.get(self.url('receivables')).json()
        source=next(item for item in data['inputs'] if item['source']=='control')
        self.assertEqual(source['status'],'incomplete')
