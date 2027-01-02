"""Finance Lead → reviewed native accounting schedules. Tests use no live provider."""
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase, TestCase, override_settings

from apps.agents import chat_report_ledger as ledger, chat_reports as chat
from apps.agents.assistant_models import AssistantConversation
from apps.core.models import Audit
from apps.finance import generation, intuit_connection as oauth, report_models
from apps.finance.intuit_models import IntuitConnection
from apps.finance.report_books import Book
from apps.finance.report_models import ReportAction, ReportEdition, ReportInput, ReportPreparation
from apps.policy.organisation_rules import register
from . import test_finance_generation as fixtures
from .test_intuit_connection import CFG, ORIGIN


class LedgerIntentTests(SimpleTestCase):
    def test_explicit_ledger_review_leaves_quickbooks_lookup_and_approval_unmodified(self):
        for phrase in (ledger.OPEN, ledger.REFRESH, 'Please show the QuickBooks expense schedule for January 2026',
                       'Can you review ledger proposals for my receivables report?'):
            self.assertTrue(ledger.matches(phrase), phrase)
        for phrase in ('Show QuickBooks balance sheet', 'Show QuickBooks expenses', 'What is account 001?',
                       ledger.CONFIRM, 'Map row 1 to tax', 'Generate a management report', 'Approve the report'):
            self.assertFalse(ledger.matches(phrase), phrase)
        state = dict(stage='ledger', step='confirm')
        self.assertTrue(ledger.matches(ledger.CONFIRM, state))
        self.assertFalse(ledger.matches(ledger.RECHECK, state))
        self.assertTrue(ledger.needs_worker(ledger.CONFIRM, state))
        self.assertFalse(ledger.needs_worker('Yes', state))
        self.assertFalse(ledger.needs_worker(ledger.CONFIRM, dict(state, step='note')))
        for step in ('edit', 'note', 'confirm'):
            state = dict(state, step=step)
            for phrase in ('Download the ledger review sheet', 'Show options for row 2', 'Use previous selection',
                           'Map account 001 to rent for SaaS', 'Include rows 1, 2', 'Exclude row 2'):
                self.assertTrue(ledger.matches(phrase, state), phrase)
            for phrase in ('Use QuickBooks to generate a report', 'Show QuickBooks balance sheet',
                           'What do I have left to do?', 'Open saved report v1', 'Show my latest reports',
                           'Approve this report', 'Record a service activity', 'Check report inputs again'):
                self.assertFalse(ledger.matches(phrase, state), phrase)
        self.assertTrue(ledger.matches('Review note: Verified the account in QuickBooks', dict(state, step='note')))


def account(number, category, closing, *, opening=None, name='Account', monthly=(), ref=None):
    return dict(id=ref or str(number), number=number, unique=True, type=category, name=name, opening=opening,
                closing=closing, monthly=list(monthly), journal=None)


