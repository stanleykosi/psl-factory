"""A project won on the Costing line's Bid outcome station (a direct outcome, no submission) can start Engagement (Route A)."""
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.core.factory_api import intake
from apps.pmo import engagement, rfp
from apps.pmo.models import RFPDisposition
from apps.workflows import factory_engagement as workflow
from apps.workflows.models import FactoryWork

from . import test_rfp as upstream
from .helpers import rev, setup_case

BASE = '/api/v1'


def direct(a, c, e, result='won'):
    """What the Costing line's station records: an outcome on the bid itself, then its disposition."""
    kwargs = dict(evidence_id=e['rfp_outcome'].pk) if result == 'won' else dict(evidence_id=None)
    outcome = rfp.outcome(a, c.pk, None, result, timezone.now(), 'Client', kwargs['evidence_id'], 'Client decision on the bid', rev(c), outside=True)
    lessons = None
    if result == 'lost':
        from apps.core.services import add_evidence
        lessons = add_evidence(a, c.pk, 'rfp_lessons', 'Reason the bid was lost', 'synthetic:lost').pk
    return rfp.dispose(a, c.pk, outcome.pk, lessons, rev(c))


class EngagementFromCostingWinTests(TestCase):
    def setUp(self):
        self.a, self.c, self.e, self.t, _ = upstream.fixture('AMG-RFP-2026-015')
        self.client.force_login(self.a)

    def start(self, case=None, **intake_body):
        case = case or self.c
        body = {'line': 'engagement/v1', 'case_id': str(case.pk), 'case_revision': rev(case), 'idempotency_key': 'ENG-DIRECT-1',
                'background': False, 'intake': intake_body}
        return self.client.post(f'{BASE}/work', body, content_type='application/json')

    def test_a_win_recorded_on_the_station_starts_engagement_with_the_bids_reference_and_no_typed_reference(self):
        disposition = direct(self.a, self.c, self.e)
        self.assertIsNone(disposition.outcome.submission_id)
        options = self.client.get(f'{BASE}/projects/{self.c.pk}/engagement-intake').json()
        self.assertEqual(options['won_dispositions'], [disposition.pk])
        self.assertEqual([(b['id'], b['reference'], b['evidence_id']) for b in options['won_bids']],
                         [(disposition.pk, 'AMG-RFP-2026-015', self.e['rfp_outcome'].pk)])
        self.assertEqual(options['won_bids'][0]['decided_on'], timezone.localdate().isoformat())
        # Route A with no decision picked and no reference typed: the one win and the bid's reference are used.
        response = self.start(route='A', evidence_id=self.e['rfp_outcome'].pk)
        self.assertEqual(response.status_code, 200, response.content)
        work = FactoryWork.objects.get(pk=response.json()['work_id'])
        capture = engagement.latest(self.c, 'capture')
        self.assertEqual((capture.data['route'], capture.data['reference'], capture.data['rfp_disposition']), ('A', 'AMG-RFP-2026-015', disposition.pk))
        self.assertEqual(work.request['reference'], 'AMG-RFP-2026-015')
        # The work reaches its first station: it reads the project and keeps planning inputs unknown.
        from apps.workflows import factory
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(workflow.native(work, self.a)['route'], 'A')
        self.assertNotEqual(work.status, 'failed')

    def test_a_typed_reference_is_ignored_and_a_chosen_decision_is_accepted(self):
        disposition = direct(self.a, self.c, self.e)
        body = {'line': 'engagement/v1', 'case_id': str(self.c.pk), 'case_revision': rev(self.c), 'idempotency_key': 'ENG-DIRECT-2',
                'background': False, 'reference': 'something-else',
                'intake': {'route': 'A', 'evidence_id': self.e['rfp_outcome'].pk, 'rfp_disposition': disposition.pk}}
        response = self.client.post(f'{BASE}/work', body, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(engagement.latest(self.c, 'capture').data['reference'], 'AMG-RFP-2026-015')

    def test_the_rfp_submission_win_still_starts_engagement(self):
        response = upstream.response(self.a, self.c, self.e)
        upstream.approve(self.a, self.c, self.e, response)
        submission = upstream.submit(self.a, self.c, self.e, self.t, response)
        outcome = rfp.outcome(self.a, self.c.pk, submission.pk, 'won', timezone.now(), 'Client', self.e['rfp_outcome'].pk, 'Won', rev(self.c))
        disposition = rfp.dispose(self.a, self.c.pk, outcome.pk, None, rev(self.c))
        reply = self.start(route='A', evidence_id=self.e['rfp_outcome'].pk)
        self.assertEqual(reply.status_code, 200, reply.content)
        self.assertEqual(engagement.latest(self.c, 'capture').data['rfp_disposition'], disposition.pk)
        self.assertEqual(self.client.get(f'{BASE}/projects/{self.c.pk}/engagement-intake').json()['won_bids'][0]['id'], disposition.pk)

    def test_a_lost_or_undecided_bid_is_refused_with_a_plain_reason(self):
        reply = self.start(route='A', evidence_id=self.e['rfp_outcome'].pk)
        self.assertEqual((reply.status_code, reply.json()['message']), (422, 'This project has no won bid yet.'))
        direct(self.a, self.c, self.e, 'lost')
        self.assertEqual(self.client.get(f'{BASE}/projects/{self.c.pk}/engagement-intake').json()['won_bids'], [])
        reply = self.start(route='A', evidence_id=self.e['rfp_outcome'].pk)
        self.assertEqual((reply.status_code, reply.json()['message']), (422, 'This project has no won bid yet.'))
        self.assertFalse(engagement.Record.objects.filter(case=self.c).exists())

    def test_another_projects_win_is_refused(self):
        other_a, other_c, other_e, _, _ = upstream.fixture('OTHER-RFP-1', context=setup_case(username='other-human'))
        other = direct(other_a, other_c, other_e)
        reply = self.start(route='A', evidence_id=self.e['rfp_outcome'].pk, rfp_disposition=other.pk)
        self.assertEqual(reply.status_code, 422, reply.content)
        self.assertIn('no won bid', reply.json()['message'])
        with self.assertRaises(ValidationError):
            engagement.capture(self.a, self.c.pk, 'A', self.e['rfp_outcome'].pk, 'AMG-RFP-2026-015', 'forged', other.pk)
        self.assertFalse(RFPDisposition.objects.filter(rfp__case=self.c).exists())

    def test_derived_reference_is_the_bids_and_without_a_bid_the_projects_own(self):
        from apps.core.models import Case
        self.assertEqual(engagement.derived_reference(self.c), 'AMG-RFP-2026-015')
        plain = Case(title='Atlas Meridian Global Ltd (AMG)', tenant='t', kind='project')
        self.assertEqual(engagement.derived_reference(plain), 'Atlas-Meridian-Global-Ltd-AMG')


class EngagementEndToEndFromCostingWinTests(TestCase):
    """The line runs end to end for a project won directly on the Costing line: start as Start work does, every station of
    the worker, each human decision by its role, the verified output and the Planning handoff."""

    def test_start_work_to_verified_output_and_planning_handoff(self):
        import json
        from pathlib import Path
        from apps.core.services import add_evidence
        from apps.policy.engagement_validators import ASSIGN, REGISTER
        from apps.workflows import factory
        from apps.workflows.models import FactoryActivity
        from .test_engagement_intake import activate

        a, c, e, _, _ = upstream.fixture('AMG-RFP-2026-015')
        self.client.force_login(a)
        policy = e['policy_decision']
        run = json.loads(Path('fixtures/factory-engagement.json').read_text())
        run.pop('classification')
        activate(a, c, 'OPS.factory_engagement_execution', run, policy)
        direct(a, c, e)
        # Start work: Route A with nothing typed.
        started = self.client.post(f'{BASE}/work', {'line': 'engagement/v1', 'case_id': str(c.pk), 'case_revision': rev(c),
            'idempotency_key': 'E2E-1', 'background': False, 'intake': {'route': 'A', 'evidence_id': e['rfp_outcome'].pk}},
            content_type='application/json')
        self.assertEqual(started.status_code, 200, started.content)
        work = FactoryWork.objects.get(pk=started.json()['work_id'])
        detail = f'{BASE}/work/{work.pk}/engagement'
        stations = []

        def run_worker(label):
            factory.run_until_wait(work.pk)
            work.refresh_from_db()
            done = list(FactoryActivity.objects.filter(work=work).order_by('pk').values_list('kind', 'status'))
            stations.append((label, work.status, done))

        # Stations before the first human decision: read the project, investigate, keep planning inputs unknown.
        values = json.loads(Path('fixtures/engagement-intake.json').read_text())
        activate(a, c, ASSIGN, values['assignment'], policy)
        activate(a, c, REGISTER, values['registration'], policy)
        run_worker('intake, investigation and planning packet')
        self.assertNotIn(work.status, ('failed', 'cancelled'))

        def decide(action, **fields):
            work.refresh_from_db()
            reply = self.client.post(detail, {'action': action, 'expected_revision': work.revision, 'case_revision': rev(c), **fields},
                                     content_type='application/json')
            self.assertEqual(reply.status_code, 201, reply.content)
            return reply.json()['record_id']

        panel = self.client.get(detail).json()
        self.assertEqual(panel['capture']['route'], 'A')
        self.assertEqual(panel['capture']['reference'], 'AMG-RFP-2026-015')
        self.assertIn('assign', panel['actions'])
        self.assertEqual(panel['managers'] and a.pk in [m['id'] for m in panel['managers']], True)
        assignment = decide('assign', pm_id=a.pk, role='PMO Lead', evidence_id=e['rfp_outcome'].pk, key='e2e-assign')
        run_worker('after the PM is confirmed')
        plan = add_evidence(a, c.pk, 'plan', 'Plan supplied by its owner', 'synthetic:plan')
        capture = self.client.get(detail).json()['capture']['id']
        details = decide('details', capture_id=capture, reference='AMG-RFP-2026-015', plan_id=plan.pk, evidence_id=e['rfp_outcome'].pk,
                         key='e2e-details', checked=True, planned_start=None, contact_id=None)
        registration = decide('register', role='PMO Lead', value='AMG-RFP-2026-015', plan_id=plan.pk, evidence_id=e['rfp_outcome'].pk,
                              key='e2e-register', details_id=details)
        run_worker('registration, verification and the Planning handoff')
        verified = self.client.get(detail).json()
        self.assertEqual((verified['assignment_id'], verified['registration_id']), (assignment, registration))
        self.assertIsNotNone(verified['planning_receipt_id'])
        self.assertIsNotNone(verified['planning_work_id'])
        self.assertEqual(workflow.verified_output(work)['registration'], registration)
        child = FactoryWork.objects.get(pk=verified['planning_work_id'])
        self.assertEqual((child.definition, child.case_id), ('planning/v1', c.pk))
        for label, status, done in stations:
            print('STATION', label, '->', status, done)
