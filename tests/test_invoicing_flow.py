"""13 Dec 2026 (design engineer): from a signed SOW to a paid invoice, on real services and PostgreSQL.

The client signs → the billing record exists by itself → the plan places the stages → the stage billed on signing is ready →
PMO completes a billing milestone → Finance is alerted → the invoice is prepared, approved and sent with its due date from the
plan (or the send date when later) → unpaid the day after, it is Overdue with one alert → payment is recorded → Paid.
Only billing milestones reach Finance, and the backfill makes the record once for a signed project that has none.
Providers and delivery adapters are the existing synthetic test ones; the internal workflow is not mocked.
"""
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.core.models import Audit
from apps.finance import signed_billing
from apps.finance.models import BillingCoverage, Handoff
from apps.identity.models import Grant
from apps.pmo.plan_revision_models import PlannedMilestone
from apps.pmo.services import complete_milestone
from apps.workflows.models import Outbox
from apps.workflows.services import run_once
from tests.billing_helpers import evidence
from tests import test_psl_sow
from tests.helpers import rev, setup_case, signed


STAGES = [{'name': 'Contract signed', 'percent': '30', 'trigger': 'On contract signing'},
          {'name': 'UAT passed', 'percent': '40', 'trigger': 'Client signs off UAT'},
          {'name': 'Go-live', 'percent': '30', 'trigger': 'Upon go-live'}]


def plan(case, packet, rows):
    """A confirmed plan's milestones (name, weeks, billing stage or None), as Planning records them on confirmation."""
    week = 1
    for position, (name, weeks, stage) in enumerate(rows):
        PlannedMilestone.objects.create(case=case, packet=packet, position=position, phase=f'Phase {position + 1}', name=name,
                                        weeks=weeks, start_week=week, end_week=week + weeks - 1, billing_stage=stage)
        week += weeks


class BillingMilestoneTests(TestCase):
    def test_only_a_milestone_that_bills_reaches_finance(self):
        a, c = setup_case(username='billing-milestones')
        e = signed(a, c)
        plan(c, e['signature'], [('Designs approved', 2, None), ('UAT passed', 3, STAGES[1]), ('Go-live', 1, STAGES[2])])
        complete_milestone(a, c.pk, 'Designs approved', e['completion'].pk, rev(c))
        run_once(case_id=c.pk)
        self.assertFalse(Outbox.objects.filter(case=c).exists())
        self.assertFalse(Handoff.objects.filter(case=c).exists())
        uat = evidence(a, c, 'completion', 'Client signed off UAT.')
        complete_milestone(a, c.pk, 'UAT passed', uat.pk, rev(c))
        run_once(case_id=c.pk)
        self.assertEqual(list(Handoff.objects.filter(case=c).values_list('milestone__name', flat=True)), ['UAT passed'])

    def test_without_a_confirmed_plan_every_completed_milestone_still_reaches_finance(self):
        a, c = setup_case(username='billing-milestones-legacy')
        e = signed(a, c)
        complete_milestone(a, c.pk, 'Contract completion criterion', e['completion'].pk, rev(c))
        run_once(case_id=c.pk)
        self.assertTrue(Handoff.objects.filter(case=c, milestone__name='Contract completion criterion').exists())


class SignedSow:
    """The Costing line in PSL's way of working to a client-signed SOW (the PSL SOW test's own steps, with a split billed on signing)."""

    def signed_sow(self, *, finance=True):
        with mock.patch.object(test_psl_sow, 'STAGES', STAGES):
            f = self.make(sending=False)
            revision, version = self.reviewed_sow(f)
        if not finance:
            # The PM who records the signature holds no Finance permission at all.
            Grant.objects.filter(case=f['case'], user=f['actor'], action__startswith='finance.').update(active=False)
        sent = self.record_send(f, version)
        _, response = self.answer(f, revision, sent)
        return f, revision, version, response


