from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from pypdf import PdfWriter

from apps.agents.models import CaseUpload
from apps.core.evidence_access import public_evidence, public_timeline
from apps.core.models import Audit
from apps.finance import cash
from apps.finance.bank_receipt_capture import ALLOCATION_POLICY, PROOF, SOURCE_POLICY, VERIFIER_POLICY
from apps.finance.models import CashAllocation, CashReceipt, CashVerification, InvoiceShortPaymentDecision
from apps.identity.models import Grant
from apps.policy.services import active_component, reference_values
from tests.billing_helpers import policy
from tests.helpers import admit_department, rev
from tests.obligation_helpers import issue_identified
from tests.settlement_helpers import draft, fixture, receipt


def pdf_file(name, width=100):
    writer=PdfWriter()
    writer.add_blank_page(width=width,height=100)
    buffer=BytesIO()
    writer.write(buffer)
    return SimpleUploadedFile(name,buffer.getvalue(),content_type='application/pdf')


class BankReceiptCaptureTests(TestCase):
    def test_payment_summary_serializes_exact_amounts_without_exponents(self):
        from apps.core.factory_api.finance_operations import amount
        self.assertIsNone(amount(None))
        self.assertEqual(amount(Decimal('0E-8')), '0.00')
        self.assertEqual(amount(Decimal(0)), '0.00')
        self.assertEqual(amount(Decimal('32.25000000')), '32.25')
        self.assertEqual(amount(Decimal('0.00000001')), '0.00000001')

    def setUp(self):
        self.actor,self.case,self.coverage,prep,proof=fixture()
        self.proofs=proof
        self.issue=issue_identified(self.actor,self.case,draft(self.actor,self.case,prep,'SAMPLE-BANK-INVOICE'),proof)
        self.url = f'/api/v1/projects/{self.case.pk}/invoices/{self.issue.pk}/payments'
        self.client.force_login(self.actor)
        self.at=(timezone.now()-timedelta(minutes=1)).isoformat()
        self.objects={}

    def report(self, amount='20', file=None):
        return self.client.post(self.url, {'revision': rev(self.case),
            'customer':self.coverage.customer,'amount':amount,'currency':'NGN','amount_basis':'gross_including_tax',
            'received_at':self.at,'source':'synthetic-bank','transaction_ref':'TEST-BANK-TRANSFER-20',
            'locator':'test-reported-statement','file':file or pdf_file('reported-bank.pdf')})

    def verify(self, receipt_url, *, locator='', file=None):
        fields = {'revision': rev(self.case), 'role': 'Finance', 'confirmed': 'on', 'locator': locator}
        if file:fields['file']=file
        return self.client.post(receipt_url + '/verification', fields)

    def test_api_report_verify_allocate_and_private_readback(self):
        self.check_payment_journey()

    def test_invited_finance_lead_has_a_payment_route_and_can_complete_each_step(self):
        lead, member = admit_department(self.actor, self.case, 'finance-lead', member=True)
        self.client.force_login(member)
        api = f'/api/v1/projects/{self.case.pk}/invoices/{self.issue.pk}/payments'
        self.assertFalse(self.client.get(api).json()['can_report'])
        self.assertIsNone(self.client.get('/api/v1/payments').json()['items'][0]['record_payment_url'])
        self.client.force_login(lead)
        listing = self.client.get('/api/v1/payments').json()['items'][0]
        self.assertEqual(listing['record_payment_url'],
                         f'/finance/payments/{self.case.pk}/invoices/{self.issue.pk}/record')
        self.check_payment_journey()
        self.assertEqual(CashReceipt.objects.get(case=self.case).actor_id, lead.pk)
        self.assertEqual(CashVerification.objects.get(receipt__case=self.case).actor_id, lead.pk)
        self.assertEqual(CashAllocation.objects.get(issue=self.issue).actor_id, lead.pk)

    def check_payment_journey(self):
        url = f'/api/v1/projects/{self.case.pk}/invoices/{self.issue.pk}/payments'
        initial = cash.open_amount(self.issue)
        options = self.client.get(url).json()
        self.assertTrue(options['can_report'])
        self.assertNotEqual(self.issue.invoice.reference, self.issue.number.number)
        self.assertEqual(options['reference'], self.issue.number.number)
        self.assertEqual(Decimal(options['remaining_due']), initial)
        with (patch('adapters.case_uploads.put', side_effect=self.objects.__setitem__),
              patch('adapters.case_uploads.read', side_effect=lambda proof: self.objects[proof.key])):
            receipt = self.client.post(url, {
                'revision': options['revision'], 'customer': options['customer'], 'amount': '20', 'currency': 'NGN',
                'amount_basis': 'gross_including_tax', 'received_at': self.at, 'source': 'synthetic-bank',
                'transaction_ref': 'TEST-BANK-API-20', 'locator': 'api-statement', 'file': pdf_file('bank.pdf'),
            })
            self.assertEqual(receipt.status_code, 201, receipt.content)
            exact = f"{url}/{receipt.json()['receipt_id']}"
            reported = self.client.get(exact).json()
            self.assertIsNone(reported['verified_lot_id'])
            self.assertIn('Finance', reported['verification_roles'])
            checked = self.client.post(exact + '/verification', {
                'revision': reported['revision'], 'role': 'Finance', 'confirmed': 'on',
            })
            self.assertEqual(checked.status_code, 201, checked.content)
            self.assertEqual(cash.open_amount(self.issue), initial)
            allocated = self.client.post(exact + '/allocations', {
                'revision': checked.json()['revision'], 'role': 'Finance', 'amount': '20',
                'key': 'api-bank-allocation', 'reason': 'Matched the sample transfer to this invoice.',
            }, content_type='application/json')
            self.assertEqual(allocated.status_code, 201, allocated.content)
            self.assertEqual(cash.open_amount(self.issue), initial - 20)
            invoice_url = f'/api/v1/projects/{self.case.pk}/billing-invoices/{self.issue.invoice_id}'
            invoice = self.client.get(invoice_url)
            self.assertEqual(invoice.status_code, 200, invoice.content)
            self.assertEqual(invoice.json()['issue_id'], self.issue.pk)
            self.assertEqual(invoice.json()['reference'], options['reference'])
            self.assertEqual(invoice.json()['paid'], '20.00')
            self.assertEqual(Decimal(invoice.json()['owed']), initial - 20)
            self.assertEqual(invoice.json()['payments_url'], url)
            checked = self.client.get(exact).json()
            self.assertEqual(Decimal(checked['remaining_cash']), 0)
            self.assertTrue(checked['verification_url'].startswith(exact + '/proof/'))
            self.assertEqual(Decimal(self.client.get(url).json()['remaining_due']), initial - 20)
            self.assertEqual(self.client.get(checked['verification_url']).status_code, 200)
            reader = get_user_model().objects.create_user(username='api-bank-read-only')
            Grant.objects.bulk_create(Grant(case=self.case, user=reader, action=action)
                                      for action in ('case.read', 'finance.read'))
            self.client.force_login(reader)
            self.assertIsNone(self.client.get(exact).json()['report_url'])
            self.assertEqual(self.client.get(checked['verification_url']).status_code, 403)

    def independent_bank_checks(self):
        """PSL's payment rules with both independence settings on: a different checker and a different person to apply the money."""
        verify_rule = reference_values(active_component(VERIFIER_POLICY, self.case))[0]
        allocate_rule = reference_values(active_component(ALLOCATION_POLICY, self.case))[0]
        policy(self.actor, self.case, VERIFIER_POLICY, dict(verify_rule, allow_reporter_verify=False))
        policy(self.actor, self.case, ALLOCATION_POLICY, dict(allocate_rule, allow_verifier_allocation=False))

    def record_own_payment(self, reference):
        with (patch('adapters.case_uploads.put', side_effect=self.objects.__setitem__),
              patch('adapters.case_uploads.read', side_effect=lambda proof: self.objects[proof.key])):
            posted = self.client.post(self.url, {
                'revision': rev(self.case), 'customer': self.coverage.customer, 'amount': '20', 'currency': 'NGN',
                'amount_basis': 'gross_including_tax', 'received_at': self.at, 'source': 'synthetic-bank',
                'transaction_ref': reference, 'locator': 'sample-statement', 'file': pdf_file('proof.pdf'),
            })
        self.assertEqual(posted.status_code, 201, posted.content)
        return f"{self.url}/{posted.json()['receipt_id']}"

    def test_the_finance_lead_checks_and_applies_her_own_payment_with_independent_checks_on(self):
        """19 Dec 2026: PSL has one Finance person. The Finance Lead may check a payment she recorded and apply the money she checked,
        even with the independence settings on; each record says it was her self-review."""
        lead, _ = admit_department(self.actor, self.case, 'finance-lead')
        self.independent_bank_checks()
        self.client.force_login(lead)
        detail = self.record_own_payment('SAMPLE-LEAD-PAY')
        with (patch('adapters.case_uploads.put', side_effect=self.objects.__setitem__),
              patch('adapters.case_uploads.read', side_effect=lambda proof: self.objects[proof.key])):
            held = self.client.get(detail).json()
            self.assertEqual((held['verification_roles'], held['verification_hold']), (['Finance'], None))
            checked = self.client.post(detail + '/verification', {
                'revision': held['revision'], 'role': 'Finance', 'confirmed': 'on',
            })
            self.assertEqual(checked.status_code, 201, checked.content)
            lot = CashVerification.objects.get(receipt__case=self.case)
            self.assertEqual(lot.actor_id, lead.pk)
            self.assertTrue(lot.authority['self_review'])
            held = self.client.get(detail).json()
            self.assertEqual((held['allocation_roles'], held['allocation_hold']), (['Finance'], None))
            applied = self.client.post(detail + '/allocations', {
                'revision': held['revision'], 'role': 'Finance', 'amount': '20', 'key': 'sample-lead-alone',
                'reason': 'The Finance Lead applies the money she checked.',
            }, content_type='application/json')
            self.assertEqual(applied.status_code, 201, applied.content)
            allocation = CashAllocation.objects.get(issue=self.issue)
            self.assertEqual(allocation.actor_id, lead.pk)
            self.assertTrue(allocation.authority['self_review'])

    def test_someone_who_is_not_the_finance_lead_keeps_the_independent_bank_checks(self):
        self.independent_bank_checks()
        detail = self.record_own_payment('SAMPLE-OTHER-PAY')
        with (patch('adapters.case_uploads.put', side_effect=self.objects.__setitem__),
              patch('adapters.case_uploads.read', side_effect=lambda proof: self.objects[proof.key])):
            held = self.client.get(detail).json()
            self.assertEqual(held['verification_roles'], [])
            self.assertIn('another person', held['verification_hold'])
            blocked = self.client.post(detail + '/verification', {
                'revision': held['revision'], 'role': 'Finance', 'confirmed': 'on',
            })
            self.assertEqual(blocked.status_code, 403)
            self.assertEqual(blocked.json()['message'], held['verification_hold'])
            self.assertFalse(CashVerification.objects.exists())
            verify_rule = reference_values(active_component(VERIFIER_POLICY, self.case))[0]
            policy(self.actor, self.case, VERIFIER_POLICY, dict(verify_rule, allow_reporter_verify=True))
            checked = self.client.post(detail + '/verification', {
                'revision': rev(self.case), 'role': 'Finance', 'confirmed': 'on',
            })
            self.assertEqual(checked.status_code, 201, checked.content)
            self.assertNotIn('self_review', CashVerification.objects.get(receipt__case=self.case).authority)
            held = self.client.get(detail).json()
            self.assertEqual(held['allocation_roles'], [])
            self.assertIn('other than the verifier', held['allocation_hold'])
            blocked = self.client.post(detail + '/allocations', {
                'revision': held['revision'], 'role': 'Finance', 'amount': '20', 'key': 'sample-alone',
                'reason': 'One verifier is not allowed to allocate.',
            }, content_type='application/json')
            self.assertEqual(blocked.status_code, 403)
            self.assertEqual(blocked.json()['message'], held['allocation_hold'])
            self.assertFalse(CashAllocation.objects.exists())

    def test_lead_verifies_a_team_receipt_after_its_recorder_confirms_the_unknown_amount(self):
        from apps.finance import cash_reported_amount
        from tests.test_cash_reported_amount import supplied_proof
        lead, _ = admit_department(self.actor, self.case, 'finance-lead')
        original, _ = receipt(self.actor, self.case, amount=None, verify=False)
        proof = supplied_proof(self.actor, self.case, original)
        cash_reported_amount.record(self.actor, self.case.pk, original.pk, proof.pk, 'Bank confirmed.', rev(self.case))
        confirmation = supplied_proof(lead, self.case, original, kind='cash_verification')
        lot = cash.verify(lead, self.case.pk, original.pk, 'Finance', confirmation.pk, rev(self.case))
        self.assertEqual(lot.amount, Decimal('12.50'))
        self.assertEqual(lot.actor, lead)
        self.assertIn('cash_finance_lead', lot.authority)

    def test_report_verify_and_apply_retains_shortfall_and_private_statement(self):
        initial = cash.open_amount(self.issue)
        self.assertGreater(initial, 20)
        self.assertTrue(self.client.get(self.url).json()['can_report'])
        with (patch('adapters.case_uploads.put', side_effect=self.objects.__setitem__),
              patch('adapters.case_uploads.read', side_effect=lambda proof: self.objects[proof.key]) as private_read):
            posted = self.report()
            self.assertEqual(posted.status_code, 201, posted.content)
            receipt = CashReceipt.objects.get(case=self.case)
            self.assertEqual(posted.json(), {'id': receipt.pk, 'receipt_id': receipt.pk, 'revision': rev(self.case)})
            receipt_url = f'{self.url}/{receipt.pk}'
            replay = self.report()
            self.assertEqual(replay.status_code, 201, replay.content)
            self.assertEqual(replay.json(), posted.json())
            self.assertEqual(CashReceipt.objects.filter(case=self.case).count(), 1)
            self.assertEqual(Audit.objects.filter(case=self.case, action=PROOF).count(), 1)
            self.assertFalse(CashVerification.objects.filter(receipt=receipt).exists())
            self.assertEqual(cash.open_amount(self.issue), initial)

            reported = self.client.get(receipt_url).json()
            self.assertIsNone(reported['verified_lot_id'])
            self.assertEqual(reported['allocation_roles'], [])
            fields = {'revision': reported['revision'], 'role': 'Finance', 'key': 'sample-bank-apply',
                      'amount': '20', 'reason': 'Confirmed synthetic payment applied to this exact invoice.'}
            refused = self.client.post(receipt_url + '/allocations', fields, content_type='application/json')
            self.assertEqual(refused.status_code, 422, refused.content)
            self.assertEqual(refused.json()['code'], 'action_unavailable')
            verified = self.verify(receipt_url)
            self.assertEqual(verified.status_code, 201, verified.content)
            lot = CashVerification.objects.get(receipt=receipt)
            self.assertEqual(verified.json(), {'id': lot.pk, 'receipt_id': receipt.pk, 'revision': rev(self.case)})
            self.assertEqual(lot.amount, 20)
            self.assertFalse(CashAllocation.objects.filter(lot=lot).exists())
            checked = self.client.get(receipt_url).json()
            self.assertEqual(checked['verified_lot_id'], lot.pk)
            self.assertIn('Finance', checked['allocation_roles'])
            self.assertEqual(cash.open_amount(self.issue), initial)

            fields['revision'] = checked['revision']
            applied = self.client.post(receipt_url + '/allocations', fields, content_type='application/json')
            self.assertEqual(applied.status_code, 201, applied.content)
            allocation = CashAllocation.objects.get(lot=lot, issue=self.issue)
            self.assertEqual(applied.json(), {'id': allocation.pk, 'receipt_id': receipt.pk, 'revision': rev(self.case)})
            self.assertEqual(allocation.amount, 20)
            self.assertEqual(cash.open_amount(self.issue), initial - 20)
            self.assertFalse(InvoiceShortPaymentDecision.objects.filter(issue=self.issue).exists())
            self.assertEqual(Decimal(self.client.get(self.url).json()['remaining_due']), initial - 20)
            self.assertEqual(Decimal(self.client.get(receipt_url).json()['remaining_cash']), 0)
            self.assertEqual(CashReceipt.objects.get(pk=receipt.pk).payload, receipt.payload)
            self.assertFalse(CaseUpload.objects.filter(case=self.case).exists())
            self.assertFalse(public_evidence(self.case.evidence.all()).filter(pk__in=[receipt.evidence_id, lot.evidence_id]).exists())
            self.assertFalse(public_timeline(self.case).filter(action=PROOF).exists())
            proof_url = checked['report_url']
            self.assertEqual(proof_url, receipt_url + '/proof/report')
            downloaded = self.client.get(proof_url)
            self.assertEqual(downloaded.status_code, 200)
            self.assertTrue(b''.join(downloaded.streaming_content).startswith(b'%PDF-'))

            cash.reverse(self.actor, self.case.pk, 'allocation', allocation.pk, 'Finance',
                         self.proofs['cash_correction'].pk, 'Correct only the synthetic allocation.', rev(self.case))
            self.assertEqual(cash.open_amount(self.issue), initial)
            self.assertEqual(cash.cash_remaining(lot), 20)
            self.assertEqual(Decimal(self.client.get(self.url).json()['remaining_due']), initial)
            self.assertEqual(Decimal(self.client.get(receipt_url).json()['remaining_cash']), 20)
            self.assertEqual(CashReceipt.objects.get(pk=receipt.pk).payload, receipt.payload)
            reader = get_user_model().objects.create_user(username='ordinary-finance-reader')
            for action in ('case.read', 'finance.read'):
                Grant.objects.create(case=self.case, user=reader, action=action)
            self.client.force_login(reader)
            limited = self.client.get(receipt_url)
            self.assertEqual(limited.status_code, 200, limited.content)
            self.assertIsNone(limited.json()['report_url'])
            self.assertIsNone(limited.json()['verification_url'])
            self.assertNotIn(b'reported-bank.pdf', limited.content)
            before = private_read.call_count
            self.assertEqual(self.client.get(proof_url).status_code, 403)
            self.assertEqual(private_read.call_count, before)

    def test_unknown_amount_and_storage_failure_do_not_create_verified_cash(self):
        initial=cash.open_amount(self.issue)
        with (patch('adapters.case_uploads.put',side_effect=OSError('simulated storage error')) as put,
              patch('adapters.case_uploads.discard_unbound') as discard):
            response=self.report()
            self.assertEqual(response.status_code, 422, response.content)
            self.assertIn('Private bank proof storage is unavailable', response.json()['message'])
            discard.assert_called_once_with(put.call_args.args[0])
        self.assertFalse(CashReceipt.objects.filter(case=self.case).exists())
        with patch('adapters.case_uploads.put') as store:
            response=self.report(amount='')
            self.assertEqual(response.status_code, 422, response.content)
            self.assertEqual(response.json()['code'], 'invalid_input')
            self.assertEqual([field['name'] for field in response.json()['fields']], ['amount'])
            store.assert_not_called()
        self.assertFalse(CashReceipt.objects.filter(case=self.case).exists())
        self.assertEqual(cash.open_amount(self.issue),initial)

    def test_new_receipts_require_amount_and_source_but_legacy_replay_is_preserved(self):
        from apps.core.services import add_evidence
        import json

        historical, _ = receipt(self.actor, self.case, amount=None, ref='legacy-unknown-amount', verify=False)
        self.assertEqual(cash.report(self.actor, self.case.pk, historical.evidence_id, rev(self.case)), historical)
        draft_evidence = add_evidence(self.actor, self.case.pk, 'cash_report',
            json.dumps({**historical.payload, 'transaction_ref': 'new-unknown-amount'}), 'synthetic:bank')
        with self.assertRaisesMessage(ValidationError, 'Confirm the amount received'):
            cash.report(self.actor, self.case.pk, draft_evidence.pk, rev(self.case))
        url = f'/api/v1/projects/{self.case.pk}/invoices/{self.issue.pk}/payments'
        fields = {'revision': rev(self.case), 'customer': self.coverage.customer, 'amount': '20',
                  'currency': 'NGN', 'amount_basis': 'gross_including_tax', 'received_at': self.at,
                  'source': 'synthetic-bank', 'transaction_ref': 'new-incomplete-receipt', 'locator': 'bank'}
        for missing in ('source', 'amount'):
            response = self.client.post(url, {**{key: value for key, value in fields.items() if key != missing},
                                              'file': pdf_file('bank.pdf')})
            self.assertEqual(response.status_code, 422, response.content)
        self.assertEqual(list(CashReceipt.objects.filter(case=self.case)), [historical])

    def test_configured_independence_requires_actual_distinct_bytes_and_locator(self):
        current=active_component(SOURCE_POLICY,self.case)
        scope=reference_values(current)[0]
        policy(self.actor,self.case,SOURCE_POLICY,{**scope,'require_independent_evidence':True})
        with patch('adapters.case_uploads.put',side_effect=self.objects.__setitem__):
            posted = self.report()
            self.assertEqual(posted.status_code, 201, posted.content)
            receipt_url = f"{self.url}/{posted.json()['receipt_id']}"
            self.assertTrue(self.client.get(receipt_url).json()['independent_file_required'])
            for locator, file in [('separate-verification', pdf_file('renamed-same-file.pdf')),
                                  ('test-reported-statement', pdf_file('another.pdf', 101))]:
                with self.subTest(locator=locator):
                    blocked = self.verify(receipt_url, locator=locator, file=file)
                    self.assertEqual(blocked.status_code, 422, blocked.content)
                    self.assertIn('different statement reference and independent file', blocked.json()['message'])
                    self.assertFalse(CashVerification.objects.filter(receipt__case=self.case).exists())
            accepted = self.verify(receipt_url, locator='separate-verification', file=pdf_file('bank-check.pdf', 101))
            self.assertEqual(accepted.status_code, 201, accepted.content)
        lot = CashVerification.objects.get(receipt__case=self.case)
        self.assertEqual((accepted.json()['id'], accepted.json()['receipt_id']), (lot.pk, lot.receipt_id))
