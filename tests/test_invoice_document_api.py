from decimal import Decimal

from django.test import TestCase

from apps.core.models import ClientBillingIdentityRevision
from apps.policy.services import active_component, transition
from tests import settlement_helpers as finance
from tests.billing_helpers import policy, stage_policy
from tests.helpers import signed


class InvoiceDocumentReadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor, cls.case, cls.coverage, cls.preparation, cls.evidence = finance.fixture()

    def test_document_fields_come_from_the_exact_coverage_and_billing_identity_and_unknown_stays_null(self):
        self.client.force_login(self.actor)
        invoice = finance.draft(self.actor, self.case, self.preparation)
        api = f'/api/v1/projects/{self.case.pk}/billing-invoices/{invoice.pk}'
        before = self.client.get(api).json()
        self.assertEqual(Decimal(before['amount']), invoice.amount)
        document = before['document']
        self.assertEqual(document['customer'], self.coverage.customer)
        self.assertEqual(document['service'], self.coverage.service)
        self.assertEqual((document['period_from'], document['period_to']), (self.coverage.from_period, self.coverage.to_period))
        self.assertEqual(document['stage'], self.preparation.kind)
        self.assertIsNone(document['customer_legal_name'])
        self.assertIsNone(document['customer_address'])
        self.assertIsNone(document['contract_total'])
        ClientBillingIdentityRevision.objects.create(
            case=self.case, coverage=self.coverage, customer_ref=self.coverage.customer, number=1, legal_name='Lagoon Health Ltd',
            billing_address='1 Marina Road, Lagos', evidence=self.coverage.evidence, actor=self.actor)
        after = self.client.get(api).json()['document']
        self.assertEqual((after['customer_legal_name'], after['customer_address']), ('Lagoon Health Ltd', '1 Marina Road, Lagos'))
        stage_policy(self.actor, self.case, self.coverage, signed(self.actor, self.case)['signature'])
        self.assertIsNone(self.client.get(api).json()['document']['contract_total'])
        transition(self.actor, active_component('D12.currency_amount_basis', self.case).pk, 'revoked')
        policy(self.actor, self.case, 'D12.currency_amount_basis', {
            'coverage_id': self.coverage.pk, 'currency': self.coverage.currency, 'amount_basis': self.coverage.amount_basis,
            'contract_value': '100.00', 'decimal_places': 2})
        self.assertEqual(self.client.get(api).json()['document']['contract_total'], '100.00')