for name in ('make', 'through_approvals', 'run_line', 'tola', 'key', 'scope', 'rows', 'estimates', 'proposal', 'approve_all',
             'address', 'reviewed_sow', 'record_send', 'answer'):
    setattr(SignedSow, name, getattr(test_psl_sow.PslLineTests, name))


class SignedBillingRecordTests(SignedSow, TestCase):
    def test_the_clients_signature_makes_the_billing_record_by_itself_without_finance_permission(self):
        f, revision, version, response = self.signed_sow(finance=False)
        case = f['case']
        coverage = BillingCoverage.objects.get(case=case)
        value = signed_billing.terms(coverage)
        self.assertEqual((coverage.contract, coverage.currency, coverage.amount_basis, coverage.completeness, coverage.version),
                         (value['contract'], 'NGN', 'fixed_contract_by_milestone', 'complete', 1))
        self.assertTrue(coverage.contract.endswith(f'-SOW-v{version.number}'))
        self.assertEqual((coverage.customer, coverage.reference), (value['customer'], value['reference']))
        self.assertEqual(coverage.actor, f['actor'])                      # the PM who recorded the signature; no Finance grant
        self.assertEqual(coverage.from_period, f'{response.created_at:%Y-%m}')
        self.assertEqual(coverage.evidence.source, f'psl:signed-sow-billing/v1:{response.pk}')
        self.assertEqual([(s['name'], s['amount'], s['on_signing']) for s in value['stages']],
                         [('Contract signed', '6237000.00', True), ('UAT passed', '8316000.00', False), ('Go-live', '6237000.00', False)])
        self.assertEqual(sum(Decimal(s['amount']) for s in value['stages']), Decimal('20790000'))
        self.assertEqual(value['signature'], {'id': response.evidence_id, 'sha256': response.evidence.sha256})
        made = Audit.objects.get(case=case, action='billing.coverage_created_from_signed_sow')
        self.assertEqual((made.actor, made.data['coverage'], made.data['text']),
                         (f['actor'], coverage.pk, 'Billing record created automatically from the signed SOW.'))
        self.assertFalse(Grant.objects.filter(case=case, user=f['actor'], action__startswith='finance.', active=True).exists())
        # A record a person registers keeps its reviewed terms: it is never read as one made from the signed SOW.
        self.assertIsNone(signed_billing.terms(BillingCoverage(case=case, evidence=f['sources']['policy_decision'], actor=f['actor'],
                                                               contract=coverage.contract, customer=coverage.customer, currency='NGN',
                                                               amount_basis=coverage.amount_basis)))

    def test_the_overview_counts_a_contract_once_from_the_day_the_client_signs(self):
        from apps.finance import overview_revenue
        from apps.pmo.models import Baseline

        f, _, _, _ = self.signed_sow()
        case, today = f['case'], timezone.localdate()
        total = signed_billing.record(case)[1]['total']

        def totals(period='7d', **days):
            return overview_revenue.read(f['actor'], period, days.get('start'), days.get('end'))['totals']
        self.assertFalse(Baseline.objects.filter(case=case, signed__isnull=False).exists())
        self.assertEqual((Decimal(totals()['signed']['value']), totals()['contracts_won']), (Decimal(total), 1))
        before = totals('custom', start=today - timedelta(days=9), end=today - timedelta(days=3))
        self.assertEqual((Decimal(before['signed']['value']), before['contracts_won']), (Decimal(0), 0))

    def test_the_overview_counts_a_project_with_its_baseline_once(self):
        from apps.finance import overview_revenue

        a, c = setup_case(username='overview-baseline')
        signed(a, c)
        price, record = {'currency': 'NGN', 'total': '500.00'}, {'currency': 'NGN', 'total': '900.00', 'signed_on': timezone.localdate().isoformat()}
        with mock.patch('apps.pmo.sow_document.signed_price', return_value=price), \
                mock.patch.object(signed_billing, 'record', return_value=(object(), record)):
            totals = overview_revenue.read(a, '7d', None, None)['totals']
        self.assertEqual((Decimal(totals['signed']['value']), totals['contracts_won']), (Decimal('500.00'), 1))

    def test_the_backfill_makes_one_record_for_a_signed_project_without_one_and_nothing_on_a_second_run(self):
        with mock.patch.object(signed_billing, 'create'):          # signed before this build: no record was made
            f, revision, version, response = self.signed_sow()
        case = f['case']
        self.assertFalse(BillingCoverage.objects.filter(case=case).exists())
        out = StringIO()
        call_command('create_signed_billing_records', stdout=out)  # a dry run lists it and makes nothing
        self.assertIn(f'Would make the billing record for {case.title}', out.getvalue())
        self.assertFalse(BillingCoverage.objects.filter(case=case).exists())
        call_command('create_signed_billing_records', '--apply', stdout=StringIO())
        coverage = BillingCoverage.objects.get(case=case)
        self.assertIsNotNone(signed_billing.terms(coverage))
        self.assertEqual(coverage.evidence.source, f'psl:signed-sow-billing/v1:{response.pk}')
        out = StringIO()
        call_command('create_signed_billing_records', '--apply', stdout=out)
        self.assertIn('Made 0 billing record(s).', out.getvalue())
        self.assertEqual(BillingCoverage.objects.filter(case=case).count(), 1)
        self.assertEqual(Audit.objects.filter(case=case, action='billing.coverage_created_from_signed_sow').count(), 1)


