"""Ops Admin Operations & Oversight Agent: strict Admin-only access, diagnostics, and confirmed recovery."""
import hashlib
import json
import os
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone
from datetime import timedelta
from django.test import TestCase

from adapters import openrouter
from apps.agents import assistant, chat_dialogue, chat_operations, chat_ops
from apps.agents.assistant_models import AssistantConversation, AssistantTurn
from apps.core.models import Audit, Case
from tests.process_role_helpers import role_accounts
from apps.policy.models import Configuration, PolicyState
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
        self.case = Case.objects.create(tenant='psl', title='PSL', kind='project', synthetic=True)
        actors = role_accounts(self.case)
        self.admin_user = actors['admin']
        self.pmo_lead = actors['pmo_head']
        self.fin_lead = actors['finance_head']
        self.room = AssistantConversation.objects.create(
            actor=self.admin_user, case=self.case, persona='ops', scope='department')

    def test_audit_read_only_forwards_allowlisted_scalars_and_rechecks_scope_and_changes(self):
        safe = dict(work_id=17, count=2, state='held', event_name='worker.held', created_at=timezone.now().isoformat())
        Audit.objects.create(case=self.case, actor=self.admin_user, action='custom.diagnostic', data=dict(
            safe, reason='private', notes='private', password='private', token='private', external_id='private',
            job_id={'secret': 'private'}, status=['private'], outcome='a free text message'))
        session = chat_dialogue.Session(self.room, str(uuid4()), 'Audit')
        result = session.invoke('audit_search', {'action': 'custom.diagnostic'})
        self.assertEqual(set(result['events'][0]), {'id', 'at', 'action', 'actor_id', 'case_id'})
        self.assertEqual(result['projection'], 'psl.ops.audit/v1')
        data = dict(turn='abc', work=2, tool='books', previous_status='held', turn_id='xyz',
                    filed_count=3, notes='private', current_phase=['private'], outcome='private')
        self.assertEqual(chat_ops._safe_audit_data(data, 'assistant.operation'),
                         dict(turn='abc', work=2, tool='books'))
        self.assertEqual(chat_ops._safe_audit_data(data, 'ops.recovery_executed'),
                         dict(turn_id='xyz', previous_status='held'))
        self.assertEqual(chat_ops._safe_audit_data(data, 'pmo.project_migrated'), dict(filed_count=3))
        self.assertEqual(chat_ops._safe_audit_data(data, 'assistant.unknown'), {})
        state = dict(calls=['audit_search'], evidence=session.guards)
        self.assertTrue(chat_dialogue.current(self.room, state))
        self.assertFalse(chat_dialogue.current(self.room, dict(calls=['audit_search'])))
        other = AssistantConversation.objects.create(actor=self.admin_user, case=self.case, persona='ops')
        self.assertFalse(chat_dialogue.current(other, state))
        Audit.objects.create(case=self.case, actor=self.admin_user, action='custom.diagnostic', data={})
        self.assertFalse(chat_dialogue.current(self.room, state))

    def test_answer_and_audit_commit_together_and_a_stale_claim_writes_neither(self):
        turn = AssistantTurn.objects.create(conversation=self.room, question='Health')
        claim = AssistantTurn.objects.filter(pk=turn.pk, status='queued')
        values = dict(status='answered', answer='Result', finished_at=timezone.now())
        with patch.object(assistant, 'event', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            assistant.record_answer(turn, claim, values)
        turn.refresh_from_db()
        self.assertEqual(turn.status, 'queued')
        self.assertTrue(assistant.record_answer(turn, claim, values))
        self.assertFalse(assistant.record_answer(turn, claim, dict(values, answer='Stale')))
        audit = Audit.objects.get(action='assistant.answered', data__turn=str(turn.pk))
        self.assertEqual(audit.data['answer_sha256'], hashlib.sha256(b'Result').hexdigest())
        turn.refresh_from_db()
        self.assertEqual(turn.answer, 'Result')

    def test_failed_reader_has_no_observation_and_repeated_successes_need_every_guard(self):
        session = chat_dialogue.Session(self.room, str(uuid4()), 'Check the sources')
        session.trace.append('audit_search')
        with patch.object(chat_ops, 'audit_search', side_effect=PermissionDenied), self.assertRaises(PermissionDenied):
            session.invoke('audit_search', {})
        _, reply = session.finish('Unsupported claim')
        self.assertIn('unavailable', reply.answer)
        self.assertEqual(reply.state['observations'], [])
        self.assertTrue(chat_dialogue.current(self.room, reply.state))
        for action in ['one', 'two']:
            session.trace.append('audit_search')
            session.invoke('audit_search', dict(action=action))
        self.assertEqual(len(session.observations), 2)
        session.guards.pop()
        with self.assertRaises(PermissionDenied):
            session.finish('Two results')

    def test_deadline_stops_the_next_tool_and_late_finalization(self):
        session = chat_dialogue.Session(self.room, str(uuid4()), 'Check the sources')
        calls = _call('system_health')
        calls['tool_calls'].extend(_call('audit_search')['tool_calls'])
        clock = [session.deadline - 4]

        def spend_budget(*args):
            clock[0] += 5
            return {}

        with patch.object(openrouter, 'monotonic', side_effect=lambda: clock[0]), patch.object(
                openrouter, 'chat_step', return_value=calls), patch.object(
                session, 'invoke', side_effect=spend_budget) as invoke:
            with self.assertRaises(TimeoutError):
                session.run()
            self.assertEqual(invoke.call_count, 1)
            with self.assertRaises(TimeoutError), openrouter.execution(session.deadline):
                session.finish('Too late')

    def test_delayed_expired_and_unresolved_turns_are_distinct(self):
        now = timezone.now()
        for status, minutes, operation in [('queued', 4, None), ('running', 4, None), ('running', 6, None),
                                            ('held', 1, {'tool': 'lines', 'dispatching': True}),
                                            ('held', 1, {'tool': 'documents', 'files': [1], 'dispatching': True})]:
            turn = AssistantTurn.objects.create(conversation=self.room, question='Check', operation=operation,
                                                status=status, started_at=now - timedelta(minutes=minutes))
            AssistantTurn.objects.filter(pk=turn.pk).update(created_at=turn.started_at)
        health = chat_ops.system_health(self.room)
        self.assertEqual(health['delayed_queued_turns_over_3m'], 1)
        self.assertEqual(health['delayed_running_turns_over_3m'], 1)
        self.assertEqual(health['recoverable_held_turns'], 1)
        self.assertEqual(health['recoverable_running_claims_over_5m'], 1)
        self.assertEqual(health['reconciliation_required_turns'], 1)
        chat_ops.propose_release_held_turn(self.room, turn_id=str(turn.pk))

    def test_scoped_identity_search_and_native_policy_state(self):
        users = get_user_model().objects
        for tenant, synthetic in [('psl', True), ('psl', False), ('elsewhere', True)]:
            case = Case.objects.create(tenant=tenant, synthetic=synthetic, kind='project', title='Team')
            for active in (True, False):
                user = users.create_user(f'match-{tenant}-{synthetic}-{active}', is_active=active)
                Grant.objects.create(case=case, user=user, action='case.read')
        result = chat_ops.permission_debug(self.room, user='match-')
        self.assertEqual({row['username'] for row in result['users']},
                         {'match-psl-True-True', 'match-psl-True-False'})
        self.assertEqual(chat_ops.permission_debug(self.room, user='match-elsewhere'),
                         chat_ops.permission_debug(self.room, user='absent'))
        from apps.identity import intake
        issuer = users.create_superuser('scope-test-issuer')
        subject = users.get(username='match-psl-True-True')
        for classification in ('synthetic', 'operational'):
            intake.provision(issuer, subject, self.case.tenant, {
                'format': 'psl.tenant-access/v3', 'create_cases': True, 'manage_access': False,
                'kinds': ['project'], 'allowed_actions': ['case.read'], 'initial_actions': ['case.read'],
                'classification': classification,
            }, timezone.now() + timedelta(hours=1), True, 'Test scope change')
            detail = chat_ops.permission_debug(self.room, user=subject.username)['users'][0]
            self.assertEqual(detail['tenant_authority'] is None, classification == 'operational')
        config = Configuration.objects.create(case=self.case, component='example', revision=2,
                                              envelope={}, created_by=self.admin_user)
        PolicyState.objects.create(configuration=config, state='draft', actor=self.admin_user)
        session = chat_dialogue.Session(self.room, str(uuid4()), 'Policy')
        row = session.invoke('policy_overview', {})['components'][0]
        self.assertEqual(session.guards[0]['kind'], 'policy_overview')
        self.assertTrue(chat_dialogue.current(self.room, {'evidence': session.guards}))
        self.assertEqual((row['version'], row['state'], row['status']), (2, 'draft', 'MISSING'))
        sources, choices = assistant.tool_context(self.room)
        self.assertIn('Administrator', str(sources))
        self.assertFalse(choices)

    def test_recovery_pins_claim_and_rolls_back_on_audit_failure(self):
        turn = AssistantTurn.objects.create(conversation=self.room, question='stuck')
        for status in ('queued', 'running'):
            turn.status, turn.started_at = status, timezone.now()
            turn.save()
            with self.assertRaises(ValidationError):
                chat_ops.propose_release_held_turn(self.room, turn_id=turn.pk)
        turn.started_at -= timedelta(minutes=10)
        turn.save()
        preview = chat_ops.propose_release_held_turn(self.room, turn_id=turn.pk)
        turn.started_at += timedelta(seconds=1)
        turn.save()
        self.assertEqual(chat_ops.confirm_recovery(self.room, preview.state).status, 'No change needed')
        preview = chat_ops.propose_release_held_turn(self.room, turn_id=turn.pk)
        with patch.object(chat_ops, 'event', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            chat_ops.confirm_recovery(self.room, preview.state)
        turn.refresh_from_db()
        self.assertEqual(turn.status, 'running')

    def test_dispatch_timeout_is_held_for_reconciliation(self):
        turn = AssistantTurn.objects.create(conversation=self.room, question='Check dispatch', status='running',
            started_at=timezone.now() - timedelta(minutes=6), operation={'tool': 'lines', 'dispatching': True})
        self.assertIsNone(assistant.claim_turn(turn.pk))
        stopped = assistant.reserve(self.admin_user, self.room.pk, uuid4(), '/stop')
        self.assertEqual(stopped.status, 'held')
        stopped.stale = False
        self.assertIn('Reconcile', chat_operations.public_result(stopped)['status'])
        with self.assertRaises(ValidationError):
            chat_ops.propose_release_held_turn(self.room, turn_id=turn.pk)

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
            actor=self.pmo_lead, case=self.case, persona='tola', scope='department',
        )
        stuck = AssistantTurn.objects.create(
            conversation=pmo_room, question='Stuck test question', status='held',
        )

        ops_room = self.room

        # Turn 1: Ops runs system_health + audit_search + stuck_work + permission_debug.
        diag_calls = [
            _call('system_health'),
            _call('stuck_work'),
            _call('audit_search', days=7, limit=10),
            _call('permission_debug', user=self.pmo_lead.username),
            _answer(f'Found 1 stuck held turn ({stuck.pk}) on ops.pmo.'),
        ]
        with patch.object(openrouter, 'chat_step', side_effect=diag_calls):
            t1 = self._run_turn(self.admin_user, ops_room, 'Check system health and stuck work')
        self.assertEqual(t1.status, 'answered')
        self.assertIn(str(stuck.pk), t1.answer)
        self.assertTrue(chat_operations.verified(t1))
        guards = {g['kind']: g['value'] for g in t1.operation['state']['evidence']}
        for name in ('system_health', 'audit_search', 'stuck_work', 'permission_debug'):
            self.assertEqual(guards[name]['scope']['actor'], self.admin_user.pk)
            self.assertEqual(len(guards[name]['hash']), 64)
            self.assertTrue(guards[name]['observed_at'])
        receipt = Audit.objects.get(action='assistant.operation', data__turn=str(t1.pk))
        self.assertEqual(receipt.data['answer_sha256'], hashlib.sha256(t1.answer.encode()).hexdigest())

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
        with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            self._run_turn(self.admin_user, ops_room, 'yesconfirm recovery')
        t3 = self._run_turn(self.admin_user, ops_room, chat_operations.review_command(t2))
        self.assertEqual((t3.operation.get('result') or {}).get('status'), 'Recovery complete')
        stuck.refresh_from_db()
        self.assertEqual(stuck.status, 'answered')
        self.assertTrue(
            Audit.objects.filter(case=self.case, action='ops.recovery_executed', data__recovery_action='release_turn', data__turn_id=str(stuck.pk)).exists()
        )
