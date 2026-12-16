"""Recipient acknowledgement is native receipt truth, not work or message state."""
from tests import current_factory_checks as factory_api
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import TestCase
from apps.core.models import Audit
from apps.identity.models import Grant
from apps.finance import payroll as native
from apps.finance.payroll_models import PayrollReportReceipt
from apps.policy.payroll_validators import REPORT
from apps.workflows import factory_payroll as payroll
from apps.workflows.factory_payroll_views import presentation
from tests import test_factory_payroll as baseline
from tests.payroll_helpers import approve,policy
from tests.helpers import rev


class PayrollReceiptConsoleTests(TestCase):
    rowsets=baseline.FactoryPayrollTests.rowsets

    @classmethod
    def setUpTestData(cls):
        baseline.FactoryPayrollTests.setUpTestData.__func__(cls)
        f=cls.f;actor=f['preparer'];case=f['case']
        cls.other=get_user_model().objects.create_user(username='payroll-second-recipient',password='test-only')
        for action in ['case.read','payroll.read','payroll.report.read','payroll.report.receive','factory.read']:
            Grant.objects.create(case=case,user=cls.other,action=action)
        policy(f,REPORT,{**f['config']['report'],'recipient_ids':[f['manager'].pk,cls.other.pk]})
        inputs={'input_ids':[i.pk for i in f['inputs']],'hr_snapshot_id':f['hr'].pk}
        cls.work=payroll.start(actor,case.pk,'RECEIPT-UX',f['request'].pk,inputs,'Synthetic receipt acknowledgement',rev(case))
        for i in f['inputs']:approve(f,i)
        r=native.combine(actor,case.pk,f['request'].pk,inputs['input_ids'],payroll.key(cls.work,'combine'),rev(case));approve(f,r)
        r=native.match(actor,case.pk,r.pk,f['hr'].pk,payroll.key(cls.work,'match'),rev(case));approve(f,r)
        r=native.aggregate(actor,case.pk,r.pk,payroll.key(cls.work,'aggregate'),rev(case));approve(f,r)
        cls.publication=payroll.human_action(actor,cls.work.pk,cls.work.revision,rev(case),'publish',{})

    def setUp(self):
        self.client.force_login(self.f['manager'])
        self.url = f'work/{self.work.pk}'

    def receive(self, publication_id=None, status=200):
        return factory_api.send(self, self.url + '/aggregate-receipt', {
            'publication_id': self.publication.pk if publication_id is None else publication_id,
        }, status=status)

    def acknowledge(self):
        saved = self.receive()
        receipt = PayrollReportReceipt.objects.get(publication=self.publication, actor=self.f['manager'])
        self.assertEqual(saved, {'publication_id': self.publication.pk, 'receipt_id': receipt.pk})
        return receipt

    def assert_recorded(self, response, receipt):
        self.assertEqual(response['aggregate']['report_id'], receipt.publication_id)
        self.assertEqual(response['aggregate']['receipt_id'], receipt.pk)
        self.assertEqual(response['status_label'], 'Receipt acknowledged')
        self.assertEqual(response['actions'], [])
        self.assertIsNone(response['case_revision'])
        row = presentation(receipt.actor, self.work)
        self.assertEqual(row['payroll']['receipt'].created_at, receipt.created_at)
        self.assertFalse(row['needs_me'])
        for private in ['E001', 'E002', 'employee_id', 'BASIC']:
            self.assertNotIn(private, str(response))

    def test_first_receipt_and_fresh_post_replay_return_original_identity_without_duplicate(self):
        self.assertEqual(connection.vendor,'postgresql')
        before = self.rowsets()
        response = factory_api.read(self, self.url)
        self.assertIsNone(response['aggregate']['receipt_id'])
        self.assertEqual(response['state'], 'waiting')
        self.assertTrue(presentation(self.f['manager'], self.work)['needs_me'])
        self.assertEqual(self.rowsets(),before)
        receipt=self.acknowledge();before=self.rowsets()
        self.assert_recorded(factory_api.read(self, self.url), receipt)
        self.assertEqual(self.rowsets(),before)
        self.assertEqual(self.receive(), {'publication_id': receipt.publication_id, 'receipt_id': receipt.pk})
        self.assert_recorded(factory_api.read(self, self.url), receipt)
        original=payroll.human_action(self.f['manager'],self.work.pk,self.work.revision,rev(self.f['case']),'receive',{'publication_id':self.publication.pk})
        self.assertEqual((original.pk,original.created_at),(receipt.pk,receipt.created_at))
        self.assertEqual(PayrollReportReceipt.objects.count(),1)
        self.assertEqual(Audit.objects.filter(action='payroll.report_receipt').count(),1)
        self.assertEqual(self.rowsets(),before)
        self.assertNotEqual(self.work.status,'verified')

    def test_stale_duplicate_post_preserves_receipt_and_native_revision_guard(self):
        original_revision = rev(self.f['case'])
        receipt = self.acknowledge()
        before = self.rowsets()
        # The recipient API never exposes a case revision. An old native command must still fail.
        with self.assertRaisesMessage(ValidationError, 'Stale revision'):
            payroll.human_action(self.f['manager'], self.work.pk, self.work.revision,
                                 original_revision, 'receive', {'publication_id': self.publication.pk})
        self.assert_recorded(factory_api.read(self, self.url), receipt)
        self.assertEqual(self.rowsets(),before)

    def test_receipt_is_personal_not_another_recipients_acknowledgement(self):
        first=self.acknowledge();self.client.force_login(self.other);before=self.rowsets()
        response = factory_api.read(self, self.url)
        self.assertIsNone(response['aggregate']['receipt_id'])
        self.assertEqual(response['state'], 'waiting')
        self.assertTrue(presentation(self.other, self.work)['needs_me'])
        self.assertEqual(self.rowsets(),before)
        saved = self.receive()
        response = factory_api.read(self, self.url)
        second=PayrollReportReceipt.objects.get(publication=self.publication,actor=self.other)
        self.assertNotEqual(first.pk,second.pk);self.assert_recorded(response,second)
        self.assertEqual(PayrollReportReceipt.objects.count(),2)
        self.assertEqual(saved['receipt_id'], second.pk)
        self.assertNotEqual(response['aggregate']['receipt_id'], first.pk)

    def counts_without_report(self):
        # The manager still holds payroll.read for progress counts.
        response = factory_api.read(self, self.url)
        self.assertEqual(response['status_label'], 'Totals only')
        for key in ('receipt_id', 'report_id', 'by_bu', 'employee_id', 'E001', 'E002', 'BASIC'):
            self.assertNotIn(key, str(response))
        self.assertIsNone(response['aggregate'])
        self.assertIsNone(response['output_url'])

    def test_revoked_report_read_hides_existing_receipt_and_blocks_replay(self):
        receipt=self.acknowledge()
        Grant.objects.filter(case=self.f['case'],user=self.f['manager'],action='payroll.report.read').update(active=False)
        before=self.rowsets()
        self.counts_without_report()
        denied = self.receive(status=403)
        self.assertNotIn('receipt_id', denied)
        self.assertNotIn('aggregate', denied)
        self.assertEqual(PayrollReportReceipt.objects.get(pk=receipt.pk).created_at, receipt.created_at)
        self.assertEqual(self.rowsets(),before)

    def test_revoked_source_review_hides_receipt_without_erasing_it(self):
        receipt=self.acknowledge();approve(self.f,payroll.run(self.work,'aggregate'),'revoke-receipt-report','revoke')
        before=self.rowsets()
        self.counts_without_report()
        denied = self.receive(status=422)
        self.assertNotIn('receipt_id', denied)
        self.assertNotIn('aggregate', denied)
        self.assertEqual(self.rowsets(),before)
        self.assertEqual(PayrollReportReceipt.objects.get(pk=receipt.pk).created_at,receipt.created_at)

    def test_wrong_publication_and_revoked_receive_never_claim_receipt(self):
        before = self.rowsets()
        denied = self.receive(self.publication.pk + 99999, status=422)
        self.assertIn('Select this work exact aggregate publication', denied['message'])
        self.assertNotIn('receipt_id', denied)
        self.assertIsNone(factory_api.read(self, self.url)['aggregate']['receipt_id'])
        self.assertEqual(self.rowsets(),before)
        Grant.objects.filter(case=self.f['case'],user=self.f['manager'],action='payroll.report.receive').update(active=False)
        before = self.rowsets()
        self.receive(status=403)
        with self.assertRaises(PermissionDenied):
            payroll.human_action(self.f['manager'],self.work.pk,self.work.revision,rev(self.f['case']),'receive',{'publication_id':self.publication.pk})
        self.assertFalse(PayrollReportReceipt.objects.exists());self.assertEqual(self.rowsets(),before)

    def test_acknowledged_get_head_and_queue_presentation_are_read_only(self):
        receipt=self.acknowledge();before=self.rowsets()
        for _ in range(2):
            self.assert_recorded(factory_api.read(self, self.url), receipt)
            self.assertEqual(self.client.head('/api/v1/' + self.url).status_code, 200)
            row=presentation(self.f['manager'],self.work)
            self.assertEqual(row['state'],'Receipt acknowledged');self.assertFalse(row['needs_me'])
            self.assertEqual(row['payroll']['receipt'].pk,receipt.pk)
        self.assertEqual(self.rowsets(),before)
