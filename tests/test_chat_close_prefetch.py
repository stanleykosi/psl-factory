"""Exercise close prefetch with actual database grants and only fixture Intuit transport."""
from datetime import date
from unittest.mock import patch

from django.test import TestCase

from apps.agents import chat_books
from apps.agents.assistant_models import AssistantBookCache
from . import test_chat_operations as ops


class ClosePrefetch(TestCase):
    sample = ops.OperationTests.sample
    setUpTestData = classmethod(sample.setUpTestData.__func__)
    supply, post, bills, generate, url = sample.supply, sample.post, sample.bills, sample.generate, sample.url

    def setUp(self):
        ops.OperationTests.setUp(self)
        self.chat.scope = 'department'
        self.chat.save(update_fields=['scope'])
        ops.OperationTests.connected(self)

    @patch.object(chat_books, '_day', return_value=date(2026, 12, 15))
    def test_close_reuses_authorised_inputs_without_overriding_explicit_refresh(self, _day):
        chat_books._warm_close(self.chat.pk, self.chat.actor_id, '2026-11')
        self.assertEqual(self.batches.call_count, 1)
        before = self.transport.call_count
        for kind in ('accounts', 'units'):
            report = chat_books.report_evidence(self.chat, kind, '2026-11', cache_only=True)
            self.assertIn('Cached reading', report['note'])
        self.assertEqual(self.transport.call_count, before)
        chat_books.report_evidence(self.chat, 'accounts', '2026-11', fresh=True)
        self.assertGreater(self.transport.call_count, before)

    def test_no_network_or_cache_writes_before_commit(self):
        with self.captureOnCommitCallbacks() as callbacks:
            chat_books.warm_close(self.chat, '2026-11')
        self.assertEqual(len(callbacks), 1)
        self.transport.assert_not_called()
        self.batches.assert_not_called()
        self.assertFalse(AssistantBookCache.objects.exists())
