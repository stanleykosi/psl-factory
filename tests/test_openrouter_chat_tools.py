"""Exercise the real transport and validators with synthetic provider responses."""
import json
import os
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

from adapters import openrouter


TOOLS = [{'type': 'function', 'function': {'name': 'books', 'parameters': {
    'type': 'object', 'properties': {'period': {'enum': ['previous', 'current']}},
    'required': ['period'], 'additionalProperties': False,
}}}]
MESSAGES = [{'role': 'user', 'content': 'Check last month.'}]
CALL = {'id': 'call_1', 'type': 'function', 'function': {'name': 'books', 'arguments': '{"period":"previous"}'}}
DETAILS = [{'type': 'reasoning.encrypted', 'data': 'opaque-signature'}]


def response(finish, **fields):
    return BytesIO(json.dumps({
        'id': 'test-generation', 'model': 'sample', 'usage': {'total_tokens': 120},
        'choices': [{'finish_reason': finish, 'message': {'role': 'assistant', **fields}}],
    }).encode())


@patch.dict(os.environ, OPENROUTER_API_KEY='test-key')
class OpenRouterToolTests(TestCase):
    def test_stream_requires_finish_and_done_before_accepting_text_or_tools(self):
        for delta, finish, done in [
            ({'content': 'Incomplete'}, None, True),
            ({'content': 'Incomplete'}, 'stop', False),
            ({'content': 'Incomplete'}, 'length', True),
            ({'tool_calls': [CALL]}, None, True),
            ({'tool_calls': [CALL]}, 'stop', True),
        ]:
            data = 'data: ' + json.dumps(dict(choices=[dict(delta=delta, finish_reason=finish)])) + '\n'
            with self.subTest(delta=delta, finish=finish, done=done), patch.object(
                    openrouter, 'open_completion', return_value=BytesIO((data + ('data: [DONE]\n' if done else '')).encode())):
                with self.assertRaises(openrouter.IncompleteResponse):
                    openrouter.chat_step('sample', MESSAGES, TOOLS, on_delta=lambda _: True)

    @patch.object(openrouter, 'urlopen')
    def test_call_replay_and_final_answer_without_tools(self, send):
        send.side_effect = [
            response('tool_calls', content=None, tool_calls=[dict(CALL, index=0)],
                     reasoning='hidden', reasoning_details=DETAILS),
            response('stop', content='Here is the result.', reasoning_details=DETAILS),
        ]
        with openrouter.record_usage() as receipt:
            turn = openrouter.chat_step('sample', MESSAGES, TOOLS, timeout=12)
            self.assertEqual(receipt['total_tokens'], 120)
        self.assertEqual(turn, {'role': 'assistant', 'content': None, 'tool_calls': [CALL], 'reasoning_details': DETAILS})
        messages = [*MESSAGES, turn, {'role': 'tool', 'tool_call_id': CALL['id'], 'content': 'synthetic'}]
        final = openrouter.chat_step('sample', messages, [])
        self.assertEqual(final, {'role': 'assistant', 'content': 'Here is the result.'})
        first, second = send.call_args_list
        self.assertEqual(first.kwargs['timeout'], 12)
        self.assertEqual(second.kwargs['timeout'], 35)
        initial, last = [json.loads(x.args[0].data) for x in (first, second)]
        for body in (initial, last):
            self.assertEqual(body['provider']['data_collection'], 'deny')
            self.assertEqual(body['provider']['sort'], 'latency')
            self.assertNotIn('response_format', body)
        self.assertEqual(initial['tools'], TOOLS)
        self.assertEqual(initial['tool_choice'], 'auto')
        self.assertTrue(initial['provider']['require_parameters'])
        self.assertEqual(last['messages'], messages)
        self.assertNotIn('tools', last)
        self.assertNotIn('tool_choice', last)

    @patch.object(openrouter, 'urlopen')
    def test_rejects_bad_calls_before_returning_any_proposal(self, send):
        invalid = [[CALL, CALL], [dict(CALL, id='')], [dict(CALL, type='custom')], ['invalid'],
                   [dict(CALL, function={'name': 'send', 'arguments': '{}'})],
                   [dict(CALL, id=str(n)) for n in range(9)]]
        for args in ('[]', 'invalid', '{}', '{"period":"current","post":true}', '{"period":"unsupported"}',
                     '{"period":"previous","period":"current"}', ' ' * 16385):
            invalid.append([dict(CALL, function={'name': 'books', 'arguments': args})])
        for calls in invalid:
            send.return_value = response('tool_calls', tool_calls=calls)
            with self.assertRaises(ValueError):
                openrouter.chat_step('sample', MESSAGES, TOOLS)
        send.return_value = response('tool_calls', tool_calls=[CALL])
        with self.assertRaises(ValueError):
            openrouter.chat_step('sample', MESSAGES, [])

    @patch.object(openrouter, 'urlopen')
    def test_stop_truncation_and_legacy_structured_completion(self, send):
        send.return_value = response('stop', content='Which month?')
        self.assertEqual(openrouter.chat_step('sample', MESSAGES, TOOLS)['content'], 'Which month?')
        send.return_value = response('length', tool_calls=[CALL])
        with self.assertRaises(openrouter.IncompleteResponse):
            openrouter.chat_step('sample', MESSAGES, TOOLS)
        for invalid in (response('stop', content=' '), response('stop', content='x', role='tool'),
                        response('stop', content='x', tool_calls=[CALL]), response('error', content='partial'),
                        BytesIO(b'x' * (openrouter.MAX_RESPONSE_BYTES + 1))):
            send.return_value = invalid
            with self.assertRaises(ValueError):
                openrouter.chat_step('sample', MESSAGES, TOOLS)
        send.return_value = response('stop', content='{"answer":"ok"}')
        self.assertEqual(openrouter.completion('sample', 'system', 'user', with_receipt=True),
                         ({'answer': 'ok'}, 'test-generation', 'sample'))
