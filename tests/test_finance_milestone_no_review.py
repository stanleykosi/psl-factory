"""13 Dec 2026 (design engineer, finding 68): a completed milestone goes straight to Finance's inbox, with no hidden review.

Real services and PostgreSQL; the Finance delivery adapter is the in-process one used by the other milestone tests.
"""
from django.test import TransactionTestCase

from apps.finance.models import Handoff
from apps.finance.services import begin_invoice_preparation
from apps.pmo.services import complete_milestone
from apps.workflows.models import FactoryWork
from apps.workflows.native_station_models import NativeStation
from apps.workflows.services import run_once as deliver_milestone
from .helpers import rev, setup_case, signed


class FinanceMilestoneHandoffTests(TransactionTestCase):
    def test_finance_prepares_the_invoice_from_a_completed_milestone_without_a_review(self):
        actor, case = setup_case()
        proof = signed(actor, case)["completion"]
        milestone = complete_milestone(actor, case.pk, "UAT passed", proof.pk, rev(case))
        self.assertFalse(NativeStation.objects.filter(process="F34").exists())
        deliver_milestone(case_id=case.pk)
        handoff = Handoff.objects.get(milestone=milestone)
        preparation = begin_invoice_preparation(actor, case.pk, handoff.pk, rev(case))
        self.assertEqual(preparation.handoff_id, handoff.pk)
        self.assertFalse(FactoryWork.objects.filter(case=case, definition="process-handoff/v1").exists())
