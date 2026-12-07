"""5 Dec 2026: assigning a received bid needs no proof (the bid's own document is the evidence) and starts the PM's
costing work, with the PMO Lead recorded as who caused it. Real services and PostgreSQL."""
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

from apps.core.models import Audit
from apps.identity.models import Grant
from apps.identity.team_models import StaffMembership
from apps.pmo import commercial_intake, commercial_stations as stations, rfp_assignment_queue as queue
from apps.pmo.models import RFPAssignment
from apps.workflows import factory_views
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

    def test_assigning_requests_background_progress_so_the_line_moves_by_itself(self):
        self.post(self.camala)
        work = FactoryWork.objects.get(case=self.project)
        job = work.background_progress
        self.assertEqual((job.status, job.requested_by_id), ('queued', self.camala.pk))

    def test_a_refused_progress_request_keeps_the_assignment_and_is_recorded(self):
        from django.core.exceptions import ValidationError
        with patch('apps.workflows.factory_progress.set_progress', side_effect=ValidationError('Held for a test.')):
            self.post(self.camala)
        work = FactoryWork.objects.get(case=self.project)
        self.assertTrue(RFPAssignment.objects.filter(intake=self.bid).exists())
        self.assertFalse(hasattr(work, 'background_progress'))
        self.assertTrue(Audit.objects.filter(case=self.project, action='rfp.bid_work_progress_held', data__work=work.pk).exists())

    def test_the_assigned_pm_reads_the_bid_so_tola_can_draft_the_scope_from_it(self):
        """6 Dec 2026: a PMO member reads the bid of a project they manage (the live 'no records for Tola' error)."""
        from apps.pmo import bid_sharing, sow_document
        with self.assertRaises(Exception):
            bid_sharing.available(self.camala, self.project)   # not her project yet
        self.post(self.camala)
        from django.contrib.auth import get_user_model
        camala = get_user_model().objects.get(pk=self.camala.pk)   # a fresh request's user (the PM projects are cached per object)
        self.assertTrue(bid_sharing.available(camala, self.project).filter(case=self.project).exists())
        keys = [row['key'] for row in sow_document.carried_forward(camala, self.project, None)]
        self.assertTrue({'bid_document', 'bid_intake'} & set(keys), keys)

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

    def inputs(self):
        work = FactoryWork.objects.get(case=self.project)
        return work, commercial_intake.read(self.camala, self.project, commercial_intake.latest(self.project))

    def test_with_psl_template_the_work_opens_at_scope(self):
        template = commercial_intake.psl_template(self.project)   # the organisation's setup loaded it on every project
        self.assertIsNotNone(template)
        self.post(self.camala)
        work, data = self.inputs()
        self.assertEqual(data['template_id'], template.pk)
        self.assertEqual([k for k, v in data.items() if v is not None], ['template_id'])
        self.assertTrue(stations.psl_line(self.project, data))
        self.assertTrue(stations.before_costing(work, data).startswith('Scope:'))
        self.client.force_login(self.camala)
        read = self.client.get(f'/api/v1/work/{work.pk}/sow').json()
        self.assertTrue(read['psl_layout'])

    def without_psl_template(self):
        return patch.object(commercial_intake, 'psl_template', return_value=None)

    def test_without_psl_template_the_old_flow_says_so(self):
        with self.without_psl_template():
            self.post(self.camala)
            work, data = self.inputs()
            self.assertIsNone(data['template_id'])
            self.assertFalse(stations.psl_line(self.project, data))
            self.assertIn('no PSL SOW template', stations.no_template_note(self.project))
            self.client.force_login(self.camala)
            self.assertFalse(self.client.get(f'/api/v1/work/{work.pk}/sow').json()['psl_layout'])
        self.assertEqual(stations.no_template_note(self.project), '')

    def run_psl_line(self, *flags):
        out = StringIO()
        call_command('put_bid_work_on_psl_line', '--tenant', self.project.tenant, *flags, stdout=out)
        return out.getvalue()

    def test_the_psl_line_backfill_lists_applies_once_and_changes_only_the_template(self):
        with self.without_psl_template():
            self.post(self.camala)
            self.assertIn('Bids to put on the PSL line: 0', self.run_psl_line())   # no template on the project yet
        template = commercial_intake.psl_template(self.project)
        listing = self.run_psl_line()
        self.assertIn('Would put on the PSL line', listing)
        self.assertIsNone(self.inputs()[1]['template_id'])
        applied = self.run_psl_line('--apply')
        self.assertIn('Changed: 1', applied)
        work, data = self.inputs()
        self.assertEqual(data['template_id'], template.pk)
        self.assertEqual([k for k, v in data.items() if v is not None], ['template_id'])
        audit = Audit.objects.get(case=self.project, action='rfp.bid_work_put_on_psl_line')
        self.assertEqual(audit.actor_id, self.camala.pk)
        self.assertIn('Changed: 0', self.run_psl_line('--apply'))
        self.assertEqual(Audit.objects.filter(case=self.project, action='rfp.bid_work_put_on_psl_line').count(), 1)

    def waiting_count(self, user):
        self.client.force_login(user)
        response = self.client.get(f'{presale.BASE}/work/counts')
        self.assertEqual(response.status_code, 200, response.content)
        return next(row['observed'] for row in response.json()['queues'] if row['key'] == 'waiting')

    def test_the_assigner_waits_on_the_pms_open_costing_work_and_the_pm_does_not(self):
        self.post(self.camala)
        work = FactoryWork.objects.get(case=self.project)
        self.assertIn(work.pk, self.listed(self.pat, 'waiting'))
        self.assertIn(work.pk, self.listed(self.pat, 'active'))
        self.assertEqual(self.waiting_count(self.pat), 1)
        self.assertNotIn(work.pk, self.listed(self.camala, 'waiting'))
        self.assertIn(work.pk, self.listed(self.camala, 'needs_me'))
        self.assertEqual(self.waiting_count(self.camala), 0)

    def test_the_pmo_lead_who_took_the_bid_himself_is_not_waiting_on_himself(self):
        self.post(self.pat)
        work = FactoryWork.objects.get(case=self.project)
        self.assertNotIn(work.pk, self.listed(self.pat, 'waiting'))
        self.assertEqual(self.waiting_count(self.pat), 0)

    def test_finished_work_drops_out_of_the_assigners_waiting(self):
        self.post(self.camala)
        work = FactoryWork.objects.get(case=self.project)
        FactoryWork.objects.filter(pk=work.pk).update(status='cancelled')
        self.assertNotIn(work.pk, self.listed(self.pat, 'waiting'))
        self.assertEqual(self.waiting_count(self.pat), 0)

    def test_a_reassigned_bid_is_awaited_by_the_new_assigner_only(self):
        self.post(self.camala)
        work = FactoryWork.objects.get(case=self.project)
        first = RFPAssignment.objects.get(intake=self.bid)
        RFPAssignment.objects.create(intake=self.bid, pm=self.camala, role=first.role, authority=first.authority,
                                     evidence=first.evidence, note='Reassigned.', actor=self.ada)
        self.assertNotIn(work.pk, self.listed(self.pat, 'waiting'))
        self.assertEqual(self.waiting_count(self.pat), 0)
        # Reading is the shared scope's job (the next test); here the rule names the new assigner as the one waiting.
        marked = factory_views.with_bid_assigner(FactoryWork.objects.filter(pk=work.pk)).get()
        self.assertTrue(factory_views.bid_work_waits(marked, self.ada))
        self.assertFalse(factory_views.bid_work_waits(marked, self.pat))

    def test_an_assigner_who_can_no_longer_read_the_work_does_not_see_it_waiting(self):
        self.post(self.camala)
        work = FactoryWork.objects.get(case=self.project)
        self.assertIn(work.pk, self.listed(self.pat, 'waiting'))
        Grant.objects.filter(case=self.project, user=self.pat).update(active=False)
        StaffMembership.objects.filter(user=self.pat).update(active=False)
        self.assertNotIn(work.pk, self.listed(self.pat, 'waiting'))
        self.assertEqual(self.waiting_count(self.pat), 0)
