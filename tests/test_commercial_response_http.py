"""P19: exercise the actual operator response boundary, not a service substitute."""
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from apps.agents.upload_views import upload_file
from apps.core.models import Audit
from apps.identity.models import Grant
from apps.pmo.models import ClientResponse, Baseline, BaselineAdoption
from .helpers import rev
from .test_commercial_client_response import CommercialClientFixture
from .test_commercial_changes import fixture, proposal, approvals, delivered


class CommercialResponseHTTPTests(CommercialClientFixture, TestCase):
    def setUp(self):
        self.setup_client_response()
        self.client.force_login(self.actor)

    def snapshot(self):
        return (rev(self.case), ClientResponse.objects.count(), Audit.objects.count(),
                Baseline.objects.count(), BaselineAdoption.objects.count())

    def test_feedback_signed_and_declined_reach_native_capture(self):
        predecessor=None
        for kind in ['feedback', 'signed', 'declined']:
            with self.subTest(kind=kind):
                before = rev(self.case)
                outcome = 'changes_requested' if kind == 'feedback' else kind
                response = self.submit(self.witness_command(outcome=outcome,predecessor_id=predecessor))
                self.assertEqual(response.status_code, 201,response.content)
                predecessor, = response.json()['record_ids']
                captured = ClientResponse.objects.get(kind=kind)
                self.assertEqual(captured.receipt_id, self.receipt.pk)
                self.assertEqual(captured.actor_id, self.actor.pk)
                self.assertEqual(captured.revision_id, self.proposal.pk)
                self.assertGreater(rev(self.case), before)
                self.assertEqual(rev(self.case),response.json()['case_revision'])
                self.assertEqual(self.client.get(self.url).json()['witness']['id'],predecessor)
                self.assertTrue(Audit.objects.filter(case=self.case, action='commercial.client_response', data__response=captured.pk).exists())
        self.assertFalse(Baseline.objects.exists())
        self.assertFalse(BaselineAdoption.objects.exists())

    def test_invalid_kind_evidence_receipt_and_blank_note_preserve_rows(self):
        for override in [dict(outcome='approve'),dict(proof_ids=[]),dict(genuine=False),
                         dict(receipt_id=0),dict(revision_id=0),dict(note=''),dict(proof_ids=['bad'])]:
            with self.subTest(override=override):
                before = self.snapshot()
                self.assertEqual(self.submit(self.witness_command(**override)).status_code,422)
                self.assertEqual(self.snapshot(), before)

    def test_stale_revision_and_duplicate_capture_preserve_rows(self):
        request = self.witness_command()
        original = self.submit(request)
        self.assertEqual(original.status_code,201,original.content)
        before = self.snapshot()
        self.assertEqual(self.submit(request).status_code,409)
        self.assertEqual(self.snapshot(), before)
        replay = self.submit({**request,'case_revision':rev(self.case)})
        self.assertEqual(replay.status_code,201,replay.content)
        self.assertEqual(replay.json(),original.json())
        self.assertEqual(self.submit(self.witness_command()).status_code,422)
        self.assertEqual(self.snapshot(), before)

    def test_revoked_response_permission_preserves_rows(self):
        Grant.objects.filter(user=self.actor, case=self.case, action='commercial.response').update(active=False)
        before = self.snapshot()
        self.assertEqual(self.submit(self.witness_command()).status_code,403)
        self.assertEqual(self.snapshot(), before)

    def test_foreign_case_response_identities_preserve_rows(self):
        other_actor, other, evidence, template = fixture(username='other-commercial')
        foreign = proposal(other_actor, other, evidence)
        approvals(other_actor, other, foreign)
        receipt = delivered(other_actor, other, foreign, template)
        proof = upload_file(other_actor,other,SimpleUploadedFile('SAMPLE-other.txt',b'SAMPLE other case proof.'))
        for override in [dict(revision_id=foreign.pk),dict(receipt_id=receipt.pk),dict(proof_ids=[proof.pk])]:
            with self.subTest(override=override):
                before = self.snapshot()
                self.assertIn(self.submit(self.witness_command(**override)).status_code,(403,404,422))
                self.assertEqual(self.snapshot(), before)
