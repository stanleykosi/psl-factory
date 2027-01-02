"""Private QuickBooks template checks through the real assistant and Finance services."""
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from adapters import quickbooks_close, quickbooks_reports
from apps.agents import assistant
from apps.agents.assistant_models import AssistantBookCache, AssistantTurn
from apps.core.models import Audit, Case
from apps.finance import ledger_layout, report_ledger
from apps.finance.report_books import Book
from apps.finance.report_models import (
    ReportAction, ReportEdition, ReportInput, ReportLedgerReading, ReportLedgerSource, ReportPreparation,
)
from apps.identity import teams
from apps.identity.team_models import StaffMembership
from . import test_ledger_sales as native
from .test_intuit_connection import ORIGIN


CHATS = '/api/v1/assistant/conversations'
TURNS = '/api/v1/assistant/turns'
MATCH = 'Match QuickBooks to the template'
JANUARY = MATCH + ' for January 2026'
REFRESH = 'Refresh the template match'
RECHECK = 'Check report inputs again'
PERIOD = '2026-01'


@override_settings(CSRF_TRUSTED_ORIGINS=[ORIGIN])
class TemplateCheckChat(TestCase):
    sample = native.PostedSales
    fixtures_class = sample.fixtures_class
    setUpTestData = classmethod(sample.setUpTestData.__func__)
    post, url, supply = sample.post, sample.url, sample.supply
    snapshot, preview = sample.snapshot, sample.preview
    operating, finances, generate = sample.operating, sample.finances, sample.generate

    def setUp(self):
        self.sample.setUp(self)
        # Keep the layout's account numbers but give the provider entirely
        # different private identifiers. Only a unique number can match.
        self.payload = deepcopy(self.read.payload)
        aliases = {}
        for index, account in enumerate(self.payload['accounts']):
            new_id = str(908471000 + index)
            aliases[account['id']] = new_id
            account['id'] = new_id
        for entry in self.payload['sales']:
            entry['account'] = aliases[entry['account']]
            entry['description'] = 'Private posting description'
        # Spaces force the real transport to reject this synthetic marker locally.
        self.token = self.enterContext(patch.object(report_ledger.conn, 'access_token', return_value='synthetic-only marker'))
        self.capture = self.enterContext(patch.object(quickbooks_close, 'capture', side_effect=self.provider))
        self.open_chat()

    def provider(self, company, token, period, lane, today):
        # This is the external capture boundary. No database access from the provider thread.
        self.assertEqual((period, lane), (PERIOD, 'company'))
        return deepcopy(self.payload)

    def open_chat(self, case=None):
        params = {'case_id': str(case.pk)} if case else {}
        response = self.post(CHATS, agent='chidi', idempotency_key=str(uuid4()), **params)
        self.assertEqual(response.status_code, 200)
        item = response.json()
        self.assertEqual(item['scope'], 'project' if case else 'department')
        self.route = f"{CHATS}/{item['conversation_id']}"

    def get_json(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def state(self, message):
        return AssistantTurn.objects.get(pk=message['id']).operation['state']

    def send(self, text, *, key=None, tool='reports'):
        key = str(key or uuid4())
        before = (self.token.call_count, self.capture.call_count)
        response = self.post(self.route + '/messages', text=text, idempotency_key=key)
        self.assertEqual(response.status_code, 202)
        self.assertEqual((self.token.call_count, self.capture.call_count), before)
        message = response.json()['message']
        self.assertEqual(message['id'], key)
        operation = AssistantTurn.objects.get(pk=key).operation or {}
        self.assertEqual(operation.get('tool'), tool)
        return message

    def finish(self, message):
        if message['status'] == 'queued':
            claim = assistant.claim_turn(message['id'], operational_only=True)
            self.assertIsNotNone(claim)
            self.assertTrue(assistant.answer_claim(claim, 'mock/flash'))
            self.assertFalse(assistant.answer_claim(claim, 'mock/flash'))
            message = self.get_json(f"{TURNS}/{message['id']}")
        self.assertEqual(message['status'], 'answered')
        self.assertIsNone(message['started_work_id'])
        return message

    def match(self, prompt=JANUARY, *, remote=True):
        count = self.capture.call_count
        turn = self.send(prompt)
        if remote:
            self.assertEqual(turn['status'], 'queued')
        card = self.finish(turn)
        self.assertEqual(self.capture.call_count, count + int(remote))
        self.assertEqual(card['result']['title'], 'Template check · January 2026')
        self.assertEqual(card['result']['status'], 'Private analysis')
        state = self.state(card)
        self.assertEqual(state['stage'], 'template_match')
        self.assertEqual((state['period'], state['case_id']), (PERIOD, str(self.case.pk)))
        self.assertTrue(state['input_pin'] and state['template_scope'] and state['snapshot'])
        self.assertNotIn('operation', card)
        self.assertNotIn('input_pin', card['result'])
        self.private(card)
        self.private(state)
        return card

    def private(self, value):
        # Use a boolean assertion so a regression never prints a provider payload.
        self.assertFalse(any(marker in str(value) for marker in (
            '90847100', 'synthetic-only', 'example.com', 'Private posting description')))

    def download(self, card):
        path, = [link['url'] for link in card['result']['links'] if link['download']]
        self.assertEqual(path, f"{TURNS}/{card['id']}/download")
        count = self.capture.call_count
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.capture.call_count, count)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertIn('.xlsx', response['Content-Disposition'])
        book = Book(response.content)
        for name in book.paths:
            self.private(book.read(name))
            self.assertFalse(any(formula for _, formula in book.read(name).values()))
        return book

    def stale(self, card):
        path = f"{TURNS}/{card['id']}"
        current = self.get_json(path)
        replay = self.send(JANUARY, key=card['id'])
        for message in (current, replay, self.get_json(self.route + '?compact=1')['messages'][0]):
            self.assertEqual(message['status'], 'source_changed')
            self.assertIsNone(message['answer'])
            self.assertIsNone(message['result'])
            self.assertFalse(message['sources'])
        self.assertEqual(self.client.get(path + '/download').status_code, 404)

    def no_finance_writes(self):
        self.assertEqual(ReportLedgerReading.objects.get().pk, self.read.pk)
        for model in (ReportInput, ReportLedgerSource, ReportEdition, ReportPreparation):
            self.assertFalse(model.objects.exists(), model.__name__)

    def test_unique_number_matches_reference_and_postings_stay_unclassified(self):
        card = self.match()
        metrics = {m['label']: m['value'] for m in card['result']['metrics']}
        self.assertEqual(metrics['Trial balance'], '5')
        self.assertEqual(metrics['Template matches'], '1 of 5')
        self.assertEqual(metrics['Posted sales'], '2')
        self.assertIn('Finance still needs', card['answer'])
        self.assertNotIn('Review posted sales', card['result']['suggestions'])
        self.assertIn('Show unmatched accounts', card['result']['suggestions'])
        self.assertIn('Refresh ledger proposals', card['answer'])
        self.assertFalse(any(term in card['answer'].lower() for term in ('report is ready', 'approved report')))
        book = self.download(card)
        self.assertEqual(list(book.paths), ['Template check', 'Account matches', 'Posted sales', 'Monthly checks'])
        self.assertIn('Unapproved', book.label('Template check', 'A1'))
        self.assertEqual(book.label('Template check', 'A5'), '0 of 6 received')
        self.assertEqual(book.label('Template check', 'B5'), '1 of 5')
        self.assertEqual(book.label('Template check', 'C5'), '2')
        self.assertEqual(book.value('Account matches', 'D5'), Decimal('0.00'))
        self.assertIsNone(book.value('Account matches', 'D6'))
        self.assertEqual(book.value('Account matches', 'F6'), Decimal('-1000.00'))
        self.assertEqual(book.label('Account matches', 'G6'), '90')
        self.assertEqual(book.label('Account matches', 'H6'), 'baas')
        self.assertEqual(book.label('Account matches', 'I6'), 'Number matched')
        self.assertEqual(book.label('Posted sales', 'F5'), '90')
        self.assertEqual(book.value('Posted sales', 'H5'), Decimal('1100.00'))
        self.assertEqual(book.value('Posted sales', 'H6'), Decimal('-100.00'))
        self.assertEqual(book.value('Monthly checks', 'B4'), Decimal('1000.00'))
        self.assertEqual(book.value('Monthly checks', 'C4'), Decimal('650.00'))
        audit = Audit.objects.get(action='finance.chat_template_check_exported')
        self.assertEqual(audit.actor_id, self.lead.pk)
        self.assertEqual(audit.data['signature'], self.state(card)['reading'])
        self.no_finance_writes()

    def test_compare_to_template_uses_the_requested_month_and_rejects_two_named_periods(self):
        self.match()
        self.payload.update(period='2026-02', start='2026-02-01', through='2026-02-28')
        for account in self.payload['accounts']:
            if account['monthly']:
                account['monthly'].append(None)
        self.capture.side_effect = lambda *args: deepcopy(self.payload)
        result = self.finish(self.send('Compare QuickBooks to the template for February 2026'))
        self.assertEqual(self.capture.call_args.args[2], '2026-02')
        self.assertEqual(self.state(result)['period'], '2026-02')
        self.assertNotIn('other', self.state(result))
        self.assertIn('2026-02-28', result['answer'])
        self.assertIn('February 2026', self.download(result).label('Template check', 'A1'))
        prompt = self.finish(self.send('Compare QuickBooks to the template for January and February 2026'))
        self.assertEqual(self.state(prompt)['stage'], 'period')
        self.assertEqual(self.capture.call_count, 2)
        self.no_finance_writes()

    def test_open_saved_report_suggestion_from_template_explicitly_selects_the_separate_edition(self):
        self.finances()
        draft = self.generate('accounts')
        self.match()
        blocked = self.finish(self.send('Can I approve this?'))
        self.assertEqual(blocked['result']['status'], 'No decision taken')
        self.assertIn('Open saved report v1', blocked['result']['suggestions'])
        mismatch = self.finish(self.send('Open saved report v9'))
        self.assertNotIn('edition', self.state(mismatch))
        selected = self.finish(self.send('Open saved report v1'))
        self.assertEqual(self.state(selected)['edition'], draft['id'])
        self.assertEqual(self.state(selected)['stage'], 'edition')
        self.assertEqual(selected['result']['status'], 'Draft')
        self.assertFalse(ReportAction.objects.exists())
        self.assertEqual(self.capture.call_count, 1)

    def test_account_and_month_questions_do_not_recompute_unchanged_finance_figures(self):
        first = self.match()
        with patch('apps.finance.generation.Run.calculate', side_effect=AssertionError('unneeded calculation')):
            for query in ('Which accounts did not match?', 'Show sales by month'):
                reply = self.send(query)
                self.assertEqual(self.state(reply)['reading'], self.state(first)['reading'])
                self.assertEqual(reply['status'], 'answered')
        self.assertEqual(self.capture.call_count, 1)
        self.no_finance_writes()

    def test_follow_ups_keep_same_date_and_workbook_without_calling_the_provider(self):
        first = self.match()
        for q, phrase in (('Show unmatched accounts', '4 of 5 accounts'),
                          ('Which accounts did not match?', 'reference'),
                          ('Show sales by month', '₦1,000.00'),
                          ('Which checks need attention?', 'Outstanding Finance inputs'),
                          ('Get the workbook', 'private analysis')):
            reply = self.send(q)
            self.assertEqual(reply['status'], 'answered', q)
            self.assertIn(phrase, reply['answer'])
            self.assertEqual(self.state(reply)['reading'], self.state(first)['reading'])
            self.private(reply)
        self.assertEqual(self.capture.call_count, 1)
        self.assertEqual(self.download(reply).value('Posted sales', 'H6'), Decimal('-100.00'))
        self.no_finance_writes()

    def test_offer_sales_review_only_when_the_saved_reading_is_the_same(self):
        self.payload = deepcopy(self.read.payload)
        first = self.match()
        self.assertIn('Review posted sales', first['result']['suggestions'])
        sheet = self.finish(self.send('Review posted sales', tool='ledger_sales'))
        self.assertEqual(self.state(sheet)['stage'], 'sheet')
        self.assertEqual(self.state(sheet)['period'], PERIOD)
        self.no_finance_writes()

    def test_interim_cutoff_does_not_match_a_different_month_end(self):
        prompt = self.finish(self.send(MATCH + ' as of 15 January 2026'))
        self.assertEqual(self.state(prompt)['stage'], 'period')
        self.assertFalse(self.capture.called)
        self.match('January 2026')
        self.no_finance_writes()

    def test_monthly_unknown_is_preserved_in_the_conversation(self):
        self.payload.pop('sales')
        self.payload['accounts'][1]['monthly'] = [None]
        self.match()
        result = self.send('Show sales by month')
        self.assertIn('January 2026 · unknown · unknown', result['answer'])
        self.assertEqual(self.capture.call_count, 1)
        self.no_finance_writes()

    def test_ambiguous_number_removes_the_match_and_unverified_sales_split(self):
        income = self.payload['accounts'][1]
        self.assertEqual(ledger_layout.locate(self.reference, income, PERIOD), (90, ''))
        income['unique'] = False
        self.assertEqual(ledger_layout.locate(self.reference, income, PERIOD), (None, ''))
        card = self.match()
        metrics = {m['label']: m['value'] for m in card['result']['metrics']}
        self.assertEqual(metrics['Template matches'], '0 of 5')
        self.assertNotIn('Posted sales', metrics)
        self.assertIn('left the split out', card['answer'])
        book = self.download(card)
        self.assertNotIn('Posted sales', book.paths)
        self.assertIsNone(book.value('Account matches', 'G6'))
        self.assertIsNone(book.value('Account matches', 'H6'))
        self.assertEqual(book.label('Account matches', 'I6'), 'Duplicate number')
        self.no_finance_writes()

    def test_unknown_cash_check_and_explicit_zero_balance_are_not_interchangeable(self):
        self.payload['controls'] = {
            'values': {'opening': '0.00', 'closing': '650.00', 'movement': '650.00', 'operating': '650.00',
                       'investing': None, 'financing': '0.00'},
            'checks': {'opening': True, 'closing': True, 'movement': None, 'bridge': True},
        }
        self.payload.pop('sales')
        self.payload['issues']['sales'] = 'unavailable'
        card = self.match()
        metrics = {m['label']: m['value'] for m in card['result']['metrics']}
        self.assertEqual(metrics['Checks agree'], '3 of 4')
        self.assertNotIn('Posted sales', metrics)
        self.assertIn('1 unknown', card['answer'])
        self.assertNotIn('No sales postings', card['answer'])
        book = self.download(card)
        self.assertNotIn('Posted sales', book.paths)
        self.assertEqual(book.value('Monthly checks', 'B11'), Decimal('0.00'))
        self.assertIsNone(book.value('Monthly checks', 'B13'))
        self.assertEqual(book.value('Monthly checks', 'B14'), Decimal('0.00'))
        self.assertEqual(book.label('Monthly checks', 'C15'), 'Unavailable')
        self.no_finance_writes()

    def test_refresh_keeps_the_original_as_of_values_and_missing_income_is_not_zero(self):
        original = self.match()
        self.payload.pop('sales')
        self.payload['accounts'][1].update(closing='-1000.00', monthly=[None])   # a year figure with no month: unknown, never ₦0
        missing = self.match(REFRESH)
        book = self.download(missing)
        self.assertIsNone(book.value('Monthly checks', 'B4'))
        self.assertIsNone(book.value('Monthly checks', 'C4'))
        self.payload['accounts'][1].update(closing='0.00', monthly=['0.00'])
        zero = self.match(REFRESH)
        self.assertEqual(self.download(zero).value('Monthly checks', 'B4'), Decimal('0.00'))
        self.assertEqual(self.download(original).value('Monthly checks', 'B4'), Decimal('1000.00'))
        self.assertEqual(self.capture.call_count, 3)
        self.no_finance_writes()

    def test_cache_reuses_one_sealed_read_until_refresh_or_expiry_and_replay_is_read_only(self):
        before = timezone.now()
        card = self.match()
        self.assertIsNone(assistant.claim_turn(card['id']))
        cached = AssistantBookCache.objects.get()
        self.assertGreaterEqual(cached.expires_at, before + timedelta(seconds=120))
        self.assertLessEqual(cached.expires_at, timezone.now() + timedelta(seconds=120))
        self.private(cached.sealed)
        replay = self.send(JANUARY, key=card['id'])
        self.assertEqual(replay['status'], 'answered')
        self.assertTrue(replay['answer'] == card['answer'])
        self.download(replay)
        again = self.send(JANUARY)
        self.assertEqual(again['status'], 'answered')
        self.assertIsNone(assistant.claim_turn(again['id']))
        self.assertTrue(self.state(again)['reading'] == self.state(card)['reading'])
        self.assertIn('Cached reading', again['answer'])
        self.assertEqual(self.token.call_count, 1)
        fresh = self.match(REFRESH)
        self.assertNotIn('Cached reading', fresh['answer'])
        self.assertEqual(self.token.call_count, 2)
        self.assertEqual(AssistantBookCache.objects.count(), 1)
        AssistantBookCache.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.match()
        self.assertEqual(self.token.call_count, 3)
        self.no_finance_writes()

    def test_month_prompt_and_blocked_sales_handoff_keep_company_context(self):
        prompt = self.finish(self.send(MATCH))
        self.assertEqual(self.state(prompt)['stage'], 'period')
        self.assertFalse(self.capture.called)
        self.match('January 2026')
        self.open_chat()
        prior = native.base.LedgerReports.reading(self, 'company')
        self.assertFalse(prior.payload.get('sales'))
        sheet = self.finish(self.send('Review posted sales for January 2026', tool='ledger_sales'))
        self.assertEqual(self.state(sheet)['stage'], 'blocked')
        self.assertIn(MATCH, sheet['result']['suggestions'])
        self.match(MATCH, remote=False)
        self.assertEqual(ReportLedgerReading.objects.count(), 2)
        self.assertFalse(ReportInput.objects.exists())
        self.assertFalse(ReportPreparation.objects.exists())

    def test_dated_preflight_and_return_preserve_the_selected_report_without_adopting_a_match(self):
        # The ordinary preflight can also ask Intuit for statements. Keep that
        # separate provider unavailable so this test uses no additional transport.
        self.token.side_effect = ValidationError('No statement transport in this fixture')
        prompt = self.finish(self.send('Check report inputs for January 2026 business-unit financials'))
        self.assertEqual(self.state(prompt)['stage'], 'gaps')
        self.token.side_effect = None
        card = self.match(MATCH)
        self.assertEqual(self.state(card)['kind'], 'units')
        self.assertIn(RECHECK, card['result']['suggestions'])
        self.token.side_effect = ValidationError('No statement transport in this fixture')
        back = self.finish(self.send(RECHECK))
        state = self.state(back)
        self.assertEqual((state['stage'], state['kind'], state['period'], state['case_id']),
                         ('gaps', 'units', PERIOD, str(self.case.pk)))
        self.assertEqual(self.capture.call_count, 1)
        self.no_finance_writes()

    def checked_statements(self):
        from urllib.parse import parse_qs, urlsplit
        from .test_chat_quickbooks_close import statement

        def response(request):
            url = urlsplit(request.full_url)
            name = url.path.rsplit('/', 1)[-1]
            if name == 'query':
                return {'QueryResponse': {'totalCount': 0, 'Account': []}}
            args = parse_qs(url.query)
            return statement(name, args['start_date'][0], args['end_date'][0])

        transport = self.enterContext(patch.object(quickbooks_reports, '_json_response', side_effect=response))
        self.token.return_value = 'synthetic-only'
        initial = self.finish(self.send('Check report inputs for January 2026 management accounts'))
        state = self.state(initial)
        self.assertEqual((state['stage'], state['period']), ('gaps', PERIOD))
        self.assertTrue(state['books']['available'])
        self.assertEqual(transport.call_count, 6)
        repeated = self.send('Check report inputs for January 2026 management accounts')
        self.assertEqual(repeated['status'], 'answered')
        self.assertEqual(self.state(repeated)['books']['pin'], state['books']['pin'])
        self.assertEqual(transport.call_count, 6)
        self.assertIsNone(assistant.claim_turn(repeated['id']))
        self.match(MATCH)
        return state['books'], transport

    def test_private_draft_after_template_match_reuses_complete_read_without_worker_or_external_access(self):
        original, transport = self.checked_statements()
        turn = self.send('Go ahead anyway')
        self.assertEqual(turn['status'], 'answered')
        self.assertIsNone(assistant.claim_turn(turn['id']))
        state = self.state(turn)
        self.assertEqual((state['stage'], state['period']), ('preview', PERIOD))
        self.assertTrue(state['books']['statements'] == original['statements'])
        self.assertEqual(state['books']['pin'], original['pin'])
        self.assertIn('Cached', state['books']['note'])
        self.download(turn)
        self.assertEqual(transport.call_count, 6)
        self.no_finance_writes()

    def test_one_expired_statement_queues_a_fresh_check_before_drafting(self):
        _, transport = self.checked_statements()
        earliest = AssistantBookCache.objects.order_by('expires_at').first()
        AssistantBookCache.objects.filter(pk=earliest.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        turn = self.send('Generate the incomplete draft')
        self.assertEqual(turn['status'], 'queued')
        self.assertEqual(transport.call_count, 6)
        self.assertEqual(self.state(self.finish(turn))['stage'], 'preview')
        self.assertEqual(transport.call_count, 7)
        self.no_finance_writes()

    def test_template_preview_cannot_reuse_statements_after_reconnection(self):
        _, transport = self.checked_statements()
        self.consent.generation = uuid4()
        self.consent.save(update_fields=['generation'])
        turn = self.finish(self.send('Go ahead anyway'))
        self.assertNotIn('books', self.state(turn))
        self.assertEqual(self.client.get(f"{TURNS}/{turn['id']}/download").status_code, 404)
        self.assertEqual(transport.call_count, 6)
        self.no_finance_writes()

    def test_unverifiable_read_never_falls_back_to_the_old_ledger_or_a_cached_download(self):
        self.capture.side_effect = quickbooks_reports.Unavailable('ledger_difference')
        item = self.finish(self.send(JANUARY))
        self.assertEqual(item['result']['status'], 'Needs attention')
        self.assertFalse(any(link['download'] for link in item['result']['links']))
        self.assertEqual(self.client.get(f"{TURNS}/{item['id']}/download").status_code, 404)
        self.assertFalse(AssistantBookCache.objects.exists())
        self.no_finance_writes()

    def test_new_layout_with_same_account_numbers_revokes_the_old_workbook(self):
        card = self.match()
        ledger_layout.register(self.case, self.reference.company, dict(self.reference.rows, sha256='a' * 64),
                               actor=self.lead)
        self.stale(card)
        self.no_finance_writes()

    def test_new_finance_source_revokes_the_prior_analysis_without_replacing_the_source(self):
        card = self.match()
        prior = self.supply('sales', '2026-01-03,SALE1,Example,baas,verification,BaaS,10,100,')
        self.stale(card)
        self.assertEqual(ReportInput.objects.get().pk, prior)
        self.assertEqual(ReportLedgerReading.objects.get().pk, self.read.pk)
        self.assertFalse(ReportPreparation.objects.exists())

    def test_reconnected_company_needs_a_new_read_and_may_not_reuse_a_previous_grant(self):
        card = self.match()
        self.consent.generation = uuid4()
        self.consent.save(update_fields=['generation'])
        self.stale(card)
        self.open_chat()
        self.match()
        self.assertEqual(self.capture.call_count, 2)
        self.no_finance_writes()

    def test_revoked_lead_has_no_history_or_workbook(self):
        card = self.match()
        role = StaffMembership.objects.get(case=self.case, user=self.lead, active=True)
        teams.revoke(self.admin, self.case.pk, role.pk, 'End synthetic Finance Lead role')
        self.assertEqual(self.client.get(self.route + '?compact=1').status_code, 404)
        self.assertEqual(self.client.get(f"{TURNS}/{card['id']}").status_code, 404)
        self.assertIn(self.client.get(f"{TURNS}/{card['id']}/download").status_code, (403, 404))
        self.assertEqual(self.capture.call_count, 1)
        self.no_finance_writes()

    def test_only_a_current_lead_in_the_company_scope_can_read_private_matches(self):
        self.open_chat(self.case)
        card = self.match()
        self.download(card)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(f"{TURNS}/{card['id']}/download").status_code, 404)
        self.open_chat()
        member = self.finish(self.send(JANUARY))
        self.client.force_login(self.lead)
        self.open_chat(Case.objects.create(tenant=self.case.tenant, kind='project', title='Unrelated', synthetic=True))
        other = self.finish(self.send(JANUARY))
        for reply in (member, other):
            self.assertFalse(any(link['download'] for link in reply['result']['links']))
            self.assertFalse(reply['sources'])
            self.assertNotEqual(reply['result']['status'], 'Private analysis')
            self.assertEqual(self.client.get(f"{TURNS}/{reply['id']}/download").status_code, 404)
        self.assertEqual(self.capture.call_count, 1)
        self.no_finance_writes()
