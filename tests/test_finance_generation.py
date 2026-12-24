"""Full Finance run, using synthetic source rows only and real PostgreSQL services."""
from decimal import Decimal
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase

from apps.finance import report_inputs, revenue
from apps.finance.report_books import Book
from apps.finance.report_models import ReportInput, ReportEdition
from . import test_report_editions as history


def with_zero_inventory(source, lines):
    """Synthetic complete extracts explicitly report inactive classifications."""
    rows = lines.splitlines()
    for date in sorted({r.split(',')[0] for r in rows}):
        month = date[:7]
        if source == 'position':
            basis = next(r.split(',')[2] for r in rows if r.startswith(date+','))
            entries = [f'{basis},Example,{code},0' for code in report_inputs.CODES[source]]
        elif source == 'budget':
            entries = [f'{code},0' for code in report_inputs.CODES[source]]
        elif source == 'sales':
            entries = [f'Example,{code},verification,{unit},0,1,,' for code in report_inputs.SALES
                       for unit in report_inputs.UNITS]
            entries.extend(f'Example,baas,{product},BaaS,0,1,,' for product in report_inputs.PRODUCTS)
        else:
            entries = []
            for code in report_inputs.CODES[source]:
                units = ['Company'] if code in ('tax','revaluation','other_income','exchange_gain') else report_inputs.UNITS
                for unit in units:
                    entries.append(('Example,' if source=='costs' else '')+f'{code},{unit},0')
        stamp = date if source=='position' else month+'-01'
        rows.extend(f'{stamp},ZERO-{date}-{i},{entry}' for i,entry in enumerate(entries))
    return '\n'.join(rows)


class ReportComparisonTests(SimpleTestCase):
    def test_live_contract_rejects_incomplete_forecast_edits_and_internal_totals(self):
        from jsonschema import Draft202012Validator
        from apps.core.factory_api.urls import contract
        paths = contract()['paths']
        station = paths['/api/v1/work/{work_id}/station-record']['post']['requestBody']['content']['application/json']['schema']
        valid = Draft202012Validator(station).is_valid
        base = dict(station='inputs', expected_revision=1, case_revision=1)
        change = dict(key='sale', why='Correction')
        self.assertFalse(valid(base))
        self.assertFalse(valid(dict(base, payload=dict(changes=[change]))))
        for fields in [dict(amount='1'), dict(expected_on='2026-01-01'), dict(amount='1', expected_on='2026-01-01')]:
            self.assertTrue(valid(dict(base, payload=dict(changes=[change | fields]))))
        upload = paths['/api/v1/finance/reports/{case_id}/month/{period}/inputs']['post']['requestBody']['content']
        sources = upload['multipart/form-data']['schema']['properties']['source']['enum']
        self.assertEqual(set(sources), set(report_inputs.SPECS) - {'posted'})

    def test_workbook_and_generated_checks_use_exact_amounts_before_display(self):
        from apps.finance.generation import Run
        from apps.finance.report_calculations import Calculation

        workbook = Calculation(None, '2026-01')
        generated = Run.__new__(Run)
        generated.result = {'checks': []}
        for amount, passed, shown in ((Decimal('10.004'), False, '0.004'), (Decimal('9.996'), False, '-0.004'),
                                      (Decimal('10.00'), True, '0.00'), (None, False, None)):
            for run, checks in ((workbook, workbook.checks), (generated, generated.result['checks'])):
                run.check('Control', amount, Decimal('10.00'), 'Review')
                self.assertEqual((checks[-1]['passed'], checks[-1]['difference']), (passed, shown))


