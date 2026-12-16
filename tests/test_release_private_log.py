import hashlib
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from apps.pmo import release_proofs
from tests import current_factory_checks as api

from apps.agents.models import CaseUpload
from apps.core.models import Case
from apps.pmo.delivery import valid_release
from apps.pmo.models import DeliveryDossier
from apps.workflows.models import FactoryWork
from tests.helpers import rev
from tests import railway_release_escalation_walkthrough_seed as seed


class ReleasePrivateLogTests(TestCase):
    def test_select_exact_private_pdf_and_keep_original_release_scope(self):
        self.assertEqual(connection.vendor, 'postgresql')
        users = get_user_model().objects
        actor = users.create_user('sample-release-pdf-operator')
        reader = users.create_user('sample-release-pdf-reader')
        objects = {}
        with patch('adapters.case_uploads.put', side_effect=objects.__setitem__):
            sample = seed.prepare_case(actor, 'release_file')
        self.assertEqual(seed.prepare_case(actor, 'release_file'), sample | {'preserved': True})
        work = FactoryWork.objects.select_related('case').get(pk=sample['work'])
        case = work.case
        seed.grant(case, reader, ('case.read', 'factory.read', 'delivery.read'))
        upload = CaseUpload.objects.get(pk=sample['private_log'])
        data = objects[upload.key]
        self.assertEqual(hashlib.sha256(data).hexdigest(), sample['file_sha256'])
        other = CaseUpload.objects.create(case=case, actor=reader, name='restricted-other.pdf', key='test-release-other',
                                          size=len(data), sha256=upload.sha256)
        wrong_case = Case.objects.create(tenant=case.tenant, title='Grounded different fixture workspace', synthetic=True)
        wrong = CaseUpload.objects.create(case=wrong_case, actor=actor, name='different-workspace.pdf', key='test-release-wrong',
                                          size=len(data), sha256=upload.sha256)
        self.client.force_login(actor)
        events = f'work/{work.pk}/stability/events'
        self.assertTrue(api.read(self, events)['can_record_release'])
        available = list(release_proofs.own_pdfs(actor, case))
        self.assertIn(upload, available)
        self.assertNotIn(other, available)
        self.assertNotIn(wrong, available)
        payload = {'action': 'release', **api.versions(work),
            'readiness_id': sample['readiness'], 'released_at': sample['released_at'],
            'environment': sample['environment'], 'reference': sample['reference'],
            'evidence_id': sample['evidence'], 'note': sample['note']}
        dossier = DeliveryDossier.objects.get(pk=sample['dossier'])
        with patch('adapters.case_uploads.read', return_value=b'invalid') as storage:
            for invalid in (other.pk, wrong.pk, upload.pk):
                api.send(self, events, payload | {'private_log_id': invalid}, status=422)
                self.assertFalse(dossier.records.filter(kind='release_outcome').exists())
            storage.assert_called_once_with(upload)
        with patch('adapters.case_uploads.read', return_value=data) as storage:
            api.send(self, events, payload | {'private_log_id': upload.pk}, status=201)
            storage.assert_called_once_with(upload)
        outcome = valid_release(dossier)
        self.assertEqual(outcome.data['private_log'], {'upload': upload.pk, 'sha256': upload.sha256, 'size': upload.size})
        self.assertEqual(outcome.evidence_id, sample['evidence'])
        self.assertFalse(outcome.snapshot['deployment_dispatched'])
        self.assertEqual(dossier.records.filter(kind='release_outcome').count(), 1)
        pins = {dossier.pk: outcome.data['private_log']}
        self.assertEqual(release_proofs.accessible_pdfs(case, actor, pins)[dossier.pk], upload)
        self.client.force_login(reader)
        summary = api.read(self, events)
        self.assertNotIn(seed.FILE_NAME, str(summary))
        self.assertNotIn(upload.key, str(summary))
        self.assertEqual(release_proofs.accessible_pdfs(case, reader, pins), {})