@override_settings(CSRF_TRUSTED_ORIGINS=[ORIGIN])
class LedgerReviewTests(TestCase):
    examples = fixtures.GenerationTests
    setUpTestData = classmethod(examples.setUpTestData.__func__)
    supply = examples.supply
    prepare = fixtures.history.ReportFlowTests.prepare

    def setUp(self):
        self.examples.setUp(self)
        self.enterContext(patch.dict('os.environ', dict(CFG, PSL_QBO_TENANT=self.case.tenant,
                                                       PSL_OPENROUTER_COORDINATION='0')))
        self.chat = AssistantConversation.objects.create(case=self.case, actor=self.lead, persona='chidi')
        self.staff = AssistantConversation.objects.create(case=self.case, actor=self.member, persona='chidi')
        if not ledger.available():
            self.skipTest('Native Finance ledger review requires migration 0097_report_ledger')
        register(self.admin, self.case, self.admin)
        self.connection = IntuitConnection(home=self.case, status='connected', configuration=oauth.fingerprint(oauth.options()))
        oauth.store_tokens(self.connection, ('sample-access', 'sample-refresh', timedelta(hours=1), timedelta(days=5)))
        self.connection.save()

    def reading(self, kind='receivables', rows=None, *, complete=True, through='2026-01-31', period='2026-01'):
        from apps.finance import report_ledger
        _, _, grant = report_ledger.grant(self.lead, self.case)
        lane = report_ledger.LANES[kind]
        if rows is None:
            rows = [account('001', 'Accounts Receivable', '650.00', name='=SUM(A1:A5)'),
                    account('002', 'Other Asset', '100.00', name='Unrelated balance')]
        counts = dict(trial=len(rows), JournalEntry=2, lines=4, customer=0, classified=0, Invoice=0,
                      Payment=0, Budget=0, profit=sum(bool(x['monthly']) for x in rows))
        payload = dict(period=period, lane=lane, complete=complete, through=through, start='2026-01-01',
                       accounts=rows, counts=counts, issues=[])
        return report_models.ReportLedgerReading.objects.create(
            actor=self.lead, case=self.case, period=period, lane=lane, grant=grant, payload=payload,
            fingerprint=report_ledger.fingerprint(self.case, period, lane, grant, payload))

    def ask(self, question, prior=None, *, who=None):
        who = who or self.chat
        state = prior.state if prior else {}
        self.assertTrue(chat.matches(who, question, state), question)
        answer = chat.handle(who, question, state, str(uuid4()))
        self.assertIsNotNone(answer, question)
        json.dumps(answer.state)
        json.dumps(answer.display('reports', '2026-12-14T10:00:00Z'))
        self.assertTrue(chat.current(who, answer.state), question)
        return answer

    def receivables(self):
        menu = self.ask('Review ledger proposals for January 2026 receivables')
        self.assertIn('Review receivables control', menu.suggestions)
        return self.ask('Review receivables control', menu)

    def confirmable(self, modified):
        preview = self.ask(ledger.PREVIEW, modified)
        self.assertEqual(preview.status, 'Review note needed', preview.answer)
        self.assertNotIn(ledger.CONFIRM, preview.suggestions)
        proposal = self.ask('Checked against close pack GL-42', preview)
        self.assertEqual(proposal.status, 'Your confirmation', proposal.answer)
        self.assertIn(ledger.CONFIRM, proposal.suggestions)
        return proposal

    def test_exact_lead_selection_passive_review_file_audit_and_bound_confirmation(self):
        reading = self.reading()
        page = self.receivables()
        self.assertIn('001', page.answer)
        self.assertFalse(page.state['selection'])
        selected = self.ask('Include account 001', page)
        proposal = self.confirmable(selected)
        self.assertIn('₦650.00', proposal.answer)
        self.assertIn('Excluded accounts · 1', proposal.answer)
        download = self.ask('Download review sheet', proposal)
        self.assertEqual(download.status, 'Ledger review sheet')
        self.assertEqual(download.state['confirmation'], proposal.state['confirmation'])
        self.assertEqual(download.links[0]['url'], f"/api/v1/assistant/turns/{download.state['key']}/download")
        self.assertTrue(download.links[0]['download'])
        name, raw = chat.download(self.chat, download.state)
        self.assertEqual(name, 'ledger-control-2026-01-review.xlsx')
        book = Book(raw)
        sheet = 'Ledger review only'
        self.assertEqual(book.value(sheet, 'B5'), '001')
        self.assertEqual(book.read(sheet)['C5'], ('=SUM(A1:A5)', ''))
        self.assertIsNone(book.value(sheet, 'E5'))
        self.assertEqual(book.value(sheet, 'F5'), Decimal(650))
        self.assertEqual(book.value(sheet, 'J5'), 'Selected')
        self.assertIsNone(book.value(sheet, 'J6'))
        self.assertEqual(book.value('Proposed input', 'A3'), '1')
        self.assertEqual(book.value('Proposed input', 'B3'), '2026-01-31')
        self.assertEqual(book.value('Proposed input', 'E3'), Decimal(650))
        self.assertTrue(Audit.objects.filter(actor=self.lead, action='finance.ledger_proposal_downloaded').exists())
        repeated = self.ask('Yes', download)
        self.assertFalse(ReportInput.objects.exists())
        self.assertTrue(chat.needs_worker(self.chat, ledger.CONFIRM, repeated.state))
        saved = self.ask(ledger.CONFIRM, repeated)
        self.assertEqual(saved.status, 'Ledger input saved', saved.answer)
        self.assertIn(ledger.RECHECK, saved.suggestions)
        self.assertTrue(chat.matches(self.chat, ledger.RECHECK, saved.state))
        item = ReportInput.objects.get(source='control')
        self.assertEqual(item.actor_id, self.lead.pk)
        self.assertEqual(item.ledger_source.reading_id, reading.pk)
        self.assertEqual(item.ledger_source.reason, 'Checked against close pack GL-42')
        self.assertNotIn('SUM(', json.dumps(item.records))
        self.assertEqual(len(item.records), 1)
        self.assertEqual(Decimal(item.records[0]['amount']), Decimal(650))
        self.assertEqual(item.records[0]['date'], reading.payload['through'])
        self.assertTrue(Audit.objects.filter(actor=self.lead, action='finance.ledger_schedule_confirmed').exists())
        self.assertFalse(chat.current(self.chat, proposal.state))
        with self.assertRaises(PermissionDenied):
            chat.download(self.chat, proposal.state)
        self.assertEqual(self.ask(ledger.CONFIRM, proposal).status, 'Check current records')
        self.assertEqual(ReportInput.objects.count(), 1)
        self.assertFalse(ReportEdition.objects.exists())
        self.assertFalse(ReportAction.objects.exists())

    def test_operating_accounts_need_valid_codes_explicit_unit_and_complete_coverage(self):
        self.prepare('accounts')
        self.prepare('units')
        self.supply('costs', '2026-04-04,C1,501,rent,SaaS,100', period='2026-04')
        self.reading('accounts', [
            account('041', 'Expense', '200.00', monthly=[None, None, None, '200.00']),
            account('042', 'Expense', '300.00', monthly=[None, None, None, '300.00']),
            account('043', 'Other Income', '-50.00', monthly=[None, None, None, '-50.00']),
            account('044', 'Income', '-500.00', monthly=[None, None, None, '-500.00'])],
            period='2026-04', through='2026-04-30')
        menu = self.ask('Review ledger proposals for April 2026 management accounts')
        page = self.ask('Review expense schedule', menu)
        self.assertEqual(page.metrics[0]['value'], '0 of 3')
        self.assertIn('rent', self.ask('Show options for row 1', page).answer)
        self.assertIn('listed classification', self.ask('Map row 1 to arbitrary', page).answer)
        choices = self.ask('Map account 041 to rent; map row 2 to payroll', page)
        self.assertEqual(choices.metrics[0]['value'], '1 of 3')
        self.assertEqual(self.ask(ledger.PREVIEW, choices).state['step'], 'edit')
        choices = self.ask('Map row 3 to other income', choices)
        self.assertIn('business unit', self.ask(ledger.PREVIEW, choices).answer)
        choices = self.ask('Map account 041 to rent for SaaS', choices)
        preview = self.confirmable(choices)
        for phrase in ('replaces the entire', 'v1 with v2', 'Management accounts v1', 'Business-unit financials v1'):
            self.assertIn(phrase, preview.answer)
        # Nothing was posted in January to March, so a complete read counts them as ₦0 and no month waits for records.
        self.assertIn('Months with amounts · 2026-01, 2026-02, 2026-03, 2026-04', preview.answer)
        _, data = chat.download(self.chat, preview.state)
        book = Book(data)
        self.assertEqual(book.value('Ledger review only', 'O7'), Decimal(-50))
        self.assertEqual(book.value('Ledger review only', 'L7'), Decimal('0.00'))
        rows = [(book.value('Proposed input', f'A{n}'), book.value('Proposed input', f'G{n}')) for n in range(3, 11)]
        self.assertEqual(sorted(value for _, value in rows if value), [Decimal(50), Decimal(200)])
        self.assertEqual(sum(value == 0 for _, value in rows), 6)   # each account's three months with nothing posted
        edited = self.ask('Map row 1 to rent for shared', preview)
        self.assertNotIn('confirmation', edited.state)
        self.assertNotIn('note', edited.state)
        self.assertFalse(self.ask(ledger.CONFIRM, edited).state.get('batch'))
        self.assertEqual(ReportInput.objects.count(), 1)
        saved = self.ask(ledger.CONFIRM, self.confirmable(edited))
        batch = ReportInput.objects.get(pk=saved.state['batch'])
        self.assertEqual(batch.version, 2)
        rows = {r['code']: r for r in batch.records}
        self.assertEqual(set(rows), {'rent', 'other_income'})
        self.assertEqual(rows['rent']['unit'], '@shared')
        self.assertEqual(rows['other_income']['unit'], 'Company')
        self.assertEqual(Decimal(rows['other_income']['amount']), Decimal(50))
        self.assertEqual(len(batch.ledger_source.selection), 3)
        self.assertFalse(ReportAction.objects.exists())
        other = self.ask('Review ledger proposals for April 2026 business-unit financials')
        again = self.ask('Review expense schedule', other)
        self.assertFalse(again.state['selection'])
        self.assertIn('Previous choice', again.answer)
        repeated = self.ask(ledger.SUGGESTED, again)
        self.assertEqual(repeated.metrics[0]['value'], '3 of 3')
        self.assertEqual(ReportInput.objects.count(), 2)

    def test_position_suggestions_are_opt_in_and_use_native_signs(self):
        self.reading('accounts', [
            account('0001', 'Bank', '325.00', opening='0.00'),
            account('0002', 'Equity', '-325.00', opening='0.00'),
            account('0003', 'Income', None, opening='-125.00')])
        menu = self.ask('Review ledger proposals for January 2026 management accounts')
        page = self.ask('Review balance schedule', menu)
        self.assertFalse(page.state['selection'])
        self.assertIn('Proposed · bank', page.answer)
        self.assertIn(ledger.SUGGESTED, page.suggestions)
        mapped = self.ask(ledger.SUGGESTED, page)
        self.assertEqual(len(mapped.state['selection']), 1)
        incomplete = self.ask(ledger.PREVIEW, mapped)
        self.assertIn('every listed account', incomplete.answer)
        reviewed = self.ask('Map row 2 to capital', incomplete)
        proposal = self.confirmable(reviewed)
        self.assertIn('prior-year result of ₦125.00', proposal.answer)
        _, data = chat.download(self.chat, proposal.state)
        book = Book(data)
        self.assertIsNone(book.value('Proposed input', 'A7'))
        self.assertEqual(book.value('Proposed input', 'F7'), 'retained')
        self.assertEqual(book.value('Proposed input', 'G7'), Decimal(125))
        saved = self.ask(ledger.CONFIRM, proposal)
        batch = ReportInput.objects.get(pk=saved.state['batch'])
        self.assertEqual(batch.source, 'position')
        actual = {(r['code'], r['basis']): (r['date'], Decimal(r['amount'])) for r in batch.records}
        self.assertEqual(actual[('capital', 'closing')], ('2026-01-31', Decimal('325')))
        self.assertEqual(actual[('bank', 'opening')], ('2026-01-01', Decimal('0')))

    def test_forecast_explicit_bank_selection_preserves_zero_and_rejects_duplicate_number(self):
        self.reading('forecast', [account('0003', 'Bank', '0.00', ref='one'),
                                  account('0003', 'Bank', '200.00', ref='two'),
                                  account('0004', 'Bank', None)], period='2026-02')
        page = self.ask('Review opening bank balances',
                        self.ask('Review ledger proposals for February 2026 cash forecast'))
        self.assertEqual(page.metrics[0]['value'], '0 of 2')
        unresolved = self.ask('Include account 0003', page)
        self.assertIn('unique account number', unresolved.answer)
        self.assertFalse(unresolved.state['selection'])
        proposed = self.ask('Include rows 1, 2', unresolved)
        proposed = self.ask('Exclude row 2', proposed)
        preview = self.confirmable(proposed)
        self.assertIn('₦0.00', preview.answer)
        saved = self.ask(ledger.CONFIRM, preview)
        batch = ReportInput.objects.get(pk=saved.state['batch'])
        self.assertEqual(batch.source, 'banks')
        self.assertEqual(len(batch.records), 1)
        self.assertEqual(batch.records[0]['date'], '2026-02-01')
        self.assertEqual(Decimal(batch.records[0]['amount']), 0)

    def test_coordinator_refresh_is_explicit_and_scoped_and_has_no_implicit_acceptance(self):
        entry = self.ask(ledger.OPEN)
        self.assertEqual(entry.state['stage'], 'kind')
        period = self.ask('Management accounts', entry)
        self.assertEqual(period.state['stage'], 'period')
        empty = self.ask('January 2026', period)
        self.assertEqual(empty.status, 'Reading needed')
        self.assertIn(ledger.REFRESH, empty.suggestions)
        decision = self.ask(ledger.REFRESH, empty)
        self.assertIn(ledger.CONFIRM_READ, decision.suggestions)
        self.assertFalse(ReportPreparation.objects.exists())
        repeat = self.ask('Go ahead', decision)
        self.assertFalse(ReportPreparation.objects.exists())
        progress = self.ask(ledger.CONFIRM_READ, repeat)
        self.assertTrue(progress.refresh)
        job = ReportPreparation.objects.get()
        self.assertEqual((job.actor, job.case, job.kind, job.period), (self.lead, self.case, 'accounts', '2026-01'))
        self.assertTrue(job.findings['refresh_books'])
        self.assertFalse(ReportInput.objects.exists())

    def test_input_guide_reuses_authorized_ledger_without_turning_a_question_into_an_effect(self):
        from apps.agents import chat_operations
        from apps.agents import chat_report_sources as guide

        entry = self.reading()
        run = generation.Run(self.case, '2026-01', 'receivables', self.lead).calculate()
        previous = chat._readiness(self.chat, self.case, dict(case_id=str(self.case.pk), kind=run.kind,
                                   period=run.period), str(uuid4()), run)
        self.assertEqual(previous.state['stage'], 'gaps')
        self.assertIn(guide.QUESTION, previous.suggestions)
        before = (ReportPreparation.objects.count(), ReportInput.objects.count(), ReportEdition.objects.count())
        for question in (guide.QUESTION, 'Who should I ask for the outstanding records?', 'How do we fill these gaps?',
                         'What can QuickBooks fill in?', 'What exactly is missing?', 'Where can we find those?'):
            self.assertTrue(guide.matches(question, previous.state), question)
            self.assertEqual(chat_operations._route(self.chat, question, 'reports', previous.state, []), 'reports')
            self.assertFalse(chat.needs_worker(self.chat, question, previous.state))
        for other in ('Which account is missing a number?', 'Where can I get these for May 2025?',
                      'Refresh QuickBooks', 'Go ahead anyway', 'Approve this report', 'Cancel',
                      'Explain the profit', 'Email HR for the outstanding records'):
            self.assertFalse(guide.matches(other, previous.state), other)

        answer = self.ask('What can QuickBooks fill in?', previous)
        self.assertIn('ledger reading through 2026-01-31', answer.answer)
        self.assertIn("QuickBooks has no customer invoices for January 2026. That doesn't mean nobody owes money.", answer.answer)
        self.assertIn('Add every invoice still unpaid at 31 January 2026', answer.answer)
        self.assertNotIn('=SUM(', answer.answer)
        self.assertEqual(answer.sources[-1]['record']['pk'], entry.pk)
        self.assertEqual(answer.state['stage'], 'gaps')
        self.assertIn(chat.PREVIEW, answer.suggestions)
        self.assertIn(ledger.OPEN, answer.suggestions)
        self.assertFalse(chat.current(self.staff, answer.state))
        self.assertEqual((ReportPreparation.objects.count(), ReportInput.objects.count(),
                          ReportEdition.objects.count()), before)
        self.reading()
        self.assertFalse(chat.current(self.chat, answer.state))
        self.assertTrue(chat.current(self.chat, previous.state))

    def test_missing_input_guide_preserves_a_private_interim_download_and_stays_off_other_cutoffs(self):
        from apps.agents import chat_report_sources as guide

        self.reading(through='2026-01-31')
        run = generation.Run(self.case, '2026-01', 'receivables', self.lead).calculate()
        previous = chat._readiness(self.chat, self.case, dict(case_id=str(self.case.pk), kind=run.kind,
                                   period=run.period, cutoff='2026-01-14'), str(uuid4()), run, preview=True)
        reply = self.ask(guide.QUESTION, previous)
        self.assertNotIn('QuickBooks has', reply.answer)
        self.assertNotIn('guide_pin', reply.state)
        self.assertIn('due date', reply.answer)
        self.assertEqual(reply.state['cutoff'], '2026-01-14')
        self.assertEqual(reply.state['stage'], 'preview')
        self.assertTrue(reply.links[0]['download'])
        self.assertIn(reply.state['key'], reply.links[0]['url'])
        self.assertFalse(ReportPreparation.objects.exists())

    def test_preflight_and_history_are_lead_only_and_interim_readings_are_read_only(self):
        self.reading(complete=False, through='2026-01-14')
        run = generation.Run(self.case, '2026-01', 'receivables', self.lead).calculate()
        self.assertEqual(ledger.preflight(self.staff, self.case, run, ''), '')
        self.assertEqual(ledger.preflight(self.chat, self.case, run, ''), ledger.OPEN)
        self.assertEqual(ledger.preflight(self.chat, self.case, run, '2026-01-13'), '')
        denied = self.ask('Review ledger proposals for January 2026 receivables', who=self.staff)
        self.assertEqual(denied.status, 'Access required')
        self.assertNotIn('SUM(', denied.answer)
        read = self.receivables()
        self.assertEqual(read.status, 'Read only')
        self.assertNotIn(ledger.PREVIEW, read.suggestions)
        self.assertFalse(chat.current(self.staff, read.state))
        with self.assertRaises(PermissionDenied):
            chat.download(self.staff, read.state)
        unchanged = self.ask('Include row 1', read)
        self.assertFalse(unchanged.state['selection'])
        self.assertFalse(ReportInput.objects.exists())

    def test_new_reading_or_changed_grant_invalidates_preview_and_private_export(self):
        self.reading()
        proposal = self.confirmable(self.ask('Include row 1', self.receivables()))
        self.reading()
        self.assertFalse(chat.current(self.chat, proposal.state))
        with self.assertRaises(PermissionDenied):
            chat.download(self.chat, proposal.state)
        self.assertEqual(self.ask(ledger.CONFIRM, proposal).status, 'Check current records')
        fresh = self.confirmable(self.ask('Include row 1', self.receivables()))
        self.connection.generation = uuid4()
        self.connection.save(update_fields=['generation'])
        self.assertFalse(chat.current(self.chat, fresh.state))
        with self.assertRaises(PermissionDenied):
            chat.download(self.chat, fresh.state)
        self.assertEqual(self.ask(ledger.CONFIRM, fresh).status, 'Check current records')
        self.assertFalse(ReportInput.objects.exists())

    def test_replacing_an_input_or_altering_the_note_invalidates_a_pending_confirmation(self):
        self.reading()
        proposal = self.confirmable(self.ask('Include row 1', self.receivables()))
        original = proposal.state['note']
        proposal.state['note'] = 'A different reference'
        self.assertEqual(self.ask(ledger.CONFIRM, proposal).status, 'Check current records')
        proposal.state['note'] = original
        self.assertFalse(ReportInput.objects.exists())
        self.supply('control', '2026-01-31,ALT,OTHER,550')
        self.assertFalse(chat.current(self.chat, proposal.state))
        self.assertEqual(self.ask(ledger.CONFIRM, proposal).status, 'Check current records')
        self.assertEqual(ReportInput.objects.get().records[0]['reference'], 'ALT')

    def test_native_assistant_round_trip_uses_one_worker_and_returns_to_the_same_report(self):
        from apps.agents import assistant, chat_operations

        self.reading()
        self.supply('bills', '2026-01-03,B,Example,I1,2026-01-13,invoice,1000,50')
        self.supply('settlements', '2026-01-08,P,Example,I1,receipt,400\n2026-01-31,complete')
        def message(question, *, worker=False):
            turn = assistant.reserve(self.lead, self.chat.pk, uuid4(), question)
            self.assertEqual(turn.operation['tool'], 'reports', question)
            if worker:
                self.assertEqual(turn.status, 'queued')
                task = assistant.claim_turn(turn.pk)
                self.assertTrue(assistant.answer_claim(task, 'mock/flash'))
                self.assertFalse(assistant.answer_claim(task, 'mock/flash'))
                turn.refresh_from_db()
            self.assertEqual(turn.status, 'answered', question)
            self.assertTrue(chat_operations.verified(turn), turn.answer)
            return turn

        start = message('Review QuickBooks proposals for January 2026 receivables')
        self.assertIn('Review receivables control', start.operation['result']['suggestions'])
        message('Review receivables control')
        message('Include row 1')
        message(ledger.PREVIEW)
        proposal = message('Checked against close pack GL-42')
        self.assertIn(ledger.CONFIRM, proposal.operation['result']['suggestions'])
        saved = message(chat_operations.review_command(proposal), worker=True)
        self.assertEqual(saved.operation['result']['status'], 'Ledger input saved', saved.answer)
        self.assertFalse(chat_operations.verified(proposal))
        self.assertEqual(ReportInput.objects.filter(source='control').count(), 1)
        checked = message(ledger.RECHECK, worker=True)
        self.assertEqual(checked.operation['state']['case_id'], str(self.case.pk))
        self.assertEqual(checked.operation['state']['period'], '2026-01')
        self.assertEqual(checked.operation['state']['kind'], 'receivables')
        self.assertEqual(checked.operation['state']['stage'], 'ready', checked.answer)

    def test_interim_ledger_never_substitutes_a_saved_full_month_approval(self):
        edition = self.prepare('accounts')
        self.reading('accounts', [account('401', 'Expense', '20.00', monthly=[None, None, None, '20.00'])],
                     period='2026-04', complete=False, through='2026-04-14')
        menu = self.ask('Review ledger proposals for management accounts as of 14 April 2026')
        page = self.ask('Review expense schedule', menu)
        self.assertTrue(page.state['day_explicit'])
        self.assertEqual(page.state['cutoff'], '2026-04-14')
        self.assertEqual(page.status, 'Read only')
        for words in ('Approve this report', 'Approve management accounts for April 2026'):
            held = self.ask(words, page)
            self.assertEqual(held.status, 'No decision taken', held.answer)
            self.assertIn('Open saved report v1', held.suggestions)
            self.assertNotIn('edition', held.state)
            opened = self.ask('Open saved report v1', held)
            self.assertEqual(opened.state['edition'], edition['id'])
        self.assertFalse(ReportAction.objects.exists())

    def test_full_month_ledger_cannot_be_submitted_as_a_report_or_reuse_an_old_confirmation(self):
        self.prepare('accounts')
        self.reading('accounts', [account('401', 'Expense', '20.00', monthly=['0.00', '0.00', '0.00', '20.00'])],
                     period='2026-04', through='2026-04-30')
        menu = self.ask('Review ledger proposals for April 2026 management accounts')
        page = self.ask('Review expense schedule', menu)
        confirmed = self.confirmable(self.ask('Map row 1 to rent for SaaS', page))
        held = self.ask('Submit this report for review', confirmed)
        self.assertEqual(held.status, 'No decision taken')
        self.assertNotIn('confirmation', held.state)
        self.assertEqual(held.state['step'], 'edit')
        self.ask(ledger.CONFIRM, held)
        self.assertFalse(ReportInput.objects.exists())
        self.assertFalse(ReportAction.objects.exists())
