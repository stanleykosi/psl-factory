from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from apps.policy.services import transition

from apps.pmo import delivery
from apps.pmo.models import GateRecord
from apps.workflows import factory, factory_delivery
from apps.workflows.models import FactoryWork
from tests.helpers import rev
from tests.railway_project_delivery_seed import prepare


class ProjectDeliveryWalkthroughTests(TestCase):
    def setUp(self):
        self.assertEqual(connection.vendor, 'postgresql')
        self.reviewer = get_user_model().objects.create_user('sample-project-delivery-reviewer')

    def test_missing_planning_owner_then_distinct_reviewer_with_exact_sources(self):
        sample = prepare(self.reviewer, 'planning')
        work = FactoryWork.objects.select_related('case', 'actor').get(pk=sample['work'])
        self.assertNotEqual(work.actor, self.reviewer)
        dossier = delivery.dossier_for(work.case, sample['dossier'])
        self.assertEqual(set(delivery.planning_inputs(dossier)['sources']), set(delivery.PLANNING))
        self.assertEqual(factory_delivery.planning_owners(work.case), [])
        self.assertIsNone(delivery.latest(dossier, 'planning_decision', False))

        self.client.force_login(self.reviewer)
        url = sample['decision_path']
        waiting = self.client.get(url)
        self.assertFalse(waiting.json()['verdicts'])
        self.assertIsNone(waiting.json()['latest_decision'])
        for state in ('validated', 'active'):
            transition(self.reviewer, sample['role_draft'], state)
        self.assertEqual(factory_delivery.planning_owners(work.case), [self.reviewer.pk])
        self.assertIn('approve', self.client.get(url).json()['verdicts'])

        decision = {'verdict': 'approve', 'expected_revision': work.revision,
                    'case_revision': rev(work.case), 'evidence_id': sample['planning_evidence'],
                    'packet': factory_delivery.projection(self.reviewer, work)['decision_packet'],
                    'note': 'Independently reviewed the current sample Planning sources.'}
        self.client.force_login(work.actor)
        self.assertFalse(self.client.get(url).json()['verdicts'])
        denied = self.client.post(url, decision, content_type='application/json')
        self.assertEqual(denied.status_code, 409, denied.content)
        self.assertIsNone(delivery.latest(dossier, 'planning_decision', False))

        self.client.force_login(self.reviewer)
        stale = self.client.post(url, decision | {'packet': '0' * 64}, content_type='application/json')
        self.assertIn(stale.status_code, (409, 422), stale.content)
        self.assertIsNone(delivery.latest(dossier, 'planning_decision', False))
        saved = self.client.post(url, decision, content_type='application/json')
        self.assertEqual(saved.status_code, 200, saved.content)
        accepted = delivery.approved_plan(dossier)
        self.assertEqual((accepted.actor, accepted.evidence_id), (self.reviewer, sample['planning_evidence']))
        self.assertEqual(accepted.snapshot, delivery.planning_inputs(dossier))
        self.assertIsNone(delivery.latest(dossier, 'release_ready', False))
        self.assertIsNone(delivery.latest(dossier, 'release_outcome', False))
        self.assertTrue(prepare(self.reviewer, 'planning')['existing_work_preserved'])
        self.assertEqual(delivery.approved_plan(dossier).pk, accepted.pk)

    def test_glpi_gate_stops_readiness_until_exact_approval_is_verified(self):
        sample = prepare(self.reviewer, 'glpi')
        work = FactoryWork.objects.select_related('case').get(pk=sample['work'])
        dossier = delivery.dossier_for(work.case, sample['dossier'])
        public = factory_delivery.projection(self.reviewer, work)
        self.assertEqual(public['checks']['planning_decision']['status'], 'ready')
        self.assertIn('glpi_ceo', public['checks']['release_evidence']['finding'])
        self.assertIsNone(delivery.latest(dossier, 'release_ready', False))

        self.client.force_login(self.reviewer)
        url = sample['delivery_path']

        def command(action, **fields):
            page = self.client.get(url)
            self.assertEqual(page.status_code, 200, page.content)
            body = {key: page.json()[key] for key in ('expected_revision', 'case_revision')}
            response = self.client.post(url, {**body, 'action': action, **fields}, content_type='application/json')
            self.assertEqual(response.status_code, 200, response.content)

        command('capture_gate', kind='glpi_ceo', reference=sample['release_reference'], evidence_id=sample['gate_evidence'])
        gate = GateRecord.objects.get(candidate=dossier.candidate, kind='glpi_ceo')
        self.assertEqual((gate.external_ref, gate.evidence_id, gate.source_owner),
                         (sample['release_reference'], sample['gate_evidence'], 'CEO'))
        self.assertFalse(gate.verifications.exists())
        self.assertContains(self.client.get(url), 'verify_gate')
        factory.run_until_wait(work.pk)
        self.assertIsNone(delivery.latest(dossier, 'release_ready', False))
        command('verify_gate', gate_id=gate.pk)
        self.assertEqual(gate.verifications.get().result['decision'], 'accepted')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        readiness = factory_delivery.prepared(work)
        self.assertIn(gate.pk, [pair[0] for pair in readiness.snapshot['glpi']])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertFalse(readiness.snapshot['deployment_authorized'])
        self.assertIsNone(delivery.latest(dossier, 'release_outcome', False))
