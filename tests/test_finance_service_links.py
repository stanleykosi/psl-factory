"""Synthetic service-to-ledger evidence through the Finance report API."""
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.finance import report_inputs, revenue
from apps.finance.report_layout import Layout
from apps.finance.report_models import ReportInput
from . import test_finance_generation as generation


class ServiceLinkTests(TestCase):
    setUpTestData = classmethod(generation.GenerationTests.setUpTestData.__func__)
    setUp = generation.GenerationTests.setUp
    post = generation.GenerationTests.post
    url = generation.GenerationTests.url
    supply = generation.GenerationTests.supply
    generate = generation.GenerationTests.generate
    review = generation.GenerationTests.review
    finances = generation.GenerationTests.finances
    operating = generation.GenerationTests.operating

    def activity(self, team='BaaS', service='Verification', price='100', accepted=True):
        item = revenue.capture(self.member,self.case.pk,dict(day='2026-01-03',unit=team,
            service=service,reference='act',customer='Example',quantity='10',rate=price,evidence='Test price list'))
        if accepted is not None:
            revenue.decide(self.lead,self.case.pk,item['id'],dict(accept=accepted,reason='Test decision'))
        return item

    def sales(self, lines):
        version = report_inputs.current(self.case,'2026-01').get('sales')
        return self.supply('sales',lines,prior=version.pk if version else 0)

    def gaps(self, kind='accounts'):
        data = self.client.get(self.url(kind)).json()
        return ' '.join(next(x for x in data['inputs'] if x['source']=='sales')['gaps'])

    def test_later_period_waits_for_its_linked_fee_only(self):
        from django.utils import timezone
        from apps.finance.report_models import ReportPreparation
        from apps.finance import generation as engine
        line = '2026-01-03,ROW,Example,baas,verification,BaaS,,,act,'
        self.supply('sales',line+'\n2026-02-01,none',period='2026-02')
        old = self.supply('sales',line,period='2026-03')
        self.supply('sales',line.replace('act,','other,'),period='2026-03',prior=old)
        before = engine.sources(self.case,'2026-03','accounts')[3]
        jobs = [ReportPreparation.objects.create(case=self.case,actor=self.member,
                    period=period,kind=kind,state='waiting',available=timezone.now())
                for period in ('2026-02','2026-03') for kind in ('accounts','units')]
        item = self.activity(accepted=None)
        for job in jobs:
            job.refresh_from_db()
        self.assertEqual([j.state for j in jobs],['queued','queued','waiting','waiting'])
        ReportPreparation.objects.filter(pk__in=[j.pk for j in jobs]).update(state='waiting')
        revenue.decide(self.lead,self.case.pk,item['id'],dict(accept=True,reason='Price and quantity verified'))
        for job in jobs:
            job.refresh_from_db()
        self.assertEqual([j.state for j in jobs],['queued','queued','waiting','waiting'])
        self.assertEqual(before,engine.sources(self.case,'2026-03','accounts')[3])

    def test_no_implied_reporting_unit_and_explicit_assignment_survives_export(self):
        self.finances()
        self.activity('Security & Control','Assessment')
        line = '2026-01-03,SALE,Example,it,security,IT Services,,,act'
        self.sales(generation.with_zero_inventory('sales',line))
        for kind in ['accounts','units']:
            self.assertIn('classification_ref',self.gaps(kind))
        held = self.generate('accounts')
        self.assertIsNone(next(x['amount'] for x in held['figures'] if x['key']=='revenue'))
        url = self.base+'/edition/'+str(held['id'])
        self.assertIn('classification_ref',self.post(url+'/explain',question='What is missing?').json()['answer'])
        # Replacing sales replaces the inactive classifications as well.
        self.sales(generation.with_zero_inventory('sales',line+',TEST-MAP-17'))
        self.assertTrue(self.client.get(url).json()['stale'])
        for kind,key in [('accounts','revenue'),('units','J4')]:
            draft = self.generate(kind,prior=held['id'] if kind=='accounts' else 0)
            figure = next(f for f in draft['figures'] if f['key']==key)
            self.assertEqual(figure['amount'],'1000.00')
            self.assertIn('TEST-MAP-17',' '.join(figure['trace']))
            book = self.review(draft)
            self.assertEqual(book.value('Service checks','C2'),'Security & Control')
            self.assertEqual(book.value('Service checks','I2'),'IT Services')
            self.assertEqual(book.value('Service checks','K2'),'TEST-MAP-17')
            self.assertEqual(book.value('Source sales','J3'),'TEST-MAP-17')
            self.assertFalse({'Source pay','Source costs','Source split','Sheet2'}.intersection(book.paths))
        tracker = revenue.tracker(self.ceo,self.case.pk,'2026-01-03')
        self.assertEqual(tracker['approved_sales']['units'],[dict(name='IT Services',amount='1000.00')])
        self.assertEqual(tracker['entries'][0]['unit'],'Security & Control')
        self.assertEqual(tracker['accepted'],'1000.00')
        self.assertEqual(ReportInput.objects.filter(source='sales').count(),3)

    def test_wrong_product_duplicate_customer_date_and_missing_reference(self):
        self.activity()
        self.assertIn('ACT',self.gaps())
        valid = '2026-01-03,SALE,Example,baas,verification,BaaS,,,act'
        for lines,expected in [
            (valid.replace('verification','lending')+',MAP-1','verification'),
            (valid.replace('Example','Other'),'customer or date'),
            (valid.replace('01-03','01-04'),'customer or date'),
            (valid.replace('act','unknown'),'No matching activity'),
            (valid.replace('BaaS','Bank'),'classification_ref'),
            (valid+'\n'+valid.replace('SALE','SALE2').replace('act','ACT'),'already counted'),
        ]:
            with self.subTest(lines=lines):
                self.sales(lines)
                self.assertIn(expected,self.gaps())
        self.sales(valid)
        self.assertEqual(self.gaps(),'')

    def test_unpriced_and_unreviewed_fees_never_become_zero(self):
        self.activity(price=None,accepted=None)
        self.sales('2026-01-03,SALE,Example,baas,verification,BaaS,,,act')
        self.assertIn('no price',self.gaps())
        self.assertIsNone(next(f['amount'] for f in self.generate('accounts')['figures'] if f['key']=='revenue'))

    def test_checked_fee_does_not_certify_other_sales_or_reuse_replaced_zeros(self):
        self.finances()
        self.activity()
        self.sales('2026-01-03,SALE,Example,baas,verification,BaaS,,,act')
        figures = {f['key']:f['amount'] for f in self.generate('accounts')['figures']}
        self.assertEqual(figures['note9'],'1000.00')
        self.assertIsNone(figures['note10'])
        self.assertIsNone(figures['revenue'])

    def test_pending_returned_and_price_override(self):
        item = self.activity(accepted=None)
        self.supply('sales','2026-01-03,SALE,Example,baas,verification,BaaS,10,200,act',expect=422)
        self.sales('2026-01-03,SALE,Example,baas,verification,BaaS,,,act')
        self.assertIn('Finance Lead to review the fee',self.gaps())
        revenue.decide(self.lead,self.case.pk,item['id'],dict(accept=False,reason='Check price'))
        self.assertIn('returned',self.gaps())

    def test_original_csv_and_workbook_sales_headers_remain_valid(self):
        headings = report_inputs.columns('sales')[:-1]
        row = ['2026-01-03','SALE','Example','baas','verification','BaaS','10','100','']
        csv = (','.join(headings)+'\n'+','.join(row)).encode()
        layout = Layout()
        layout.row('Sales',1,headings)
        layout.row('Sales',2,row)
        for name,raw in [('sales.csv',csv),('sales.xlsx',layout.render())]:
            with self.subTest(name=name):
                parsed = report_inputs.parse('sales','2026-01',SimpleUploadedFile(name,raw),raw)
                self.assertEqual(parsed[0]['classification_ref'],'')
                self.assertEqual(parsed[0]['rate'],'100')
