"""Real assistant claims, quota ledger, cancellation, and provider boundary."""
from io import BytesIO
import json
import os
from unittest.mock import patch
from uuid import UUID, uuid4

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from adapters import openrouter
from apps.agents import assistant, assistant_budget, chat_operations
from apps.agents.assistant_models import (
    AssistantConversation, AssistantExecution, AssistantReservation, AssistantSettlement, AssistantTurn,
)
from apps.core.factory_api.agents import _turn_data
from apps.core.models import Audit, Case
from tests.process_role_helpers import role_accounts


@patch.dict(os.environ, OPENROUTER_MODEL='sample', OPENROUTER_API_KEY='fixture', PSL_OPS_REASONING='1')
class AssistantSafetyTests(TestCase):
    def setUp(self):
        self.case = Case.objects.create(tenant='test', title='Test', kind='project', synthetic=True)
        actors = role_accounts(self.case)
        self.actor = actors['admin']
        self.other = actors['pmo_head']
        self.room = self.room_for()
        self.client.force_login(self.actor)

    def room_for(self, actor=None, case=None):
        return AssistantConversation.objects.create(actor=actor or self.actor, case=case or self.case,
                                                    persona='ops', scope='department')

    def queued(self, room=None):
        return AssistantTurn.objects.create(conversation=room or self.room, question='Check the sources')

    def test_identical_microseconds_use_the_ordered_turn_key(self):
        a, b = [AssistantTurn.objects.create(pk=UUID(int=n), conversation=self.room, question='Next')
                for n in (1, 2)]
        self.room.turns.update(created_at=b.created_at)
        for before in (b, (b.created_at, b.pk)):
            self.assertEqual(chat_operations._last(self.room, before).pk, a.pk)
        self.assertIsNone(chat_operations._last(self.room, b.created_at))

    def test_stop_via_api_targets_exact_claim_and_retry_does_not_stop_successor(self):
        turn = assistant.claim_turn(self.queued().pk)
        url = f'/api/v1/assistant/conversations/{self.room.pk}/messages'
        displayed = self.client.get(f'/api/v1/assistant/turns/{turn.pk}').json()
        self.assertEqual(displayed['started_at'], turn.started_at.isoformat())
        data = dict(text='/stop', idempotency_key=str(uuid4()), turn_id=str(turn.pk),
                    expected_claim=displayed['started_at'])

        def stop(**changes):
            return self.client.post(url, {**data, **changes}, content_type='application/json')

        self.assertEqual(stop(expected_claim=None).status_code, 409)
        self.assertEqual(stop(turn_id=str(uuid4())).status_code, 409)
        self.assertEqual(stop().status_code, 202)
        newer = self.queued()
        self.assertEqual(stop().json()['message_id'], str(turn.pk))
        self.assertEqual(stop(turn_id=str(newer.pk)).status_code, 409)
        self.assertEqual(stop(idempotency_key=str(uuid4())).status_code, 409)
        newer.refresh_from_db()
        self.assertEqual(newer.status, 'queued')

    def test_reconciliation_projection_and_dispatch_fence(self):
        turn = assistant.claim_turn(self.queued().pk)
        turn.operation = {'tool': 'lines', 'dispatching': True}
        turn.save()
        result = assistant.reserve(self.actor, self.room.pk, uuid4(), '/stop', turn_id=turn.pk,
                                   expected_claim=turn.started_at)
        self.assertEqual(result.status, 'running')
        result.status = 'held'
        result.stale = False
        row = _turn_data(result)
        self.assertIs(row['reconciliation_required'], True)
        self.assertIn(str(turn.pk), row['reconciliation_url'])
        self.assertIn('Reconcile', row['reconciliation_summary'])
        result.reconciliation_work_id = 123
        self.assertEqual(_turn_data(result)['reconciliation_url'], '/work/123')

    def test_worker_cleanup_records_the_expired_claim_and_clears_partial_text(self):
        from datetime import timedelta
        from django.utils import timezone
        from config import worker

        turn = assistant.claim_turn(self.queued().pk)
        AssistantTurn.objects.filter(pk=turn.pk).update(
            started_at=timezone.now() - assistant.CLAIM_TIMEOUT - timedelta(seconds=1), answer='unfinished')
        with patch.object(worker, 'Event') as stop, patch.object(worker.signal, 'signal'), patch(
                'django.db.connections.close_all'), patch('django.db.close_old_connections'):
            stop.return_value.is_set.side_effect = [False, True]
            worker.consumer('work_assistant')
        turn.refresh_from_db()
        self.assertEqual((turn.status, turn.answer), ('held', ''))
        self.assertTrue(AssistantExecution.objects.filter(turn=turn, failure_category='lease_expired').exists())
        self.assertTrue(Audit.objects.filter(action='assistant.held', data__turn=str(turn.pk)).exists())

    def test_fair_claim_rotates_organisation_then_actor(self):
        first = self.queued()
        backlog = self.queued(self.room_for())
        other = self.queued(self.room_for(self.other))
        case = Case.objects.create(tenant='second', title='Second', kind='project', synthetic=True)
        second = self.queued(self.room_for(case=case))
        self.assertEqual([assistant.claim_turn().pk for _ in range(4)],
                         [first.pk, second.pk, other.pk, backlog.pk])

    def test_admission_is_cumulative_and_replays_do_not_consume_slots(self):
        key = uuid4()
        with override_settings(PSL_ASSISTANT_ACTOR_PENDING=1):
            turn = assistant.reserve(self.actor, self.room.pk, key, 'Explain system availability')
            self.assertEqual(turn.status, 'queued')
            self.assertEqual(assistant.reserve(self.actor, self.room.pk, key, turn.question).pk, key)
            with self.assertRaises(assistant_budget.BudgetExceeded):
                assistant.reserve(self.actor, self.room_for().pk, uuid4(), 'Explain system availability')
        with override_settings(PSL_ASSISTANT_ORG_PENDING=1):
            with self.assertRaises(assistant_budget.BudgetExceeded):
                assistant.reserve(self.actor, self.room_for().pk, uuid4(), 'Explain system availability')
        self.assertEqual(AssistantTurn.objects.count(), 1)

    @override_settings(PSL_ASSISTANT_COST_RESERVE_PER_CALL='0.4', PSL_ASSISTANT_ORG_DAILY_COST='0.6')
    def test_reservation_and_settlement_include_failed_and_unknown_usage(self):
        turn = assistant.claim_turn(self.queued().pk)
        body = {'model': 'sample', 'max_tokens': 10}
        with assistant_budget.generation(turn, body, {'usage': {'total_tokens': 5, 'cost': 0.1}}):
            with self.assertRaises(assistant_budget.BudgetExceeded):
                with assistant_budget.generation(turn, body, {}):
                    self.fail('Concurrent reservation exceeded the cap')
        with self.assertRaises(TimeoutError), assistant_budget.generation(turn, body, {}):
            raise TimeoutError
        unknown = AssistantSettlement.objects.latest('pk')
        self.assertIsNone(unknown.cost)
        self.assertIsNone(unknown.total_tokens)
        self.assertIsNone(assistant_budget.usage(turn)['cost'])
        with self.assertRaises(assistant_budget.BudgetExceeded), assistant_budget.generation(turn, body, {}):
            self.fail('Unknown expenditure must retain its reservation')
        self.assertEqual(AssistantReservation.objects.count(), 2)

    def test_daily_token_limit_checks_prior_settlements_and_full_history(self):
        turn = assistant.claim_turn(self.queued().pk)
        body = {'model': 'sample', 'max_tokens': 10, 'messages': ['history' * 100]}
        with assistant_budget.generation(turn, body, {'usage': {'total_tokens': 700}}):
            pass
        for key in ['PSL_ASSISTANT_ACTOR_DAILY_TOKENS', 'PSL_ASSISTANT_ORG_DAILY_TOKENS']:
            with override_settings(**{key: 1000}), self.assertRaises(ValidationError):
                with assistant_budget.generation(turn, body, {}):
                    self.fail('The prior usage and the next prompt must both count')

    def test_provider_receipt_is_atomic_and_budget_refusal_does_not_call_provider(self):
        def request():
            room = self.room_for()
            return assistant.claim_turn(assistant.reserve(
                self.actor, room.pk, uuid4(), 'Explain system availability').pk)

        payload = dict(id='gen-123', model='actual-model', usage=dict(prompt_tokens=12, completion_tokens=3,
                       total_tokens=15, cost=0.003), choices=[dict(delta=dict(content='Ready'), finish_reason='stop')])
        stream = BytesIO(('data: ' + json.dumps(payload) + '\ndata: [DONE]\n').encode())
        with patch.object(openrouter, 'urlopen', return_value=stream) as send:
            turn = request()
            self.assertTrue(assistant.answer_claim(turn, 'sample'))
            receipt = AssistantExecution.objects.get(turn=turn)
            self.assertIsNone(receipt.failure_category)
            self.assertGreaterEqual(receipt.elapsed_ms, 0)
            self.assertEqual(receipt.usage['generation_ids'], ['gen-123'])
            self.assertEqual(receipt.usage['model'], 'actual-model')
            self.assertEqual(receipt.usage['total_tokens'], 15)
            self.assertEqual(float(receipt.usage['cost']), 0.003)
            self.assertEqual(Audit.objects.get(action='assistant.operation', data__turn=str(turn.pk)).data[
                'generation_ids'], ['gen-123'])
            with override_settings(PSL_ASSISTANT_ACTOR_DAILY_TOKENS=1):
                refused = request()
                self.assertTrue(assistant.answer_claim(refused, 'sample'))
                self.assertEqual(refused.execution.failure_category, 'budget')
                self.assertIsNone(refused.execution.usage['cost'])
            send.assert_called_once()
