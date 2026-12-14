"""Real Finance reading and accounting services. Storage and inference are isolated test providers."""
import json
import os
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.http import Http404
from django.test import SimpleTestCase, TestCase, override_settings

from apps.agents import assistant, chat_finance_original as original, chat_finance_readings as chat, chat_lines as lines
from apps.agents.chat_line_tools import normal
from apps.finance import document_review as documents
from apps.finance.models import FinanceDocument, FinancialImport, ReviewedFinanceFigure
from apps.identity.models import Grant
from apps.identity.team_models import StaffMembership
from apps.workflows import factory_accounting_intake as intake
from tests import test_finance_document_review as native
from tests.helpers import admit_department
from tests.test_chat_lines import ask, conversation
from tests.upload_helpers import pdf_data, stored_upload


class ReadingRouting(SimpleTestCase):
    def test_only_finance_reading_prompts_can_open_reader_actions(self):
        for op, prompt in chat.PROMPTS.items():
            with self.subTest(op=op):
                self.assertEqual(chat.command(normal(prompt)), op)
                self.assertEqual(lines.intent(SimpleNamespace(persona='chidi'), prompt, {}), 'billing')
                self.assertNotEqual(lines.intent(SimpleNamespace(persona='tola'), prompt, {}), 'billing')
        for prompt in ('Read a meeting document', 'Approve invoice', 'Use a trial balance',
                       'Download an invoice PDF', 'Approve a Finance report', 'Start accounting intake'):
            self.assertFalse(chat.command(normal(prompt)), prompt)


