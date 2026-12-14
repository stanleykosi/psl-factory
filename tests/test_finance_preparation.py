from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from apps.core.models import Audit
from apps.finance import preparation
from apps.finance.report_models import ReportEdition, ReportPreparation
from . import test_finance_generation as fixtures


class PreparationTests(TestCase):
    data = fixtures.GenerationTests
    setUpTestData = classmethod(data.setUpTestData.__func__)
    setUp = data.setUp
    supply = data.supply
    operating = data.operating
    finances = data.finances
    bills = data.bills
    cash_plan = data.cash_plan
    post = data.post
    review = data.review

    def endpoint(self,kind):
        month = '2026-02' if kind=='forecast' else '2026-01'
        return self.base+'/month/'+month+'/coordinate/'+kind

    def start(self,kind):
        response = self.post(self.endpoint(kind))
        self.assertEqual(response.status_code,200,response.content[:300])
        return response.json()

    def view(self,kind):
        return self.client.get(self.endpoint(kind)).json()

    @patch.dict('os.environ',{'PSL_OPENROUTER_COORDINATION':'0'})
    def test_start_before_inputs_then_automatic_preparation_and_review(self):
        for kind in ('accounts','units','receivables','forecast'):
            self.assertEqual(self.view(kind)['state'],'idle')
            first = self.start(kind)
            self.assertEqual(self.start(kind),first)
            self.assertTrue(preparation.process())
            self.assertEqual(self.view(kind)['state'],'waiting')
            self.assertTrue(self.view(kind)['priority'])
        self.assertFalse(ReportEdition.objects.exists())
        summary = self.client.get(self.base+'/month/2026-01').json()['preparations']
        self.assertEqual([(job['kind'],job['state']) for job in summary],
            [('accounts','waiting'),('receivables','waiting'),('units','waiting')])
        self.assertEqual(set(summary[0]),{'kind','state','revision'})
        self.finances()
        self.bills()
        self.cash_plan()
        for _ in range(4):
            self.assertTrue(preparation.process())
        self.assertFalse(preparation.process())
        self.assertEqual(self.view('forecast')['state'],'waiting')
        for kind in ('accounts','units','receivables','forecast'):
            if kind=='forecast':
                self.assertTrue(preparation.process())
            status = self.view(kind)
            self.assertEqual(status['state'],'draft',status)
            row = self.client.get(self.base+'/edition/'+str(status['edition'])).json()
            self.assertNotIn('preparation_steps',row)
            self.review(row)
            self.assertEqual(self.view(kind)['state'],'approved')
            self.assertEqual(self.start(kind)['edition'],row['id'])
        self.assertEqual(ReportEdition.objects.count(),4)
        self.assertEqual(self.client.get(self.base+'/month/2026-01').json()['preparations'],[])
        self.assertEqual(Audit.objects.filter(action='finance.report_exported').count(),4)
        self.assertEqual(Audit.objects.filter(action='finance.report_published').count(),4)

    @patch.dict('os.environ',{'PSL_OPENROUTER_COORDINATION':'0'})
    def test_scoped_lead_can_approve_own_sources_and_version_after_submission(self):
        from apps.finance.report_models import ReportAction
        self.client.force_login(self.lead)
        self.bills()
        self.start('receivables')
        self.assertTrue(preparation.process())
        url = self.base+'/edition/'+str(self.view('receivables')['edition'])
        pin = self.client.get(url).json()['pin']
        self.assertEqual(self.post(url,action='approved',note='Skip submission',pin=pin).status_code,403)
        self.assertIn('approved',self.post(url,action='submitted',note='Checked receipts',pin=pin).json()['allowed'])
        self.client.force_login(self.member)
        self.assertEqual(self.post(url,action='approved',note='Member',pin=pin).status_code,403)
        self.client.force_login(self.lead)
        self.assertEqual(self.post(url,action='approved',note='Ledger reconciled',pin=pin).json()['state'],'approved')
        audit = ReportAction.objects.get(action='approved',actor=self.lead).payload
        self.assertTrue(audit['prepared_by_approver'])
        self.assertTrue(audit['inputs_by_approver'])
        self.assertEqual(self.post(url,action='approved',note='Again',pin=pin).status_code,403)

    def test_lead_reviews_own_service_record_with_pricing(self):
        self.client.force_login(self.lead)
        url = self.base+'/activity'
        entry = dict(day='2026-01-09',unit='BaaS',service='Verification',customer='Sample',
                     reference='rate',evidence='Example rate sheet',quantity='12',rate='2.50')
        for ref,price,expected in [('priced','2.50',200),('unpriced',None,422)]:
            saved = self.post(url,**dict(entry,reference=ref,rate=price)).json()
            self.assertTrue(saved['can_review'])
            response = self.post(url+'/'+str(saved['id']),accept=True,reason='Reviewed fees')
            self.assertEqual(response.status_code,expected,response.content[:200])
        self.assertTrue(Audit.objects.get(action='finance.activity_reviewed').data['prepared_by_reviewer'])

    def test_publication_must_read_back_before_approval(self):
        self.bills()
        self.start('receivables')
        with patch.dict('os.environ',{'PSL_OPENROUTER_COORDINATION':'0'}):
            preparation.process()
        url = self.base+'/edition/'+str(self.view('receivables')['edition'])
        inbox = '/api/v1/finance/reports/inbox'
        self.assertEqual(self.client.get(inbox).json()['items'][0]['state'],'draft')
        self.post(url,action='submitted',note='Check this',pin=self.client.get(url).json()['pin'])
        self.assertEqual(self.client.get(inbox).json()['items'],[])
        self.client.force_login(self.cto)
        self.assertEqual(self.client.get(inbox).json()['items'],[])
        self.client.force_login(self.lead)
        waiting = self.client.get(inbox).json()['items']
        self.assertEqual([(i['title'],i['state']) for i in waiting],[('Receivables','submitted')])
        pin = self.client.get(url).json()['pin']
        with patch('apps.finance.report_export.verified_copy',side_effect=OSError()):
            self.assertEqual(self.post(url,action='approved',note='Approved',pin=pin).status_code,422)
        self.assertEqual(self.client.get(url).json()['state'],'submitted')
        self.assertFalse(Audit.objects.filter(action='finance.report_published').exists())
        self.assertEqual(self.post(url,action='approved',note='Approved',pin=pin).json()['state'],'approved')
        self.assertEqual(self.client.get(inbox).json()['items'],[])
        self.assertEqual(self.client.get(url+'/file').content,self.client.get(url+'/file').content)

    def test_ownership_recheck_and_recovery(self):
        self.start('accounts')
        self.client.force_login(self.cto)
        self.assertEqual(self.client.get(self.endpoint('accounts')).status_code,404)
        self.assertEqual(self.post(self.endpoint('accounts')).status_code,404)
        self.client.force_login(self.member)
        job,_ = preparation.claim()
        self.assertFalse(preparation.process())
        ReportPreparation.objects.filter(pk=job.pk).update(available=timezone.now()-timedelta(minutes=1))
        self.assertTrue(preparation.process())
        self.assertEqual(self.view('accounts')['state'],'waiting')
        self.assertTrue(Audit.objects.filter(action='finance.preparation_started',data__recovered=True).exists())

    @patch.dict('os.environ',{'PSL_OPENROUTER_COORDINATION':'1','OPENROUTER_MODEL':'synthetic','OPENROUTER_API_KEY':'test'})
    @patch('adapters.openrouter.completion')
    def test_expired_paid_request_never_becomes_a_local_draft_or_repeats(self, model):
        self.bills()
        self.start('receivables')
        job, _ = preparation.claim()
        ReportPreparation.objects.filter(pk=job.pk).update(available=timezone.now()-timedelta(minutes=1))
        self.assertTrue(preparation.process())
        model.assert_not_called()
        status = self.view('receivables')
        self.assertEqual(status['state'], 'failed')
        self.assertIn('expired', status['message'])
        self.assertFalse(ReportEdition.objects.exists())
        self.assertFalse(preparation.process())
        self.assertEqual(self.start('receivables')['state'], 'queued')
        model.side_effect = [
            ({'order':['A05','A03']},'same-receipt','synthetic'),
            ({'keys':['bills','settlements','control']},'same-receipt','synthetic')]
        self.assertTrue(preparation.process())
        self.assertEqual(self.view('receivables')['state'], 'failed')
        self.assertFalse(ReportEdition.objects.exists())

    @patch.dict('os.environ',{'PSL_OPENROUTER_COORDINATION':'1','OPENROUTER_MODEL':'synthetic','OPENROUTER_API_KEY':'test'})
    @patch('adapters.openrouter.completion')
    def test_coordinator_and_two_bound_tools(self,model):
        self.bills()
        self.start('receivables')
        model.side_effect = [
            ({'order':['A05','A03']},'r1','synthetic'),
            ({'keys':['bills','settlements','control']},'r2','synthetic'),
            ({'keys':[]},'r3','synthetic')]
        self.assertTrue(preparation.process())
        result = Audit.objects.get(action='finance.preparation_checked').data
        self.assertEqual(result['route']['source'],'openrouter')
        self.assertEqual(len(result['tools']),2)
        self.assertNotIn('Example',str(model.call_args_list))
        self.assertNotIn('650',str(model.call_args_list))
        self.assertEqual(self.view('receivables')['state'],'draft')
        url = self.base+'/edition/'+str(self.view('receivables')['edition'])
        steps = self.client.get(url).json()['preparation_steps']
        self.assertEqual([step['step'] for step in steps],['calculation','evidence'])
        self.assertEqual(steps[0]['records'][0],'Customer invoices and opening debts')
        self.assertEqual(steps[1]['records'],[])
        self.assertNotIn('r1',str(steps))
        self.assertEqual(model.call_count,3)
        self.assertEqual(self.start('receivables')['state'],'draft')
        self.assertFalse(preparation.process())

    @patch.dict('os.environ',{'PSL_OPENROUTER_COORDINATION':'1','OPENROUTER_MODEL':'synthetic','OPENROUTER_API_KEY':'test'})
    @patch('adapters.openrouter.completion',return_value=({'order':['approve']},'id','synthetic'))
    def test_invented_decision_cannot_approve_or_change_the_difference(self,model):
        self.bills('651')
        self.start('receivables')
        self.assertTrue(preparation.process())
        event = Audit.objects.get(action='finance.preparation_checked')
        self.assertEqual(event.data['route']['source'],'local_after_unverified_reply')
        self.assertGreater(event.data['differences'],0)
        self.assertEqual(event.data['route']['failed_role'],'O01')
        self.assertEqual(self.view('receivables')['state'],'failed')
        self.assertFalse(ReportEdition.objects.exists())
