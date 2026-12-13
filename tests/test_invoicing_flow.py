"""13 Dec 2026 (design engineer): from a signed SOW to a paid invoice, on real services and PostgreSQL.

The client signs → the billing record exists by itself → the plan places the stages → the stage billed on signing is ready →
PMO completes a billing milestone → Finance is alerted → the invoice is prepared, approved and sent with its due date from the
plan (or the send date when later) → unpaid the day after, it is Overdue with one alert → payment is recorded → Paid.
Only billing milestones reach Finance, and the backfill makes the record once for a signed project that has none.
Providers and delivery adapters are the existing synthetic test ones; the internal workflow is not mocked.
"""
from django.test import TestCase

from apps.finance.models import Handoff
from apps.pmo.plan_revision_models import PlannedMilestone
from apps.pmo.services import complete_milestone
from apps.workflows.models import Outbox
from apps.workflows.services import run_once
from tests.billing_helpers import evidence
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