class ReadingChat(TestCase):
    setUpTestData = classmethod(native.FinanceDocumentTests.setUpTestData.__func__)
    upload = native.FinanceDocumentTests.upload
    extract = native.FinanceDocumentTests.extract
    approve = native.FinanceDocumentTests.approve
    values = native.FinanceDocumentTests.values

    def setUp(self):
        native.FinanceDocumentTests.setUp(self)
        Grant.objects.get_or_create(user=self.reviewer, case=self.case, action='agent.extract')
        self.owner = conversation(self.actor, self.case, 'chidi')
        self.room = conversation(self.reviewer, self.case, 'chidi')

    def check(self, proposal, phrase, *, room=None):
        self.assertTrue(lines.current(room or self.room, proposal.state), proposal.answer)
        self.assertIn(phrase, proposal.suggestions)
        result = ask(room or self.room, phrase, proposal)
        self.assertTrue(lines.current(room or self.room, result.state), result.answer)
        return result

    def test_upload_waits_for_confirmation_then_refresh_only_reads_citations(self):
        empty = ask(self.owner, 'Show Finance readings')
        self.assertIn('Read a Finance document', empty.suggestions)
        self.assertTrue(lines.current(self.owner, empty.state))
        initial = ask(self.owner, 'Read a Finance document', empty)
        self.assertEqual(initial.upload_case_id, str(self.case.pk), initial.answer)
        raw = pdf_data()
        other = stored_upload(self, self.case, self.reviewer, 'not-yours.pdf', raw)
        self.assertEqual(ask(self.owner, 'Attached', initial, files=[other.pk]).status, 'Access required')
        upload = stored_upload(self, self.case, self.actor, 'private.pdf', raw)
        proposal = ask(self.owner, 'Confirm Finance reading', initial, files=[upload.pk])
        self.assertIn('private.pdf', proposal.answer)
        self.assertIn('AI provider', proposal.answer)
        self.assertTrue(lines.needs_worker(self.owner, 'Confirm Finance reading', proposal.state))
        self.assertFalse(FinanceDocument.objects.exists())
        with patch('adapters.case_uploads.put') as store:
            pending = self.check(proposal, 'Confirm Finance reading', room=self.owner)
            self.check(proposal, 'Confirm Finance reading', room=self.owner)
            store.assert_called_once()
        self.assertTrue(pending.refresh)
        self.assertEqual(lines.refresh(self.owner, pending.state).status, 'Waiting for Chidi')
        response = {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(self.proposal)}}]}
        with patch.dict(os.environ, {'OPENROUTER_API_KEY': 'test', 'OPENROUTER_MODEL': 'test-reader'}), \
                patch('adapters.case_uploads.read', return_value=raw), \
                patch('adapters.openrouter.urlopen', return_value=BytesIO(json.dumps(response).encode())) as model:
            self.assertTrue(documents.run_once())
            current = lines.refresh(self.owner, pending.state)
            model.assert_called_once()
        self.assertFalse(current.refresh)
        self.assertIn('Page 1: Service 250', current.answer)
        self.assertIn('Someone else', current.answer)
        self.assertNotIn(chat.PROMPTS['approve'], current.suggestions)
        refused = ask(self.owner, chat.PROMPTS['approve'], pending)
        self.assertEqual(refused.status, 'On hold', refused.answer)
        self.assertFalse(ReviewedFinanceFigure.objects.exists())

    def test_independent_correction_reconciles_signed_and_zero_amounts(self):
        self.proposal.update(unit='unknown', issues=['Check the heading.'])
        self.extract()
        request = ask(self.room, f'Approve Finance reading #{self.doc.pk}')
        self.assertEqual(request.state.get('asking'), 'correction', request.answer)
        changed = ask(self.room, 'unit: mixed; row 1: Service | (1.25) | millions | Page 1; '
                      'row 2: Other | 0 | units | Page 1; total unit: thousands; note: Checked each scale.', request)
        self.assertEqual(changed.state.get('asking'), 'correction', changed.answer)
        self.assertIn('-1250000', changed.answer)
        accepted = ask(self.room, 'printed total: -1250', changed)
        self.assertIn('Other · 0 · units', accepted.answer)
        attachment = ask(self.room, 'Download Finance original', accepted)
        self.assertEqual(attachment.status, 'Private file', attachment.answer)
        self.assertNotIn('confirmation', attachment.state)
        self.assertEqual(ask(self.room, 'go ahead', accepted).state.get('asking'), 'confirm')
        self.assertFalse(ReviewedFinanceFigure.objects.exists())
        approved = self.check(accepted, 'Confirm checked figures')
        self.assertEqual(approved.status, 'Approved by Finance', approved.answer)
        self.assertFalse(lines.current(self.room, accepted.state))
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.reviewer, self.reviewer)
        self.assertEqual(self.doc.draft['unit'], 'unknown')
        self.assertEqual(self.doc.approved['full_control_total'], '-1250000')
        self.assertCountEqual(self.doc.figures.values_list('amount', flat=True), [-1250000, 0])

    def test_approved_figure_handoff_reuses_the_exact_accounting_receipt(self):
        self.extract()
        open_card = ask(self.room, 'Check Finance reading')
        blocked = ask(self.room, 'Use approved Finance figures', open_card)
        self.assertNotIn('confirmation', blocked.state)
        approval = ask(self.room, 'Approve Finance reading', open_card)
        approved = self.check(approval, 'Confirm checked figures')
        proposal = ask(self.room, 'Use approved Finance figures; company code: synthetic-company; '
                       'basis: accrual; coverage: complete', approved)
        self.assertIn('synthetic-company', proposal.answer)
        self.assertIn('325000', proposal.answer)
        count = FinancialImport.objects.count()
        result = self.check(proposal, 'Confirm accounts handoff')
        self.assertIn('Work started', result.answer)
        self.doc.refresh_from_db()
        receipt = self.doc.receipt
        self.assertEqual(receipt.actor, self.reviewer)
        self.assertEqual(receipt.data['request']['entity'], 'synthetic-company')
        batch = FinancialImport.objects.get(pk=intake.latest(receipt)['batch'])
        self.assertEqual(batch.rows[0]['amount'], '250000')
        repeated = ask(self.room, 'Confirm accounts handoff', proposal)
        self.assertIn(f'submission #{receipt.pk}', repeated.answer)
        self.assertEqual(FinancialImport.objects.count(), count + 1)

    def test_no_printed_total_needs_explicit_human_answer_and_return_revokes_proposal(self):
        self.proposal['control_total'] = ''
        self.extract()
        prompt = ask(self.room, f'Approve Finance reading #{self.doc.pk}')
        self.assertIn('No printed total', prompt.suggestions)
        approval = ask(self.room, 'No printed total', prompt)
        self.assertTrue(lines.current(self.room, approval.state))
        returned = ask(self.owner, f'Return Finance reading #{self.doc.pk}; reason: Provide page two.')
        reply = self.check(returned, 'Confirm reading return', room=self.owner)
        self.assertEqual(reply.status, 'Returned by Finance')
        self.assertIn('Provide page two.', reply.answer)
        self.assertFalse(lines.current(self.room, approval.state))
        stale = ask(self.room, 'Confirm checked figures', approval)
        self.assertEqual(stale.status, 'Returned by Finance')
        self.assertFalse(ReviewedFinanceFigure.objects.exists())

    def test_interrupted_reader_resumes_once_preserving_the_uploader(self):
        self.upload()
        with patch.dict(os.environ, {'OPENROUTER_API_KEY': ''}):
            self.assertTrue(documents.run_once())
        held = ask(self.room, f'Check Finance reading #{self.doc.pk}')
        self.assertIn('Retry Finance reading', held.suggestions)
        retry = ask(self.room, 'Retry Finance reading', held)
        pending = self.check(retry, 'Confirm reading retry')
        self.assertTrue(pending.refresh)
        self.assertFalse(lines.current(self.room, retry.state))
        self.doc.refresh_from_db()
        self.assertEqual((self.doc.uploader, self.doc.requested_by), (self.actor, self.reviewer))
        Grant.objects.filter(case=self.case, user=self.reviewer, action='finance.review').update(active=False)
        self.assertFalse(lines.current(self.room, pending.state))
        self.assertIsNone(lines.refresh(self.room, pending.state))

    def test_all_review_pages_must_be_checked_again_after_a_change(self):
        self.proposal.update(control_total='28', rows=[
            dict(account=f'Account {i}', amount=str(i), unit='file', citation=f'Page 1: Item {i}') for i in range(1, 8)])
        self.extract()
        lead, _ = admit_department(self.actor, self.case, 'finance-lead')
        room = conversation(lead, self.case, 'chidi')
        first = assistant.reserve(lead, room.pk, uuid4(), f'Approve Finance reading #{self.doc.pk}')
        self.assertEqual(first.operation['tool'], 'lines')
        self.assertIn('Checked page 1', first.operation['result']['suggestions'])
        last = assistant.reserve(lead, room.pk, uuid4(), 'Checked page 1')
        self.assertIn('Account 7', last.answer)
        edited = assistant.reserve(lead, room.pk, uuid4(), 'row 7: Amended title | 7 | file | Page 1')
        self.assertIn('Checked page 1', edited.operation['result']['suggestions'])
        last = assistant.reserve(lead, room.pk, uuid4(), 'Checked page 1')
        self.assertIn('Amended title', last.answer)
        done = assistant.reserve(lead, room.pk, uuid4(), 'Confirm checked figures')
        self.assertEqual(done.operation['result']['status'], 'Approved by Finance', done.answer)
        self.assertEqual(self.doc.figures.count(), 7)

    def original_turn(self):
        self.extract()
        lead, member = admit_department(self.actor, self.case, 'finance-lead', member=True)
        room = conversation(lead, self.case, 'chidi')
        opened = assistant.reserve(lead, room.pk, uuid4(), f'Check Finance reading #{self.doc.pk}')
        self.assertIn(original.REQUEST, opened.operation['result']['suggestions'])
        self.assertFalse(any(link['download'] for link in opened.operation['result']['links']))
        turn = assistant.reserve(lead, room.pk, uuid4(), original.REQUEST)
        path = original.url(turn.pk)
        self.assertTrue(any(link['url'] == path and link['download'] for link in turn.operation['result']['links']))
        return lead, member, opened, turn, path + '/'

    @override_settings(ROOT_URLCONF='config.urls', PSL_DJANGO_UI=False)
    def test_only_the_explicit_turn_owner_can_download_the_exact_attachment(self):
        lead, member, opened, turn, path = self.original_turn()
        with self.assertRaises(Http404):
            original._authorised(turn, member)
        with patch('adapters.case_uploads.read', return_value=self.pdf) as fetch:
            self.assertEqual(self.client.get(path).status_code, 401)
            for other in (member, self.actor):
                self.client.force_login(other)
                self.assertTrue(documents.workspaces(other).filter(pk=self.case.pk).exists())
                self.assertEqual(self.client.get(path).status_code, 404)
            self.client.force_login(lead)
            self.assertEqual(self.client.get(original.url(opened.pk) + '/').status_code, 404)
            fetch.assert_not_called()
            result = self.client.get(path)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.content, self.pdf)
            self.assertEqual(result['Cache-Control'], 'no-store')
            self.assertEqual(result['X-Content-Type-Options'], 'nosniff')
            self.assertEqual(result['Content-Type'], 'application/octet-stream')
            self.assertEqual(result['Content-Disposition'], f'attachment; filename="PSL-Finance-original-{self.doc.pk}.pdf"')
            self.assertIn('sandbox', result['Content-Security-Policy'])
            fetch.assert_called_once()
            # An approved version must be opened again before downloading.
            self.approve()
            self.assertFalse(lines.current(turn.conversation, turn.operation['state']))
            self.assertEqual(self.client.get(path).status_code, 404)
            fetch.assert_called_once()

    @override_settings(ROOT_URLCONF='config.urls', PSL_DJANGO_UI=False)
    def test_original_rejects_malformed_digests_changed_bytes_and_mid_read_revocation(self):
        lead, _, _, turn, path = self.original_turn()
        self.client.force_login(lead)
        state = turn.operation['state']
        for invalid in ('malformed', '0' * 64):
            self.assertFalse(lines.current(turn.conversation, dict(state, document_sha=invalid)))
            self.assertFalse(lines.current(turn.conversation, dict(state, original_pin=invalid)))
            turn.context_hash = invalid
            with self.assertRaises(Http404):
                original._authorised(turn, lead)
        with patch('adapters.case_uploads.read', return_value=b'!' + self.pdf[1:]):
            self.assertEqual(self.client.get(path).status_code, 404)

        def revoke_during_read(_doc):
            StaffMembership.objects.filter(user=lead).update(active=False)
            return self.pdf

        with patch('adapters.case_uploads.read', side_effect=revoke_during_read) as fetch:
            self.assertEqual(self.client.get(path).status_code, 404)
            self.assertEqual(self.client.get(path).status_code, 404)
            fetch.assert_called_once()
