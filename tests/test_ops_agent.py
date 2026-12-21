"""Ops Admin Operations & Oversight Agent: strict Admin-only access, diagnostics, and confirmed recovery."""
import json
import os
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase

from adapters import openrouter
from apps.agents import assistant, chat_operations, chat_ops
from apps.agents.assistant_models import AssistantConversation, AssistantTurn
from apps.core.models import Audit, Case
from apps.identity import staff
from apps.identity.models import Grant


def _call(name, **args):
    return {'role': 'assistant', 'content': None, 'tool_calls': [
        {'id': name, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]}


def _answer(text):
    return {'role': 'assistant', 'content': text}


@patch.dict(os.environ, {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': 'mock/flash',
                         'OPENROUTER_API_KEY': 'fixture', 'PSL_OPS_REASONING': '1'})
class OpsAgentTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.bootstrap = User.objects.create_user(username='ops.boot', email='ops.boot@psl.com', password='x', is_superuser=True)
        self.case = Case.objects.create(tenant='psl', title='PSL · Organisation', kind='project', synthetic=False)
        for action in ('case.read', 'staff.manage', 'policy.read'):
            Grant.objects.create(case=self.case, user=self.bootstrap, action=action)

        self.admin_user = User.objects.create_user(username='ops.admin', email='ops.admin@psl.com', password='x')
        self.pmo_lead = User.objects.create_user(username='ops.pmo', email='ops.pmo@psl.com', password='x')
        self.fin_lead = User.objects.create_user(username='ops.fin', email='ops.fin@psl.com', password='x')

        for user, role, mode in (
            (self.admin_user, 'admin', 'administrator'),
            (self.pmo_lead, 'pmo-lead', 'lead'),
            (self.fin_lead, 'finance-lead', 'lead'),
        ):
            inv = staff.invite_person(self.bootstrap, self.case.pk, user.email, role, mode=mode)
            staff.accept(user, inv.token)

    def _run_turn(self, actor, conversation, text):
        turn = assistant.reserve(actor, conversation.pk, uuid4(), text)
        if turn.status == 'queued':
            claimed = assistant.claim_turn(turn.pk)
            self.assertIsNotNone(claimed)
            assistant.answer_claim(claimed, 'mock/flash')
            turn.refresh_from_db()
        return turn

    def test_ops_is_strictly_admin_only(self):
        self.client.force_login(self.admin_user)
        admin_agents = self.client.get('/api/v1/me').json()['assistant_agents']
        self.assertIn('ops', admin_agents)

        for non_admin in (self.pmo_lead, self.fin_lead):
            self.client.force_login(non_admin)
            agents = self.client.get('/api/v1/me').json()['assistant_agents']
            self.assertNotIn('ops', agents)
            self.assertFalse(chat_ops.admin_cases(non_admin).exists())
            fake_room = AssistantConversation(actor=non_admin, case=self.case, persona='ops', scope='department')
            with self.assertRaises(PermissionDenied):
                chat_ops.system_health(fake_room)

    def test_ops_diagnostics_and_explicit_admin_confirmed_recovery(self):
        # Seed a stuck held turn in a PMO Lead conversation.
        pmo_room = AssistantConversation.objects.create(
            actor=self.pmo_lead, case=self.case, persona='tola', scope='department', title='PMO',
        )
        stuck = AssistantTurn.objects.create(
            conversation=pmo_room, question='Stuck test question', status='held',
        )

        ops_room = AssistantConversation.objects.create(
            actor=self.admin_user, case=self.case, persona='ops', scope='department', title='Ops',
        )

        # Turn 1: Ops runs system_health + audit_search + stuck_work + permission_debug.
        diag_calls = [
            _call('system_health'),
            _call('stuck_work'),
            _call('audit_search', days=7, limit=10),
            _call('permission_debug', user='ops.pmo'),
            _answer(f'Found 1 stuck held turn ({stuck.pk}) on ops.pmo.'),
        ]
        with patch.object(openrouter, 'chat_step', side_effect=diag_calls):
            t1 = self._run_turn(self.admin_user, ops_room, 'Check system health and stuck work')
        self.assertEqual(t1.status, 'answered')
        self.assertIn(str(stuck.pk), t1.answer)
        self.assertTrue(chat_operations.verified(t1))

        # Turn 2: Ops proposes releasing the stuck turn -> confirmation card, turn still held.
        with patch.object(openrouter, 'chat_step', side_effect=[
            _call('propose_release_held_turn', turn_id=str(stuck.pk), reason='Unblock PMO Lead chat'),
        ]):
            t2 = self._run_turn(self.admin_user, ops_room, f'Clear stuck turn {stuck.pk}')
        self.assertEqual((t2.operation.get('result') or {}).get('status'), 'Check before I proceed')
        self.assertIn('Confirm recovery action', (t2.operation.get('result') or {}).get('suggestions') or [])
        stuck.refresh_from_db()
        self.assertEqual(stuck.status, 'held')

        # Turn 3: Admin confirms -> stuck turn settled + immutable ops.recovery_executed audit logged.
        t3 = self._run_turn(self.admin_user, ops_room, 'Confirm recovery action')
        self.assertEqual((t3.operation.get('result') or {}).get('status'), 'Recovery complete')
        stuck.refresh_from_db()
        self.assertEqual(stuck.status, 'answered')
        self.assertTrue(
            Audit.objects.filter(case=self.case, action='ops.recovery_executed', data__turn_id=str(stuck.pk)).exists()
        )
