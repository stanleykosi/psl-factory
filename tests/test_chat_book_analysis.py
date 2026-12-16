"""Chidi's dated explanations through staff chat, using an external QuickBooks fixture."""
from datetime import date
import os
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from apps.agents import chat_book_analysis as analysis, chat_books as books
from tests import test_chat_operations as ops


def facts(**figures):
    return [dict(label=name, amount=value, source='Profit and loss', currency='NGN', basis='Accrual')
            for name, value in figures.items()]


class AnalysisTests(SimpleTestCase):
    def answer(self, kind, current, prior):
        return analysis.explain(kind, [current, prior], ['November', 'October'], books._money)

    def test_change_is_signed_and_residual_is_disclosed(self):
        current = facts(Income='95', **{'Operating expenses': '10', 'Net income': '-4'})
        prior = facts(Income='100', **{'Operating expenses': '12', 'Net income': '2'})
        reply = self.answer('movement', current, prior)
        self.assertIn('₦6.00 lower', reply)
        self.assertIn('Lower income reduced profit by ₦5.00', reply)
        self.assertIn('Lower operating expenses increased profit by ₦2.00', reply)
        self.assertIn('decrease of ₦3.00 unexplained', reply)
        self.assertIn('cost of sales', reply)

    def test_margin_is_a_ratio_and_the_change_is_in_points(self):
        for label in ('Gross profit', 'Net income', 'Operating income'):
            result = self.answer(label, facts(Income='100', **{label: '-10'}), facts(Income='200', **{label: '30'}))
            self.assertIn('25.00 percentage points lower', result)
            self.assertIn('-10.00%', result)
            self.assertIn('15.00%', result)

    def test_no_fabricated_margins_or_mixed_controls(self):
        good = facts(Income='100', **{'Net income': '0'})
        for income in [None, '-10', '0']:
            result = self.answer('Net income', good, facts(Income=income, **{'Net income': '12'}))
            self.assertIn('0.00%', result)
            self.assertIn('can’t quote', result)
            self.assertNotIn('percentage points', result)
        for field, value in [('basis', ''), ('currency', 'USD'), ('basis', 'Cash')]:
            other = [dict(row, **{field: value}) for row in good]
            self.assertIn('consistent reporting basis', self.answer('movement', good, other))

    def test_explicit_scope_and_context(self):
        self.assertEqual(analysis.focus('why', {}), '')
        self.assertEqual(analysis.focus('why', {'view': 'ProfitAndLoss'}), 'movement')
        for text in ('what is a margin', 'why did project profit and cash fall', 'profit movement by unit'):
            self.assertEqual(analysis.focus(text, {}), '')


@patch.dict(os.environ, {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': 'mock/flash', 'OPENROUTER_API_KEY': 'fixture'})
class AnalysisChatTests(TestCase):
    sample = ops.OperationTests.sample
    setUpTestData = classmethod(sample.setUpTestData.__func__)
    supply, post, bills, generate, url = sample.supply, sample.post, sample.bills, sample.generate, sample.url
    setUp = ops.OperationTests.setUp
    connected = ops.OperationTests.connected
    ask = ops.OperationTests.ask
    complete = ops.OperationTests.complete

    @patch.object(books, '_day', return_value=date(2026, 12, 15))
    def test_followups_recheck_both_periods_without_refetching_the_same_statement(self, _today):
        self.connected()
        result = self.complete(self.ask('Why did our profit change in November 2026?'))
        self.assertIn('₦22.04 higher in November 2026 than in October 2026', result['answer'])
        self.assertIn('unexplained', result['answer'])
        calls = self.transport.call_count
        for question in ('What was our net margin?', 'And gross margin?', 'Which expenses drove that change?'):
            row = self.complete(self.ask(question))
            self.assertIn('November 2026', row['answer'])
            self.assertIn('October 2026', row['answer'])
            self.assertIn('income is missing' if 'margin' in question else 'matched expenses', row['answer'])
            self.assertEqual(calls, self.transport.call_count)
