"""Reopen changed, previously verified readiness only. No deployment transport or live client approvals."""
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.utils import timezone

from apps.agents import chat_lines
from apps.agents.assistant_presentation import open_conversation
from apps.core.models import Audit
from apps.identity import teams
from apps.identity.models import Grant
from apps.pmo import delivery, gates
from apps.workflows import factory, factory_delivery
from apps.workflows.models import FactoryWork
from tests.helpers import rev
from tests.test_factory_delivery import release_sources, setup
from tests.test_lines_by_role import organisation, place

REQUEST = 'Reassess delivery evidence'
CONFIRM = 'Confirm delivery reassessment'
REASON = 'QA replaced its approval after retesting the candidate.'


class DeliveryReassessmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        f = cls.f = setup()
        release_sources(f)
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        cls.ready = factory_delivery.prepared(f.work)
        cls.room = open_conversation(f.actor, 'tola', f.case, uuid4())
        cls.command = f'Reassess changed delivery evidence for work #{f.work.pk}'

    def ask(self, question, previous=None, room=None):
        result = chat_lines.handle(room or self.room, question, previous.state if previous else {}, str(uuid4()))
        self.assertIsNotNone(result, question)
        return result

    def change(self, reference='QA-2', *, verify=True):
        f = self.f
        gate = gates.record_gate(f.actor, f.case.pk, f.candidate.pk, 'qa_exit', reference,
                                 f.e['requirements'].pk, rev(f.case))
        if verify:
            gates.verify_gate(f.actor, f.case.pk, gate.pk, rev(f.case))
        return gate

    def proposal(self):
        result = self.ask(self.command + '; reason: ' + REASON)
        self.assertIn(CONFIRM, result.suggestions, result.answer)
        return result

    def audits(self):
        return Audit.objects.filter(case=self.f.case, action='factory.reassessment')

    def test_verified_change_needs_a_reason_and_precise_confirmation_before_new_native_review(self):
        f = self.f
        self.assertEqual(f.work.status, 'verified', f.work.finding)
        self.assertNotIn(CONFIRM, self.ask(self.command + '; reason: ' + REASON).suggestions)
        gate = self.change(verify=False)
        self.assertNotIn(CONFIRM, self.ask(self.command + '; reason: ' + REASON).suggestions)
        gates.verify_gate(f.actor, f.case.pk, gate.pk, rev(f.case))
        panel = self.ask(f'Show release checks for work #{f.work.pk}')
        self.assertIn(REQUEST, panel.suggestions, panel.answer)
        requested = self.ask(REQUEST, panel)
        self.assertEqual(requested.state['asking'], 'reason')
        self.assertEqual(self.ask(CONFIRM, requested).state['asking'], 'reason')
        preview = self.ask(REASON, requested)
        self.assertIn(CONFIRM, preview.suggestions, preview.answer)
        self.assertIn(REASON, preview.answer)
        self.assertTrue(chat_lines.current(self.room, preview.state))
        self.ask('yes', preview)
        self.ask('Cancel', preview)
        self.assertFalse(self.audits().exists())
        preview = self.proposal()
        prior_revision, spent, limits = f.work.revision, f.work.budget_used, f.work.budget_limit
        result = self.ask(CONFIRM, preview)
        self.assertEqual(result.work_id, f.work.pk, result.answer)
        f.work.refresh_from_db()
        self.assertEqual((f.work.status, f.work.revision), ('ready', prior_revision + 1))
        self.assertEqual((f.work.budget_used, f.work.budget_limit), (spent, limits))
        entry = self.audits().get()
        self.assertEqual((entry.actor, entry.data['work'], entry.data['reason']), (f.actor, f.work.pk, REASON))
        self.assertFalse(chat_lines.current(self.room, preview.state))
        self.assertEqual(list(f.d.records.filter(kind='release_ready')), [self.ready])
        self.assertFalse(f.d.records.filter(kind='release_outcome').exists())
        self.assertEqual(FactoryWork.objects.filter(case=f.case).count(), 1)

        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        self.assertEqual(f.work.status, 'waiting', f.work.finding)
        self.assertEqual(list(f.d.records.filter(kind='release_ready')), [self.ready])
        delivery.record_release_request(f.actor, f.case.pk, f.d.pk, 'GLPI-2', f.e['requirements'].pk,
                                        'Synthetic successor request after the new QA check', rev(f.case))
        f.gates(delivery.GLPI_GATES, 'GLPI-2')
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        self.assertEqual(f.work.status, 'verified', f.work.finding)
        self.assertNotEqual(factory_delivery.prepared(f.work).pk, self.ready.pk)
        self.assertTrue(f.d.records.filter(pk=self.ready.pk).exists())
        self.assertFalse(factory_delivery.verify(f.work)['deployment_dispatched'])

    def test_lost_authority_alone_is_not_evidence_and_revoke_blocks_a_pending_request(self):
        f = self.f
        verifier = Grant.objects.filter(case=f.case, user=f.actor, action='pmo.gate_verify')
        verifier.update(active=False)
        with self.assertRaises(PermissionDenied):
            factory_delivery.verify(f.work, actor=f.actor)
        self.assertNotIn(CONFIRM, self.ask(self.command + '; reason: ' + REASON).suggestions)
        verifier.update(active=True)
        self.change()
        preview = self.proposal()
        Grant.objects.filter(case=f.case, user=f.actor, action='factory.manage').update(active=False)
        self.assertFalse(chat_lines.current(self.room, preview.state))
        self.ask(CONFIRM, preview)
        self.assertFalse(self.audits().exists())
        f.work.refresh_from_db()
        self.assertEqual(f.work.status, 'verified')

    def test_replacement_after_preview_or_actual_release_blocks_the_old_confirmation(self):
        f = self.f
        self.change()
        original = self.proposal()
        self.change('QA-3')
        self.assertFalse(chat_lines.current(self.room, original.state))
        self.ask(CONFIRM, original)
        replacement = self.proposal()
        self.assertNotEqual(original.state['release_reassessment'], replacement.state['release_reassessment'])
        delivery.capture_release(f.actor, f.case.pk, f.d.pk, self.ready.pk, timezone.now(), 'OBSERVED-RELEASE',
                                 f.e['completion'].pk, 'Actual synthetic release was witnessed', rev(f.case))
        self.assertFalse(chat_lines.current(self.room, replacement.state))
        self.ask(CONFIRM, replacement)
        self.assertNotIn(CONFIRM, self.ask(self.command + '; reason: ' + REASON).suggestions)
        self.assertFalse(self.audits().exists())
        self.assertEqual(f.d.records.filter(kind='release_outcome').count(), 1)
        self.assertEqual(f.d.records.filter(kind='release_ready').count(), 1)

    def test_assigned_project_manager_uses_real_chat_and_one_idempotent_reassessment(self):
        f = self.f
        self.change()
        _, admin, home = organisation(f.case.tenant)
        team = teams.create_team(admin, home.pk, 'pmo-lead', 'Project management')
        place(admin, home, f.actor, 'pmo-lead', 'member', team)
        lead = get_user_model().objects.create_user('delivery-review-lead')
        place(admin, home, lead, 'pmo-lead', 'lead', team)
        lead_room = open_conversation(lead, 'tola', f.case, uuid4())
        denied = self.ask(self.command + '; reason: ' + REASON, room=lead_room)
        self.assertNotIn(CONFIRM, denied.suggestions)

        self.client.force_login(f.actor)
        url = f'/api/v1/assistant/conversations/{self.room.pk}/messages'

        def say(text, key):
            response = self.client.post(url, {'text': text, 'idempotency_key': str(key)}, content_type='application/json')
            self.assertEqual(response.status_code, 202, response.content[:500])
            self.assertEqual(response.json()['status'], 'answered', response.content[:500])
            return response.json()['message']

        preview = say(self.command + '; reason: ' + REASON, uuid4())
        command = preview['result']['suggestions'][0]
        self.assertTrue(command.startswith(CONFIRM + ' [review '), preview['answer'])
        self.assertFalse(self.audits().exists())
        key = uuid4()
        self.assertEqual(say(command, key)['started_work_id'], f.work.pk)
        self.assertEqual(say(command, key)['id'], str(key))
        self.assertEqual(self.audits().get().actor_id, f.actor.pk)
        f.work.refresh_from_db()
        self.assertEqual(f.work.status, 'ready')
        self.assertFalse(f.d.records.filter(kind='release_outcome').exists())
