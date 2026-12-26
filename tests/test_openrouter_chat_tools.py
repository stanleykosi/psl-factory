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
    def test_non_streaming_drip_shrinks_socket_across_nested_deadlines(self):
        from types import SimpleNamespace
        clock, timeouts = [10], []

        class Drip(BytesIO):
            fp = SimpleNamespace(raw=SimpleNamespace(_sock=SimpleNamespace(settimeout=timeouts.append)))

            def read1(self, size):
                clock[0] += 1
                return super().read1(min(size, 1))

        with patch.object(openrouter, 'monotonic', side_effect=lambda: clock[0]), patch.object(
                openrouter, 'urlopen', return_value=Drip(b'{"choices":[]}')) as send:
            with self.assertRaises(TimeoutError), openrouter.execution(13), openrouter.execution(99):
                openrouter.chat_step('sample', MESSAGES, TOOLS, timeout=2)
        self.assertEqual(send.call_args.kwargs['timeout'], 2)
        self.assertEqual(timeouts, [2, 2, 1])

    def test_retry_cannot_start_after_original_deadline(self):
        from urllib.error import HTTPError
        clock = [0]
        refusal = HTTPError(openrouter.URL, 429, 'busy', {'Retry-After': '1'}, None)
        with patch.object(openrouter, 'monotonic', side_effect=lambda: clock[0]), patch.object(
                openrouter, 'urlopen', side_effect=refusal) as send, patch.object(
                openrouter, 'sleep', side_effect=lambda _: clock.__setitem__(0, 4)):
            with self.assertRaises(TimeoutError), openrouter.execution(3):
                openrouter.chat_step('sample', MESSAGES, TOOLS)
        self.assertEqual(send.call_count, 1)

    def test_stream_bounds_each_line_even_without_a_newline(self):
        class CheckedStream(BytesIO):
            def read1(self, size=-1):
                if not 0 < size <= openrouter.MAX_STREAM_LINE_BYTES + 1:
                    raise AssertionError('Unbounded stream read')
                return super().read1(size)

        stream = CheckedStream(b':' + b'x' * openrouter.MAX_STREAM_LINE_BYTES)
        with patch.object(openrouter, 'open_completion', return_value=stream):
            with self.assertRaisesRegex(ValueError, 'maximum size'):
                openrouter.chat_step('sample', MESSAGES, TOOLS, on_delta=lambda _: True)

    def test_stream_deadline_includes_heartbeats_and_time_inside_a_read(self):
        clock = [0]

        class Drip(BytesIO):
            def read1(self, size=-1):
                clock[0] += 1
                return super().readline(size)

        with patch.object(openrouter, 'monotonic', side_effect=lambda: clock[0]), patch.object(
                openrouter, 'open_completion', return_value=Drip(b': heartbeat\ndata: [DONE]\n')):
            with self.assertRaises(TimeoutError):
                openrouter.chat_step('sample', MESSAGES, TOOLS, timeout=2, on_delta=lambda _: True)

    def test_fragmented_line_shrinks_the_socket_timeout_on_each_read(self):
        from types import SimpleNamespace

        clock, timeouts = [0], []
        sock = SimpleNamespace(settimeout=timeouts.append)

        class Drip(BytesIO):
            fp = SimpleNamespace(raw=SimpleNamespace(_sock=sock))

            def read1(self, size):
                clock[0] += 1
                return super().read1(min(size, 1))

        with patch.object(openrouter, 'monotonic', side_effect=lambda: clock[0]):
            with self.assertRaises(TimeoutError):
                list(openrouter._stream_lines(Drip(b': trickle without newline'), 3))
        self.assertEqual(timeouts, [3, 2, 1])

    def test_material_delta_cannot_disappear(self):
        for invalid in [{'content': ['not ']}, {'tool_calls': [False]}, {'tool_calls': {}},
                        {'tool_calls': [{'index': 0, 'function': {'arguments': []}}]}, []]:
            frames = [({'content': 'Payment is '}, None), (invalid, None), ({'content': 'confirmed'}, 'stop')]
            raw = ''.join('data: '+json.dumps({'choices':[dict(delta=d,finish_reason=f)]})+'\n' for d,f in frames)
            with patch.object(openrouter, 'open_completion', return_value=BytesIO((raw+'data: [DONE]\n').encode())):
                with self.assertRaises(openrouter.IncompleteResponse):
                    openrouter.chat_step('sample', MESSAGES, TOOLS, on_delta=lambda text: True)

    def test_choice_content_cannot_be_silently_dropped(self):
        for choice in ({'content': 'lost', 'delta': {}}, {'content': 'lost'}, {'text': 'lost', 'delta': {}}):
            frame = json.dumps({'choices': [dict(choice, finish_reason='stop')]})
            stream = BytesIO(f'data: {frame}\n\ndata: [DONE]\n'.encode())
            with patch.object(openrouter, 'open_completion', return_value=stream), self.assertRaises(openrouter.IncompleteResponse):
                openrouter.chat_step('sample', MESSAGES, TOOLS, on_delta=lambda _: True)

    def test_valid_stream_still_flushes_the_last_delta(self):
        delta = dict(content='Ready')
        data = json.dumps(dict(choices=[dict(delta=delta, finish_reason='stop')]))
        stream = BytesIO(f': hello\ndata: {data}\n\ndata: [DONE]\n'.encode())
        received = []
        with patch.object(openrouter, 'open_completion', return_value=stream):
            result = openrouter.chat_step('sample', MESSAGES, TOOLS, on_delta=received.append)
        self.assertEqual(result['content'], 'Ready')
        self.assertEqual(received, ['Ready'])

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
        self.assertEqual(json.loads(send.call_args.args[0].data)['max_tokens'], 16384)

    @patch.object(openrouter, 'open_completion')
    def test_stream_accepts_trailing_empty_usage_chunk_and_rejects_trailing_content(self, open_stream):
        def sse(chunks):
            lines = [f'data: {json.dumps(c)}\n\n'.encode() for c in chunks] + [b'data: [DONE]\n\n']
            return BytesIO(b''.join(lines))

        open_stream.return_value = sse([
            {'id': 'gen-1', 'model': 'sample', 'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': 'Hi!'}, 'finish_reason': None}]},
            {'id': 'gen-1', 'model': 'sample', 'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': ''}, 'finish_reason': 'stop'}]},
            {'id': 'gen-1', 'model': 'sample', 'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': ''}, 'finish_reason': 'stop'}],
             'usage': {'prompt_tokens': 5, 'completion_tokens': 2}},
        ])
        deltas = []
        result = openrouter.chat_step('sample', MESSAGES, TOOLS, on_delta=lambda text: deltas.append(text) or True)
        self.assertEqual(result['content'], 'Hi!')
        self.assertEqual(deltas[-1], 'Hi!')

        open_stream.return_value = sse([
            {'id': 'gen-2', 'model': 'sample', 'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': 'Hi!'}, 'finish_reason': 'stop'}]},
            {'id': 'gen-2', 'model': 'sample', 'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': ' extra'}, 'finish_reason': 'stop'}]},
        ])
        with self.assertRaises(openrouter.IncompleteResponse):
            openrouter.chat_step('sample', MESSAGES, TOOLS, on_delta=lambda _text: True)
