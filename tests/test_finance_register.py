"""Issued project invoices flow into company debt without replacing outside records."""
from decimal import Decimal

from django.test import TestCase

from apps.finance import generation, preparation, report_inputs, report_register, revenue
from apps.finance.report_calculations import money, period_after, period_start
from apps.finance.report_models import ReportInput, ReportPreparation
from apps.policy import organisation_rules
from . import settlement_helpers as settlement
from .helpers import setup_case, admit_department
from .obligation_helpers import issue_identified
from . import test_finance_generation as generation_fixtures


class CompanyRegisterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        actor, project, coverage, prep, proof = settlement.fixture()
        cls.project, cls.actor, cls.coverage, cls.proof = project,actor,coverage,proof
        cls.issue = issue_identified(actor,project,settlement.draft(actor,project,prep),proof)
        cls.admin, cls.case = setup_case(username='register-owner')
        cls.lead, cls.member = admit_department(cls.admin,cls.case,'finance-lead',member=True)
        organisation_rules.register(cls.admin,cls.case,cls.admin)
        cls.base = f'/api/v1/finance/reports/{cls.case.pk}'
        cls.period = cls.issue.created_at.astimezone(revenue.ZONE).strftime('%Y-%m')
        cls.url_register = cls.base+'/month/'+cls.period+'/invoice-register'

    post = generation_fixtures.GenerationTests.post
    supply = generation_fixtures.GenerationTests.supply
    url = generation_fixtures.GenerationTests.url
    generate = generation_fixtures.GenerationTests.generate

    def setUp(self):
        generation_fixtures.GenerationTests.setUp(self)
        self.client.force_login(self.lead)

    def selection(self):
        response = self.client.get(self.url_register)
        self.assertEqual(response.status_code,200,response.content[:180])
        page = response.json()
        self.assertEqual(len(page['items']),1)
        row = page['items'][0]
        self.assertEqual(row['number'],self.issue.number.number)
        self.assertEqual(row['amount'],money(self.issue.invoice.amount))
        return dict(items=[dict(id=row['id'],pin=row['pin'])],prior=page['prior'],payments=page['payments'],
                    checked=True,all_recorded=True)

    def attach(self):
        response = self.post(self.url_register,**self.selection())
        self.assertEqual(response.status_code,201,response.content[:260])
        self.assertEqual(response.json()['added'],1)

    def close_control(self,amount):
        day = report_inputs.closing_date(period_start(self.period))
        self.supply('control',f'{day},A1,1200,{money(amount)}',self.period)

    def pay(self):
        actor,c,proof = self.actor,self.project,self.proof
        cash,lot = settlement.receipt(actor,c)
        settlement.assign(actor,c,cash,self.coverage,proof)
        return settlement.allocate(actor,c,lot,self.issue,'10',proof)

    def test_selected_project_resumes_on_applied_cash_and_stale_review_stops(self):
        preparation.request_run(self.member,self.case.pk,self.period,'receivables')
        self.attach()
        job = ReportPreparation.objects.get(case=self.case,kind='receivables')
        self.assertEqual(job.actor,self.lead)
        self.close_control(self.issue.invoice.amount)
        draft = self.generate('receivables',self.period)
        self.assertTrue(all(c['passed'] for c in draft['checks']),draft['checks'])
        self.assertEqual(next(f['amount'] for f in draft['figures'] if f['key']=='outstanding'),
                         money(self.issue.invoice.amount))
        claimed,expired=preparation.claim()
        self.assertEqual(claimed.pk,job.pk)
        self.assertFalse(expired)
        self.pay()
        job.refresh_from_db()
        self.assertEqual(job.state,'queued')
        self.assertGreater(job.revision,claimed.revision)
        url = self.base+'/edition/'+str(draft['id'])
        self.assertTrue(self.client.get(url).json()['stale'])
        old=self.post(url,action='submitted',pin=draft['pin'],note='Earlier review')
        self.assertIn(old.status_code,(403,409))
        run=generation.Run(self.case,self.period,'receivables',self.lead).calculate()
        self.assertEqual(len(run.rows['settlements']),1)
        self.assertEqual(run.rows['settlements'][0]['amount'],'10.00')
        self.assertFalse(all(c['passed'] for c in run.result['checks']))
        self.assertEqual(run.result['debts'][0]['amount'],money(self.issue.invoice.amount-Decimal('10')))
        run.render()
        payment = run.layout.sheets['Source settlements'][3]
        self.assertEqual(payment['B'], run.rows['settlements'][0]['reference'])
        self.assertEqual(payment['F'], Decimal('10.00'))
        row = run.layout.sheets['Source bills'][3]
        self.assertEqual(row['I'],self.issue.invoice.amount)
        self.assertEqual(row['J'],self.issue.invoice.reference)

    def test_access_is_checked_for_listing_replay_edition_export_and_forecast(self):
        data=self.selection()
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(self.url_register).status_code,404)
        self.assertEqual(self.post(self.url_register,**data).status_code,404)
        self.client.force_login(self.lead)
        self.attach()
        self.close_control(self.issue.invoice.amount)
        draft=self.generate('receivables',self.period)
        url=self.base+'/edition/'+str(draft['id'])
        for action in ('submitted','approved'):
            reply=self.post(url,action=action,pin=draft['pin'],note='Reviewed the training invoice')
            self.assertEqual(reply.status_code,200,reply.content[:200])
            draft=reply.json()
        self.assertEqual(self.client.get(url+'/file').status_code,200)
        next_month=period_after(period_start(self.period),1)
        self.supply('plan',f'{next_month}-01,A,in,8,Collection,,0,{self.coverage.customer},{self.issue.number.number}',next_month)
        cash=self.generate('forecast',next_month)
        self.client.force_login(self.member)
        for path in [url,url+'/file',self.url('receivables',self.period),self.url('forecast',next_month),
                     self.base+'/edition/'+str(cash['id'])]:
            self.assertEqual(self.client.get(path).status_code,403,path)
        # A former company home can no longer inspect another project's figures.
        organisation_rules.register(self.admin,self.project,self.admin)
        self.client.force_login(self.lead)
        self.assertEqual(self.client.get(url+'/file').status_code,403)

    def test_exact_month_organisation_and_invoice_replay(self):
        data=self.selection()
        earlier=period_after(period_start(self.period),-1)
        earlier_url=self.base+'/month/'+earlier+'/invoice-register'
        self.assertFalse(self.client.get(earlier_url).json()['items'])
        self.assertEqual(self.post(earlier_url,**data).status_code,409)
        for other in [dict(tenant='other-team',synthetic=True),
                      dict(tenant=self.case.tenant,synthetic=False)]:
            scope=type(self.case).objects.create(title='Separate',kind='project',**other)
            self.assertFalse(report_register.issues(self.lead,scope,self.period).exists())
        altered=[dict(data['items'][0],pin='a'*64)]
        self.assertEqual(self.post(self.url_register,**dict(data,items=altered)).status_code,409)
        for invalid in [dict(checked=False),dict(items=2*data['items']),dict(items=[])]:
            self.assertEqual(self.post(self.url_register,**(data|invalid)).status_code,422)
        self.assertFalse(ReportInput.objects.filter(case=self.case).exists())
        self.attach()
        self.assertEqual(self.post(self.url_register,**data).status_code,409)
        page=self.client.get(self.url_register).json()
        self.assertTrue(page['confirmed'])
        self.assertEqual(page['items'][0]['state'],'linked')
        self.assertEqual(self.post(self.url_register,**self.selection()).status_code,409)

    def test_manual_bills_payments_and_existing_references_are_preserved(self):
        self.supply('bills',self.period+'-01,A1,Other,R1,'+self.period+'-07,invoice,20,1',self.period)
        end = report_inputs.closing_date(period_start(self.period))
        self.supply('settlements',f'{self.period}-08,C1,Other,R1,receipt,5\n{end},complete',self.period)
        data=self.selection()
        self.assertEqual(self.post(self.url_register,**data).status_code,422)
        self.assertEqual(self.post(self.url_register,**dict(data,all_recorded=False)).status_code,201)
        run=generation.Run(self.case,self.period,'receivables',self.lead).calculate()
        self.assertEqual(len(run.rows['bills']),2)
        self.assertEqual(run.rows['settlements'][0]['reference'],'C1')
        self.assertEqual({d['invoice']:d['amount'] for d in run.result['debts']}['R1'],'16.00')

    def test_manual_overlap_and_stale_settlement_coverage(self):
        invoice=self.issue.number.number
        first=self.supply('bills',f'{self.period}-01,M1,Other,{invoice},{self.period}-02,invoice,10,0',self.period)
        page=self.client.get(self.url_register).json()
        self.assertEqual(page['items'][0]['state'],'overlap')
        self.assertEqual(self.post(self.url_register,**dict(self.selection(),all_recorded=False)).status_code,409)
        self.supply('bills',self.period+'-01,none',self.period,first)
        self.attach()
        prior=ReportInput.objects.filter(case=self.case,source='bills').latest('pk')
        self.supply('bills',self.period+'-01,X1,New,B1,'+self.period+'-02,invoice,100,0',self.period,prior.pk)
        run=generation.Run(self.case,self.period,'receivables',self.lead).calculate()
        self.assertIn('changed',run.missing['settlements'][0])
