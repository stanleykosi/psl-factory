import hashlib
from contextlib import contextmanager
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from tests import current_factory_checks as api
from apps.pmo import change_impacts, release_proofs

from adapters import case_uploads
from apps.agents.models import CaseUpload
from apps.core.models import Case
from apps.documents.models import Publication
from apps.identity.models import Grant
from apps.pmo.changes import impact
from apps.pmo.models import ChangeAuthorization, ChangeVersion
from apps.workflows import factory_change
from apps.workflows.models import FactoryWork
from tests import railway_change_impact_seed as seed
from tests.helpers import rev


class LocalObjectStorage:
    def __init__(self, objects=None):
        self.objects = {} if objects is None else objects
        self.reads = []

    @contextmanager
    def connection(self):
        yield self, 'test-private-files'

    def put_object(self, *, Bucket, Key, Body, ContentType):
        self.objects[Key] = Body

    def get_object(self, *, Bucket, Key):
        self.reads.append(Key)
        return {'Body': BytesIO(self.objects[Key])}


class ChangeImpactWalkthroughTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.trial = get_user_model().objects.create_user('psl-agent-trial')
        storage = LocalObjectStorage()
        with patch.object(case_uploads, 'storage_client', storage.connection):
            cls.sample = seed.prepare(cls.trial)
        cls.objects = storage.objects
        cls.workspace = Case.objects.get(pk=seed.CASE_ID)
        cls.version = ChangeVersion.objects.get(pk=cls.sample['version'])
        cls.work = FactoryWork.objects.get(pk=cls.sample['work'])

    def setUp(self):
        self.client.force_login(self.trial)
        self.storage = LocalObjectStorage(dict(self.objects))

    def fields(self):
        return {
            'action': 'assess', 'expected_revision': self.work.revision, 'case_revision': rev(self.workspace),
            'change_version_id': self.version.pk, 'contributor': 'Security', 'evidence': self.sample['evidence'],
            'note': 'Recorded from the sample Security owner statement and private assessment.',
            'cost_impact': False, 'timeline_impact': False, 'client_facing': False,
            'production_impact': None, 'scope_items': None,
            'outputs': {
                'discipline': self.sample['discipline'], 'timeline': 'The current dates are retained.',
                'cost_resource': 'Already included in the time set aside for review.',
                'risk': 'No new privacy exposure was reported.', 'dependency': 'The current provider remains required.',
            },
            'effort_person_days': self.sample['effort'], 'proof_upload': self.sample['upload'],
        }

    def test_latest_security_effort_and_private_proof_preserve_assessments_without_authorizing(self):
        self.assertEqual(connection.vendor, 'postgresql')
        with patch.dict('os.environ', {'RAILWAY_PROJECT_ID': seed.PREVIEW_PROJECT,
                                       'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance', seed.GUARD: '0',
                                       'PGDATABASE': 'isolated-preview'}):
            with self.assertRaisesMessage(RuntimeError, 'Normal change impact fixture guard'):
                seed.run()
        file = CaseUpload.objects.get(pk=self.sample['upload'])
        path = f'work/{self.work.pk}/change'
        with patch.object(case_uploads, 'storage_client', self.storage.connection):
            first = api.read(self, path)
            self.assertEqual(len(first['impact']), 4)
            self.assertIsNone(first['impact'][-1]['effort'])
            self.assertTrue(release_proofs.own_pdfs(self.trial, self.workspace).filter(pk=file.pk).exists())
            self.assertEqual(self.storage.reads, [])
            fields = self.fields()
            saved = api.send(self, path, fields, status=201)
            self.assertEqual(self.storage.reads, [file.key])
            after = api.read(self, path)
            self.assertEqual(after['impact'][-1]['effort'], '0.5')
            self.assertEqual(after['impact'][-1]['summary'], self.sample['discipline'])
            private = change_impacts.impact_rows(self.trial, self.workspace, self.version)[-1]['proof']
            self.assertEqual(private.pk, file.pk)
            self.assertEqual(self.storage.reads, [file.key])
            self.assertEqual(hashlib.sha256(case_uploads.read(private)).hexdigest(), file.sha256)
        latest = self.version.assessments.filter(contributor='Security').latest('pk')
        self.assertEqual(latest.impact_details['effort_person_days'], '0.5')
        self.assertEqual(latest.impact_details['private_proof'],
                         {'upload': file.pk, 'sha256': file.sha256, 'size': file.size})
        self.assertEqual(after['impact'][-1]['assessment_id'], latest.pk)
        self.assertEqual(saved['record_id'], latest.pk)
        self.assertEqual(self.version.assessments.count(), 5)
        self.assertEqual(list(self.version.assessments.exclude(pk=latest.pk).order_by('pk')
                              .values_list('pk', flat=True)), self.sample['initial'])
        ids, flags = impact(self.version)
        self.assertIn(latest.pk, ids)
        self.assertFalse(flags['cost_impact'])
        api.send(self, path, fields, status=409)
        self.assertEqual(self.version.assessments.count(), 5)
        self.assertFalse(self.version.decisions.exists())
        self.assertFalse(ChangeAuthorization.objects.filter(version=self.version).exists())
        self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())
        self.assertNotIn('private_proof', factory_change.report(self.work)['owner_impacts'][-1]['impact_details'])

        reader = get_user_model().objects.create_user('sample-impact-read-only')
        Grant.objects.bulk_create([Grant(case=self.workspace, user=reader, action=action) for action in (
            'case.read', 'change.read', 'factory.read', 'evidence.add',
        )])
        self.client.force_login(reader)
        shared = api.read(self, path)
        self.assertEqual(shared['impact'][-1]['effort'], '0.5')
        self.assertNotIn(file.name, str(shared))
        self.assertNotIn(file.key, str(shared))
        self.assertIsNone(change_impacts.impact_rows(reader, self.workspace, self.version)[-1]['proof'])
        self.assertFalse(release_proofs.own_pdfs(reader, self.workspace).filter(pk=file.pk).exists())

    def test_invalid_estimates_and_foreign_file_stop_before_any_proof_read_or_change(self):
        file = CaseUpload.objects.create(case=self.workspace, actor_id=self.sample['owner'],
            name='other-assessment.pdf', key='isolated-owner-file', sha256='a' * 64, size=100)
        fields = self.fields()
        with patch.object(case_uploads, 'storage_client', self.storage.connection):
            for value in ('-1', '0', 'NaN', '0.0001'):
                api.send(self, f'work/{self.work.pk}/change', {**fields, 'effort_person_days': value}, status=422)
            api.send(self, f'work/{self.work.pk}/change', {**fields, 'proof_upload': file.pk}, status=422)
        self.assertEqual(self.storage.reads, [])
        self.assertEqual(self.version.assessments.count(), 4)
