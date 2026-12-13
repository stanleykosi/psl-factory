"""Accepted usage goes through the real invoice, review, delivery and cash records."""
from datetime import timedelta
from decimal import Decimal
import json
import tempfile

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase
from django.utils import timezone

from adapters.factory_invoices import MockFactoryInvoiceAdapter
from apps.agents.models import AgentRun
from apps.core.models import Audit, Case
from apps.finance import cash, report_invoices, revenue, usage_intake
from apps.finance.models import BillingPreparation, InvoiceDelivery, InvoiceIssue, InvoiceReview
from apps.identity.models import Grant
from apps.identity.services import can
from apps.workflows import factory
from apps.workflows.models import FactoryWork
from tests.billing_helpers import evidence
from tests.helpers import admit_department, rev
from tests.obligation_helpers import factory_approve_identified
from tests.settlement_helpers import allocate, assign, configured
from tests.test_factory_invoice_intake import configuration
from tests.usage_intake_helpers import fixture, prices, receive


class ServiceInvoiceJourney(TransactionTestCase):
    def setUp(self):
        self.owner, self.case, self.coverages, source, controls = fixture('usage-reviewer')
        self.receipt = receive(self.owner, self.case, source, controls)
        self.preparer = get_user_model().objects.create_user(username='usage-preparer')
        Grant.objects.bulk_create([
            Grant(case=self.case, user=self.preparer, action=action)
            for action in ('case.read', 'factory.start', 'factory.execute', 'factory.read', 'finance.read',
                           'finance.invoice.draft', 'finance.billing.prepare', 'agent.billing', 'agent.extract', 'evidence.add')
        ])
        self.client.force_login(self.preparer)

    def accept(self):
        acceptance = usage_intake.accept(self.owner, self.case.pk, self.receipt.source_id, rev(self.case))
        return acceptance.partitions.get(coverage=self.coverages[0])

    def options(self):
        response = self.client.get(f'/api/v1/projects/{self.case.pk}/intake-sources',
                                   {'line': 'pmo-finance/v1', 'field': 'usage_id'})
        self.assertEqual(response.status_code, 200, response.content[:500])
        return response.json()['items']

    def start(self, usage, **changes):
        body = dict(line='pmo-finance/v1', case_id=str(self.case.pk), case_revision=rev(self.case),
                    idempotency_key='usage-bill-1', background=False,
                    intake=dict(mode='usage', usage_id=usage.pk, due_date='2027-01-31'))
        body.update(changes)
        return self.client.post('/api/v1/work', body, content_type='application/json')

    def test_invoice_review_receipt_and_receivables(self):
        owner, case = self.owner, self.case
        self.assertFalse(self.options())
        usage = self.accept()
        prices(owner, case, self.coverages)
        configured(owner, case)
        proof = configuration(owner, case)
        listing = {x['id']: x['label'] for x in self.options()}
        self.assertIn('2026-09', listing[usage.pk])
        self.assertIn('C1', listing[usage.pk])
        before = rev(case)
        response = self.start(usage)
        self.assertEqual(response.status_code, 200, response.content[:500])
        work = FactoryWork.objects.get(pk=response.json()['work_id'])
        self.assertEqual(work.preparation.usage, usage)
        self.assertEqual(work.preparation.actor, self.preparer)
        self.assertEqual(self.start(usage, case_revision=before).json()['work_id'], work.pk)
        self.assertNotIn(usage.pk, [x['id'] for x in self.options()])
        self.assertEqual(BillingPreparation.objects.count(), 1)
        self.assertEqual(Audit.objects.filter(case=case, action='factory.usage_invoice_started').count(), 1)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'waiting', work.finding)
        self.assertEqual(work.invoice.amount, Decimal('20'))
        self.assertEqual(work.invoice.actor, self.preparer)
        self.assertFalse(InvoiceIssue.objects.exists())
        factory_approve_identified(dict(actor=owner, case=case, proof=proof, work=work))
        self.assertEqual(InvoiceReview.objects.get(invoice=work.invoice).actor, owner)
        with tempfile.TemporaryDirectory() as directory:
            factory.run_until_wait(work.pk, adapter=MockFactoryInvoiceAdapter(directory))
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        issue = InvoiceIssue.objects.get(invoice=work.invoice)
        self.assertEqual(InvoiceDelivery.objects.filter(invoice=work.invoice).count(), 1)

        coverage = self.coverages[0]
        payment = json.dumps(dict(source='synthetic-bank', transaction_ref='usage-deposit',
                                  customer=coverage.customer, amount='12.00', currency='NGN',
                                  amount_basis='gross_including_tax',
                                  received_at=(timezone.now()-timedelta(minutes=1)).isoformat()))
        document = evidence(owner, case, 'cash_report', payment)
        receipt = cash.report(owner, case.pk, document.pk, rev(case))
        proof = evidence(owner, case, 'cash_verification', payment)
        lot = cash.verify(owner, case.pk, receipt.pk, 'Finance', proof.pk, rev(case))
        self.assertEqual(cash.open_amount(issue), Decimal('20'))
        proofs = {key: evidence(owner, case, key, 'Sample payment allocation')
                  for key in ('cash_correction', 'cash_allocation')}
        assign(owner, case, receipt, coverage, proofs)
        allocate(owner, case, lot, issue, '12', proofs)
        self.assertEqual(cash.open_amount(issue), Decimal('8'))
        day = issue.created_at.astimezone(revenue.ZONE).date().isoformat()
        selection = [dict(reference='Usage', customer=coverage.customer, invoice=work.invoice.reference,
                          date=day, type='factory')]
        bills, payments, gaps = report_invoices.compiled(case, day[:7], selection)
        self.assertFalse(gaps)
        self.assertEqual([x['amount'] for x in bills], ['20.00'])
        self.assertEqual([x['amount'] for x in payments], ['12.00'])

    def test_missing_rules_withdrawal_and_permissions_hold_only_this_start(self):
        usage = self.accept()
        self.assertEqual(self.start(usage, case_revision=rev(self.case)-1).status_code, 409)
        self.assertEqual(self.start(usage).json()['code'], 'setup_required')
        self.assertFalse(BillingPreparation.objects.exists())
        proof = evidence(self.owner, self.case, 'usage_intake_withdrawal', 'Sample withdrawn data')
        usage_intake.withdraw(self.owner, self.case.pk, self.receipt.source_id, proof.pk,
                              'Withdrawn pending a corrected service record', rev(self.case))
        self.assertFalse(self.options())
        self.assertEqual(self.start(usage).status_code, 422)
        Grant.objects.filter(user=self.preparer, case=self.case, action='finance.billing.prepare').update(active=False)
        self.assertEqual(self.start(usage).status_code, 403)
        self.assertFalse(FactoryWork.objects.exists())
        self.assertFalse(InvoiceIssue.objects.exists())

    def test_invited_lead_can_investigate_but_not_authorise_or_cross_organisations(self):
        lead, member = admit_department(self.owner, self.case, 'finance-lead', member=True)
        elsewhere = Case.objects.create(tenant='other-sample', kind='project', title='Different', synthetic=True)
        self.assertTrue(can(lead, self.case, 'agent.billing'))
        self.assertFalse(can(member, self.case, 'agent.billing'))
        self.assertFalse(can(lead, elsewhere, 'agent.billing'))
        for action in ('finance.billing.capture', 'finance.invoice.review',
                       'finance.invoice.issue', 'finance.invoice.deliver'):
            self.assertFalse(can(lead, self.case, action))
        usage = self.accept()
        prices(self.owner, self.case, self.coverages)
        configured(self.owner, self.case)
        configuration(self.owner, self.case)
        self.client.force_login(lead)
        self.assertIn(usage.pk, [x['id'] for x in self.options()])
        response = self.start(usage)
        self.assertEqual(response.status_code, 200, response.content[:500])
        work = FactoryWork.objects.get(pk=response.json()['work_id'])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'waiting', work.finding)
        self.assertTrue(AgentRun.objects.filter(case=self.case, actor=lead,
            provider='deterministic-billing-investigation-v1').exists())
        self.assertEqual(work.invoice.actor, lead)
        self.assertFalse(InvoiceIssue.objects.exists())
