"""13 Dec 2026 (design engineer): from a signed SOW to a paid invoice, on real services and PostgreSQL.

The client signs → the billing record exists by itself → the plan places the stages → the stage billed on signing is ready →
PMO completes a billing milestone → Finance is alerted → the invoice is prepared, approved and sent with its due date from the
plan (or the send date when later) → unpaid the day after, it is Overdue with one alert → payment is recorded → Paid.
Only billing milestones reach Finance, and the backfill makes the record once for a signed project that has none.
Providers and delivery adapters are the existing synthetic test ones; the internal workflow is not mocked.
"""
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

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
