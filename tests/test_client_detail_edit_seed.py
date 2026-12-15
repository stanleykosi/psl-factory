from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import DatabaseError, connection, transaction
from django.test import TestCase

from apps.core import client_project_people
from apps.core.models import Case, ClientBillingIdentityRevision, ClientContactRevision, ClientProjectPersonRevision
from apps.core.services import add_evidence
from apps.finance.models import Invoice, InvoiceDelivery, InvoiceIssue, InvoiceJob, InvoiceReview
from apps.identity.models import Grant
from tests import current_factory_checks as api
from tests.helpers import rev, setup_case
from tests.railway_client_detail_edit_seed import BILLING, CASE_ID, LEGAL, PRIMARY, PROCUREMENT, TRIAL, prepare


class ClientDetailEditFixtureTests(TestCase):
    def setUp(self):
        self.trial = get_user_model().objects.create_user(TRIAL)
        self.sample = prepare()
        self.case = Case.objects.get(pk=CASE_ID)
        self.url = f'clients/{self.case.pk}'
        self.client.force_login(self.trial)

    def person_post(self, **overrides):
        return {'revision': rev(self.case), 'previous_id': self.sample['person'],
                'name': 'SAMPLE Updated Procurement Lead', 'role': 'Contracting lead',
                'email': 'sample-updated-procurement@example.invalid', 'evidence_id': self.sample['person_proof'], **overrides}

    def test_trial_updates_legal_billing_and_named_contact_without_changing_invoice_or_primary(self):
        self.assertEqual(connection.vendor, 'postgresql')
        sample = self.sample
        before = {model: list(model.objects.all().values()) for model in (Invoice, InvoiceReview, InvoiceIssue, InvoiceJob)}
        identities = self.url + '/billing-identities'
        people = self.url + '/project-people'
        invoice = f"projects/{self.case.pk}/billing-invoices/{sample['invoice']}"
        start = (api.read(self, self.url), api.read(self, identities), api.read(self, people))
        for label in (LEGAL, PRIMARY, PROCUREMENT, BILLING, '10 SAMPLE Road'):
            self.assertIn(label, str(start))
        amount = Decimal(sample['invoice_amount'])
        self.assertEqual(Decimal(api.read(self, invoice)['amount']), amount)
        legal = {'revision': rev(self.case), 'coverage_id': sample['coverage'],
                 'evidence_id': sample['correction'], 'legal_name': LEGAL, 'billing_address': '12 SAMPLE Road',
                 'tax_reference': 'SAMPLE-TAX-REF'}
        api.send(self, identities, legal, status=201)
        billing = {'purpose': 'billing', 'expected_revision': rev(self.case), 'customer': sample['customer'],
                   'client_name': LEGAL, 'name': 'SAMPLE New Accounts Desk', 'role': 'Accounts',
                   'email': 'sample-billing-update@example.invalid', 'evidence_id': sample['correction']}
        api.send(self, self.url + '/contacts', billing)
        self.assertTrue(api.read(self, people)['can_save'])
        api.send(self, people, self.person_post(), status=201)
        saved = ClientProjectPersonRevision.objects.get(previous_id=sample['person'])
        self.assertEqual((saved.number, saved.evidence_id, saved.actor_id), (2, sample['person_proof'], self.trial.pk))
        original = ClientProjectPersonRevision.objects.get(pk=sample['person'])
        self.assertEqual(saved.person_key, original.person_key)
        newer = self.person_post(previous_id=None, name='SAMPLE Patient Services', role='User liaison', email='')
        api.send(self, people, newer, status=201)

        current = api.read(self, identities)
        self.assertIn(sample['legal'], [entry['id'] for entry in current['history']])
        final = (api.read(self, self.url), current['items'], api.read(self, people)['items'])
        for label in ('12 SAMPLE Road', 'SAMPLE New Accounts Desk', PRIMARY,
                      'SAMPLE Updated Procurement Lead', 'SAMPLE Patient Services'):
            self.assertIn(label, str(final))
        self.assertNotIn(PROCUREMENT, str(final))
        self.assertEqual(Decimal(api.read(self, invoice)['amount']), amount)
        self.assertEqual(ClientBillingIdentityRevision.objects.get(previous_id=sample['legal']).actor_id, self.trial.pk)
        self.assertEqual(ClientContactRevision.objects.get(case=self.case, purpose='project').pk, sample['primary'])
        billing_history = ClientContactRevision.objects.filter(case=self.case, purpose='billing').order_by('number')
        self.assertEqual(list(billing_history.values_list('name', flat=True)), [BILLING, 'SAMPLE New Accounts Desk'])
        for model, history in before.items():
            self.assertEqual(list(model.objects.all().values()), history)
        self.assertFalse(InvoiceDelivery.objects.filter(invoice__case=self.case).exists())
        self.assertTrue(prepare()['preserved'])

    def test_contact_source_privacy_stale_revision_and_postgresql_history_guards(self):
        permission = get_user_model().objects.create_user('sample-client-finance-reader')
        Grant.objects.bulk_create(Grant(case=self.case, user=permission, action=action)
                                  for action in ('case.read', 'finance.read'))
        self.client.force_login(permission)
        people = self.url + '/project-people'
        self.assertNotIn(PROCUREMENT, str(api.read(self, self.url)))
        api.send(self, people, self.person_post(), status=403)
        self.client.force_login(self.trial)
        stale = self.person_post(revision=rev(self.case) - 1)
        api.send(self, people, stale, status=409)
        outsider, other_case = setup_case(username='unrelated-sample-contact')
        foreign = add_evidence(outsider, other_case.pk, 'engagement_source', 'Another project', 'synthetic:other')
        api.send(self, people, self.person_post(evidence_id=foreign.pk), status=422)
        [original] = client_project_people.current(self.case)
        with self.assertRaises(DatabaseError), transaction.atomic():
            ClientProjectPersonRevision.objects.filter(pk=original.pk).update(name='Overwritten')
        with self.assertRaises(DatabaseError), transaction.atomic():
            ClientProjectPersonRevision.objects.create(case=self.case, previous=original, person_key=original.person_key,
                number=2, name='Wrong source', role='Procurement', evidence=foreign, actor=self.trial)
        self.assertEqual(client_project_people.current(self.case).get().pk, original.pk)
