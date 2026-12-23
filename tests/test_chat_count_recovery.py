"""QuickBooks count batches. Synthetic HTTP responses only, including the recovery attempt."""
from collections import Counter
from email.message import Message
from http.client import HTTPResponse
from io import BytesIO
import json
from socket import EAI_AGAIN, EAI_NONAME, gaierror, socketpair
from threading import Event
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from uuid import uuid4

from django.test import SimpleTestCase, TestCase

from adapters import quickbooks_reports as qb
from apps.agents import chat_books
from apps.agents.assistant_models import AssistantBookCache
from apps.core.models import Audit
from apps.finance import book_observations as books
from . import test_chat_operations as fixtures


COMPANY = ('sandbox', '123')
NAMES = tuple(qb.ENTITIES)[:qb.COUNT_BATCH]


def response(value):
    data = value if isinstance(value, bytes) else json.dumps(value).encode()
    reply = BytesIO(data)
    reply.status = 200
    reply.headers = Message()
    reply.headers['Content-Type'] = 'application/json'
    return reply


def failure(status, **headers):
    return HTTPError('https://example.invalid/private', status, 'private error', headers, None)


def count(index, value):
    return {'bId': 'c' + str(index), 'QueryResponse': {'totalCount': value}}


class BatchBoundaries(SimpleTestCase):
    def test_http_response_finishes_after_socket_ownership_passes_to_reader(self):
        request = qb.Request(qb._company_url(COMPANY, 'temporary-auth') + 'query')
        for framing, body in ((b'Content-Length: 7', b'{"n":1}'),
                              (b'Transfer-Encoding: chunked', b'4\r\n{"n"\r\n3\r\n:1}\r\n0\r\n\r\n')):
            for budget in (None, 2):
                with self.subTest(framing=framing, budget=budget):
                    reader, writer = socketpair()
                    with reader, writer, HTTPResponse(reader) as reply, patch.object(qb, 'build_opener') as opener:
                        writer.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n' + framing + b'\r\n\r\n' + body)
                        reply.begin()
                        reader.close()  # urllib releases its socket before returning the response.
                        opener.return_value.open.return_value = reply
                        deadline = qb.monotonic() + budget if budget else None
                        self.assertEqual(qb._json_response(request, deadline=deadline), {'n': 1})
                        self.assertTrue(reply.isclosed())

    def read(self, *responses, single=None):
        names = NAMES if single is None else ('row',)
        codes = Counter()
        with patch.object(qb, 'build_opener') as opener, patch.object(books, 'sleep') as sleep:
            transport = opener.return_value.open
            transport.side_effect = responses
            result, repeated = books._read_group(COMPANY, 'temporary-auth', names, single, retry_errors=codes)
        self.assertEqual(transport.call_count, len(responses))
        self.assertEqual(repeated, len(responses) == 2)
        self.assertEqual(sleep.call_count, int(repeated))
        if repeated:
            first, second = [call.args[0] for call in transport.call_args_list]
            self.assertEqual((first.get_method(), second.get_method()), ('POST', 'POST'))
            self.assertEqual((first.full_url, first.data), (second.full_url, second.data))
            self.assertEqual(len(json.loads(first.data)['BatchItemRequest']), len(names))
        self.assertEqual(tuple(result), names)
        return result, codes

    def test_dialogue_deadline_reaches_the_book_read_and_refresh(self):
        from adapters import intuit_oauth
        from apps.agents.chat_dialogue import Session
        session = Session(None, 'test', 'Check the statement')
        with patch.object(chat_books, 'can_read', return_value=True), patch.object(
                books, 'observe', side_effect=TimeoutError) as observe, self.assertRaises(TimeoutError):
            session.invoke('books', dict(view='BalanceSheet', start='2025-01-01', end='2025-01-31'))
        self.assertEqual(observe.call_args.kwargs['deadline'], session.deadline)
        with patch.object(intuit_oauth, 'monotonic', return_value=10), patch.object(
                intuit_oauth, 'build_opener') as opener:
            with self.assertRaises(TimeoutError):
                intuit_oauth.tokens('synthetic', 'synthetic', {}, deadline=9)
            opener.return_value.open.assert_not_called()

    def test_dialogue_deadline_bounds_open_and_prevents_late_retries(self):
        with patch.object(books, 'monotonic', return_value=10), patch.object(
                qb, 'monotonic', return_value=10), patch.object(qb, 'build_opener') as opener, patch.object(books, 'sleep') as sleep:
            transport = opener.return_value.open
            transport.side_effect = failure(503)
            _, retried = books._read_group(COMPANY, 'temporary-auth', NAMES, None, deadline=10.125)
            self.assertFalse(retried)
            self.assertEqual(transport.call_args.kwargs['timeout'], 0.125)
            sleep.assert_not_called()
            with self.assertRaises(TimeoutError):
                books._read_group(COMPANY, 'temporary-auth', NAMES, None, deadline=10)
            self.assertEqual(transport.call_count, 1)
            self.assertIsNone(qb.read_deadline.get())

    def test_transient_whole_batch_only_once_with_order_and_real_zero(self):
        for error, code in [(failure(500), 'http_500'), (URLError(gaierror(EAI_AGAIN, 'private')), 'temporary_dns')]:
            with self.subTest(code=code):
                rows = [count(i, i) for i in reversed(range(len(NAMES)))]
                result, retried = self.read(error, response({'BatchItemResponse': rows}))
                self.assertEqual(retried, {code: len(NAMES)})
                self.assertEqual([row['data'] for row in result.values()], list(range(len(NAMES))))
        result, _ = self.read(failure(500), failure(500))
        self.assertEqual(books._codes(result), {'http_500': len(NAMES)})
        self.assertTrue(all(row['error'] == 'unavailable' for row in result.values()))
        result, _ = self.read(failure(500), failure(429))
        self.assertEqual(books._codes(result), {'rate_limit': len(NAMES)})
        result, _ = self.read(failure(500), response({'BatchItemResponse': [count(0, 0)]}))
        self.assertEqual(result['Account'], {'data': 0})
        self.assertEqual(books._codes(result), {'missing_count': len(NAMES) - 1})

    def test_denial_throttling_advisories_and_ambiguous_failures_are_terminal(self):
        for error in [failure(status) for status in (400, 401, 403, 404, 429, 501, 505)] + [
                failure(500, **{'retry-after': ''}), failure(503, **{'Retry-After': '30'}),
                URLError(gaierror(EAI_NONAME, 'private')), URLError('private detail'),
                qb.Unavailable('unavailable'), qb.Unavailable('private diagnostic')]:
            with self.subTest(error=type(error).__name__):
                packets, codes = self.read(error)
                self.assertFalse(codes)
                self.assertNotIn('private', str(packets))
                self.assertTrue(all('data' not in row for row in packets.values()))
        for single in [('count', 'Account'), ('list', 'Attachable'), ('files', 1, 0, 1, None)]:
            self.assertFalse(self.read(failure(500), single=single)[1])

    def test_corrupt_conflicting_unknown_and_partial_answers_do_not_retry(self):
        for payload, reason in [
                (b'{"a":1,"a":2}', 'invalid_json'), (b'{', 'invalid_json'),
                ({'Fault': {'Message': 'private'}}, 'provider_fault'),
                ({'BatchItemResponse': {}}, 'invalid_batch'), ({'BatchItemResponse': []}, 'missing_count'),
                ({'BatchItemResponse': [count(0, 2), count(0, 3)]}, 'batch_correlation'),
                ({'BatchItemResponse': [count(99, 2)]}, 'batch_correlation')]:
            with self.subTest(reason=reason):
                packets, _ = self.read(response(payload))
                self.assertEqual(books._codes(packets), {reason: len(NAMES)})
                self.assertTrue(all(item['error'] == 'unexpected_reply' for item in packets.values()))
        rows = [count(0, 0), count(1, True), count(2, -1), dict(count(3, 5), Fault={}),
                {'bId': 'c4', 'Fault': {'Message': 'private'}}]
        packets, _ = self.read(response({'BatchItemResponse': rows}))
        self.assertEqual(packets['Account'], {'data': 0})
        self.assertEqual(books._codes(packets), {'invalid_count': 2, 'conflicting_count': 1,
                                                'batch_fault': 1, 'missing_count': len(NAMES) - len(rows)})
        self.assertNotIn('private', str(packets))

    def test_same_observation_hold_during_backoff_suppresses_retry(self):
        for held in (failure(429), failure(503, **{'Retry-After': '30'}), failure(403)):
            pause = Event()

            def peer(_):
                result, repeated = books._read_group(COMPANY, 'temporary-auth', ['Invoice', 'Bill'], None, pause=pause)
                self.assertFalse(repeated)
                self.assertIn('error', result['Invoice'])

            with patch.object(qb, 'build_opener') as builder, patch.object(books, 'sleep', side_effect=peer):
                builder.return_value.open.side_effect = [failure(500), held]
                result, repeated = books._read_group(COMPANY, 'temporary-auth', NAMES, None, pause=pause)
                self.assertFalse(repeated)
                self.assertEqual(builder.return_value.open.call_count, 2)
                self.assertEqual(books._codes(result), {'http_500': len(NAMES)})

    def test_explicit_retry_after_does_not_suggest_an_immediate_retry(self):
        packets, _ = self.read(failure(503, **{'Retry-After': '300'}))
        errors = {key: packet['error'] for key, packet in packets.items()}
        self.assertEqual(set(errors.values()), {'retry_after'})
        self.assertNotIn('in a moment', ' '.join(chat_books._missing({'errors': errors})))


