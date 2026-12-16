"""Independent cash correction review and exact Project Money readback."""

from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.core.models import Case
from apps.finance import cash, invoice_numbers
from apps.finance.models import (CashAllocation, CashReceipt, CashReversal, CashSuccessor, CashSuccessorAcceptance,
                                 CashVerification, FinancialCorrectionReview, InvoiceDelivery, InvoiceIssue, InvoiceJob)
from apps.identity import staff
from apps.identity.models import Grant
from tests import railway_admitted_cash_successor_seed as seed, railway_admitted_schedule_seed as admission_seed
from tests.helpers import rev
from tests.railway_batch_walkthrough_seed import PREVIEW_PROJECT
from tests.test_staff_profiles import configured


ENVIRONMENT = {'RAILWAY_PROJECT_ID': PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
               'PSL_COMPOSED_WALKTHROUGH': '1', seed.GUARD: '1'}


@patch.dict('os.environ', ENVIRONMENT)
@patch.object(admission_seed, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(admission_seed, 'ADMISSION_PROFILE', 'sample-reader')
class AdmittedCashSuccessorWalkthroughTests(TestCase):
    def test_exact_trial_review_and_separate_successor_application_reconcile_project_money(self):
        configuration = configured()
        origin = configuration['scopes'][0]['case']
        reviewer = get_user_model().objects.create_user('psl-agent-trial')
        invitation, token = staff.invite(configuration['actor'], origin.pk, 'sample-admitted-cash-successor',
                                         'Sample cash correction executor', 'sample-cash-correction@example.invalid',
                                         ['case.read'], rev(origin), profile_key='sample-reader')
        maker = staff.accept(token, 'Synthetic!cash.successor.369')
        actor_grants = Grant.objects.filter(user__in=[maker, reviewer])
        original_grants = set(actor_grants.values_list('case_id', 'user_id', 'action', 'active'))
        with patch.dict('os.environ', {seed.GUARD: '0'}), self.assertRaises(RuntimeError):
            seed.prepare(invitation.pk, maker.pk)
        self.assertFalse(Case.objects.filter(tenant=seed.TENANT).exists())
        sample = seed.prepare(invitation.pk, maker.pk)
        self.assertEqual(seed.prepare(invitation.pk, maker.pk), sample)
        case = Case.objects.get(pk=sample['case'], synthetic=True, tenant=seed.TENANT)
        self.assertEqual(set(actor_grants.exclude(case=case).values_list('case_id', 'user_id', 'action', 'active')),
                         original_grants)
        issue = InvoiceIssue.objects.get(pk=sample['issue'], invoice__case=case)
        self.assertEqual(issue.invoice.reference, seed.REFERENCE)
        printed_number = invoice_numbers.of_invoice(issue.invoice)
        self.assertIsNotNone(printed_number)
        original_lot = CashVerification.objects.get(pk=sample['original_lot'], receipt__case=case)
        original_allocation = CashAllocation.objects.get(pk=sample['original_allocation'], lot=original_lot, issue=issue)
        request = CashSuccessor.objects.get(pk=sample['request'], case=case, parent=original_lot)
        self.assertNotIn(request.actor_id, (maker.pk, reviewer.pk))
        self.assertEqual((original_lot.amount, original_allocation.amount), (Decimal('50.00'), Decimal('20.00')))
        self.assertEqual(cash.open_amount(issue), Decimal('32.25'))
        self.assertFalse(FinancialCorrectionReview.objects.filter(successor=request).exists())
        self.assertFalse(CashSuccessorAcceptance.objects.filter(request=request).exists())

        api_case = f'/api/v1/projects/{case.pk}'
        api_corrections = sample['corrections_path']
        api_exact = f'{api_corrections}/cash/{request.pk}'

        def api_correct(action, **fields):
            return self.client.post(api_corrections, {'action': action, 'revision': rev(case),
                'record_id': request.pk, 'role': 'Finance', **fields}, content_type='application/json')

        def assert_money(paid, owed, *, applied_lot=None):
            response = self.client.get(sample['money_path'])
            self.assertEqual(response.status_code, 200, response.content)
            [figure] = response.json()['items']
            [line] = figure['invoices']
            self.assertEqual(line['reference'], printed_number)
            self.assertEqual((line['id'], line['version'], Decimal(line['paid']), Decimal(line['owed'])),
                             (issue.invoice_id, issue.invoice.version, Decimal(paid), Decimal(owed)))
            applied_sources = [source for source in figure['sources'] if source['kind'] == 'cash-lot']
            self.assertEqual(len(applied_sources), int(applied_lot is not None))
            if applied_lot is not None:
                self.assertIn(sample['transaction'], applied_sources[0]['label'])
                self.assertEqual(applied_sources[0]['record_id'], applied_lot.pk)

        self.client.force_login(reviewer)
        assert_money('0', '32.25')
        self.assertEqual(Decimal(request.payload['amount']), Decimal('40.00'))
        self.assertEqual(api_correct('apply_successor').status_code, 403)
        self.assertEqual(self.client.get(api_corrections).json()['actions'], ['review'])
        exact = self.client.get(api_exact).json()
        self.assertEqual((exact['source_id'], exact['currency']), (original_lot.pk, 'NGN'))
        self.assertEqual(Decimal(exact['proposed_amount']), Decimal('40.00'))
        self.assertIsNone(exact['successor_lot_id'])
        decision = api_correct('review', kind='cash', verdict='approve', evidence_id=sample['review_proof'],
                               reason=seed.REVIEW_REASON)
        self.assertEqual(decision.status_code, 201, decision.content)
        approved = FinancialCorrectionReview.objects.get(successor=request)
        self.assertEqual((approved.actor_id, approved.snapshot['reversal']), (reviewer.pk, sample['original_reversal']))
        self.assertFalse(CashSuccessorAcceptance.objects.filter(request=request).exists())

        self.client.force_login(maker)
        self.assertEqual(self.client.get(api_corrections).json()['actions'], ['apply_successor'])
        self.assertEqual(api_correct('review', kind='cash', verdict='return', evidence_id=sample['review_proof'],
                                     reason='Wrong person for this decision.').status_code, 403)
        verify_grant = Grant.objects.filter(user=maker, case=case, action='finance.cash.verify')
        verify_grant.update(active=False)
        self.assertEqual(self.client.get(api_corrections).json()['actions'], [])
        self.assertEqual(api_correct('apply_successor').status_code, 403)
        self.assertFalse(CashSuccessorAcceptance.objects.filter(request=request).exists())
        verify_grant.update(active=True)

        for permission, effect in (('finance.invoice.correct', 'adjust'),
                                   ('finance.invoice.correction_deliver', 'adjust_deliver')):
            grant = Grant.objects.create(user=maker, case=case, action=permission)
            options = self.client.get(api_corrections).json()
            self.assertIn('invoice_effect', options['actions'])
            self.assertEqual(options['effects'], [effect])
            Grant.objects.filter(pk=grant.pk).update(active=False)
        applied = api_correct('apply_successor')
        self.assertEqual(applied.status_code, 201, applied.content)
        acceptance = CashSuccessorAcceptance.objects.get(request=request, review=approved, parent=original_lot)
        lot = acceptance.lot
        self.assertEqual((acceptance.actor_id, lot.amount, lot.receipt_id),
                         (maker.pk, Decimal('40.00'), original_lot.receipt_id))
        self.assertEqual(cash.cash_remaining(lot), Decimal('40.00'))
        self.assertEqual(self.client.get(api_exact).json()['successor_lot_id'], lot.pk)
        original = self.client.get(f'{api_case}/cash-lots/{original_lot.pk}').json()
        self.assertEqual(original['successor_lot_id'], lot.pk)
        self.assertTrue(original['reversed'])
        [reversed_item] = original['allocations']
        self.assertEqual((reversed_item['id'], reversed_item['reversed']), (original_allocation.pk, True))
        assert_money('0', '32.25')
        tracked = self.client.post(sample['settlement_path'], {'revision': rev(case), 'role': 'Finance',
            'amount': seed.ALLOCATION_AMOUNT, 'key': seed.ALLOCATION_KEY,
            'reason': 'Apply the corrected bank receipt to the original invoice.'}, content_type='application/json')
        self.assertEqual(tracked.status_code, 201, tracked.content)
        self.assertEqual(cash.cash_remaining(lot), Decimal('15.00'))
        successor = self.client.get(f'{api_case}/cash-lots/{lot.pk}').json()
        self.assertEqual(Decimal(successor['remaining']), Decimal('15.00'))
        self.assertEqual(successor['allocations'][0]['invoice_id'], issue.pk)
        self.assertEqual(successor['allocations'][0]['id'], tracked.json()['id'])
        assert_money('25.00', '7.25', applied_lot=lot)

        self.assertEqual(CashReversal.objects.get(pk=sample['original_reversal']).lot_id, original_lot.pk)
        lots = self.client.get(api_corrections).json()['lots']
        self.assertEqual({row['id']: row['reversed'] for row in lots}, {original_lot.pk: True, lot.pk: False})
        self.assertEqual(CashReceipt.objects.filter(case=case).count(), 1)
        self.assertEqual(CashVerification.objects.filter(receipt=original_lot.receipt).count(), 2)
        self.assertEqual(CashReversal.objects.filter(allocation=original_allocation).count(), 1)
        self.assertEqual(InvoiceIssue.objects.filter(invoice__case=case).count(), 1)
        self.assertFalse(InvoiceDelivery.objects.filter(invoice__case=case).exists())
        self.assertEqual(list(InvoiceJob.objects.filter(invoice__case=case).values_list('kind', 'status')),
                         [('issue', 'confirmed')])

        reader = get_user_model().objects.create_user('sample-cash-history-reader')
        Grant.objects.bulk_create([Grant(case=case, user=reader, action=action) for action in ('case.read', 'finance.read')])
        self.client.force_login(reader)
        options = self.client.get(api_corrections).json()
        self.assertEqual((options['actions'], options['effects'], options['lots']), ([], [], []))
        history = self.client.get(api_exact).json()
        self.assertEqual((history['successor_lot_id'], history['source_id']), (lot.pk, original_lot.pk))
        self.assertEqual([row['id'] for row in history['reviews']], [approved.pk])
        self.assertEqual(api_correct('apply_successor').status_code, 403)
        self.assertEqual(self.client.get(f'{api_case}/cash-lots/{lot.pk}').status_code, 403)
        self.assertEqual(CashSuccessorAcceptance.objects.filter(request=request).count(), 1)
        self.assertEqual(seed.prepare(invitation.pk, maker.pk), sample)
