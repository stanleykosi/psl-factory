"""Ageing uses the authorised summary and open lines, with only the external transport replaced."""
from copy import deepcopy
from decimal import Decimal
import os
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from adapters import quickbooks_reports as qb
from apps.agents import chat_book_balances as balances, chat_books as books
from apps.finance.report_books import Book
from apps.finance.report_layout import Layout
from apps.finance.report_models import ReportAction, ReportEdition
from . import test_chat_operations as fixture


TAB = 'Overdue by name'


def ageing(company, token, endpoint, params):
    response = fixture.accounting(company, token, endpoint, params)
    if not endpoint.startswith('reports/Aged'):
        return response
    customer = 'Receivable' in endpoint
    party = 'Customer' if customer else 'Vendor'
    labels = ['Current', '1 - 30', '31 - 60', '61 - 90', '91 and over' if customer else '91 and Over', 'Total']
    if customer:
        data = [['North', '20', '0', '70', '0', '-10', '80'],
                ['South', '0', '0', '0', '0', '30', '30'],
                ['East', '150', None, None, None, None, '150']]
    else:
        data = [['Cobalt', None, None, None, None, '19.03', '19.03']]
        data += [[name, None, None, None, None, '0', '0'] for name in ('=2+2', 'Green', 'Red', 'Blue', 'Gold')]

    def cells(values):
        return {'ColData': [{'value': v} for v in values]}

    if endpoint.endswith('Detail'):
        columns = [('Date', 'Date'), ('Transaction Type', 'String'), (party, 'String'),
                   ('Amount', 'Money'), ('Open Balance', 'Money')]
        rows = [cells(['2026-04-01', 'Journal Entry', r[0], '9876.54', r[-1]]) for r in data]
    else:
        columns = [('', party), *((t, 'Money') for t in labels)]
        total = ['170', '0', '70', '0', '20', '260'] if customer else [None] * 4 + ['19.03', '19.03']
        rows = [cells(r) for r in data] + [dict(group='GrandTotal', Summary=cells(['Total', *total]))]
    response['Columns']['Column'] = [{'ColTitle': t, 'ColType': k} for t, k in columns]
    response['Rows']['Row'] = rows
    return response


def pair(customer=True):
    with patch.object(qb, '_get', side_effect=ageing):
        return [qb.report(('sandbox', '123'), 'temporary-auth', name, '2026-11-01', '2026-11-30')
                for name in books.AGEING[0 if customer else 1]]


def workbook(result):
    layout = Layout()
    result.write(layout)
    return Book(layout.render())


