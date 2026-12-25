"""Conversation → governed report services → private Excel. Only external storage is simulated."""
import json
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase

from apps.agents import chat_reports as chat, chat_report_intents as language, chat_report_book
from apps.agents.assistant_models import AssistantConversation
from apps.agents.upload_views import upload_file
from apps.core.models import Audit, Case
from apps.finance import preparation, report_inputs, generation
from apps.finance.report_books import Book
from apps.finance.report_models import ReportAction, ReportEdition, ReportInput, ReportPreparation
from . import test_finance_generation as fixtures
from .helpers import use_environment


class IntentTests(SimpleTestCase):
    @patch.object(language, 'today_local', return_value=date(2026, 12, 15))
    def test_earlier_month_changes_only_the_reading_and_annual_requests_need_clarification(self, _):
        previous = dict(stage='gaps', kind='accounts', period='2026-11')
        for question in ['And the month before?', 'The previous month', 'Two months ago']:
            self.assertTrue(language.matches(question, previous))
            result = language.intent(question, previous)
            self.assertEqual((result['period'], result['action']), ('2026-10', 'summary'))
        self.assertEqual(language.intent('Same month last year', previous)['period'], '2025-11')
        self.assertEqual(language.intent('What about the prior month?', dict(previous, cutoff='2026-11-10'))['cutoff'],
                         '2026-10-10')
        self.assertTrue(language.intent('Generate management accounts for Q1 2026', previous)['invalid_date'])

    def test_calendar_boundaries(self):
        today = date(2026, 1, 2)
        for phrase, expected in [
                ('last month', ('2025-12', '')), ('this month', ('2026-01', '2026-01-02')),
                ('as of today', ('2026-01', '2026-01-02')), ('yesterday', ('2026-01', '2026-01-01')),
                ('November 2025', ('2025-11', '')), ('30th of November 2025', ('2025-11', '2025-11-30')),
                ('September 14, 2025', ('2025-09', '2025-09-14')), ('2024-02-29', ('2024-02', '2024-02-29')),
                ('November', ('2025-11', '')), ('2025-12', ('2025-12', '')), ('04/2025', ('2025-04', '')),
                ('15/11/2025', ('2025-11', '2025-11-15')), ('Last month, December 2025', ('2025-12', ''))]:
            with self.subTest(phrase):
                self.assertEqual(language.dates(phrase.lower(), today, 'accounts'), [expected])
        self.assertTrue(language.intent('Generate management accounts for 2026-02-29', {})['invalid_date'])
        self.assertTrue(language.intent('Generate receivables for 2026-13', {})['invalid_date'])
        self.assertTrue(language.intent('Generate receivables as of 05/11/2026', {})['invalid_date'])
        self.assertTrue(language.matches('Generate a month-end statement', {}))

    def test_quickbooks_invoice_and_pmo_questions_are_not_hijacked(self):
        for phrase in ['Show QuickBooks P&L', 'Prepare an invoice', 'Submit the weekly client report',
                       'What do I have to do?', 'Can you verify April verification revenue?']:
            self.assertFalse(language.matches(phrase, {}), phrase)
        self.assertFalse(language.matches('Log an issue', {'stage': 'edition'}))
        self.assertTrue(language.matches('Generate management accounts from QuickBooks for last month', {}))
        self.assertTrue(language.matches('Go ahead without them', {'stage': 'gaps'}))
        self.assertFalse(language.confirmed('yes', 'approved'))

    def test_trial_balance_requires_unambiguous_money_columns_and_preserves_source_order(self):
        report = dict(name='TrialBalance', start='2026-11-01', end='2026-11-30', currency='NGN', basis='Accrual',
                      columns=[('Accounts', 'Account'), ('Credit', 'Money'), ('Debit', 'Money')],
                      rows=[dict(cells=['001 Not a code', '100', None], account_id='001'),
                            dict(cells=['Second line', '0', '-10'], account_code='0340'),
                            dict(group='GrandTotal', cells=['Total', '100', '-10'])])
        ledger = chat_report_book.ledger_accounts(report)
        self.assertEqual(ledger['rows'], [[None, '001 Not a code', None, '100'], ['0340', 'Second line', '-10', '0']])
        self.assertEqual(chat_report_book.ledger_accounts(dict(report, name='ProfitAndLoss')), {})
        ambiguous = dict(report, columns=[('', 'Account'), ('Debit', 'Money'), ('Debit', 'Money')])
        self.assertEqual(chat_report_book.ledger_accounts(ambiguous), {})
        self.assertEqual(chat_report_book.ledger_accounts(dict(report, empty=True)), {})
        self.assertEqual(language.ledger_query('Show account #0042'), {'mode': 'number', 'code': '0042'})
        self.assertEqual(language.ledger_query('Show GL code AB-0007'), {'mode': 'number', 'code': 'AB-0007'})
        self.assertIsNone(language.ledger_query('Change account number 0042'))
        self.assertIsNone(language.ledger_query('Approve this trial balance'))

    def test_the_model_can_only_hint_at_reads(self):
        self.assertNotIn(language.intent('What about that report?', {},
                         {'kind': 'accounts', 'period': '2026-01', 'intent': 'approved'})['action'],
                         ('approved', 'confirm'))
        self.assertEqual(language.intent('Generate it for January 2026', {},
                         {'kind': 'accounts', 'intent': 'summary'})['action'], 'readiness')
        self.assertNotEqual(language.intent('Do not generate receivables for January 2026', {})['action'], 'generate')
        self.assertNotEqual(language.intent('Do not approve this report', {'stage': 'confirm', 'review': 'approved'})['action'], 'confirm')