class InventoryAudit(TestCase):
    sample = fixtures.OperationTests.sample
    setUpTestData = classmethod(sample.setUpTestData.__func__)
    setUp = fixtures.OperationTests.setUp
    connected = fixtures.OperationTests.connected

    def test_recovered_batch_produces_clean_cached_answer_and_safe_counts(self):
        self.connected()
        failed = False

        def transport(request):
            nonlocal failed
            if b'count(*) from Account"' in request.data and not failed:
                failed = True
                raise qb.Unavailable('unavailable', reason='http_500')
            return fixtures.batch_fixture(request)

        self.batches.side_effect = transport
        with patch.object(books, 'sleep'):
            answer = chat_books.handle(self.chat, 'Show QuickBooks inventory', {}, str(uuid4()))
        self.assertEqual((self.batches.call_count, self.transport.call_count), (4, 1))
        self.assertIn('26 QuickBooks record types', answer.answer)
        self.assertNotIn('Partial', answer.status)
        self.assertNotIn('http_500', str(answer))
        audit = Audit.objects.get(action='finance.quickbooks_chat_read').data
        self.assertEqual(audit['retry_errors'], {'http_500': len(NAMES)})
        self.assertEqual(audit['error_counts'], {})
        self.assertEqual(set(audit['retried']), set(NAMES))
        cached = chat_books.cached_reply(self.chat, 'Show QuickBooks inventory', {}, str(uuid4()))
        self.assertIn('Cached', cached.status)
        self.assertEqual((self.batches.call_count, self.transport.call_count), (4, 1))
        self.assertEqual(AssistantBookCache.objects.count(), len(qb.ENTITIES) + 2)

    def test_invalid_totals_stay_unknown_and_only_verified_zero_is_cached(self):
        self.connected()
        self.batches.return_value = {'BatchItemResponse': [count(0, 0), count(1, True),
                                     {'bId': 'c2', 'Fault': {'Message': 'private provider error'}}]}
        self.batches.side_effect = None
        result = books.observe(self.chat, {key: ('count', key) for key in NAMES})
        self.assertEqual(result['data'], {'Account': 0})
        self.assertEqual(set(result['errors'].values()), {'unexpected_reply'})
        self.assertEqual(self.batches.call_count, 1)
        self.assertEqual(AssistantBookCache.objects.count(), 1)
        audit = Audit.objects.get(action='finance.quickbooks_chat_read').data
        self.assertEqual(audit['error_counts'], {'invalid_count': 1, 'batch_fault': 1,
                                                'missing_count': len(NAMES) - 3})
        self.assertEqual(audit['retry_errors'], {})
        for value in ('private provider error', 'temporary-auth', 'c2'):
            self.assertNotIn(value, str(audit['error_counts']))
        self.assertNotIn('private provider error', str(result))