class AgeingTests(SimpleTestCase):
    def test_explicit_ageing_questions_are_reads_and_exclude_instructions_to_act(self):
        last = {'view': 'AgedReceivableDetail'}
        for text, view in [
            ('Which customers are overdue?', 'AgedReceivableDetail'),
            ('Which suppliers are over 90 days late?', 'AgedPayableDetail'),
            ('What do we owe suppliers?', 'AgedPayableDetail'),
            ('Send reminders to overdue customers', ''),
            ('Can you pay overdue suppliers?', ''),
            ('Approve the overdue supplier payment', ''),
            ('Which approvals are overdue?', ''),
            ('Which customer projects are overdue?', ''),
            ('Which suppliers are overdue delivering milestones?', ''),
            ('Which customers and suppliers are overdue?', 'choose_party'),
        ]:
            with self.subTest(prompt=text):
                self.assertEqual(books.questions.direct(books.text(text), last), view)

    def test_separate_names_and_bands_keep_their_signs_even_when_the_net_is_positive(self):
        reports = pair()
        original = deepcopy(reports)
        summary = balances.overdue(*reports)
        text = summary.explanation(books._money)
        self.assertIn('past due', text)
        self.assertIn('31–60 days ₦70.00', text)
        self.assertIn('91+ days −₦10.00', text)
        self.assertIn('91+ days ₦30.00', text)
        self.assertIn('credits', text)
        self.assertIn('East  Unknown', text)
        self.assertNotIn('₦150.00', text)
        self.assertNotIn('₦20.00', text)
        self.assertNotIn('9,876.54', text)
        self.assertEqual([m['value'] for m in summary.metrics(books._money)], ['2', '1', '0', '1'])
        self.assertEqual(reports, original)
        sheet = workbook(summary)
        self.assertEqual(sheet.value(TAB, 'D5'), 70)
        self.assertEqual(sheet.value(TAB, 'F5'), -10)
        self.assertEqual(sheet.value(TAB, 'B7'), 150)
        self.assertIsNone(sheet.value(TAB, 'F7'))

    def test_over_ninety_uses_only_the_91_band_and_keeps_unknowns(self):
        result = balances.overdue(*pair(), over_90=True)
        self.assertEqual(result.bands, ('91+',))
        self.assertEqual(result.groups, (['South'], ['North'], [], ['East']))
        self.assertNotIn('₦70.00', result.explanation(books._money))
        sheet = workbook(result)
        self.assertEqual(sheet.label(TAB, 'C4'), '91+ days')
        self.assertEqual(sheet.label(TAB, 'A5'), 'South')
        self.assertEqual(sheet.value(TAB, 'C5'), 30)
        self.assertIsNone(sheet.value(TAB, 'C7'))

    def test_early_bands_blank_vendor_capitalisation_and_five_reported_zeros(self):
        result = balances.overdue(*pair(customer=False))
        metrics = result.metrics(books._money)
        self.assertEqual([m['value'] for m in metrics], ['1', '0', '5', '₦19.03'])
        self.assertEqual(metrics[-1]['detail'], 'Cobalt')
        text = result.explanation(books._money)
        self.assertIn('Blank bands are unknown', text)
        self.assertEqual(text.count('91+ days ₦0.00'), 5)
        sheet = workbook(result)
        self.assertEqual(sheet.label(TAB, 'A4'), 'Supplier')
        self.assertEqual(sheet.value(TAB, 'F5'), Decimal('19.03'))
        self.assertEqual(sheet.read(TAB)['A6'], ('=2+2', ''))
        self.assertEqual(sheet.value(TAB, 'F6'), 0)
        self.assertEqual(sheet.label(TAB, 'G6'), '91+')
        for address in ('C6', 'D6', 'E6'):
            self.assertIsNone(sheet.value(TAB, address))

    def test_an_all_blank_band_cannot_be_inferred_from_open_balances_or_entry_dates(self):
        summary, detail = pair(customer=False)
        for row in summary['rows']:
            row['cells'][5] = None
        result = balances.overdue(summary, detail, over_90=True)
        self.assertIn('left all requested 91+ days past due amounts blank', result.explanation(books._money))
        self.assertEqual(len(result.groups[-1]), 6)
        self.assertIsNone(workbook(result).value(TAB, 'C5'))

    def test_ambiguous_missing_inconsistent_or_unmatched_sources_are_explicit(self):
        summary, detail = pair()
        for heading in [('90+', 'Money'), ('61 - 90', 'Money'), ('91 and over', 'String')]:
            bad = deepcopy(summary)
            bad['columns'][5] = heading
            with self.subTest(heading=heading), self.assertRaises(balances.MissingEvidence):
                balances.overdue(bad, detail, over_90=True)
        bad = deepcopy(summary)
        bad['rows'][0]['cells'][2] = '3'
        suppliers, entries = pair(customer=False)
        suppliers['rows'][-1]['cells'][5] = '10'
        with self.assertRaisesRegex(balances.MissingEvidence, 'band total'):
            balances.overdue(suppliers, entries)
        swapped = deepcopy(detail)
        swapped['rows'][0]['cells'][-1], swapped['rows'][1]['cells'][-1] = '30', '80'
        for left, right in [(bad, detail), (summary, swapped), (summary, None),
                            (summary, dict(detail, basis='Cash')), (summary, dict(detail, end='2026-11-29'))]:
            with self.assertRaises(balances.MissingEvidence):
                balances.overdue(left, right)


@patch.dict(os.environ, {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': 'mock/flash'})
class OverdueChatTests(TestCase):
    support = fixture.OperationTests
    sample = support.sample
    setUpTestData = classmethod(support.setUpTestData.__func__)
    setUp, post = support.setUp, support.post
    ask, complete, connected = support.ask, support.complete, support.connected

    def test_customer_follow_up_reuses_the_same_reports_and_download_loses_access(self):
        self.connected()
        self.transport.side_effect = ageing
        with patch('adapters.openrouter.answer') as model:
            first = self.complete(self.ask('Which customers are overdue in November 2026?'))
            self.assertIn('31–60 days ₦70.00', first['answer'])
            self.assertIn('past due', first['answer'])
            calls = self.transport.call_count
            follow = self.complete(self.ask('Who is over 90 days late?'))
            self.assertIn('91+ days −₦10.00', follow['answer'])
            self.assertNotIn('₦70.00', follow['answer'])
            url = follow['result']['links'][0]['url']
            file = self.client.get(url)
            self.assertEqual(file.status_code, 200)
            self.assertEqual(Book(file.content).label(TAB, 'C4'), '91+ days')
            self.assertEqual(self.transport.call_count, calls)
            supplier = self.complete(self.ask('Which suppliers are overdue for November 2026?'))
            self.assertIn('Cobalt', supplier['answer'])
            self.assertEqual(supplier['answer'].count('91+ days ₦0.00'), 5)
            self.assertFalse(model.called)
        self.assertFalse(ReportAction.objects.exists())
        self.assertFalse(ReportEdition.objects.exists())
        self.grant.status = 'revocation_pending'
        self.grant.save(update_fields=['status'])
        self.assertIn(self.client.get(url).status_code, (403, 404))
        hidden = self.client.get('/api/v1/assistant/turns/' + follow['id']).json()
        self.assertEqual(hidden['status'], 'source_changed')
        self.assertIsNone(hidden['answer'])