@patch.dict('os.environ', {'PSL_OPENROUTER_COORDINATION': '0'})
class ReportChatTests(TestCase):
    examples = fixtures.GenerationTests
    setUpTestData = classmethod(examples.setUpTestData.__func__)
    supply = examples.supply
    post = examples.post
    operating = examples.operating
    finances = examples.finances
    bills = examples.bills
    cash_plan = examples.cash_plan
    generate = examples.generate
    url = examples.url
    review = examples.review

    def setUp(self):
        self.examples.setUp(self)
        self.chat = AssistantConversation.objects.create(case=self.case, actor=self.member, persona='chidi')
        self.supervisor = AssistantConversation.objects.create(case=self.case, actor=self.lead, persona='chidi')

    def ask(self, question, prior=None, *, conversation=None, attachments=None):
        conversation = conversation or self.chat
        state = dict(prior.state) if prior else {}
        if attachments is not None:
            state['attachments'] = attachments
        self.assertTrue(chat.matches(conversation, question, state), question)
        reply = chat.handle(conversation, question, state, str(uuid4()))
        self.assertIsNotNone(reply, question)
        json.dumps(reply.state)
        json.dumps(reply.display('reports', '2026-12-14T10:00:00Z'))
        self.assertTrue(chat.current(conversation, reply.state), reply)
        return reply

    def test_type_period_missing_records_and_an_honest_checklist(self):
        first = self.ask('Chidi, please put together a report for me.')
        self.assertEqual(first.state['stage'], 'kind')
        self.assertEqual(len(first.suggestions), 4)
        when = self.ask('Management accounts', first)
        self.assertEqual(when.state['stage'], 'period')
        with patch.object(language, 'today_local', return_value=date(2026, 2, 1)):
            gaps = self.ask('Last month', when)
        self.assertEqual(gaps.state['period'], '2026-01')
        self.assertEqual(gaps.state['stage'], 'gaps')
        self.assertIn('Staff costs from HR', gaps.answer)
        self.assertIn('Monthly targets — Jan–Dec 2026', gaps.answer)
        self.assertFalse(any(item['download'] for item in gaps.links))
        copy = self.ask('Go ahead anyway', gaps)
        name, raw = chat.download(self.chat, copy.state)
        self.assertEqual(name, 'accounts-2026-01-checklist.xlsx')
        self.assertEqual(Book(raw).label('Draft and coverage', 'C1'), 'Input checklist')
        self.assertIsNone(Book(raw).value('Income statement', 'H27'))
        self.assertFalse(ReportEdition.objects.exists())
        self.assertFalse(ReportAction.objects.exists())
        self.assertFalse(ReportPreparation.objects.exists())

    def test_private_working_copy_unknown_and_explicit_zero_recheck(self):
        self.supply('sales', '2026-01-03,ZERO,Example,baas,verification,BaaS,0,100,')
        gaps = self.ask('Please generate my January 2026 management accounts')
        copy = self.ask(chat.PREVIEW, gaps)
        name, raw = chat.download(self.chat, copy.state)
        self.assertEqual(name, 'accounts-2026-01-incomplete.xlsx')
        book = Book(raw)
        self.assertEqual(book.value('Notes 1-4', 'G9'), Decimal('0.00'))
        self.assertIsNone(book.value('Income statement', 'H9'))
        self.assertIsNone(book.value('Income statement', 'H27'))
        self.assertIn('Inputs and checks', book.paths)
        self.assertFalse(ReportEdition.objects.exists())
        self.assertNotIn('approved', copy.state)
        self.supply('pay', '2026-01-04,PAY,salary,BaaS,200')
        self.assertFalse(chat.current(self.chat, copy.state))
        with self.assertRaises(PermissionDenied):
            chat.download(self.chat, copy.state)
        changed = self.ask('Go ahead', gaps)
        self.assertEqual(changed.state['stage'], 'gaps')
        self.assertIn('changed', changed.answer)

    def test_quickbooks_observations_are_separate_from_unclassified_psl_totals(self):
        run = generation.Run(self.case, '2026-01', 'accounts', self.member).calculate()
        synthetic = dict(available=True, start='2026-01-01', end='2026-01-15',
                         as_of='2026-01-15', note='Synthetic observations',
                         figures=[dict(label='Income', amount=None, currency='NGN', source='P&L'),
                                  dict(label='Expenses', amount='550.01', currency='NGN', source='P&L'),
                                  dict(label='Cash', amount='0', currency='NGN', source='Cash flow')])
        raw = chat_report_book.preview(run, self.case, dict(as_of='2026-01-15', cutoff='2026-01-15', books=synthetic))
        book = Book(raw)
        self.assertIsNone(book.value('QuickBooks observations', 'B5'))
        self.assertEqual(book.value('QuickBooks observations', 'B6'), Decimal('550.01'))
        self.assertEqual(book.value('QuickBooks observations', 'B7'), Decimal(0))
        with self.assertRaises(ValidationError):
            chat_report_book.preview(run, self.case, dict(as_of='2026-01-15', cutoff='2026-01-15',
                                                           books=dict(synthetic, end='2026-01-31')))
        self.assertIsNone(book.value('Income statement', 'H9'))
        self.assertIsNone(book.value('Income statement', 'H27'))
        self.assertFalse(ReportEdition.objects.exists())

    def test_interim_draft_and_explanation_never_use_later_sales_or_month_end_balances(self):
        self.finances()
        late = '2026-01-25,LATE25,LaterCustomer,baas,verification,BaaS,1,987654,,'
        self.supply('sales', fixtures.with_zero_inventory('sales', late),
                    prior=ReportInput.objects.get(source='sales').pk)
        for kind, sheet in [('management accounts', 'Income statement'), ('business-unit financials', 'Income stat')]:
            with self.subTest(kind=kind):
                gaps = self.ask(f'Generate {kind} as of 15 January 2026')
                preview = self.ask('Go ahead anyway', gaps)
                explained = self.ask('Explain the profit', preview)
                guide = self.ask('Where do I get the missing inputs?', preview)
                for item in (gaps, preview, explained, guide):
                    self.assertNotIn('figure', item.state)
                    self.assertNotIn('987,654', item.answer)
                    self.assertFalse(any(m['detail'].startswith('Finance · ') for m in item.metrics))
                    self.assertNotIn('LATE25', item.answer)
                self.assertIn('15 January 2026', explained.answer)
                self.assertIn('Full-month Finance figures are excluded', explained.answer)
                self.assertIn('Check the full month', preview.suggestions)
                book = Book(chat.download(self.chat, preview.state)[1])
                self.assertIn(sheet, book.paths)
                self.assertNotIn('Sheet2', book.paths)
                self.assertNotIn('BalanceSheet', book.paths)
                for tab in book.paths:
                    cells = book.read(tab)
                    self.assertNotIn('LATE25', str(cells))
                    self.assertFalse(any(isinstance(value, Decimal) for value, _ in cells.values()))
                full = self.ask('Check the full month', explained)
                self.assertNotIn('cutoff', full.state)
                self.assertTrue(any(m['detail'].startswith('Finance · ') for m in full.metrics))
                if kind == 'management accounts':
                    self.assertIn('987,654.00', full.answer)
        self.assertFalse(ReportEdition.objects.exists())
        self.assertFalse(ReportPreparation.objects.exists())

    def test_dated_debt_copy_omits_customer_rows_later_settlements_and_control_until_full_month(self):
        self.bills()
        request = self.ask('Generate receivables as of 5 January 2026')
        preview = self.ask('Go ahead', request)
        detail = self.ask('Explain the outstanding debt', preview)
        for reply in (request, preview, detail):
            self.assertNotIn('650.00', reply.answer)
            self.assertNotIn('650.00', str(reply.metrics))
        book = Book(chat.download(self.chat, preview.state)[1])
        self.assertFalse({'GL', 'Invoice Report', 'Open invoices'}.intersection(book.paths))
        self.assertNotIn('Example', str(book.read('SUMMARY')))
        self.assertIsNone(book.value('SUMMARY', 'B168'))
        self.assertIsNone(book.value('SUMMARY', 'B169'))
        full = self.ask('What about the whole month?', detail)
        self.assertNotIn('cutoff', full.state)
        self.assertIn('650.00', full.answer)
        self.assertFalse(ReportPreparation.objects.exists())

    def test_native_preparation_then_separate_review_and_verified_download(self):
        self.bills()
        first = self.ask('Generate receivables for January 2026')
        self.assertTrue(first.refresh)
        self.assertEqual(first.upload_case_id, str(self.case.pk))
        self.assertEqual(self.ask('Generate receivables for January 2026').state['revision'], first.state['revision'])
        self.assertEqual(ReportPreparation.objects.count(), 1)
        self.assertFalse(ReportEdition.objects.exists())
        self.assertTrue(preparation.process())
        result = chat.refresh(self.chat, first.state)
        self.assertFalse(result.refresh)
        self.assertEqual(result.state['status'], 'draft')
        self.assertIn('₦650.00', result.answer)
        self.assertTrue(result.links[0]['download'])
        self.assertTrue(result.links[0]['url'].endswith('/file'))
        ready = self.ask('Check report status', first)
        self.assertEqual(ready.state['edition'], result.state['edition'])
        permission = self.ask('Can I submit this report for review?', ready)
        self.assertEqual(permission.state['stage'], 'edition')
        self.assertIn('You can submit', permission.answer)
        self.assertFalse(ReportAction.objects.exists())
        note = self.ask('Submit for review', ready)
        summary = self.ask('Customer receipts checked against the ledger', note)
        self.assertEqual(summary.state['stage'], 'confirm')
        self.assertFalse(ReportAction.objects.exists())
        self.ask('Yes', summary)
        self.assertFalse(ReportAction.objects.exists())
        sent = self.ask('Confirm submission', summary)
        self.assertEqual(sent.state['status'], 'submitted')
        self.assertFalse(chat.current(self.chat, ready.state))
        self.assertNotIn('Confirm approval', self.ask('Approve this report', sent).suggestions)
        self.assertEqual(ReportAction.objects.count(), 1)
        lead = self.supervisor
        view = self.ask('Show receivables for January 2026', conversation=lead)
        advice = self.ask('Can I approve this report?', view, conversation=lead)
        self.assertIn('You can approve', advice.answer)
        self.assertEqual(advice.state['stage'], 'edition')
        self.assertFalse(ReportAction.objects.filter(action='approved').exists())
        decision = self.ask('Approve this report because I matched the customer schedule', view, conversation=lead)
        self.assertEqual(decision.state['stage'], 'confirm')
        self.assertTrue(chat.needs_worker(lead, 'Confirm approval', decision.state))
        self.assertEqual(self.ask('Go ahead', decision, conversation=lead).state['stage'], 'confirm')
        self.assertEqual(ReportAction.objects.count(), 1)
        approved = self.ask('Confirm approval', decision, conversation=lead)
        self.assertEqual(approved.state['status'], 'approved')
        filename, raw = chat.download(lead, approved.state)
        self.assertEqual(filename, 'receivables-2026-01-v1-approved.xlsx')
        self.assertEqual(Book(raw).value('SUMMARY', 'B168'), Decimal('650'))
        self.assertEqual(raw, chat.download(lead, approved.state)[1])
        self.assertTrue(Audit.objects.filter(action='finance.report_published').exists())
        self.assertFalse(chat.current(lead, decision.state))
        self.ask('Confirm approval', decision, conversation=lead)
        self.assertEqual(ReportAction.objects.filter(action='approved').count(), 1)

    def test_private_cutoff_cannot_redirect_a_review_even_when_the_month_is_repeated(self):
        self.bills()
        self.generate('receivables')
        draft = self.ask('Show January 2026 receivables')
        proposal = self.ask('Submit for review because I checked the records', draft)
        submitted = self.ask('Confirm submission', proposal)
        lead = self.supervisor
        gaps = self.ask('Generate receivables as of 15 January 2026', conversation=lead)
        self.assertEqual(gaps.state['stage'], 'gaps')
        preview = self.ask('Go ahead anyway', gaps, conversation=lead)
        self.assertEqual(preview.state['stage'], 'preview')
        for prior, phrase in [
            (gaps, 'Approve January 2026 receivables because I checked the ledger'),
            (preview, 'Can I approve this report for January 2026?'),
            (preview, 'Return January 2026 receivables because the creditor is missing'),
            (preview, 'Approve receivables as of 15 January 2026 because I checked the ledger'),
        ]:
            paused = self.ask(phrase, prior, conversation=lead)
            self.assertEqual(paused.status, 'No decision taken')
            self.assertEqual(paused.state['stage'], prior.state['stage'])
            self.assertEqual(paused.state['cutoff'], '2026-01-15')
            self.assertNotIn('edition', paused.state)
            self.assertIn('Open saved report v1', paused.suggestions)
        ignored = self.ask('Confirm approval', paused, conversation=lead)
        self.assertEqual(ignored.status, 'No decision taken')
        copy = self.ask('Download the draft', ignored, conversation=lead)
        self.assertEqual(copy.state['stage'], 'preview')
        self.assertIn('incomplete', chat.download(lead, copy.state)[0])
        mismatch = self.ask('Open saved report v9', copy, conversation=lead)
        self.assertEqual(mismatch.status, 'No decision taken')
        self.assertEqual(ReportAction.objects.count(), 1)
        selected = self.ask('Open saved report v1', mismatch, conversation=lead)
        self.assertEqual(selected.state['edition'], submitted.state['edition'])
        self.assertNotIn('cutoff', selected.state)
        decision = self.ask('Approve this report because I checked the ledger', selected, conversation=lead)
        self.assertEqual(decision.state['stage'], 'confirm')
        self.assertFalse(ReportAction.objects.filter(action='approved').exists())
        approved = self.ask('Confirm approval', decision, conversation=lead)
        self.assertEqual(approved.state['status'], 'approved')

    def test_earlier_cutoff_after_viewing_saved_version_cannot_quote_its_figures_or_status(self):
        self.bills()
        saved = self.generate('receivables')
        draft = self.ask('Show January 2026 receivables')
        self.assertIn('650.00', draft.answer)
        dated = self.ask('What is missing as of 15 January 2026?', draft)
        self.assertEqual(dated.state['stage'], 'gaps')
        self.assertNotIn('650.00', dated.answer)
        status = self.ask('Check report status', dated)
        self.assertEqual(status.status, 'Interim check')
        self.assertIn('15 January 2026', status.answer)
        self.assertNotIn('edition', status.state)
        self.assertIn('Open saved report v1', status.suggestions)
        reopened = self.ask('Open saved report v1', status)
        self.assertEqual(reopened.state['edition'], saved['id'])
        self.assertNotIn('cutoff', reopened.state)
        self.assertFalse(ReportAction.objects.exists())

    def test_direct_interim_review_requires_opening_the_monthly_edition(self):
        self.bills()
        self.generate('receivables')
        draft = self.ask('Show January 2026 receivables')
        proposal = self.ask('Submit for review because I checked the records', draft)
        submitted = self.ask('Confirm submission', proposal)
        lead = self.supervisor
        for prior in (None, self.ask('Show January 2026 receivables', conversation=lead)):
            paused = self.ask('Approve receivables as of 15 January 2026 because I checked the ledger',
                              prior, conversation=lead)
            self.assertEqual(paused.status, 'No decision taken')
            self.assertEqual(paused.state['stage'], 'interim')
            self.assertIn('15 January 2026', paused.answer)
            self.assertNotIn('edition', paused.state)
            self.assertIn('Open saved report v1', paused.suggestions)
            ignored = self.ask('Confirm approval', paused, conversation=lead)
            self.assertEqual(ignored.status, 'No decision taken')
            selected = self.ask('Open saved report v1', ignored, conversation=lead)
            self.assertEqual(selected.state['edition'], submitted.state['edition'])
            self.assertNotIn('cutoff', selected.state)
        month_end = self.ask('Approve receivables as of 31 January 2026 because I checked the ledger', conversation=lead)
        self.assertEqual(month_end.state['stage'], 'confirm')
        self.assertFalse(ReportAction.objects.filter(action='approved').exists())

    def test_full_month_private_download_stays_private_until_saved_version_is_selected(self):
        self.supply('bills', '2026-01-03,B,Example,I1,2026-01-13,invoice,700,50')
        saved = self.generate('receivables')
        gaps = self.ask('Check report inputs for January 2026 receivables')
        preview = self.ask('Go ahead anyway', gaps)
        blocked = self.ask('Submit receivables for January 2026 because I checked the schedule', preview)
        self.assertEqual(blocked.status, 'No decision taken')
        copy = self.ask('Download the draft', blocked)
        self.assertEqual(copy.state['stage'], 'preview')
        self.assertIn('incomplete', chat.download(self.chat, copy.state)[0])
        selected = self.ask('Show the saved version', copy)
        self.assertEqual(selected.state['edition'], saved['id'])
        self.assertFalse(ReportAction.objects.exists())

    @patch.object(language, 'today_local', return_value=date(2026, 2, 10))
    def test_month_end_differences_and_selective_recovery(self, _):
        self.bills('656')
        plan = self.ask('Can you put together our month-end pack for January 2026?')
        self.assertIn('Ledger less customer schedule differs by ₦6', plan.answer)
        started = self.ask(chat.pack.CONFIRM, plan)
        for _ in range(4):
            self.assertTrue(preparation.process())
        self.assertIn('Match invoices', self.ask(chat.pack.CHECK, started).answer)
        prior = ReportInput.objects.get(source='control').pk
        self.supply('control','2026-01-31,L,120,650',prior=prior)
        self.assertEqual(list(ReportPreparation.objects.filter(state='queued').values_list('kind',flat=True)),
                         ['receivables'])
        self.assertTrue(preparation.process())
        self.assertFalse(preparation.process())
        self.assertNotIn('Match invoices', self.ask(chat.pack.CHECK, started).answer)

    def test_standalone_cash_plan_ignores_unrelated_debt_approval(self):
        self.bills()
        self.supply('plan','2026-02-01,E1,in,8,Expected fees,100,0,,','2026-02')
        preparation.request_run(self.member, self.case.pk, '2026-02', 'forecast')
        self.assertTrue(preparation.process())
        job = ReportPreparation.objects.get(kind='forecast')
        before = job.revision
        self.review(self.generate('receivables'))
        job.refresh_from_db()
        self.assertEqual((job.state,job.revision), ('waiting',before))
        self.assertFalse(preparation.process())

    def test_forecast_owns_its_input_question(self):
        from apps.agents.chat_operations import _route
        question = 'Use November’s closing figures for a December 2026 cash forecast. Which parts need my input?'
        self.assertEqual(_route(self.chat, question, '', {}, []), 'reports')
        request = language.intent(question, {})
        self.assertEqual(request.get('period'), '2026-12', request)
        self.assertEqual(request.get('action'), 'readiness')

    @patch.object(language, 'today_local', return_value=date(2026, 2, 10))
    def test_one_month_end_request_through_four_independent_approvals(self, _):
        self.finances()
        self.bills()
        self.cash_plan()
        plan = self.ask('Can you put together our month-end pack for January 2026?')
        started = self.ask(chat.pack.CONFIRM, plan)
        self.assertEqual(ReportPreparation.objects.count(), 4)
        for _ in range(4):
            self.assertTrue(preparation.process())
        forecast = ReportPreparation.objects.get(kind='forecast')
        self.assertEqual(forecast.state, 'waiting')
        self.assertIn('approved January 2026 receivables', self.ask(chat.pack.CHECK, started).answer)
        initial = forecast.revision
        for kind, month, sheet, cell, amount in [
                ('accounts', '2026-01', 'Income statement', 'H27', '0.65'),
                ('units', '2026-01', 'Income stat', 'U14', '650'),
                ('receivables', '2026-01', 'SUMMARY', 'B168', '650'),
                ('forecast', '2026-02', 'Sheet1', 'F35', '600')]:
            with self.subTest(kind=kind):
                status = self.ask(chat.pack.CHECK, started)
                title = chat.TITLES[kind]
                draft = self.ask('Open ' + title, status)
                self.assertEqual(draft.state.get('period'), month, draft.answer)
                self.assertEqual(draft.state.get('status'), 'draft', draft.answer)
                note = self.ask('Submit for review', draft)
                summary = self.ask('Checked the underlying records and reconciled the amounts.', note)
                sent = self.ask('Confirm submission', summary)
                self.assertEqual(sent.state['status'], 'submitted')
                lead = self.supervisor
                view = self.ask(f'Show {title} for {language.month_label(month)}', conversation=lead)
                check = self.ask('Approve this report because I checked the supporting records', view, conversation=lead)
                approved = self.ask('Confirm approval', check, conversation=lead)
                self.assertEqual(approved.state.get('status'), 'approved', approved.answer)
                forecast.refresh_from_db()
                if kind in ('accounts', 'units'):
                    self.assertEqual((forecast.state, forecast.revision), ('waiting', initial))
                if kind == 'receivables':
                    self.assertEqual((forecast.state, forecast.revision), ('queued', initial + 1))
                    self.assertEqual(Audit.objects.filter(action='finance.preparation_queued',
                        data__trigger='receivables_approved', data__report='forecast').count(), 1)
                filename, content = chat.download(lead, approved.state)
                self.assertIn('approved', filename)
                self.assertEqual(Book(content).value(sheet, cell), Decimal(amount))
                for _ in range(4):
                    if not preparation.process():
                        break
        self.assertEqual(ReportEdition.objects.count(), 4)
        self.assertEqual(ReportAction.objects.filter(action='approved').count(), 4)
        for edition in ReportEdition.objects.all():
            checked = Audit.objects.get(action='finance.preparation_checked', data__report=edition.kind,
                                        data__missing=[])
            self.assertEqual(checked.data['passed'], checked.data['checks'])
            self.assertEqual(checked.data['sources'], edition.result['input_ids'])
            if edition.kind == 'forecast':
                self.assertEqual(checked.data['approved_debt'], ReportEdition.objects.get(kind='receivables').pk)
            if edition.kind == 'units':
                self.assertIn('split', checked.data['sources'])

    @patch.object(language, 'today_local', return_value=date(2026, 2, 10))
    def test_month_end_pack_preparation_and_progress(self, _):
        from apps.agents.chat_operations import _route
        prompt = 'Prepare the month-end pack'
        self.assertEqual(_route(self.chat, prompt, '', {}, []), 'reports')
        month = self.ask(prompt)
        self.assertEqual(month.state['stage'], 'pack_month')
        plan = self.ask('Last month', month)
        self.assertEqual(plan.state['period'], '2026-01')
        self.assertIn('February 2026', plan.answer)
        self.assertEqual(self.ask('Go ahead', plan).state['stage'], 'pack')
        self.assertFalse(ReportPreparation.objects.exists())
        self.assertEqual(_route(self.chat, chat.pack.CONFIRM, 'reports', plan.state, []), 'reports')
        started = self.ask(chat.pack.CONFIRM, plan)
        self.assertEqual(ReportPreparation.objects.filter(state='queued').count(), 4)
        self.assertIn('started nothing', self.ask(chat.pack.CONFIRM, plan).answer)
        for _ in range(4):
            self.assertTrue(preparation.process())
        status = self.ask(chat.pack.CHECK, started)
        self.assertIn('waiting for inputs', status.answer)
        self.assertEqual(self.ask('Report 3', status).state['kind'], 'receivables')
        self.bills()
        self.assertTrue(preparation.process())
        refreshed = self.ask('Check the month-end pack for January 2026')
        draft = self.ask('Report 3', refreshed)
        self.assertEqual(draft.state['status'], 'draft')
        self.assertIn('receivables', chat.download(self.chat, draft.state)[0])
        self.assertFalse(ReportAction.objects.filter(action__in=['submitted', 'approved']).exists())
        self.assertFalse(preparation.process())

    @patch.object(language, 'today_local', return_value=date(2026, 2, 10))
    def test_month_end_pack_rechecks_scope_and_sources(self, _):
        prompt = 'Prepare all four reports for January 2026'
        self.assertEqual(self.ask('Prepare the month-end pack for this month').state['stage'], 'pack_month')
        plan = self.ask(prompt)
        excluded = AssistantConversation.objects.create(case=self.case, actor=self.cto, persona='chidi')
        self.assertFalse(chat.current(excluded, plan.state))
        self.bills()
        self.assertFalse(chat.current(self.chat, plan.state))
        changed = self.ask(chat.pack.CONFIRM, plan)
        self.assertIn('started nothing', changed.answer)
        self.assertFalse(ReportPreparation.objects.exists())
        self.generate('receivables')
        fresh = self.ask(prompt)
        self.assertIn('3 new preparations', fresh.answer)
        self.ask(chat.pack.CONFIRM, fresh)
        self.assertFalse(ReportPreparation.objects.filter(kind='receivables').exists())
        self.assertEqual(ReportEdition.objects.count(), 1)

    def test_wait_resume_all_templates_and_private_copies(self):
        waiting = self.ask('Prepare management accounts for 2026-01')
        request = self.ask(chat.WATCH, waiting)
        self.assertTrue(preparation.process())
        self.assertEqual(chat.refresh(self.chat, request.state).status, 'Waiting for records')
        self.finances()
        self.bills()
        self.cash_plan()
        self.assertTrue(preparation.process())
        self.assertEqual(chat.refresh(self.chat, request.state).state['status'], 'draft')
        for kind, title, tab in [('accounts', 'Management accounts', 'Income statement'),
                                 ('units', 'Business-unit financials', 'Income stat'),
                                 ('receivables', 'Receivables', 'SUMMARY'), ('forecast', 'Cash forecast', 'Sheet1')]:
            period = '2026-02' if kind == 'forecast' else '2026-01'
            answer = self.ask(f'Generate {title} for {period}')
            if answer.refresh:
                self.assertTrue(preparation.process())
                answer = self.ask('Check report status', answer)
            self.assertEqual(answer.state['status'], 'draft', answer)
            name, raw = chat.download(self.chat, answer.state)
            self.assertIn(kind, name)
            self.assertIn(tab, Book(raw).paths)
            if kind == 'receivables':
                row = self.client.get(self.base + '/edition/' + str(answer.state['edition'])).json()
                self.review(row)
        self.assertEqual(ReportEdition.objects.count(), 4)

    def test_refusal_after_source_change_and_explicit_return(self):
        prior = self.bills()
        self.generate('receivables')
        draft = self.ask('Show January 2026 receivables')
        proposal = self.ask('Submit for review because I checked the records', draft)
        submitted = self.ask('Confirm submission', proposal)
        decision = self.ask('Approve January 2026 receivables because I checked the ledger', conversation=self.supervisor)
        self.supply('control', '2026-01-31,L,120,656', prior=prior)
        self.assertFalse(chat.current(self.supervisor, decision.state))
        rejected = self.ask('Confirm approval', decision, conversation=self.supervisor)
        self.assertEqual(rejected.status, 'Sources changed')
        self.assertFalse(ReportAction.objects.filter(action='approved').exists())
        stale = self.ask('Show January 2026 receivables')
        self.assertTrue(stale.state['stale'])
        correction = self.ask('Return for changes because the control changed', stale)
        returned = self.ask('Confirm return', correction)
        self.assertEqual(returned.state['status'], 'returned')
        self.assertFalse(chat.current(self.chat, submitted.state))

    def test_scoped_discovery_and_comparison(self):
        self.bills()
        self.generate('receivables')
        self.supply('bills', '2026-02-03,B,Example,I1,2026-02-13,invoice,700,50', '2026-02')
        self.supply('settlements', '2026-02-15,none,,,,', '2026-02')
        self.supply('control', '2026-02-28,L,120,750', '2026-02')
        self.generate('receivables', period='2026-02')
        listing = self.ask('Show my latest reports')
        self.assertEqual(len(listing.state['options']), 2)
        latest = self.ask('Report 1', listing)
        self.assertEqual(latest.state['period'], '2026-02')
        change = self.ask('Compare with the previous month', latest)
        self.assertIn('up ₦100.00', change.answer)
        self.assertEqual(len(change.sources), 2)
        excluded = AssistantConversation.objects.create(case=self.case, actor=self.cto, persona='chidi')
        self.assertFalse(chat.current(excluded, change.state))
        with self.assertRaises(PermissionDenied):
            chat.download(excluded, latest.state)
        tola = AssistantConversation.objects.create(case=self.case, actor=self.member, persona='tola')
        self.assertFalse(chat.matches(tola, 'Generate a report'))
        self.assertIsNone(chat.handle(tola, 'Generate a report', {}, str(uuid4())))

    def test_choice_between_projects_and_stale_coverage_confirmation(self):
        other = Case.objects.create(title='Other project', tenant=self.case.tenant, synthetic=True, kind='project')
        department = AssistantConversation.objects.create(case=self.case, actor=self.lead, persona='chidi', scope='department')
        prompt = self.ask('Generate management accounts for January 2026', conversation=department)
        self.assertEqual(prompt.state['stage'], 'workspace')
        self.assertEqual(len(prompt.state['choices']), 2)
        selected = self.ask('Workspace 2', prompt, conversation=department)
        self.assertEqual(selected.state['case_id'], str(self.case.pk))
        self.assertFalse(chat.current(self.chat, prompt.state))
        ask = self.ask('Approve receivables as of 15 January 2026', conversation=department)
        self.assertEqual(ask.state['stage'], 'workspace')
        self.bills()
        self.generate('receivables')
        paused = self.ask('Workspace 2', ask, conversation=department)
        self.assertEqual(paused.state['stage'], 'interim')
        self.assertIn('Open saved report v1', paused.suggestions)
        sole = self.ask('Generate management accounts for January 2026')
        self.assertEqual(sole.state['case_id'], str(self.case.pk))
        self.assertNotEqual(str(other.pk), sole.state['case_id'])

    def test_uploaded_extract_needs_coverage_and_exact_prior_before_replacement(self):
        lead = self.supervisor
        ask = self.ask('Generate management accounts for January 2026', conversation=lead)
        upload = self.ask('Upload sales', ask, conversation=lead)
        self.assertEqual(upload.upload_case_id, str(self.case.pk))
        self.assertTrue(upload.links[0]['download'])
        template_name, raw = chat.download(lead, upload.state)
        self.assertEqual(template_name, 'sales-2026-01-input.xlsx')
        sheet = Book(raw)
        self.assertEqual(list(sheet.paths), ['Input'])
        self.assertEqual(sheet.label('Input', 'J1'), 'classification_ref')
        guide = self.ask('Show input codes', upload, conversation=lead)
        self.assertIn('2026-01-03,SALE1', guide.answer)
        self.assertIn('verification', guide.answer)
        def file(amount):
            contents = ','.join(report_inputs.columns('sales')) + f'\n2026-01-03,S,Example,baas,verification,BaaS,1,{amount},,'
            return upload_file(self.lead, self.case, SimpleUploadedFile('sales.csv', contents.encode()))
        one = file(600)
        offer = self.ask('Here is the sales file', upload, conversation=lead, attachments=[one.pk])
        self.assertEqual(offer.state['stage'], 'coverage')
        self.assertTrue(chat.needs_worker(lead, 'Confirm complete coverage', offer.state))
        self.assertEqual(self.ask('Yes', offer, conversation=lead).state['stage'], 'coverage')
        self.assertFalse(ReportInput.objects.exists())
        applied = self.ask('Confirm complete coverage', offer, conversation=lead)
        self.assertEqual(applied.state['stage'], 'uploaded')
        self.assertEqual(ReportInput.objects.get().records[0]['rate'], '600')
        self.assertTrue(Audit.objects.filter(action='finance.report_input_coverage_confirmed').exists())
        second = self.ask('New sales extract', applied, conversation=lead, attachments=[file(750).pk])
        self.assertIn('replaces v1', second.answer)
        self.client.force_login(self.lead)
        self.supply('sales', '2026-01-03,S,Example,baas,verification,BaaS,1,800,,', prior=ReportInput.objects.get().pk)
        self.assertFalse(chat.current(lead, second.state))
        result = self.ask('Confirm complete coverage', second, conversation=lead)
        self.assertIn('No report input was replaced', result.answer)
        self.assertEqual(ReportInput.objects.count(), 2)

    def test_project_grant_wrapped_quickbooks_draft_explanation_comparison_and_revocation(self):
        from datetime import timedelta
        from django.test import override_settings
        from apps.finance import intuit_connection as oauth
        from apps.finance.intuit_models import IntuitConnection
        from apps.policy.organisation_rules import register
        from .test_intuit_connection import CFG, ORIGIN

        use_environment(self, dict(CFG, PSL_QBO_TENANT=self.case.tenant))
        self.enterContext(override_settings(CSRF_TRUSTED_ORIGINS=[ORIGIN]))
        register(self.admin, self.case, self.admin)
        grant = IntuitConnection(home=self.case, status='connected', configuration=oauth.fingerprint(oauth.options()))
        oauth.store_tokens(grant, ('sample-access', 'sample-refresh', timedelta(hours=1), timedelta(days=5)))
        grant.save()

        def external(company, access, endpoint, params):
            self.assertEqual(company, ('sandbox', '123'))
            self.assertEqual(access, 'sample-access')
            if endpoint == 'query':
                if 'from Account' in params['query']:
                    return {'QueryResponse': {'Account': [
                        {'Id': '20', 'AcctNum': '0042', 'Name': 'Cash desk'},
                        {'Id': '21', 'AcctNum': '0999'}, {'Id': '21', 'AcctNum': '0998'},
                        {'Id': '22', 'AcctNum': '0007'}]}}
                return {'QueryResponse': {'totalCount': 0}}
            name = endpoint.split('/')[-1]
            start, end = params['start_date'], params['end_date']
            if name == 'TrialBalance':
                return {'Header': {'ReportName': name, 'StartPeriod': start, 'EndPeriod': end,
                                   'Currency': 'NGN', 'ReportBasis': 'Accrual'},
                        'Columns': {'Column': [{'ColType': 'Account', 'ColTitle': 'Accounts'},
                                               {'ColType': 'Money', 'ColTitle': 'Debit'},
                                               {'ColType': 'Money', 'ColTitle': 'Credit'}]},
                        'Rows': {'Row': [
                            {'ColData': [{'value': 'Cash desk', 'id': '20'}, {'value': '175.55'}, {}]},
                            {'ColData': [{'value': 'Cash desk', 'id': '33'}, {}, {'value': '175.55'}]},
                            {'ColData': [{'value': '=SUM(A1:A5)', 'id': '21'}, {'value': '0'}, {}]},
                            {'ColData': [{'value': 'Reserve', 'id': '22'}, {}, {}]},
                            {'group': 'GrandTotal', 'Summary': {'ColData': [
                                {'value': 'Total'}, {'value': '175.55'}, {'value': '175.55'}]}}]}}
            income = '250' if start == '2026-02-01' else '175'
            rows = [{'group': 'Income', 'Header': {'ColData': [{'value': 'Income'}]},
                     'Rows': {'Row': [{'ColData': [{'value': 'One detail', 'id': '20'}, {'value': '0'}]}]},
                     'Summary': {'ColData': [{'value': 'Income'}, {'value': ''}]}},
                    {'group': 'NetIncome', 'Summary': {'ColData': [{'value': 'Net income'}, {'value': income}]}}]
            return {'Header': {'ReportName': name, 'StartPeriod': start, 'EndPeriod': end,
                               'Currency': 'NGN', 'ReportBasis': 'Accrual'},
                    'Columns': {'Column': [{'ColType': 'Account', 'ColTitle': 'Accounts'},
                                           {'ColType': 'Money', 'ColTitle': 'Total'}]},
                    'Rows': {'Row': rows if name == 'ProfitAndLoss' else []}}

        requests = self.enterContext(patch('adapters.quickbooks_reports._get', side_effect=external))
        lead = self.supervisor
        ask = 'Generate management accounts for February 2026'
        self.assertTrue(chat.needs_worker(lead, ask, {}))
        self.assertFalse(chat.needs_worker(self.chat, ask, {}))
        gaps = self.ask(ask, conversation=lead)
        self.assertIn('income blank', gaps.answer)
        self.assertIn('₦250.00', gaps.answer)
        self.assertFalse(chat.current(self.chat, gaps.state))
        unpinned = dict(gaps.state, books=dict(gaps.state['books'], pin=''))
        self.assertFalse(chat.current(lead, unpinned))
        statement_only = dict(gaps.state, books={'statements': gaps.state['books']['statements']})
        self.assertFalse(chat.current(lead, statement_only))
        n = requests.call_count
        self.assertGreater(n, 0)
        self.assertFalse(chat.needs_worker(lead, 'Go ahead anyway', gaps.state))
        preview = self.ask('Go ahead anyway', gaps, conversation=lead)
        unknown = self.ask('Why is QuickBooks income blank?', preview, conversation=lead)
        self.assertIn('Income · Unknown', unknown.answer)
        self.assertIn('did not explain why', unknown.answer)
        self.assertEqual(self.ask('Can I approve this?', preview, conversation=lead).status, 'No decision taken')
        detail = self.ask('Explain the profit', preview, conversation=lead)
        self.assertIn('₦250.00', detail.answer)
        self.assertIn('Accrual', detail.answer)
        self.assertEqual(detail.state['stage'], 'preview')
        book = Book(chat.download(lead, preview.state)[1])
        self.assertIsNone(book.value('QuickBooks observations', 'B5'))
        self.assertEqual(book.value('QuickBooks observations', 'B6'), Decimal(250))
        self.assertEqual(book.value('QuickBooks P&L', 'A5'), '0042')
        self.assertEqual(book.value('QuickBooks P&L', 'C5'), Decimal(0))
        self.assertEqual(book.label('QuickBooks P&L', 'F5'), 'Income')
        self.assertIsNone(book.value('QuickBooks P&L', 'D6'))
        self.assertEqual(book.value('QuickBooks P&L', 'D7'), Decimal(250))
        self.assertNotIn('QuickBooks cash flow', book.paths)
        self.assertIn('2 of 4 trial balance lines', preview.answer)
        tab = 'Ledger accounts'
        self.assertIn('WAT', book.label(tab, 'F1'))
        self.assertEqual(book.value(tab, 'A5'), '0042')
        self.assertEqual(book.value(tab, 'C5'), Decimal('175.55'))
        self.assertIsNone(book.value(tab, 'D5'))
        self.assertIsNone(book.value(tab, 'A6'))
        self.assertEqual(book.value(tab, 'D6'), Decimal('175.55'))
        self.assertIsNone(book.value(tab, 'A7'))
        self.assertEqual(book.read(tab)['B7'], ('=SUM(A1:A5)', ''))
        self.assertEqual(book.value(tab, 'C7'), Decimal('0'))
        self.assertEqual(book.value(tab, 'A8'), '0007')
        self.assertIsNone(book.value(tab, 'C8'))
        self.assertIsNone(book.value(tab, 'A9'))
        self.assertIsNone(book.value('Income statement', 'H27'))
        from apps.agents import chat_operations
        missing = 'Which QuickBooks account is missing a number?'
        self.assertEqual(chat_operations._route(lead, missing, 'reports', preview.state, []), 'reports')
        self.assertFalse(chat.needs_worker(lead, missing, preview.state))
        unlinked = self.ask(missing, preview, conversation=lead)
        self.assertIn('No linked number · Cash desk', unlinked.answer)
        self.assertNotIn('0042', unlinked.answer)
        self.assertFalse(language.ledger_followup('Show the trial balance last month', unlinked.state))
        self.assertFalse(language.ledger_followup('Show account 0042 for January 2026', unlinked.state))
        account = self.ask('Show account 0042', unlinked, conversation=lead)
        self.assertIn('0042 · Cash desk · Debit ₦175.55 · Credit Unknown', account.answer)
        self.assertEqual(account.state['stage'], 'preview')
        self.assertTrue(account.links[0]['download'])
        absent = self.ask('Show account 42', account, conversation=lead)
        self.assertIn('no line linked to account 42', absent.answer)
        trial = self.ask('Explain the trial balance', absent, conversation=lead)
        self.assertIn('reported debits and credits agree', trial.answer)
        self.assertEqual(trial.metrics[2]['value'], '₦0.00')
        self.assertEqual(Book(chat.download(lead, trial.state)[1]).value(tab, 'A5'), '0042')
        self.assertEqual(requests.call_count, n)
        self.ask('Check report inputs again', detail, conversation=lead)
        self.assertGreater(requests.call_count, n)
        change = self.ask('Compare with the previous month', detail, conversation=lead)
        self.assertIn('Up ₦75.00', change.answer)
        self.assertNotIn('accounts', change.state['books'])
        self.assertNotIn('accounts', change.state['other_books'])
        self.assertNotIn('statements', change.state['books'])
        self.assertNotIn('statements', change.state['other_books'])
        copy = self.ask('Download comparison', change, conversation=lead)
        comparison = Book(chat.download(lead, copy.state)[1])
        self.assertIsNone(comparison.value('Comparison', 'D5'))
        self.assertEqual(comparison.value('Comparison', 'D6'), Decimal(75))
        self.assertFalse(ReportEdition.objects.exists())
        grant.status = 'revocation_pending'
        grant.save(update_fields=['status'])
        for reply in (gaps, preview, detail, change, unlinked, account, trial):
            self.assertFalse(chat.current(lead, reply.state))
            with self.assertRaises(PermissionDenied):
                chat.download(lead, reply.state)

    def test_upload_completed_workbook_rechecks_prior_and_never_approves(self):
        from .test_report_editions import workbook
        lead = self.supervisor
        prompt = self.ask('Import a completed workbook', conversation=lead)
        month = self.ask('Management accounts', prompt, conversation=lead)
        step = self.ask('April 2026', month, conversation=lead)
        self.assertEqual(step.state['stage'], 'workbook')
        def source(changes=None):
            raw = workbook('accounts', changes)
            return upload_file(self.lead, self.case, SimpleUploadedFile('complete.xlsx', raw))
        file = source()
        offer = self.ask('Attached', step, conversation=lead, attachments=[file.pk])
        self.assertEqual(offer.state['stage'], 'workbook_offer')
        self.assertIn('₦40,000.00', [item['value'] for item in offer.metrics])
        self.ask('Go ahead', offer, conversation=lead)
        self.assertFalse(ReportEdition.objects.exists())
        saved = self.ask('Confirm workbook import', offer, conversation=lead)
        self.assertEqual(saved.state['status'], 'draft')
        self.assertEqual(ReportEdition.objects.count(), 1)
        self.assertFalse(chat.current(lead, offer.state))
        self.assertFalse(ReportAction.objects.exists())
        self.assertTrue(Audit.objects.filter(action='finance.report_workbook_confirmed').exists())
        new = self.ask('Upload a finished workbook', saved, conversation=lead)
        replacement = source({('Income statement', 'H27'): 39})
        second = self.ask('Attached', new, conversation=lead, attachments=[replacement.pk])
        self.assertIn('supersede v1', second.answer)
        confirm = self.ask('Submit for review because I checked the controls', saved, conversation=lead)
        self.ask('Confirm submission', confirm, conversation=lead)
        self.assertFalse(chat.current(lead, second.state))
        refused = self.ask('Confirm workbook import', second, conversation=lead)
        self.assertIn('changed', refused.answer)
        self.assertEqual(ReportEdition.objects.count(), 1)

    def test_unsuitable_inputs_and_reimport_of_an_incomplete_draft_are_rejected(self):
        lead = self.supervisor
        report = self.ask('Prepare January 2026 management accounts', conversation=lead)
        preview = self.ask('Proceed', report, conversation=lead)
        name, raw = chat.download(lead, preview.state)
        file = upload_file(self.lead, self.case, SimpleUploadedFile(name, raw))
        request = self.ask('Import a completed workbook', preview, conversation=lead)
        refused = self.ask('Attached', request, conversation=lead, attachments=[file.pk])
        self.assertIn('incomplete chat draft', refused.answer)
        self.assertFalse(ReportEdition.objects.exists())
        other = upload_file(self.lead, self.case, SimpleUploadedFile('source.csv', b'date,amount\nnot-a-date,wrong\n'))
        rejected = self.ask('Check my file', report, conversation=lead, attachments=[other.pk])
        self.assertIn('No report input was replaced', rejected.answer)
        self.assertFalse(ReportInput.objects.exists())
        with self.assertRaises(PermissionDenied):
            chat.handle(self.chat, 'Check my file', dict(report.state, attachments=[other.pk]), str(uuid4()))

    def test_assistant_routes_the_spoken_flow_and_preserves_the_exact_reader(self):
        from apps.agents import assistant, chat_operations
        for phrase in ('Can you verify April verification revenue?',
                       'What inputs are missing for 2026-01 management accounts?',
                       'What inputs are missing for the September 2026 cash forecast?'):
            self.assertEqual(chat_operations._route(self.chat, phrase, '', {}, []), '', phrase)
        self.assertEqual(chat_operations._route(self.chat, 'Generate a report from QuickBooks', 'books', {}, []), 'reports')

        def send(question):
            turn = assistant.reserve(self.member, self.chat.pk, uuid4(), question)
            self.assertEqual(turn.status, 'answered', question)
            self.assertEqual(turn.operation['tool'], 'reports')
            self.assertTrue(chat_operations.verified(turn))
            return turn

        self.assertEqual(send('Chidi, I want to generate a report.').operation['state']['stage'], 'kind')
        self.assertEqual(send('Management accounts, please.').operation['state']['stage'], 'period')
        with patch.object(language, 'today_local', return_value=date(2026, 12, 14)):
            missing = send('For the last full month, please.')
            self.assertEqual(missing.operation['state']['period'], '2026-11')
            preview = send('All right, go ahead and generate it regardless of the missing information.')
            self.assertEqual(preview.operation['state']['stage'], 'preview')
            name, data = chat_operations.download(preview)
            self.assertEqual(name, 'accounts-2026-11-checklist.xlsx')
            self.assertIn('Inputs and checks', Book(data).paths)
            reset = send('Now generate a report as of today')
            self.assertEqual(reset.operation['state']['stage'], 'kind')
            self.assertEqual(reset.operation['state']['cutoff'], '2026-12-14')
            interim = send('Receivables')
            self.assertIn('14 December 2026', interim.answer)
        self.assertFalse(ReportEdition.objects.exists())

    def test_project_mismatch_and_date_confusion_do_not_start_work(self):
        self.bills()
        rejected = self.ask('Generate January 2026 receivables in workspace Other')
        self.assertEqual(rejected.status, 'No action taken')
        self.assertFalse(ReportPreparation.objects.exists())
        mismatch = self.ask('Compare management accounts for 2026-01-10 versus 2026-02-12')
        self.assertEqual(mismatch.title, 'Comparison unavailable')
        self.assertFalse(any(item['download'] for item in mismatch.links))
        self.assertFalse(ReportPreparation.objects.exists())

    def test_waiting_followup_reads_the_refreshed_state_before_preview(self):
        plan = self.ask('Generate receivables for 2026-01')
        request = self.ask(chat.WATCH, plan)
        self.assertTrue(preparation.process())
        self.assertEqual(chat.refresh(self.chat, request.state).status, 'Waiting for records')
        preview = self.ask('Go ahead without the missing records', request)
        self.assertEqual(preview.state['stage'], 'preview')
        self.assertEqual(ReportPreparation.objects.get().state, 'waiting')
        self.assertFalse(ReportEdition.objects.exists())

    def test_unattested_accounting_picture_has_checkable_values_and_no_inferred_posting(self):
        from apps.finance.report_books import MAIN, xml
        run = generation.Run(self.case, '2026-11', 'accounts', self.member).calculate()
        def observed(source, label, value, currency='NGN'):
            return dict(source=source, label=label, amount=value, currency=currency, basis='Accrual')
        evidence = dict(available=True, as_of='30 Nov 2026', start='2026-11-01', end='2026-11-30',
                        note='Synthetic checks · November 2026', insights=['Total assets match liabilities and equity.'],
                        gaps=['Income was blank.', 'Budget classification outstanding.'],
                        figures=[
                            observed('Profit and loss', 'Income', None),
                            observed('Profit and loss', 'Net income', '-10.25'),
                            observed('Profit and loss', 'Gross profit', '215'),
                            observed('Balance sheet', 'Total assets', '500'),
                            observed('Balance sheet', 'Liabilities and equity', '500'),
                            observed('Trial balance', 'Debit', '321'),
                            observed('Trial balance', 'Credit', '300'),
                            observed('Cash flow', 'Opening cash', '0'),
                            observed('Cash flow', 'Closing cash', '170'),
                            observed('Cash flow', 'Net change in cash', '170', 'USD')])
        book = Book(chat_report_book.preview(run, self.case, dict(books=evidence, as_of='30 Nov 2026')))
        self.assertEqual(list(book.paths)[:4], ['Draft and coverage', 'QuickBooks observations',
                                               'QuickBooks checks', 'Inputs and checks'])
        self.assertIsNone(book.value('Income statement', 'H27'))
        self.assertEqual(book.value('QuickBooks observations', 'B6'), Decimal('-10.25'))
        self.assertEqual(book.label('QuickBooks observations', 'F5'), 'Unknown')
        self.assertEqual(book.value('QuickBooks observations', 'B12'), Decimal('0'))
        values = book.read('QuickBooks checks')
        checks = [(v, book.value('QuickBooks checks', 'D' + addr[1:]), book.label('QuickBooks checks', 'F' + addr[1:]))
                  for addr, (v, _) in values.items() if addr.startswith('A')]
        self.assertIn(('Financial position', Decimal('0'), 'Agrees'), checks)
        self.assertIn(('Gross profit', None, 'Incomplete'), checks)
        self.assertIn(('Trial balance', Decimal('21'), 'Difference'), checks)
        self.assertNotIn(('Cash movement', Decimal(0), 'Agrees'), checks)
        headers = book.read('Inputs and checks').values()
        self.assertTrue(any(v == 'Jan–Nov 2026' for v, _ in headers))
        self.assertTrue(any(v == 'Upload staff costs from hr' for v, _ in headers))
        tab = xml(book.archive.read(book.paths['QuickBooks observations']))
        self.assertEqual(tab.find(MAIN + 'autoFilter').get('ref'), 'A4:F14')
        self.assertFalse(any(formula for _, formula in values.values()))
        self.assertFalse(ReportEdition.objects.exists())

    def test_private_statement_tabs_match_the_dated_company_reports_without_prefilling_psl_cells(self):
        from apps.finance.report_books import MAIN, xml
        from apps.agents.chat_report_layout import STATEMENT_TABS
        def report(name):
            return dict(name=name, start='2026-11-01', end='2026-11-30', currency='NGN', basis='Accrual',
                        columns=[['', 'Account'], ['Total', 'Money']],
                        rows=[
                            dict(cells=['=SUM(A1:A2)', '-25.20'], account_code='0007', parent='Main', section='Top'),
                            dict(cells=['Explicit zero', '0'], section='Top'),
                            dict(cells=['Missing', None], section='Top'),
                            dict(cells=['Total', '31'], total=True, group='Top', account_code='must be ignored')])
        evidence = dict(available=False, start='2026-11-01', end='2026-11-30', as_of='30 Nov 2026, 17:46 WAT',
                        figures=[], gaps=[], note='Synthetic statement controls',
                        statements=[report(name) for name in STATEMENT_TABS])
        for kind, expected, template, cell in [
                ('accounts', list(STATEMENT_TABS.values()), 'Income statement', 'H27'),
                ('units', ['QuickBooks P&L'], 'Income stat', 'X14'),
                ('receivables', [], 'SUMMARY', 'B168'),
                ('forecast', ['QuickBooks cash flow'], 'Sheet1', 'B34')]:
            with self.subTest(kind=kind):
                period = '2026-12' if kind == 'forecast' else '2026-11'
                run = generation.Run(self.case, period, kind, self.member).calculate()
                state = dict(books=evidence, as_of='30 Nov 2026')
                book = Book(chat_report_book.preview(run, self.case, state))
                self.assertEqual([s for s in book.paths if s in STATEMENT_TABS.values()], expected)
                self.assertIsNone(book.value(template, cell))
                for tab in expected:
                    self.assertEqual(book.label(tab, 'F1'), evidence['as_of'])
                    self.assertEqual(book.label(tab, 'B2'), evidence['start'])
                    self.assertEqual(book.label(tab, 'D2'), evidence['end'])
                    self.assertEqual(book.label(tab, 'F2'), 'Accrual')
                    self.assertEqual(book.label(tab, 'G2'), 'NGN')
                    self.assertEqual(book.value(tab, 'A5'), '0007')
                    self.assertEqual(book.read(tab)['B5'], ('=SUM(A1:A2)', ''))
                    self.assertEqual(book.value(tab, 'C5'), Decimal('-25.20'))
                    self.assertIsNone(book.value(tab, 'D5'))
                    self.assertEqual(book.value(tab, 'F5'), 'Top')
                    self.assertEqual(book.value(tab, 'G5'), 'Main')
                    self.assertEqual(book.value(tab, 'C6'), Decimal(0))
                    self.assertIsNone(book.value(tab, 'C7'))
                    self.assertIsNone(book.value(tab, 'A8'))
                    self.assertIsNone(book.value(tab, 'C8'))
                    self.assertEqual(book.value(tab, 'D8'), Decimal('31'))
                    sheet = xml(book.archive.read(book.paths[tab]))
                    self.assertEqual(sheet.find(MAIN + 'autoFilter').get('ref'), 'A4:G8')
                    self.assertEqual(sheet.find(f".//{MAIN}c[@r='D8']").get('s'), '4')
        self.assertFalse(ReportEdition.objects.exists())
        self.assertFalse(ReportInput.objects.exists())

    def test_statement_projection_excludes_duplicate_reports_wrong_dates_and_ambiguous_amounts(self):
        source = dict(name='ProfitAndLoss', start='2026-11-01', end='2026-11-30', currency='NGN',
                      columns=[['Account', 'Account'], ['Total', 'Money']], rows=[{'cells': ['Income', '0']}])
        for contents in [[source, source], [dict(source, empty=True)], [dict(source, currency='')],
                         [dict(source, end='2026-12-01')], [dict(source, name='GeneralLedger')],
                         [dict(source, columns=[*source['columns'], ['Previous', 'Money']],
                               rows=[{'cells': ['Income', '10', '20']}])]]:
            evidence = dict(statements=contents, start='2026-11-01', end='2026-11-30')
            self.assertEqual(chat_report_book.statements('accounts', evidence), [])