class GenerationTests(TestCase):
    setUpTestData = classmethod(history.ReportFlowTests.setUpTestData.__func__)
    setUp = history.ReportFlowTests.setUp
    post = history.ReportFlowTests.post

    def url(self,kind,period='2026-01'):
        return self.base+'/month/'+period+'/generate/'+kind

    def supply(self,source,lines,period='2026-01',prior=0,expect=201):
        data = ','.join(report_inputs.columns(source))+'\n'+lines+'\n'
        response = self.client.post(self.base+'/month/'+period+'/inputs',dict(source=source,prior=str(prior),
            coverage='complete-for-listed-periods',file=SimpleUploadedFile('source.csv',data.encode())))
        self.assertEqual(response.status_code,expect,response.content[:350])
        if expect==201:
            return response.json()['id']

    def generate(self,kind,period='2026-01',prior=0):
        url = self.url(kind,period)
        response = self.client.get(url)
        self.assertEqual(response.status_code,200,response.content[:300])
        result = self.post(url,pin=response.json()['pin'],prior=str(prior))
        self.assertEqual(result.status_code,201,result.content[:400])
        return result.json()

    def review(self,row):
        url = self.base+'/edition/'+str(row['id'])
        self.assertFalse(row['pending'],[f for f in row['figures'] if f['gap']])
        self.assertFalse([c for c in row['checks'] if not c['passed']])
        submitted = self.post(url,action='submitted',pin=row['pin'],note='Synthetic records checked')
        self.assertEqual(submitted.status_code,200,submitted.content[:300])
        self.assertNotIn('approved',submitted.json()['allowed'])
        self.client.force_login(self.lead)
        detail = self.client.get(url).json()
        self.assertIn('approved',detail['allowed'],detail['checks'])
        reply = self.post(url,action='approved',pin=detail['pin'],note='Independent review')
        self.assertEqual(reply.json()['state'],'approved')
        export = self.client.get(url+'/file')
        self.assertEqual(export.status_code,200,export.content[:80])
        book = Book(export.content)
        self.assertIn('Finance review',book.paths)
        self.client.force_login(self.member)
        return book

    def operating(self):
        sales = self.supply('sales',with_zero_inventory('sales','2026-01-03,SALE1,Example,baas,verification,BaaS,10,100,'))
        self.supply('pay',with_zero_inventory('pay','2026-01-04,PAY,salary,@engineering,200'))
        self.supply('costs',with_zero_inventory('costs','2026-01-03,D1,501,baas_cost,BaaS,100\n2026-01-04,C1,502,rent,SaaS,50'))
        return sales

    def finances(self):
        self.operating()
        self.supply('split','2026-01-01,W1,@engineering,BaaS,3\n2026-01-01,W2,@engineering,SaaS,1')
        self.supply('position',with_zero_inventory('position','2026-01-01,A,opening,001,bank,0\n2026-01-31,B,closing,001,bank,650'))
        self.supply('cash','2026-01-10,none,,')
        self.supply('budget',with_zero_inventory('budget','\n'.join(f'2026-{n:02d}-01,T{n},baas,900' for n in range(1,13))))

    def bills(self,control='650'):
        self.supply('bills','2026-01-03,B,Example,I1,2026-01-13,invoice,1000,50')
        self.supply('settlements','2026-01-08,P,Example,I1,receipt,400\n2026-01-10,R,Example,I1,reversal,30\n'
                    '2026-01-13,C,Example,I1,credit,20\n2026-01-14,W,Example,I1,withholding,10\n2026-01-31,complete')
        return self.supply('control','2026-01-31,L,120,'+control)

    def cash_plan(self):
        self.supply('banks','2026-02-01,BANK,Current,150','2026-02')
        self.supply('plan','2026-02-01,E1,in,8,Expected application fees,,0,Example,I1\n'
                    '2026-02-20,E2,out,17,Salary,250,50,,\n'+'\n'.join(
            f'2026-{m:02d}-01,none,,,,,,' for m in range(3,7)),'2026-02')

    def test_payment_row_does_not_declare_the_settlement_population(self):
        from apps.finance.generation import Run
        self.supply('bills','2026-01-03,B,Example,I1,2026-01-13,invoice,1000,50')
        self.supply('control','2026-01-31,L,120,650')
        payment = '2026-01-08,P,Example,I1,receipt,400'
        prior = self.supply('settlements', payment)
        def calculate():
            return Run(self.case, '2026-01', 'receivables', self.member).calculate()
        partial = calculate()
        self.assertTrue(partial.missing['settlements'])
        self.assertIsNone(partial.result['debts'][0]['amount'])
        self.supply('settlements', payment+'\n2026-01-30,complete', prior=prior, expect=422)
        self.supply('settlements', payment+'\n2026-01-31,complete', prior=prior)
        complete = calculate()
        self.assertFalse(complete.missing['settlements'])
        self.assertEqual(complete.result['debts'][0]['amount'], '650.00')
        self.assertEqual(len(complete.rows['settlements']), 1)

    def test_excel_settlements_fit_the_full_population_plus_declaration(self):
        from apps.finance.report_layout import Layout
        book = Layout()
        book.row('Payments', 1, report_inputs.columns('settlements'), True)
        for i in range(10_000):
            book.row('Payments', i + 2, ['2026-01-08', f'P{i}', 'Example', 'I1', 'receipt', '0.01'])
        book.row('Payments', 10_002, ['2026-01-31', 'complete'])
        response = self.client.post(self.base + '/month/2026-01/inputs', dict(
            source='settlements', prior='0', coverage='complete-for-listed-periods',
            file=SimpleUploadedFile('payments.xlsx', book.render())))
        self.assertEqual(response.status_code, 201, response.content[:300])
        saved = report_inputs.current(self.case, '2026-01')['settlements']
        self.assertEqual(len(saved.records), 10_001)
        self.assertTrue(saved.records[-1]['population_complete'])

    def test_settlement_declaration_does_not_use_a_transaction_slot(self):
        from apps.finance.generation import Run
        self.supply('bills', '2026-01-03,B,Example,I1,2026-01-13,invoice,1000,50')
        self.supply('control', '2026-01-31,L,120,950')
        payments = '\n'.join(f'2026-01-08,P{i},Example,I1,receipt,0.01' for i in range(10_000))
        declaration = '2026-01-31,complete,,,,'
        prior = self.supply('settlements', payments + '\n' + declaration)
        extra = payments + '\n2026-01-08,extra,Example,I1,receipt,0.01'
        for suffix in ('', '\n' + declaration):
            self.supply('settlements', extra + suffix, prior=prior, expect=422)
        run = Run(self.case, '2026-01', 'receivables', self.member).calculate()
        self.assertEqual(len(run.rows['settlements']), 10_000)
        self.assertFalse(run.missing['settlements'])
        self.assertEqual(run.result['debts'][0]['amount'], '950.00')
        self.assertTrue(all(check['passed'] for check in run.result['checks']))

    def test_complete_is_a_payment_reference_when_payment_fields_are_present(self):
        from apps.finance.generation import Run
        self.supply('bills', '2026-01-03,B,Example,I1,2026-01-13,invoice,1000,50')
        self.supply('control', '2026-01-31,L,120,650')
        payment = '2026-01-31,Complete,Example,I1,receipt,400'
        prior = self.supply('settlements', payment)
        partial = Run(self.case, '2026-01', 'receivables', self.member).calculate()
        self.assertTrue(partial.missing['settlements'])
        self.supply('settlements', payment + '\n2026-01-31,complete', prior=prior)
        run = Run(self.case, '2026-01', 'receivables', self.member).calculate()
        self.assertEqual([row['reference'] for row in run.rows['settlements']], ['Complete'])
        self.assertEqual(run.result['debts'][0]['amount'], '650.00')

    def test_four_files_through_independent_approval(self):
        self.finances()
        self.bills()
        self.cash_plan()
        for kind,period,tab,cell,amount in [
                ('accounts','2026-01','Income statement','H27','0.65'),
                ('units','2026-01','Income stat','U14','650'),
                ('receivables','2026-01','SUMMARY','B168','650'),
                ('forecast','2026-02','Sheet1','F35','600')]:
            with self.subTest(kind=kind):
                result = self.generate(kind,period)
                self.assertEqual(self.generate(kind,period)['id'],result['id'])
                file = self.review(result)
                self.assertEqual(file.value(tab,cell),Decimal(amount))
                if kind=='accounts':
                    self.assertEqual(file.value(tab,'C9'),Decimal('10.8'))
                if kind=='units':
                    self.assertEqual(file.value(tab,'B7'),150)
                    self.assertEqual(file.value(tab,'L7'),50)
        self.assertEqual(ReportEdition.objects.count(),4)

    def test_missing_and_explicit_zero(self):
        self.assertEqual(len(self.client.get(self.url('accounts')).json()['inputs']),6)
        self.supply('sales','2026-01-03,ZERO,Example,baas,verification,BaaS,0,100,')
        row = self.generate('accounts')
        values = {f['key']:f['amount'] for f in row['figures']}
        self.assertEqual(values['note9'],'0.00')
        self.assertIsNone(values['note10'])
        self.assertIsNone(values['revenue'])
        self.assertIsNone(values['profit'])
        url = self.base+'/edition/'+str(row['id'])
        self.assertIn('Staff costs from HR',self.post(url+'/explain',question='What inputs are missing?').json()['answer'])
        self.post(url,action='submitted',note='Please check',pin=row['pin'])
        self.client.force_login(self.lead)
        self.assertNotIn('approved',self.client.get(url).json()['allowed'])

    def test_incomplete_position_units_and_cash_do_not_imply_zero(self):
        from apps.finance.generation import sum_known
        self.assertIsNone(sum_known([]))
        self.supply('position','2026-01-01,A,opening,Bank,bank,0\n2026-01-31,B,closing,Bank,bank,0')
        self.supply('sales','2026-01-01,none')
        self.supply('pay','2026-01-01,none')
        self.supply('costs','2026-01-02,Cost,Example,rent,BaaS,50')
        self.supply('cash','2026-01-02,Tax,tax_paid,0')
        accounts = self.generate('accounts')
        values = {f['key']:f['amount'] for f in accounts['figures']}
        self.assertEqual(values['revenue'],'0.00')
        self.assertEqual(values['cash23'],'0.00')
        self.assertEqual(values['cash48'],'0.00')
        for key in ('balance12','balance21','balance16','balance35','cash49','cash11','cash45','profit'):
            self.assertIsNone(values[key],key)
        self.assertFalse(next(c for c in accounts['checks'] if 'Opening assets' in c['label'])['passed'])
        units = {f['key']:f['amount'] for f in self.generate('units')['figures']}
        self.assertEqual(units['J4'],'0.00')
        self.assertIsNone(units['J11'])
        self.assertIsNone(units['X14'])

    def test_cumulative_profit_matches_the_after_tax_balance_sheet(self):
        self.finances()
        prior = ReportInput.objects.get(source='costs').pk
        self.supply('costs',with_zero_inventory('costs',
            '2026-01-03,Cost,Example,rent,BaaS,760\n2026-01-04,Tax,Example,tax,Company,5'),prior=prior)
        result = self.generate('accounts')
        values = {f['key']:f['amount'] for f in result['figures']}
        self.assertEqual(values['ytd_profit'],'40.00')
        self.assertEqual(values['ytd_after_tax'],'35.00')
        self.assertEqual(values['balance29'],values['ytd_after_tax'])

    def test_ytd_requires_each_classification_in_each_month(self):
        self.supply('sales','2026-01-01,A,Example,baas,verification,BaaS,1,20,\n'
                    '2026-02-01,B,Example,it,it,IT Services,1,50,','2026-02')
        result = self.generate('accounts','2026-02')
        values = {f['key']:f['amount'] for f in result['figures']}
        self.assertIsNone(values['ytd_note9'])
        self.assertIsNone(values['ytd_revenue'])
        self.assertEqual(values['note13'],'50.00')

    def test_member_cannot_generate_over_own_signed_draft(self):
        self.finances()
        row = self.generate('accounts')
        self.review(row)
        self.supply('cash', '2026-01-11,none,,', prior=ReportInput.objects.get(source='cash').pk)
        url = self.url('accounts')
        pin = self.client.get(url).json()['pin']
        self.assertEqual(self.post(url, pin=pin, prior=str(row['id'])).status_code, 403)
        self.assertEqual(ReportEdition.objects.get().pk, row['id'])
        self.client.force_login(self.lead)
        self.assertEqual(self.post(url, pin=pin, prior=str(row['id'])).status_code, 201)

    def test_stale_source_rework(self):
        self.bills('650.01')
        before = self.generate('receivables')
        self.assertEqual(before['checks'][0]['difference'],'0.01')
        plan = self.client.get(self.url('receivables')).json()
        url = self.base+'/edition/'+str(before['id'])
        self.post(url,action='submitted',pin=before['pin'],note='Check')
        prior = ReportInput.objects.get(source='control').pk
        self.supply('control','2026-01-31,L,120,650',prior=prior)
        self.assertGreaterEqual(self.post(self.url('receivables'),pin=plan['pin'],prior=str(before['id'])).status_code,400)
        self.client.force_login(self.lead)
        old = self.client.get(url).json()
        self.assertTrue(old['stale'])
        self.assertNotIn('approved',old['allowed'])
        self.post(url,action='returned',pin=old['pin'],note='Use the corrected ledger')
        self.client.force_login(self.member)
        fresh = self.generate('receivables',prior=before['id'])
        self.assertEqual(fresh['version'],2)
        self.review(fresh)

    def test_role_cutoff_duplicates_and_invalid_prices(self):
        self.supply('costs','2026-01-03,D1,501,baas_cost,BaaS,100\n2026-01-04,D1,502,rent,SaaS,50',expect=422)
        self.supply('sales','2026-01-03,X,C,baas,verification,BaaS,1,,',expect=422)
        self.supply('settlements','2026-02-03,P,Example,I1,receipt,400',expect=422)
        self.supply('banks','2026-01-01,P,Current,NaN',expect=422)
        self.client.force_login(self.ceo)
        self.assertEqual(self.client.get(self.url('accounts')).status_code,404)
        self.assertFalse(ReportInput.objects.exists())

    def test_split_missing_and_activity_binding(self):
        item = revenue.capture(self.member,self.case.pk,dict(day='2026-01-05',unit='BaaS',service='Verification',
            reference='ACT',customer='Example',quantity='150',rate='2.25',evidence='Sample'))
        self.supply('sales',with_zero_inventory('sales','2026-01-05,SA,Example,baas,verification,BaaS,,,ACT'))
        self.supply('pay','2026-01-04,PAY,salary,@engineering,200')
        before = self.client.get(self.url('units')).json()
        self.assertEqual(next(s for s in before['inputs'] if s['source']=='split')['status'],'missing')
        self.assertTrue(any('activity' in c['action'] for c in before['checks']))
        revenue.decide(self.lead,self.case.pk,item['id'],dict(accept=True,reason='Verified'))
        row = self.generate('accounts')
        self.assertEqual(next(f['amount'] for f in row['figures'] if f['key']=='revenue'),'337.50')
        self.assertEqual(row['activity'],'337.50')

    def test_april_company_and_unit_reports_from_four_months_of_transactions(self):
        def supply(name,lines):
            raw = '\n'.join(lines)
            self.supply(name,raw if name=='cash' else with_zero_inventory(name,raw),'2026-04')
        supply('sales',[f'2026-0{i}-04,Sale{i},Example,baas,verification,BaaS,{i},100,' for i in range(1,5)])
        supply('costs',[f'2026-0{i}-04,Rent{i},R101,rent,IT Services,20' for i in range(1,5)])
        supply('pay',[f'2026-0{i}-04,Payroll{i},salary,SaaS,30' for i in range(1,5)])
        supply('position',['2026-01-01,OP,opening,Current,bank,500','2026-01-01,C,opening,Capital,capital,500',
                           '2026-04-30,CL,closing,Current,bank,1300','2026-04-30,CE,closing,Capital,capital,500'])
        supply('cash',['2026-04-01,none,,'])
        supply('budget',[f'2026-{m:02d}-01,Plan{m},baas,200' for m in range(1,13)])
        accounts = self.review(self.generate('accounts','2026-04'))
        units = self.review(self.generate('units','2026-04'))
        self.assertEqual(accounts.value('Income statement','H27'),Decimal('0.35'))
        self.assertEqual(accounts.value('Income statement','E27'),Decimal('0.8'))
        self.assertEqual(accounts.value('INCOME LINE','AQ3'),400)
        self.assertEqual(units.value('Income stat','X14'),350)
        self.assertEqual(units.value('Income stat','Y14'),800)

    def test_partial_invoice_timing_and_approved_debt_revision(self):
        self.bills()
        self.cash_plan()
        wait = self.client.get(self.url('forecast','2026-02')).json()
        self.assertEqual(wait['inputs'][1]['status'],'incomplete')
        self.review(self.generate('receivables'))
        plan = self.generate('forecast','2026-02')
        self.assertFalse(plan['stale'])
        self.supply('settlements','2026-01-08,P,Example,I1,receipt,350',prior=ReportInput.objects.get(source='settlements').pk)
        changed = self.client.get(self.base+'/edition/'+str(plan['id'])).json()
        self.assertTrue(changed['stale'])
        self.assertNotIn('submitted',changed['allowed'])

    def test_chidi_before_generation(self):
        from apps.agents import assistant
        from apps.agents.assistant_models import AssistantConversation
        from uuid import uuid4
        conversation = AssistantConversation.objects.create(case=self.case,actor=self.member,persona='chidi')
        turn = assistant.reserve(self.member,conversation.pk,uuid4(),'What inputs are missing for 2026-01 management accounts?')
        self.assertIn('Staff costs from HR',turn.answer)
        self.assertEqual(turn.sources,assistant.turn_context(turn)[0])
        self.operating()
        self.assertNotEqual(turn.sources,assistant.turn_context(turn)[0])

    def test_chidi_understands_a_named_forecast_month_before_intake(self):
        from apps.agents import assistant
        from apps.agents.assistant_models import AssistantConversation
        from uuid import uuid4
        self.cash_plan()
        self.generate('forecast','2026-02')
        conversation = AssistantConversation.objects.create(case=self.case,actor=self.member,persona='chidi')
        turn = assistant.reserve(self.member,conversation.pk,uuid4(),'What inputs are missing for the September 2026 cash forecast?')
        self.assertIn('2026-09',turn.answer)
        self.assertIn('Available opening cash',turn.answer)
        self.assertIn('Expected receipts and spending',turn.answer)

    def test_signed_net_baas_reduces_cash_once_across_the_year_boundary(self):
        self.supply('banks','2026-09-01,B,Current,500','2026-09')
        for row in ['in,8,Invoice,-10,0','out,17,Payroll,-10,0','in,3,Net,-100,-20']:
            self.supply('plan','2026-10-01,X,'+row+',,','2026-09',expect=422)
        plan = ('2026-09-01,none\n2026-10-01,Net,in,3,Net BaaS,-100,20,,\n2026-10-01,Z,out,17,Payroll,0,0,,\n'
                '2026-11-01,none\n2026-12-01,none\n2027-01-01,none')
        self.supply('plan',plan,'2026-09')
        row = self.generate('forecast','2026-09')
        self.assertIn('net BaaS',next(f for f in row['figures'] if f['key']=='C3')['trace'][-1])
        book = self.review(row)
        self.assertEqual(book.value('Sheet1','C3'),-80)
        self.assertEqual(book.value('Sheet1','C15'),-80)
        self.assertEqual(book.value('Sheet1','C33'),0)
        self.assertEqual(book.value('Sheet1','F35'),420)
        self.supply('plan',plan.replace('-100,20','-100,105'),'2026-09',prior=ReportInput.objects.get(source='plan').pk)
        result = self.client.get(self.url('forecast','2026-09')).json()
        self.assertEqual(result['inputs'][1]['status'],'incomplete')

    def test_checked_daily_sales_only_after_approval_and_only_until_changed(self):
        self.finances()
        draft = self.generate('accounts')
        def tracker():
            return revenue.tracker(self.ceo,self.case.pk,'2026-01-03')['approved_sales']
        self.assertIsNone(tracker())
        self.review(draft)
        self.assertEqual(tracker()['amount'],'1000.00')
        self.assertEqual(tracker()['units'],[{'name':'BaaS','amount':'1000.00'}])
        self.supply('sales','2026-01-03,SALE1,Example,baas,verification,BaaS,12,100,',
                    prior=ReportInput.objects.get(source='sales').pk)
        self.assertIsNone(tracker())

    def test_generated_sales_respond_to_price_changes_and_prior_draft_stales(self):
        self.finances()
        first = self.generate('accounts')
        self.supply('sales',with_zero_inventory('sales','2026-01-03,SALE1,Example,baas,verification,BaaS,10,110,'),
                    prior=ReportInput.objects.get(source='sales').pk)
        self.assertTrue(self.client.get(self.base+'/edition/'+str(first['id'])).json()['stale'])
        second = self.generate('accounts',prior=first['id'])
        self.assertEqual(next(f['amount'] for f in second['figures'] if f['key']=='profit'),'750.00')
        self.assertFalse(next(c for c in second['checks'] if 'closing assets' in c['label'].lower())['passed'])
        self.assertEqual(self.generate('units')['figures'][0]['amount'],'1100.00')

    def test_xlsx_input_and_blank_month_in_forecast(self):
        from apps.finance.report_layout import Layout
        file = Layout()
        file.row('Bank',1,report_inputs.columns('banks'),True)
        file.row('Bank',2,['2026-09-01','ref','Example',100])
        response = self.client.post(self.base+'/month/2026-09/inputs',dict(source='banks',prior='0',
            coverage='complete-for-listed-periods',file=SimpleUploadedFile('source.xlsx',file.render())))
        self.assertEqual(response.status_code,201,response.content[:200])
        self.supply('plan','2026-09-02,X,in,3,Receipts,200,20,,\n2026-09-02,Z,out,17,Payroll,0,0,,\n2026-11-03,none','2026-09')
        result = self.generate('forecast','2026-09')
        figures = {f['key']:f['amount'] for f in result['figures']}
        self.assertEqual(figures['B35'],'280.00')
        self.assertIsNone(figures['C35'])
        self.assertIsNone(figures['D34'])
        self.assertIsNone(figures['F35'])


