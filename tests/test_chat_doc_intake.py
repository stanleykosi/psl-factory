"""Free-form in-chat document upload, Lead-only domain promotion, and Admin visibility."""
import json
import os
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from adapters import openrouter
from apps.agents import assistant, chat_doc_intake, upload_views
from apps.core.evidence_access import public_evidence, public_timeline
from apps.core.models import Audit, Evidence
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
        confirmed = self._run_turn(self.lead, self.chat, 'Confirm domain-wide save')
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

    def test_finance_member_cannot_promote_document_domain_wide(self):
        from pathlib import Path

        from apps.core.services import add_evidence
        from apps.identity.models import Grant
        from apps.policy.bu_validators import SOURCE
        from tests.bu_helpers import policy

        # A Finance member needs an assigned source to upload on this project.
        # Reading that source must not confer the lead's promotion authority.
        member = self.member
        for action in ('policy.read', 'policy.configure', 'policy.activate'):
            Grant.objects.get_or_create(case=self.case, user=self.admin, action=action)
        evidence = {kind: add_evidence(self.admin, self.case.pk, kind, 'Synthetic approval', 'synthetic:chat')
                    for kind in ('policy_decision', 'bu_source_contract', 'bu_design_decision')}
        source = json.loads(Path('fixtures/bu.json').read_text(encoding='utf-8'))['source']
        source.update(owner_id=self.lead.pk, reader_ids=[member.pk],
                      source_contract_evidence_id=evidence['bu_source_contract'].pk,
                      design_decision_evidence_id=evidence['bu_design_decision'].pk)
        policy({'preparer': self.admin, 'case': self.case, 'e': evidence}, SOURCE, source)
        room = assistant.AssistantConversation.objects.create(
            actor=member, case=self.case, persona='chidi', scope='department',
        )
        upload = upload_views.upload_file(
            member, room.case,
            SimpleUploadedFile('notes.txt', b'Draft Q4 notes for review.', content_type='text/plain'),
        )
        offered_tools = []

        def fake_chat_step(model, messages, tools, **kwargs):
            offered_tools.extend(t['function']['name'] for t in tools)
            return _answer('Read your draft Q4 notes.')

        with patch.object(openrouter, 'chat_step', side_effect=fake_chat_step):
            turn = self._run_turn(member, room, 'What does this file say?', files=[upload.pk])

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
