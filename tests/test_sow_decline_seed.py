"""Observed decline and correction on the same native internal delivery receipt."""

from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.agents.models import AgentJob, CaseUpload
from apps.core.models import Case
from apps.documents.delivery import run_publication_once
from apps.documents.models import Publication, PublicationJob, PublicationReceipt
from apps.pmo import commercial_client_response as domain
from apps.pmo.models import BaselineAdoption, ClientResponse
from tests import railway_sow_decline_seed as seed
from tests.helpers import rev
from tests.test_commercial_client_response import PrivateStore


class SowDeclineFixtureTests(TestCase):
    def test_browser_actions_record_decline_and_correction_without_superseding_delivery(self):
        self.assertEqual(connection.vendor, 'postgresql')
        recorder = get_user_model().objects.create_user(seed.RECORDER)
        sample = seed.prepare(recorder)
        case = Case.objects.get(pk=sample['case'])
        repeated = seed.prepare(recorder)
        self.assertTrue(repeated['preserved'])
        self.assertEqual(repeated['version'], sample['version'])
        for model in (Publication, PublicationJob, PublicationReceipt, CaseUpload, ClientResponse, BaselineAdoption, AgentJob):
            self.assertFalse(model.objects.exists(), model.__name__)
        with self.assertRaisesMessage(ValidationError, 'exact client delivery receipt'):
            domain.receipt_for(case, sample['proposal'], 0)

        self.client.force_login(recorder)
        from apps.documents.controlled import reserve_publication
        from tests import current_factory_checks as api
        path = f'projects/{case.pk}/commercial-response'
        self.assertEqual(sample['response'], '/api/v1/' + path)
        self.assertTrue(api.read(self, path)['can_record'])
        reserve_publication(recorder, case.pk, sample['version'], rev(case))
        self.assertTrue(run_publication_once(case_id=case.pk))
        receipt = PublicationReceipt.objects.get(publication__version_id=sample['version'])
        self.assertEqual(receipt.recipient_id, recorder.pk)
        self.assertEqual(receipt.payload_sha256, sample['document_sha256'])
        replied_at = timezone.now().isoformat()

        def observe(variant, predecessor):
            proof = seed.sample_proof(sample, receipt.pk, variant)
            self.assertIn(str(receipt.pk).encode(), proof)
            upload = self.client.post(sample['response'] + '/files', {'case_revision': rev(case),
                'file': SimpleUploadedFile(seed.PROOF_NAMES[variant], proof)})
            self.assertEqual(upload.status_code, 201, upload.content[:500])
            source = CaseUpload.objects.get(case=case, actor=recorder, name=seed.PROOF_NAMES[variant])
            self.assertEqual(upload.json()['id'], source.pk)
            api.send(self, path, {'action': 'witness', 'case_revision': rev(case), 'revision_id': sample['proposal'],
                'operation_key': str(uuid4()), 'predecessor_id': predecessor, 'receipt_id': receipt.pk,
                'client_name': seed.CLIENT_NAMES[variant], 'responded_at': replied_at, 'outcome': 'declined',
                'proof_ids': [source.pk], 'genuine': True, 'party_ref': None,
                'note': f'SAMPLE {variant} witnessed reply to this exact delivery.'}, status=201)
            metadata = domain.latest(case)
            value, response = domain.read(recorder, case, metadata)
            self.assertEqual((value['receipt'], value['document_sha256'], value['predecessor']),
                (receipt.pk, sample['document_sha256'], predecessor))
            self.assertEqual((response.kind, value['proofs'][0]['id']), ('declined', source.pk))
            return metadata, response

        with patch('adapters.case_uploads.bucket', return_value=(PrivateStore(), 'private-sample')):
            initial, original = observe('initial', None)
            desk = api.read(self, path)
            self.assertTrue(desk['can_record'])
            self.assertEqual(desk['witness']['id'], initial.pk)
            corrected, current = observe('corrected', initial.pk)
            desk = api.read(self, path)
            self.assertEqual(desk['witness']['outcome'], 'declined')
            self.assertEqual(desk['witness']['client_name'], seed.CLIENT_NAMES['corrected'])
            self.assertIsNone(desk['adoption'])
        self.assertNotEqual(initial.pk, corrected.pk)
        self.assertEqual(list(ClientResponse.objects.filter(receipt=receipt).order_by('pk').values_list('pk', flat=True)),
            [original.pk, current.pk])
        self.assertEqual(PublicationReceipt.objects.count(), 1)
        self.assertFalse(BaselineAdoption.objects.exists())
        files_after = CaseUpload.objects.count()
        preserved = seed.prepare(recorder)
        self.assertEqual((preserved['existing_delivery'], preserved['existing_responses']), (receipt.publication_id, 2))
        self.assertEqual(CaseUpload.objects.count(), files_after)
