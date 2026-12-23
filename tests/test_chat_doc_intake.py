"""Free-form in-chat document upload, Lead-only domain promotion, and Admin visibility."""
import json
import os
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase

from adapters import openrouter
from apps.agents import assistant, chat_doc_intake, upload_views
from apps.core.evidence_access import public_evidence, public_timeline
from apps.core.models import Audit, Evidence
from apps.agents.chat_operations import review_command
from . import test_chat_operations as ops


def _call(name, **args):
    return {'role': 'assistant', 'content': None, 'tool_calls': [
        {'id': name, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]}


def _answer(text):
    return {'role': 'assistant', 'content': text}


@patch.dict(os.environ, {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': 'mock/flash',
                         'OPENROUTER_API_KEY': 'fixture', 'PSL_FINANCE_REASONING': '1',
                         'PSL_PMO_REASONING': '1'})
class ChatDocIntakeTests(TestCase):
    sample = ops.OperationTests.sample
    setUpTestData = classmethod(sample.setUpTestData.__func__)

    def setUp(self):
        ops.OperationTests.setUp(self)
        self.chat.scope = 'department'
        self.chat.save(update_fields=['scope'])

    def _run_turn(self, actor, conversation, text, *, files=None):
        turn = assistant.reserve(actor, conversation.pk, uuid4(), text, file_upload_ids=files or [])
        if turn.status == 'queued':
            claimed = assistant.claim_turn(turn.pk)
            self.assertIsNotNone(claimed)
            assistant.answer_claim(claimed, 'mock/flash')
            turn.refresh_from_db()
        return turn

    @patch.dict(os.environ, PSL_FINANCE_REASONING='0')
    def test_document_inspection_can_stop_during_read_without_dispatch_fence(self):
        upload = upload_views.upload_file(self.lead, self.case, SimpleUploadedFile(
            'preview.txt', b'Draft private notes', content_type='text/plain'))
        turn = assistant.reserve(self.lead, self.chat.pk, uuid4(), 'Read this document', file_upload_ids=[upload.pk])
        claimed = assistant.claim_turn(turn.pk)
        self.assertEqual(claimed.operation['tool'], 'documents')
        inspect = chat_doc_intake.inspect_uploads
        observed = []

        def stop_before_read(*args, **kwargs):
            turn.refresh_from_db()
            observed.append(turn.operation.get('dispatching', False))
            assistant.reserve(self.lead, self.chat.pk, uuid4(), '/stop', turn_id=turn.pk,
                              expected_claim=claimed.started_at)
            return inspect(*args, **kwargs)

        with patch.object(chat_doc_intake, 'inspect_uploads', side_effect=stop_before_read):
            self.assertFalse(assistant.answer_claim(claimed, 'mock/flash'))
        self.assertEqual(observed, [False])
        turn.refresh_from_db()
        self.assertTrue(turn.operation['stopped'])
        self.assertNotIn('private notes', turn.answer)
        self.assertFalse(Evidence.objects.filter(kind='finance_domain_document').exists())

    def test_finance_lead_freeform_upload_inspect_confirm_admin_visibility_and_reuse(self):
        csv_bytes = b'unit,month,amount\nBaaS,2026-12,1250000\nSaaS,2026-12,840000\n'
        upload = upload_views.upload_file(
            self.lead, self.chat.case,
            SimpleUploadedFile('baas-dec-usage.csv', csv_bytes, content_type='text/csv'),
        )
        captured_prompts = []

        def fake_chat_step(model, messages, tools, **kwargs):
            captured_prompts.append((messages, [t['function']['name'] for t in tools]))
            return _answer('BaaS is 1,250,000 and SaaS is 840,000 in baas-dec-usage.csv.')

        with patch.object(openrouter, 'chat_step', side_effect=fake_chat_step):
            turn = self._run_turn(self.lead, self.chat, 'Summarise this monthly usage file', files=[upload.pk])

        self.assertEqual(turn.status, 'answered')
        self.assertIn('1,250,000', turn.answer)
        # Model received the document excerpt and the Lead-only propose_domain_save tool.
        self.assertIn('baas-dec-usage.csv', captured_prompts[0][0][1]['content'])
        self.assertIn('propose_domain_save', captured_prompts[0][1])
        # Uploading alone never promotes or writes domain Evidence.
        self.assertFalse(Evidence.objects.filter(kind='finance_domain_document').exists())
        suggestions = (turn.operation.get('result') or {}).get('suggestions') or []
        self.assertIn('Save document across Finance', suggestions)

        # Step 1: Lead clicks the promotion chip -> explicit confirmation proposal (still nothing saved).
        proposal = self._run_turn(self.lead, self.chat, 'Save document across Finance')
        self.assertEqual(proposal.status, 'answered')
        self.assertEqual((proposal.operation.get('result') or {}).get('status'), 'Check before I proceed')
        self.assertIn('Confirm domain-wide save', (proposal.operation.get('result') or {}).get('suggestions') or [])
        self.assertFalse(Evidence.objects.filter(kind='finance_domain_document').exists())

        # Step 2: Lead explicitly confirms -> saved as audited Evidence visible to Admin & future chats.
        with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            self._run_turn(self.lead, self.chat, 'yesconfirm')
        confirmed = self._run_turn(self.lead, self.chat, review_command(proposal))
        self.assertEqual(confirmed.status, 'answered')
        self.assertEqual((confirmed.operation.get('result') or {}).get('status'), 'Saved domain-wide')
        home = chat_doc_intake.home_case(self.chat)
        ev = Evidence.objects.filter(case=home, kind='finance_domain_document').first()
        self.assertIsNotNone(ev)
        self.assertIn('baas-dec-usage.csv', ev.body)
        self.assertIn('1250000', ev.body)
        # Admin visibility: included in public_evidence and public_timeline + Audit event.
        self.assertTrue(public_evidence(home.evidence.all()).filter(pk=ev.pk).exists())
        audit_row = Audit.objects.filter(case=home, action='assistant.domain_document_promoted').first()
        self.assertIsNotNone(audit_row)
        self.assertEqual(audit_row.data['domain'], 'finance')
        self.assertEqual(audit_row.data['evidence_id'], ev.pk)
        self.assertTrue(public_timeline(home).filter(pk=audit_row.pk).exists())

        # Future chat reuse: Chidi's domain_documents tool reads the approved document.
        calls = [_call('domain_documents', query='baas'), _answer('Found the approved BaaS usage file.')]
        with patch.object(openrouter, 'chat_step', side_effect=calls):
            reused = self._run_turn(self.lead, self.chat, 'Check our saved Finance domain documents for BaaS')
        self.assertEqual(reused.status, 'answered')
        self.assertIn('domain_documents', reused.operation['state'].get('calls', []))
        guard = next(g['value'] for g in reused.operation['state']['evidence'] if g['kind'] == 'domain_documents')
        self.assertEqual(guard['args'], {'query': 'baas'})
        self.assertTrue(guard['observed_at'])
        self.assertEqual(len(guard['hash']), 64)

    def test_finance_member_cannot_promote_document_domain_wide(self):
        member = self.member
        room = assistant.AssistantConversation.objects.create(
            actor=member, case=self.case, persona='chidi', scope='department',
        )
        # A Finance member has no blanket upload grant. Even knowing a Lead's
        # private upload ID must not let them attach or promote it.
        with self.assertRaises(PermissionDenied):
            upload_views.upload_file(member, room.case, SimpleUploadedFile('notes.txt', b'Draft Q4 notes'))
        upload = upload_views.upload_file(self.lead, room.case, SimpleUploadedFile('notes.txt', b'Draft Q4 notes'))
        with self.assertRaises(PermissionDenied):
            self._run_turn(member, room, 'Read this document', files=[upload.pk])
        offered_tools = []

        def fake_chat_step(model, messages, tools, **kwargs):
            offered_tools.extend(t['function']['name'] for t in tools)
            return _answer('Read your draft Q4 notes.')

        with patch.object(openrouter, 'chat_step', side_effect=fake_chat_step):
            turn = self._run_turn(member, room, 'What documents can I save across Finance?')

        self.assertEqual(turn.status, 'answered')
        self.assertNotIn('propose_domain_save', offered_tools)
        suggestions = (turn.operation.get('result') or {}).get('suggestions') or []
        self.assertNotIn('Save document across Finance', suggestions)
        self.assertFalse(chat_doc_intake.can_promote(member, room))
        with self.assertRaises(PermissionDenied):
            chat_doc_intake.propose(room, [{'upload_id': upload.pk, 'case_id': str(room.case_id), 'sha256': upload.sha256}])

    def test_cross_domain_promotion_is_refused(self):
        # Finance Lead attempting to confirm a PMO domain state on a Finance chat (or vice versa) is refused.
        upload = upload_views.upload_file(
            self.lead, self.chat.case,
            SimpleUploadedFile('scope.txt', b'PMO scope summary', content_type='text/plain'),
        )
        pmo_state = {
            'stage': 'confirm',
            'domain': 'pmo',
            'kind': 'pmo_domain_document',
            'home_id': str(chat_doc_intake.home_case(self.chat).pk),
            'uploads': [{'upload_id': upload.pk, 'case_id': str(self.chat.case_id), 'name': upload.name, 'sha256': upload.sha256}],
        }
        with self.assertRaises(PermissionDenied):
            chat_doc_intake.confirm(self.chat, pmo_state)


class ParserLimitsTests(SimpleTestCase):
    def test_bounded_single_pass_and_timeout(self):
        from apps.agents import document_parser
        self.assertEqual(chat_doc_intake._extract_bounded('note.txt', b'abcdef', 4), ('abcd', True))
        with patch.object(document_parser, 'TIMEOUT', 0.001), self.assertRaises(ValidationError):
            chat_doc_intake._extract_bounded('note.txt', b'x' * 1000000)

    def test_shared_string_expansion_is_truncated_before_row_join(self):
        from io import BytesIO
        from zipfile import ZipFile, ZIP_DEFLATED
        ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
        body = BytesIO()
        with ZipFile(body, 'w', ZIP_DEFLATED) as archive:
            archive.writestr('xl/sharedStrings.xml', f'<sst xmlns="{ns}"><si><t>' + 'x' * 100000 + '</t></si></sst>')
            archive.writestr('xl/worksheets/sheet1.xml', f'<worksheet xmlns="{ns}"><row>'
                             + '<c t="s"><v>0</v></c>' * 10000 + '</row></worksheet>')
        text, truncated = chat_doc_intake._extract_bounded('large.xlsx', body.getvalue(), 500)
        self.assertEqual(len(text), 500)
        self.assertTrue(truncated)