def finance_ready(f):
    """Finance's existing set-up for the invoice line and settlement (synthetic rules, as the factory and settlement tests use).

    The project's people already hold their roles (the actor is also Finance), so the role assignments stay as Costing pinned them."""
    from apps.policy.factory_routing_validators import COMPONENT
    from apps.policy.operator_drafts import draft_operator_policy
    from apps.policy.services import transition
    from tests.billing_helpers import policy
    from tests.settlement_helpers import FIXTURE

    a, c = f['actor'], f['case']
    decision = evidence(a, c, 'policy_decision', 'Synthetic Finance set-up for the invoice line (test data)')
    rules = json.loads(FIXTURE.read_text(encoding='utf-8'))
    rules['adapter']['recipient_id'] = a.pk
    for key, value in [('D05.decision_action_matrix', rules['review']), ('D08.adapter_contract_ref', rules['adapter']),
                       ('D08.duplicate_correction_rules', rules['identity']), ('D14.receipt_verification_source_ref', rules['source']),
                       ('D14.recorder_authority_ref', rules['recorder']), ('D14.allocation_rule_ref', rules['matching']),
                       ('D14.adjustment_correction_rule_refs', rules['reversals']), ('D14.legal_document_requirements', rules['legal'])]:
        policy(a, c, key, value)
    owners = {'definition': 'pmo-finance/v1', 'process_id': 'F30', 'activity': 'ACT10', 'method': 'native_finance_single_review/v1',
              'process_owner_id': a.pk, 'activity_owner_id': a.pk, 'policy_owner_id': a.pk, 'governance_resolver_id': a.pk}
    value = {'definition': 'pmo-finance/v1', 'max_steps': 40, 'max_tokens': 20000, 'tokens_per_call': 100, 'max_children': 100,
             'max_depth': 1, 'lease_seconds': 120, 'max_age_seconds': 86400, 'required_evidence_kinds': ['completion'],
             'information_resolver_id': a.pk, 'executor_id': a.pk, 'review_role': 'Finance', 'provider': 'synthetic_factory_v1',
             'enabled': True}
    for component, content in ((COMPONENT, owners), ('OPS.factory_execution', value)):
        config = draft_operator_policy(a, c.pk, component, content, decision.pk, timezone.now())
        transition(a, config.pk, 'validated')
        transition(a, config.pk, 'active')
    f['proof'] = evidence(a, c, 'invoice_review', 'Synthetic exact publication review evidence')


