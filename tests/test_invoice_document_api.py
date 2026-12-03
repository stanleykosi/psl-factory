from decimal import Decimal

from django.test import TestCase

from apps.core.models import ClientBillingIdentityRevision
from tests import settlement_helpers as finance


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
            billing_address='1 Marina Road, Lagos', evidence=self.evidence, actor=self.actor)
        after = self.client.get(api).json()['document']
        self.assertEqual((after['customer_legal_name'], after['customer_address']), ('Lagoon Health Ltd', '1 Marina Road, Lagos'))
