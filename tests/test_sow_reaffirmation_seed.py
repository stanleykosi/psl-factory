"""The hosted sample leaves same-identity signature rechecking to the browser."""

from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from apps.agents.models import AgentJob, CaseUpload
from apps.core.models import Case
from apps.documents.models import PublicationReceipt
from apps.finance.models import SignedBaselineIntake
from apps.pmo import signatures
from apps.pmo.models import BaselineAdoption, ClientResponse, CommercialSignatureReaffirmation
from tests import railway_sow_reaffirmation_seed as seed
from tests.helpers import rev
from tests.test_commercial_client_response import PrivateStore


class SowReaffirmationFixtureTests(TestCase):
    def test_same_exact_sources_need_a_new_human_packet_and_separate_reaffirmation(self):
        self.assertEqual(connection.vendor, 'postgresql')
        recorder = get_user_model().objects.create_user(seed.RECORDER)
        with patch('adapters.case_uploads.bucket', return_value=(PrivateStore(), 'private-sample')):
            sample = seed.prepare(recorder)
            case = Case.objects.get(pk=sample['case'])
            original = signatures.latest(case)
            self.assertEqual(original.pk, sample['original_packet'])
            self.assertIsNone(sample['confirmed_packet'])
            self.assertNotEqual(sample['original_role'], sample['renewed_role'])
            self.assertNotEqual(sample['original_contract'], sample['renewed_contract'])
            self.assertFalse(CommercialSignatureReaffirmation.objects.exists())

            self.client.force_login(recorder)
            from tests import current_factory_checks as api
            path = f'projects/{case.pk}/commercial-response'
            self.assertEqual(sample['path'], '/api/v1/' + path)
            desk = api.read(self, path)
            self.assertFalse(desk['adoption']['current'])
            self.assertEqual(desk['adoption']['finance_intake_id'], sample['finance_intake'])

            def reaffirm(packet, status):
                return api.send(self, path, {'action': 'reaffirm', 'packet_id': packet.pk,
                               'case_revision': rev(case)}, status=status)

            premature = reaffirm(original, 422)
            self.assertIn('Signature recorder authority changed', premature['message'])
            api.send(self, path, {'action': 'signatures', 'operation_key': str(uuid4()),
                'predecessor_id': original.pk, 'case_revision': rev(case), 'response_id': sample['response'],
                'prd_id': sample['prd'], 'signatures': sample['signature_checks'],
                'note': 'Rechecked both unchanged synthetic copies against the original proof and current authority.'},
                status=201)
            fresh = signatures.latest(case)
            self.assertEqual((fresh.predecessor_id, fresh.sources, fresh.signatures),
                             (original.pk, original.sources, original.signatures))
            self.assertEqual((fresh.authority_id, fresh.policy_id), (sample['renewed_role'], sample['renewed_contract']))
            self.assertFalse(CommercialSignatureReaffirmation.objects.exists())
            self.assertFalse(api.read(self, path)['adoption']['current'])

            reaffirm(fresh, 201)
            self.assertEqual(signatures.assert_current_signed_baseline(case).pk, fresh.pk)
            self.assertTrue(api.read(self, path)['adoption']['current'])
            retained = seed.prepare(recorder)

        self.assertEqual(retained['confirmed_packet'], fresh.pk)
        for model in (ClientResponse, PublicationReceipt, BaselineAdoption, SignedBaselineIntake,
                      CaseUpload, CommercialSignatureReaffirmation):
            self.assertEqual(model.objects.count(), 1, model.__name__)
        finance = SignedBaselineIntake.objects.get(pk=sample['finance_intake'])
        self.assertEqual(finance.payload['signature_packet']['id'], original.pk)
        self.assertFalse(finance.payload['invoice_created'])
        self.assertFalse(AgentJob.objects.exists())
