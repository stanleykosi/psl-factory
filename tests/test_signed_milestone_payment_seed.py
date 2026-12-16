from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from apps.core.models import Case
from apps.finance.models import CashAllocation, InvoiceDelivery, InvoiceIssue
from apps.pmo.models import ChangeMilestoneLink
from tests.helpers import rev
from tests.railway_signed_milestone_payment_seed import (
    CASE_ID, CHANGE_REFERENCE, CHANGE_SCOPE, MILESTONE, PART_PAYMENT, REFERENCE, SIGNED_AMOUNT, TRIAL, prepare,
)


class SignedMilestonePaymentFixtureTests(TestCase):
    def test_trial_links_current_change_and_original_part_payment_remains_exact(self):
        self.assertEqual(connection.vendor, 'postgresql')
        trial = get_user_model().objects.create_user(TRIAL)
        prepared = prepare()
        case = Case.objects.get(pk=CASE_ID)
        self.assertEqual(prepared['trial'], trial.pk)
        self.assertNotEqual(prepared['trial'], prepared['preparer'])
        self.assertIsNone(prepared['linked'])
        self.assertFalse(prepared['preserved'])
        self.assertFalse(ChangeMilestoneLink.objects.filter(case=case).exists())
        same = prepare()
        self.assertTrue(same['preserved'])
        self.assertEqual(same['issue'], prepared['issue'])
        self.assertEqual(same['allocation'], prepared['allocation'])

        self.client.force_login(trial)
        from tests import current_factory_checks as api
        base = f'projects/{case.pk}'
        path = base + '/change-milestone-link'

        def balance():
            stage, = api.read(self, base + '/money', query={'figure': 'completion'})['items']
            self.assertEqual((stage['currency'], Decimal(stage['amount'])), ('NGN', SIGNED_AMOUNT))
            self.assertEqual(stage['milestone_id'], prepared['milestone'])
            invoice, = stage['invoices']
            self.assertEqual(invoice['id'], prepared['invoice'])
            self.assertEqual((Decimal(invoice['paid']), Decimal(invoice['owed'])), (PART_PAYMENT, Decimal('22.50')))
            return stage

        self.assertFalse(balance()['changes'])
        ready = api.read(self, path)
        plan = next(row for row in ready['plans'] if row['id'] == prepared['plan'])
        self.assertIn(CHANGE_REFERENCE, plan['label'])
        self.assertIn(MILESTONE, next(row['label'] for row in ready['stages'] if row['value'] == 'completion'))
        self.assertTrue(ready['can_link'])
        api.send(self, path, {'stage': 'completion', 'plan_event_id': prepared['plan'],
                 'scope_note': CHANGE_SCOPE, 'revision': rev(case)})
        change, = balance()['changes']
        self.assertIsNone(change['additional_amount'])
        self.assertEqual((change['note'], change['plan_id'], change['version_id']),
                         (CHANGE_SCOPE, prepared['original_plan'], prepared['change']))
        self.assertEqual(InvoiceIssue.objects.get(pk=prepared['issue']).invoice.reference, REFERENCE)

        saved = ChangeMilestoneLink.objects.get(case=case, actor=trial)
        self.assertEqual((saved.version_id, saved.plan_event_id, saved.signed_id, saved.terms_id),
                         (prepared['change'], prepared['plan'], prepared['signed'], prepared['terms']))
        self.assertEqual(prepare()['linked'], saved.pk)
        [issue] = InvoiceIssue.objects.filter(invoice__case=case)
        [allocation] = CashAllocation.objects.filter(issue=issue)
        self.assertEqual((issue.pk, issue.invoice.amount, allocation.pk, allocation.amount),
                         (prepared['issue'], SIGNED_AMOUNT, prepared['allocation'], PART_PAYMENT))
        self.assertFalse(InvoiceDelivery.objects.filter(invoice__case=case).exists())