def engagement_start(f, start):
    """The project's engagement with its planned start (week 1 of the plan)."""
    from apps.pmo.engagement_models import EngagementDetails, EngagementRecord

    a, c = f['actor'], f['case']
    source = evidence(a, c, 'engagement_capture', 'Synthetic engagement capture (test data)')
    capture = EngagementRecord.objects.create(case=c, kind='capture', operation_key=str(uuid.uuid4()), data={'route': 'A'},
                                             evidence=source, actor=a)
    plan_source = evidence(a, c, 'plan', 'Synthetic project plan (test data)')
    EngagementDetails.objects.create(case=c, capture=capture, reference='ENG-1', plan=plan_source, evidence=plan_source, planned_start=start,
                                     actor=a, operation_key=str(uuid.uuid4()))


def paid(f, invoice, coverage, amount, ref):
    """Finance records the client's payment: the bank receipt, its verification, assignment and allocation to the sent invoice."""
    from apps.finance import cash
    from apps.finance.models import InvoiceIssue

    a, c = f['actor'], f['case']
    value = {'source': 'synthetic-bank', 'transaction_ref': ref, 'customer': coverage.customer, 'amount': amount, 'currency': 'NGN',
             'amount_basis': 'gross_including_tax', 'received_at': (timezone.now() - timedelta(hours=1)).isoformat()}
    receipt = cash.report(a, c.pk, evidence(a, c, 'cash_report', json.dumps(value)).pk, rev(c))
    lot = cash.verify(a, c.pk, receipt.pk, 'Finance', evidence(a, c, 'cash_verification', json.dumps(value)).pk, rev(c))
    cash.assign(a, c.pk, receipt.pk, coverage.pk, 'Finance', evidence(a, c, 'cash_correction', 'Synthetic receipt assignment').pk,
                'Synthetic evidenced receipt assignment', rev(c))
    cash.allocate(a, c.pk, lot.pk, InvoiceIssue.objects.get(invoice=invoice).pk, amount, 'match-' + ref, 'Finance',
                  evidence(a, c, 'cash_allocation', 'Synthetic allocation').pk, rev(c))


def on(day):
    """Finance looks on this day (the plain state and the alerts read the local date)."""
    from apps.finance import invoice_state

    return mock.patch.object(invoice_state.timezone, 'localdate', lambda value=None: timezone.localtime(value).date() if value else day)


