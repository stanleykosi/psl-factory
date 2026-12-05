"""5 Dec 2026: assigning a received bid needs no proof (the bid's own document is the evidence) and starts the PM's
costing work, with the PMO Lead recorded as who caused it. Real services and PostgreSQL."""
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

from apps.core.models import Audit
from apps.pmo import rfp_assignment_queue as queue
from apps.pmo.models import RFPAssignment
from apps.workflows.models import FactoryWork
from tests import test_presale_decisions as presale
from tests.helpers import rev
from tests.test_bid_pm_assignment import BidPmAssignmentTests

LINE = 'commercial/v1'


class BidAssignmentWorkTests(TestCase):
    # The organisation and the new bid, as the PM assignment tests set them up (borrowed, so those tests do not run again).
    setUp_organisation = presale.PresaleDecisionsTests.setUp
    url = presale.PresaleDecisionsTests.url
    read = presale.PresaleDecisionsTests.read
    send = presale.PresaleDecisionsTests.send
    draft = presale.PresaleDecisionsTests.draft
    review = presale.PresaleDecisionsTests.review
    in_force_rules = presale.PresaleDecisionsTests.in_force
    setUp = BidPmAssignmentTests.setUp
    fresh = BidPmAssignmentTests.fresh
    screen = BidPmAssignmentTests.screen

    def post(self, candidate, *, user=None, status=201, **extra):
        self.client.force_login(user or self.pat)
        response = self.client.post(f'{presale.BASE}/received-bids/{self.project.pk}/assignment', {
            'intake': self.bid.pk, 'revision': rev(self.project), 'candidate': candidate.pk, 'role': 'PMO Lead',
            'reason': 'Camala ran the last fintech bid.', **extra}, content_type='application/json')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def listed(self, user, queue_name):
        self.client.force_login(user)
        response = self.client.get(f'{presale.BASE}/work', {'queue': queue_name})
        self.assertEqual(response.status_code, 200, response.content)
        return [item['id'] for item in response.json()['items']]

    def test_assigning_needs_no_proof_and_uses_the_bid_document_as_the_evidence(self):
        self.assertNotIn('proofs', self.screen())
        self.post(self.camala)
        self.assertEqual(RFPAssignment.objects.get(intake=self.bid).evidence_id, self.bid.evidence_id)

    def test_a_request_that_still_carries_a_proof_is_refused_and_nothing_changes(self):
        self.post(self.camala, status=422, evidence=self.bid.evidence_id)
        self.post(self.camala, status=422, upload_id=1, checked=True)
        self.assertFalse(RFPAssignment.objects.filter(intake=self.bid).exists())
        self.assertFalse(FactoryWork.objects.filter(case=self.project).exists())

    def test_assigning_starts_the_costing_work_for_the_pm_and_records_the_pmo_lead_as_its_cause(self):
        self.post(self.camala)
        work = FactoryWork.objects.get(case=self.project)
        self.assertEqual((work.definition, work.actor_id, work.status), (LINE, self.camala.pk, 'ready'))
        self.assertEqual(work.request['reference'], 'REF-555-34')
        # Her Needs me and Started by me hold it; the PMO Lead's Needs me does not, and Active work shows it to him.
        self.assertIn(work.pk, self.listed(self.camala, 'needs_me'))
        self.assertIn(work.pk, self.listed(self.camala, 'mine'))
        self.assertNotIn(work.pk, self.listed(self.pat, 'needs_me'))
        self.assertIn(work.pk, self.listed(self.pat, 'active'))
        caused = Audit.objects.get(case=self.project, action='rfp.bid_work_started')
        self.assertEqual((caused.actor_id, caused.data['pm'], caused.data['work']), (self.pat.pk, self.camala.pk, work.pk))
        self.assertTrue(Audit.objects.filter(case=self.project, action='factory.started', actor=self.camala).exists())

    def test_the_work_is_not_started_twice(self):
        self.post(self.camala)
        self.assertIsNone(queue.start_bid_work(self.pat, self.fresh(self.camala), self.project,
                                               queue.bids().get(case=self.project)))
        self.assertEqual(FactoryWork.objects.filter(case=self.project, definition=LINE).count(), 1)

    def test_the_pmo_lead_taking_the_bid_gets_the_work_in_his_own_needs_me(self):
        self.post(self.pat)
        work = FactoryWork.objects.get(case=self.project)
        self.assertEqual(work.actor_id, self.pat.pk)
        self.assertIn(work.pk, self.listed(self.pat, 'needs_me'))

    def test_someone_outside_the_pmo_lead_role_still_cannot_assign_and_nothing_starts(self):
        self.post(self.camala, user=self.fin, status=403)
        self.post(self.camala, user=self.camala, status=404)
        self.assertFalse(RFPAssignment.objects.filter(intake=self.bid).exists())
        self.assertFalse(FactoryWork.objects.filter(case=self.project).exists())

    def run_backfill(self, *flags):
        out = StringIO()
        call_command('start_assigned_bid_work', '--tenant', self.project.tenant, *flags, stdout=out)
        return out.getvalue()

    def test_the_backfill_lists_without_apply_and_starts_with_it_once(self):
        with patch.object(queue, 'start_bid_work', return_value=None):
            self.post(self.camala)
        self.assertFalse(FactoryWork.objects.filter(case=self.project).exists())
        listing = self.run_backfill()
        self.assertIn('Would start costing work', listing)
        self.assertIn('Bvndle App', listing)
        self.assertFalse(FactoryWork.objects.filter(case=self.project).exists())
        applied = self.run_backfill('--apply')
        self.assertIn('Started costing work', applied)
        work = FactoryWork.objects.get(case=self.project)
        self.assertEqual((work.definition, work.actor_id), (LINE, self.camala.pk))
        self.assertIn(work.pk, self.listed(self.camala, 'needs_me'))
        self.assertEqual(Audit.objects.get(case=self.project, action='rfp.bid_work_started').actor_id, self.pat.pk)
        again = self.run_backfill('--apply')
        self.assertIn('Started: 0', again)
        self.assertEqual(FactoryWork.objects.filter(case=self.project).count(), 1)

    def test_the_backfill_ignores_a_bid_with_no_assignment(self):
        self.assertIn('Bids needing costing work: 0', self.run_backfill())
        self.assertFalse(FactoryWork.objects.filter(case=self.project).exists())
