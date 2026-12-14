"""A real reviewed proposal, human-recorded send and a separately evidenced client response."""
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.agents import chat_lines
from apps.agents.upload_views import upload_file
from apps.documents.models import Publication
from apps.pmo import commercial_client_response as witness, sow_sent
from tests import test_psl_sow
from tests.test_chat_lines import ask, conversation


class DeliveredSow(TestCase):
    def setUp(self):
        self.fixture = test_psl_sow.PslLineTests()
        self.f = self.fixture.make(sending=False)
        self.revision, self.version = self.fixture.reviewed_sow(self.f)
        self.room = conversation(self.f['actor'], self.f['case'], 'tola')
        self.work = self.f['work']
        self.objects = {}
        self.enterContext(patch('adapters.case_uploads.put', side_effect=self.objects.__setitem__))
        self.enterContext(patch('adapters.case_uploads.read', side_effect=lambda proof: self.objects[proof.key]))

    def send(self):
        status = ask(self.room, f'Show SOW delivery for work #{self.work.pk}')
        self.assertIn('Record SOW sent', status.suggestions, status.answer)
        upload = ask(self.room, 'Record SOW sent; sent to: Client team; how: Email; '
                     'address: client@example.test; sent on: today', status)
        self.assertEqual(upload.upload_case_id, str(self.work.case_id), upload.answer)
        return ask(self.room, 'Skip', upload)

    def test_witness_requires_a_real_send_exact_proof_and_distinct_confirmation(self):
        blocked = ask(self.room, f'Record SOW response for work #{self.work.pk}')
        self.assertEqual(blocked.status, 'On hold', blocked.answer)
        check = self.send()
        self.assertIn('Confirm SOW sent', check.answer)
        self.assertFalse(sow_sent.delivered(self.version))
        receipt = ask(self.room, 'Confirm SOW sent', check)
        self.assertEqual(receipt.work_id, self.work.pk, receipt.answer)
        self.assertFalse(Publication.objects.filter(version=self.version).exists())
        kind, send = sow_sent.delivered(self.version)
        self.assertEqual((kind, send.sent_to), ('pm', 'Client team'))
        self.fixture.run_line(self.f)
        upload = ask(self.room, 'Record SOW response; client name: Ada Client; client title: Director; outcome: Signed; '
                     'channel: Email; reply time: now; note: Client signed this copy.', receipt)
        if upload.state.get('asking') == 'signatory_ref':
            upload = ask(self.room, 'Skip', upload)
        self.assertEqual(upload.upload_case_id, str(self.work.case_id), upload.answer)
        doc = upload_file(self.room.actor, self.room.case, SimpleUploadedFile('reply.txt', b'Client accepts SAMPLE SOW.'))
        self.assertTrue(chat_lines.current(self.room, upload.state))
        check = ask(self.room, 'Confirm witnessed response', upload, files=[doc.pk])
        self.assertIn('Confirm witnessed response', check.answer)
        self.assertIn('reply.txt', check.answer)
        self.assertTrue(chat_lines.needs_worker(self.room, 'Confirm witnessed response', check.state))
        self.assertFalse(self.revision.responses.exists())
        no = ask(self.room, 'go ahead', check)
        self.assertFalse(self.revision.responses.exists())
        saved = ask(self.room, 'Confirm witnessed response', no)
        self.assertEqual(saved.work_id, self.work.pk, saved.answer)
        result = self.revision.responses.get()
        self.assertEqual((result.sent_id, result.receipt_id, result.kind), (send.pk, None, 'signed'))
        self.assertEqual(witness.proof_rows(self.room.actor, self.room.case, witness.latest(self.room.case)), [doc])

    def test_an_intervening_send_invalidates_confirmation(self):
        check = self.send()
        self.fixture.record_send(self.f, self.version)
        self.assertFalse(chat_lines.current(self.room, check.state))
        held = ask(self.room, 'Confirm SOW sent', check)
        self.assertEqual(held.status, 'On hold')
        self.assertEqual(sow_sent.for_version(self.version).sent_to, 'Tunde Bakare')