class InvoicingFlowTests(SignedSow, TransactionTestCase):
    """Sending an invoice is an external effect outside any open transaction, so these run as transaction tests."""

    def adopt(self, f, revision, response):
        """Planning agrees the baseline from the client-signed SOW (as the Planning line does), so PMO can complete milestones."""
        from apps.pmo.commercial import adopt_signed
        from tests.signature_helpers import packet_for

        packet_for(f['actor'], f['case'], {'policy_decision': f['sources']['policy_decision'], 'signature': response.evidence}, revision)
        adopt_signed(f['actor'], f['case'].pk, revision.pk, response.pk, rev(f['case']))

    def ready(self, start):
        """Signed by the client's configured signer (as Planning needs to agree the baseline), with the plan's start and milestones."""
        from apps.pmo import commercial_client_response as witness
        from tests.signature_helpers import contract

        with mock.patch.object(test_psl_sow, 'STAGES', STAGES):
            f = self.make(sending=False)
            revision, version = self.reviewed_sow(f)
        sent = self.record_send(f, version)
        contract(f['actor'], f['case'], f['sources']['policy_decision'])
        record = witness.record
        with mock.patch.object(witness, 'record', lambda *args, **values: record(*args, **values, party_ref='synthetic-client')):
            _, response = self.answer(f, revision, sent)
        engagement_start(f, start)
        finance_ready(f)
        self.adopt(f, revision, response)
        plan(f['case'], response.evidence, [('Designs approved', 2, None), ('UAT passed', 3, STAGES[1]), ('Go-live', 1, STAGES[2])])
        return f, BillingCoverage.objects.get(case=f['case'])

    def invoice(self, f, coverage, handoff, reference):
        """Finance starts "Prepare an invoice" and the line prepares and drafts it, up to the Finance Lead's approval."""
        from apps.workflows import factory

        a, c = f['actor'], f['case']
        work = factory.start(a, c.pk, reference, coverage.pk, handoff.pk if handoff else None, reference, rev(c))
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.finding, 'Awaiting Finance review')
        return work

    def send(self, f, work):
        """Record an internal issue followed by the client's separate delivery evidence."""
        from apps.finance import invoice_sends, invoice_state
        import tempfile

        from adapters.factory_invoices import MockFactoryInvoiceAdapter
        from apps.workflows import factory
        from tests.obligation_helpers import factory_approve_identified

        factory_approve_identified({**f, 'work': work})
        with tempfile.TemporaryDirectory() as directory:
            factory.run_until_wait(work.pk, adapter=MockFactoryInvoiceAdapter(directory))
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        invoice = work.invoice
        self.assertEqual(invoice_state.of_invoice(invoice)['code'], 'issued')
        invoice_sends.record_sent(f['actor'], invoice.case_id, invoice.invoiceissue.pk, 'by_hand',
                                  'Test client', timezone.localdate())
        return invoice

    def alert_rows(self, f, kind):
        from apps.core import alerts

        return [row for row in alerts.items(f['actor']) if row['target_kind'] == kind]

    def test_from_the_signed_sow_to_a_paid_invoice(self):
        from apps.finance import invoice_state, project_money

        today = timezone.localdate()
        start = today + timedelta(days=7 - today.weekday())           # the plan starts next Monday
        f, coverage = self.ready(start)
        a, c = f['actor'], f['case']

        # The stage billed on signing is ready as soon as the record exists, and Finance is told.
        ready = self.alert_rows(f, 'invoice_ready')
        self.assertEqual([row['detail'] for row in ready],
                         ['The SOW is signed. Invoice ₦6,237,000 for Contract signed is ready to prepare.'])
        self.assertEqual(invoice_state.stage_list(c)[0]['state']['code'], 'ready')

        # Finance starts it from the record, with no milestone; it is due on signing, or the day it is sent if later.
        signing = self.invoice(f, coverage, None, 'INV-SIGNING')
        self.assertEqual((signing.invoice.amount, signing.invoice.due_date), (Decimal('6237000.00'), today))
        self.assertEqual(signing.preparation.result['due_basis'], 'signing')
        self.assertEqual(invoice_state.of_invoice(signing.invoice)['code'], 'draft')
        self.assertFalse(self.alert_rows(f, 'invoice_ready'))
        sent = self.send(f, signing)
        self.assertEqual(invoice_state.of_invoice(sent)['code'], 'sent')
        paid(f, sent, coverage, '2000000.00', 'tx-signing-1')
        self.assertEqual(invoice_state.of_invoice(sent)['code'], 'part_paid')
        paid(f, sent, coverage, '4237000.00', 'tx-signing-2')
        self.assertEqual(invoice_state.of_invoice(sent)['code'], 'paid')

        # PMO completes the milestones: the one that bills nothing never reaches Finance.
        complete_milestone(a, c.pk, 'Designs approved', evidence(a, c, 'completion', 'Designs approved by the client.').pk, rev(c))
        run_once(case_id=c.pk)
        self.assertFalse(Handoff.objects.filter(case=c).exists())
        complete_milestone(a, c.pk, 'UAT passed', evidence(a, c, 'completion', 'Client signed off UAT.').pk, rev(c))
        run_once(case_id=c.pk)
        handoff = Handoff.objects.get(case=c)
        self.assertEqual([row['detail'] for row in self.alert_rows(f, 'invoice_ready')],
                         ['UAT passed is complete. Invoice ₦8,316,000 is ready to prepare.'])

        # Its invoice is due on the milestone's planned end date: the Friday of week 5, as Planning shows it.
        uat = self.invoice(f, coverage, handoff, 'INV-UAT')
        planned = start + timedelta(days=5 * 7 - 3)
        self.assertEqual((uat.invoice.amount, uat.invoice.due_date), (Decimal('8316000.00'), planned))
        self.assertEqual(uat.preparation.result['due_basis'], 'planned_end')
        self.assertEqual(uat.invoice.payload['lines'], [{'stage': 'UAT passed', 'total': '8316000.00'}])
        self.assertNotEqual(uat.business_key, signing.business_key)    # one obligation per billing stage
        # The next milestone completing meanwhile does not disturb this stage's invoice: it reads its own milestone.
        complete_milestone(a, c.pk, 'Go-live', evidence(a, c, 'completion', 'The system went live.').pk, rev(c))
        run_once(case_id=c.pk)
        invoice = self.send(f, uat)
        state = invoice_state.of_invoice(invoice)
        self.assertEqual((state['code'], state['label'], state['due_date']), ('sent', 'Sent', planned))

        # Unpaid the day after: Overdue with its days, and one alert that stays one alert.
        client = signed_billing.terms(coverage)['client']
        with on(planned + timedelta(days=1)):
            state = invoice_state.of_invoice(invoice)
            self.assertEqual((state['code'], state['days_overdue']), ('overdue', 1))
            overdue = self.alert_rows(f, 'invoice_overdue')
            self.assertEqual([row['detail'] for row in overdue], [f'PSL-INV-{today.year}-0002 for {client} is 1 day overdue'])
        with on(planned + timedelta(days=3)):
            later = self.alert_rows(f, 'invoice_overdue')
            self.assertEqual([(row['key'], row['detail']) for row in later], [(overdue[0]['key'], f'PSL-INV-{today.year}-0002 for {client} is 3 days overdue')])
            money = {row['label']: row['state'] for row in project_money.projection(a, c)['rows']}
            self.assertEqual((money['UAT passed']['code'], money['UAT passed']['days_overdue']), ('overdue', 3))
            self.assertEqual(money['Contract signed']['code'], 'paid')
            self.assertEqual(money['Go-live']['code'], 'ready')
            self.assertIsNone(money['Designs approved'])
            paid(f, invoice, coverage, '8316000.00', 'tx-uat')
            self.assertEqual(invoice_state.of_invoice(invoice)['code'], 'paid')
            self.assertFalse(self.alert_rows(f, 'invoice_overdue'))

    def test_an_invoice_sent_after_its_planned_date_is_due_the_day_it_is_sent(self):
        from apps.finance import invoice_state

        today = timezone.localdate()
        start = today - timedelta(days=today.weekday() + 10 * 7)      # the plan started ten weeks ago: UAT passed was due in week 5
        f, coverage = self.ready(start)
        a, c = f['actor'], f['case']
        complete_milestone(a, c.pk, 'UAT passed', evidence(a, c, 'completion', 'Client signed off UAT.').pk, rev(c))
        run_once(case_id=c.pk)
        work = self.invoice(f, coverage, Handoff.objects.get(case=c), 'INV-LATE')
        self.assertEqual((work.invoice.due_date, work.preparation.result['due_basis']), (today, 'sent'))
        invoice = self.send(f, work)
        with on(today):
            self.assertEqual(invoice_state.of_invoice(invoice)['code'], 'sent')
        with on(today + timedelta(days=1)):                          # overdue from the next day: no payment window
            state = invoice_state.of_invoice(invoice)
            self.assertEqual((state['code'], state['days_overdue'], state['due_date']), ('overdue', 1, today))
        # Sent a day after it was drafted, it would be due the day it was sent.
        later = mock.Mock(created_at=invoice.invoiceissue.created_at + timedelta(days=1))
        self.assertEqual(signed_billing.due(invoice, later), today + timedelta(days=1))

    def test_a_milestone_that_bills_nothing_alerts_no_one(self):
        today = timezone.localdate()
        f, coverage = self.ready(today + timedelta(days=7 - today.weekday()))
        a, c = f['actor'], f['case']
        complete_milestone(a, c.pk, 'Designs approved', evidence(a, c, 'completion', 'Designs approved.').pk, rev(c))
        run_once(case_id=c.pk)
        self.assertFalse(Handoff.objects.filter(case=c).exists())
        # Only the stage billed on signing is ready; "Designs approved" bills nothing and tells Finance nothing.
        self.assertEqual([row['detail'] for row in self.alert_rows(f, 'invoice_ready')],
                         ['The SOW is signed. Invoice ₦6,237,000 for Contract signed is ready to prepare.'])

    def test_the_project_page_sends_the_money_totals_and_the_record_facts(self):
        from apps.core.factory_api import invoice_states
        from apps.core.models import ClientContactRevision
        from apps.core.project_journey import finance_facts

        today = timezone.localdate()
        f, coverage = self.ready(today + timedelta(days=7 - today.weekday()))
        a, c = f['actor'], f['case']
        ClientContactRevision.objects.create(case=c, purpose='billing', customer=coverage.customer, client_name='Client', name='Adaora Nwosu',
                                             email='adaora@example.test', role='Operations Director', number=1, actor=a,
                                             evidence=evidence(a, c, 'policy_decision', 'Synthetic contact proof (test data)'))
        # Contract signed is sent and paid in full; UAT passed is sent and unpaid; Go-live is not invoiced.
        signing = self.send(f, self.invoice(f, coverage, None, 'INV-SIGNING'))
        paid(f, signing, coverage, '6237000.00', 'tx-signing')
        complete_milestone(a, c.pk, 'UAT passed', evidence(a, c, 'completion', 'Client signed off UAT.').pk, rev(c))
        run_once(case_id=c.pk)
        self.send(f, self.invoice(f, coverage, Handoff.objects.get(case=c), 'INV-UAT'))

        facts = finance_facts(a, c)
        record = invoice_states.record(facts['record'])
        value = signed_billing.terms(coverage)
        self.assertEqual({key: record[key] for key in ('contract', 'invoiced', 'paid', 'left_to_invoice')},
                         {'contract': '20790000.00', 'invoiced': '14553000.00', 'paid': '6237000.00', 'left_to_invoice': '6237000.00'})
        self.assertEqual((record['reference'], record['version'], record['signed_on'], record['currency']),
                         (value['reference'], value['document_number'], today, 'NGN'))
        self.assertEqual((record['recorded_by'], record['contact'], record['plan_version']),
                         (a.get_full_name() or a.get_username(), {'name': 'Adaora Nwosu', 'role': 'Operations Director'}, None))
        self.assertEqual(record['approvers'], ['PM', 'PMO Lead', 'Finance Lead', 'CEO'])
        stages = invoice_states.stages(facts['billing'])
        self.assertEqual([(s['sent_on'], s['paid_on']) for s in stages], [(today, today), (today, None), (None, None)])
        self.assertEqual([s['state']['code'] for s in stages], ['paid', 'sent', 'waiting'])

        # A reader who only completes milestones sees no amount and no contact, and no figure turns into 0.
        self.assertEqual(facts['delivered'], 2)
        milestones = finance_facts(a, c, milestones_only=True)
        self.assertIsNone(milestones['delivered'])
        self.assertEqual([stage['state']['code'] for stage in milestones['billing']], ['paid', 'sent', 'waiting'])
        for stage in milestones['billing']:
            self.assertIsNone(stage['invoice_reference'])
            self.assertIsNone(stage['sent_on'])
            self.assertIsNone(stage['paid_on'])
            self.assertIsNone(stage['state']['paid'])
            self.assertIsNone(stage['state']['owed'])
        limited = milestones['record']
        self.assertEqual([limited[key] for key in ('contract', 'invoiced', 'paid', 'left_to_invoice', 'contact')], [None] * 5)
        self.assertEqual(limited['reference'], value['reference'])
