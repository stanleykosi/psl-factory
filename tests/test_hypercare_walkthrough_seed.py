"""Exercise the isolated fixture through the existing case and work commands."""

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.identity.models import Grant
from apps.pmo.models import DeliveryDossier, DeliverySource
from apps.policy.services import resolve, transition
from apps.workflows import factory_hypercare, factory_progress
from apps.workflows.models import FactoryProgress, FactoryWork
from tests import railway_hypercare_walkthrough_seed as seed
from tests.helpers import rev


class HypercareWalkthroughSeedTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.operator = get_user_model().objects.create_user('hypercare-walkthrough-operator')
        cls.sample = seed.prepare(cls.operator)

    def test_primary_continue_sample_is_a_separate_unprocessed_workspace(self):
        self.assertEqual(connection.vendor, 'postgresql')
        original = self.sample
        primary = seed.prepare(self.operator, scenario=seed.PRIMARY_CONTINUE)
        self.assertEqual(primary['case'], str(seed.PRIMARY_CASE_ID))
        for identity in ('work', 'case', 'dossier', 'candidate', 'release', 'acceptance', 'receipt', 'criteria_draft',
                         'criteria_proof', 'infrastructure_source', 'infrastructure_recorder'):
            self.assertNotEqual(primary[identity], original[identity], identity)
        self.assertFalse(primary['existing_work_preserved'])
        self.assertEqual(seed.prepare(self.operator), original | {'existing_work_preserved': True})
        self.assertEqual(seed.prepare(self.operator, scenario=seed.PRIMARY_CONTINUE),
                         primary | {'existing_work_preserved': True})
        work = FactoryWork.objects.get(pk=primary['work'], actor=self.operator)
        dossier = DeliveryDossier.objects.get(pk=primary['dossier'], case=work.case)
        self.assertEqual(work.status, 'configuration_needed')
        self.assertNotEqual(resolve(seed.COMPONENT, work.case).status, 'ACTIVE')
        self.assertFalse(dossier.sources.filter(kind='hypercare_engineering').exists())
        self.assertFalse(dossier.records.filter(kind='hypercare').exists())
        self.assertFalse(FactoryProgress.objects.filter(work=work).exists())
        self.client.force_login(self.operator)
        path = f'/api/v1/work/{work.pk}'
        self.assertIsNone(self.client.get(path + '/stability').json()['configuration_id'])
        self.assertNotIn('background', self.client.get(path).json()['actions'])

    def test_setup_hold_and_exact_failed_then_qualifying_observations(self):
        self.assertEqual(connection.vendor, 'postgresql')
        users = get_user_model().objects
        operator, sample = self.operator, self.sample
        work = FactoryWork.objects.get(pk=sample['work'])
        dossier = DeliveryDossier.objects.get(pk=sample['dossier'])
        path = f'/api/v1/work/{work.pk}'
        stability = path + '/stability'
        def post(endpoint, payload):
            return self.client.post(path + endpoint, payload, content_type='application/json')
        self.assertEqual(work.status, 'configuration_needed')
        self.assertNotEqual(resolve(seed.COMPONENT, work.case).status, 'ACTIVE')
        self.assertFalse(dossier.records.filter(kind='hypercare').exists())
        self.assertNotEqual(sample['infrastructure_recorder'], operator.pk)

        self.client.force_login(operator)
        start = self.client.get(stability).json()
        self.assertIsNone(start['configuration_id'])
        self.assertNotIn('Engineering', start['observation_owners'])
        self.assertNotIn('background', self.client.get(path).json()['actions'])
        for state in ('validated', 'active'):
            transition(operator, sample['criteria_draft'], state)
        self.assertEqual(self.client.get(stability).json()['configuration_id'], sample['criteria_draft'])
        self.assertIn('resume', self.client.get(path).json()['available_control'])
        self.assertEqual(post('/control', {'action': 'resume', 'expected_revision': work.revision}).status_code, 200)

        reader = users.create_user('hypercare-walkthrough-reader')
        Grant.objects.bulk_create([Grant(user=reader, case=work.case, action=action)
                                   for action in ('case.read', 'delivery.read', 'factory.read')])

        previous_source = None
        progress_id = None
        for result, count in (('not_met', 2), ('qualified', 0)):
            work.refresh_from_db()
            proof = sample['engineering_proofs'][result]
            values = {'owner': 'Engineering', 'configuration_id': sample['criteria_draft'],
                      'observed_at': timezone.now().isoformat(), 'confirmed': True, 'reference': proof['ref'],
                      'evidence_id': proof['id'], 'verify_sample': True, 'metrics': {'errors': count},
                      'expected_revision': work.revision, 'case_revision': rev(work.case)}
            if result == 'not_met':
                self.client.force_login(reader)
                self.assertNotIn('Engineering', self.client.get(stability).json()['observation_owners'])
                self.assertEqual(post('/stability', values).status_code, 403)
                self.assertFalse(dossier.sources.filter(kind='hypercare_engineering').exists())
                self.client.force_login(operator)

            recorded = post('/stability', values)
            self.assertEqual(recorded.status_code, 201, recorded.content)
            source = dossier.sources.filter(kind='hypercare_engineering').latest('pk')
            self.assertEqual((source.actor_id, source.evidence_id), (operator.pk, proof['id']))
            self.assertEqual(source.payload['metrics']['errors'], {'unit': 'count', 'value': count})
            work.refresh_from_db()
            advance = {'enabled': True, 'expected_revision': work.revision}
            activity_count = work.activities.count()
            assessment_count = dossier.records.filter(kind='hypercare').count()
            if result == 'not_met':
                self.client.force_login(reader)
                self.assertEqual(post('/background', advance).status_code, 403)
                self.client.force_login(operator)
                stale = post('/background', {**advance, 'expected_revision': work.revision - 1})
                self.assertEqual(stale.status_code, 409, stale.content)
                self.assertFalse(FactoryProgress.objects.filter(work=work).exists())
            else:
                self.assertEqual(FactoryProgress.objects.get(pk=progress_id).status, 'paused')
                self.assertIsNone(factory_progress.run_once())

            for _ in range(2):
                self.assertEqual(post('/background', advance).status_code, 202)
            progress = FactoryProgress.objects.get(work=work)
            if progress_id is not None:
                self.assertEqual(progress.pk, progress_id)
            progress_id = progress.pk
            self.assertEqual((progress.requested_by_id, progress.status), (operator.pk, 'queued'))
            self.assertEqual(work.activities.count(), activity_count)
            self.assertEqual(dossier.records.filter(kind='hypercare').count(), assessment_count)

            for _ in range(12):
                self.assertEqual(factory_progress.run_once(), progress_id)
                progress.refresh_from_db()
                if progress.status in {'waiting', 'finished'}:
                    break
            self.assertEqual(progress.status, 'waiting' if result == 'not_met' else 'finished')
            work.refresh_from_db()
            assessment = factory_hypercare.assessed(work)
            self.assertEqual(assessment.snapshot['sources']['Infrastructure'][0], sample['infrastructure_source'])
            self.assertEqual(assessment.snapshot['sources']['Engineering'][0], source.pk)
            self.assertEqual(assessment.snapshot['acceptance_id'], sample['acceptance'])
            self.assertEqual(assessment.snapshot['qualified'], count == 0)
            if result == 'not_met':
                self.assertEqual(work.status, 'waiting')
                self.assertIs(self.client.get(stability).json()['qualified'], False)
                previous_source, previous_assessment = source, assessment
                pause = post('/background', {'expected_revision': work.revision, 'enabled': False})
                self.assertEqual(pause.status_code, 202, pause.content)

        self.assertEqual(work.status, 'verified')
        verified = factory_hypercare.verify(work, operator)
        self.assertEqual(verified['hypercare'], assessment.pk)
        self.assertFalse(verified['deployment_authorized'])
        self.assertFalse(verified['financial_release_granted'])
        self.assertFalse(verified['closure_approved'])
        final = self.client.get(stability).json()
        self.assertTrue(final['qualified'])
        self.assertTrue(final['verified'])
        self.assertTrue(DeliverySource.objects.filter(pk=previous_source.pk).exists())
        self.assertTrue(dossier.records.filter(pk=previous_assessment.pk, snapshot__qualified=False).exists())
        self.assertEqual(dossier.records.filter(kind='hypercare').count(), 2)
        self.assertEqual(seed.prepare(operator), sample | {'existing_work_preserved': True})
