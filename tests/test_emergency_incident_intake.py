from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from apps.core.models import Case
from apps.core.services import add_evidence
from apps.documents.models import Publication
from apps.identity.models import Grant
from apps.pmo import emergencies as native
from apps.pmo.models import ChangeRequest, EmergencyAuthorization, EmergencyOutcome, EmergencyProfile
from apps.workflows import factory_emergency
from apps.workflows.factory_emergency_intake import PROFILE_INPUTS, REQUESTED
from apps.workflows.models import FactoryWork
from tests import railway_emergency_incident_seed as seed
from tests.helpers import rev, setup_case


class EmergencyIncidentIntakeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.viewer = get_user_model().objects.create_user('psl-agent-trial')
        cls.sample = seed.prepare(cls.viewer)
        cls.case = Case.objects.get(pk=seed.CASE_ID)

    def setUp(self):
        self.client.force_login(self.viewer)

    def request_fields(self):
        response = self.client.get(self.sample['start'])
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.sample['incident'], [item['id'] for item in response.json()['incidents']])
        self.assertNotIn('audience', response.json())
        return {'request_id': str(uuid4()), 'incident_id': self.sample['incident'],
                'module': self.sample['module'], 'plan': self.sample['plan'], 'revision': response.json()['revision']}

    def post_json(self, url, fields):
        return self.client.post(url, fields, content_type='application/json')

    def requested(self):
        response = self.post_json(self.sample['start'], self.request_fields())
        self.assertEqual(response.status_code, 201, response.content)
        version = ChangeRequest.objects.get(case=self.case).current
        self.assertEqual(response.json()['version_id'], version.pk)
        return version, f"{self.sample['start']}/{version.pk}"

    def test_exact_incident_creates_one_request_then_unknown_classification_and_work(self):
        self.assertEqual(connection.vendor, 'postgresql')
        with patch.dict('os.environ', {'RAILWAY_PROJECT_ID': seed.PREVIEW_PROJECT,
                                       'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
                                       'PGDATABASE': 'isolated-preview', seed.GUARD: '0'}):
            with self.assertRaisesMessage(RuntimeError, 'Emergency incident fixture guard'):
                seed.run()
        fields = self.request_fields()
        outsider, other = setup_case(username='sample-other-incident-owner')
        foreign = add_evidence(outsider, other.pk, 'incident', 'Confidential foreign incident detail', 'synthetic:other')
        invalid = self.post_json(self.sample['start'], {**fields, 'incident_id': foreign.pk})
        self.assertContains(invalid, 'Choose available incident evidence for this project.', status_code=422)
        self.assertNotContains(invalid, foreign.body, status_code=422)
        self.assertFalse(ChangeRequest.objects.filter(case=self.case).exists())
        response = self.post_json(self.sample['start'], fields)
        self.assertEqual(response.status_code, 201, response.content)
        following = f"{self.sample['start']}/{response.json()['version_id']}"
        version = ChangeRequest.objects.get(case=self.case).current
        self.assertEqual((version.actor_id, version.category, version.incident_id),
                         (self.viewer.pk, 'Emergency', self.sample['incident']))
        self.assertEqual((version.description, version.evidence.body), (self.sample['plan'], self.sample['plan']))
        self.assertEqual(self.case.audit.filter(action=REQUESTED).count(), 1)
        self.assertFalse(FactoryWork.objects.filter(case=self.case).exists())
        self.assertFalse(EmergencyProfile.objects.filter(version=version).exists())
        self.assertEqual(self.post_json(self.sample['start'], fields).json(), response.json())
        duplicate = self.post_json(self.sample['start'], {**fields, 'plan': fields['plan'] + ' Unreviewed edit.'})
        self.assertContains(duplicate, 'This request already recorded another plan.', status_code=422)
        self.assertEqual(ChangeRequest.objects.get(case=self.case).versions.count(), 1)

        page = self.client.get(following).json()
        self.assertEqual(page['plan'], self.sample['plan'])
        self.assertTrue(page['can_classify'])
        self.assertIsNone(page['profile_id'])
        classification = {'revision': page['revision'], 'candidate_id': self.sample['candidate'],
                          'evidence_id': self.sample['classification'], 'p1': None, 'critical_production': None,
                          'note': 'The exact source records neither classification as confirmed.'}
        no_evidence = self.post_json(following, {**classification, 'evidence_id': None})
        self.assertEqual(no_evidence.status_code, 422)
        self.assertFalse(EmergencyProfile.objects.filter(version=version).exists())
        Grant.objects.filter(case=self.case, user=self.viewer, action='emergency.manage').update(active=False)
        self.assertEqual(self.post_json(following, classification).status_code, 403)
        Grant.objects.filter(case=self.case, user=self.viewer, action='emergency.manage').update(active=True)
        executed = self.post_json(following, classification)
        self.assertEqual(executed.status_code, 201, executed.content)
        work = FactoryWork.objects.get(case=self.case, definition=factory_emergency.DEFINITION)
        self.assertEqual(self.client.get(following).json()['work_id'], work.pk)
        profile, data = factory_emergency.source(work, self.viewer)
        self.assertEqual((profile.version_id, profile.candidate_id, profile.evidence_id),
                         (version.pk, self.sample['candidate'], self.sample['classification']))
        self.assertEqual((profile.critical_production, profile.p1), (None, None))
        self.assertEqual(data['inputs'], PROFILE_INPUTS)
        self.assertIn('explicit incident P1 basis', factory_emergency.report(work, self.viewer)['finding'])
        self.assertEqual(self.post_json(following, classification).status_code, 201)
        self.assertEqual(FactoryWork.objects.filter(case=self.case).count(), 1)
        self.assertEqual(EmergencyProfile.objects.filter(version=version).count(), 1)
        self.assertFalse(profile.decisions.exists())
        self.assertFalse(EmergencyAuthorization.objects.filter(profile=profile).exists())
        self.assertFalse(EmergencyOutcome.objects.filter(profile=profile).exists())
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())

    def test_api_incident_and_classification_pin_the_original_request(self):
        url = f'/api/v1/projects/{self.case.pk}/emergency-intake'
        options = self.client.get(url).json()
        self.assertIn(self.sample['incident'], [row['id'] for row in options['incidents']])
        request = {'revision': options['revision'], 'request_id': str(uuid4()), 'incident_id': self.sample['incident'],
                   'module': self.sample['module'], 'plan': self.sample['plan']}
        response = self.client.post(url, request, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.client.post(url, request, content_type='application/json').json(), response.json())
        version_id = response.json()['version_id']
        exact_url = f'{url}/{version_id}'
        classification = self.client.get(exact_url).json()
        self.assertEqual(classification['incident_id'], self.sample['incident'])
        self.assertIn(self.sample['candidate'], [row['id'] for row in classification['candidates']])
        command = {'revision': classification['revision'], 'candidate_id': self.sample['candidate'],
                   'evidence_id': self.sample['classification'], 'p1': None, 'critical_production': None,
                   'note': 'Source classification remains unknown'}
        started = self.client.post(exact_url, command, content_type='application/json')
        self.assertEqual(started.status_code, 201, started.content)
        work = FactoryWork.objects.get(case=self.case)
        self.assertEqual(self.client.get(exact_url).json()['work_id'], work.pk)
        source, _ = factory_emergency.source(work, self.viewer)
        self.assertEqual((source.p1, source.critical_production), (None, None))
        selected = self.client.get(f'/api/v1/projects/{self.case.pk}/intake-sources', {
            'line': 'pmo-emergency/v1', 'field': 'profile_id',
        }).json()
        self.assertEqual([row['id'] for row in selected['items']], [source.pk])
        self.assertFalse(EmergencyAuthorization.objects.filter(profile=source).exists())

    def test_exact_existing_native_profile_resumes_and_rejects_an_unrelated_selection(self):
        version, following = self.requested()
        profile = native.capture_profile(self.viewer, self.case.pk, version.pk, self.sample['candidate'],
            None, None, self.sample['classification'], 'Classification proof previously recorded.', rev(self.case))
        page = self.client.get(following).json()
        self.assertEqual(page['profile_id'], profile.pk)
        self.assertIsNone(profile.p1)
        self.assertIsNone(profile.critical_production)
        fields = {'profile_id': profile.pk + 1, 'revision': page['revision']}
        invalid = self.post_json(following, fields)
        self.assertContains(invalid, 'The classification changed.', status_code=422)
        self.assertFalse(FactoryWork.objects.filter(case=self.case).exists())
        accepted = self.post_json(following, {**fields, 'profile_id': profile.pk})
        self.assertEqual(accepted.status_code, 201, accepted.content)
        current = FactoryWork.objects.get(case=self.case)
        self.assertEqual(factory_emergency.source(current, self.viewer)[0].pk, profile.pk)
        self.assertEqual(EmergencyProfile.objects.filter(version=version).count(), 1)
        self.assertEqual(self.client.get(following).json()['work_id'], current.pk)

    def test_report_preparation_waits_for_an_explicit_audience_after_native_retrospective(self):
        from tests.test_factory_emergency import FactoryEmergencyTests

        entry = FactoryEmergencyTests()
        entry.setUp()
        entry.inputs['audience'] = None
        _, _, record = entry.ready_work()
        entry.advance()
        self.assertEqual(factory_emergency.report(entry.work)['retrospective_record'], record.pk)
        self.assertIn('Choose the retrospective report template and audience', entry.work.finding)
        self.assertIsNone(factory_emergency.document(entry.work))
        self.assertFalse(Publication.objects.filter(factory_work=entry.work).exists())
        entry.inputs['audience'] = 'client'
        factory_emergency.correct(entry.actor, entry.work.pk, entry.work.revision, rev(entry.case),
                                  entry.profile.pk, entry.inputs, 'Select the sample report’s audience explicitly.')
        entry.advance()
        self.assertEqual(factory_emergency.document(entry.work).audience, 'client')
        self.assertFalse(Publication.objects.filter(factory_work=entry.work).exists())