class NativeReceivableTests(TestCase):
    def test_issued_invoice_and_cash_are_scoped_and_cut_off(self):
        from apps.finance.report_invoices import compiled
        from apps.finance.report_calculations import period_start,period_after
        from .settlement_helpers import fixture,draft,receipt,assign,allocate
        from .obligation_helpers import issue_identified as issue
        a,c,coverage,preparation,evidence = fixture()
        issued = issue(a,c,draft(a,c,preparation),evidence)
        day = issued.created_at.astimezone(revenue.ZONE).date().isoformat()
        invoice = issued.invoice
        selected = [dict(reference='T',customer=coverage.customer,invoice=invoice.reference,date=day,type='factory')]
        bills,events,gaps = compiled(c,day[:7],selected)
        self.assertFalse(gaps)
        self.assertEqual(Decimal(bills[0]['amount']),invoice.amount)
        self.assertFalse(events)
        cash,lot = receipt(a,c)
        assign(a,c,cash,coverage,evidence)
        allocate(a,c,lot,issued,'10',evidence)
        self.assertEqual(compiled(c,day[:7],selected)[1][0]['amount'],'10.00')
        earlier = period_after(period_start(day[:7]),-1)
        self.assertTrue(compiled(c,earlier,selected)[2])
        self.assertTrue(compiled(c,day[:7],[dict(selected[0],customer='Different')])[2])
