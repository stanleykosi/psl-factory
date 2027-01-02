"""What a rehearsal of the Finance Lead's month found in the reports (2 January 2027). Every name and amount is made up."""
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.test import override_settings
from django.utils import timezone

from apps.agents import chat_reports
from apps.agents.assistant_models import AssistantConversation
from apps.finance import forecast, intuit_connection as oauth, month_forecast, preparation, report_ledger
from apps.finance.report_models import ReportEdition

from . import test_finance_report_gaps as gaps
from . import test_intuit_connection as grants
from .helpers import rev
from .test_finance_month_forecast import PERIOD, MonthForecastBase, books

MOVED = '1130.00'


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class TwoReports(gaps.GapCase):
    """The accounts and the Business-unit report: one report's version never makes the other look changed."""

    def supply_budget(self):
        self.supply('budget', '\n'.join(f'2026-{m:02d}-01,Plan{m},baas,200' for m in range(1, 13)), gaps.PERIOD)

    def test_preparing_the_other_report_leaves_a_submitted_one_as_it_was(self):
        self.read_books()
        row = self.draft('accounts')
        self.act(row, 'submitted')
        self.draft('units')
        view = self.detail(row)
        self.assertFalse(view['stale'])
        self.assertNotIn('source records changed', view['hold'])
        self.supply_budget()   # its own records did change: it can't be approved
        view = self.detail(row)
        self.assertTrue(view['stale'])
        self.assertNotIn('approved', view['allowed'])

    def test_an_approved_report_has_nothing_newer_after_the_other_is_prepared(self):
        self.read_books()
        row = self.draft('accounts')
        self.act(row, 'submitted')
        self.assertEqual(self.act(row, 'approved').status_code, 200)
        self.draft('units')
        self.assertFalse(self.detail(row)['stale'])

    def test_a_new_accounts_version_leaves_a_submitted_unit_report_as_it_was(self):
        """The saved pin names both reports, as the pins already saved do."""
        self.read_books()
        first = self.draft('accounts')
        units = self.draft('units')
        self.act(units, 'submitted')
        self.supply_budget()   # only the accounts use the budget
        self.assertNotEqual(self.draft('accounts')['id'], first['id'])
        self.assertFalse(self.detail(units)['stale'])

    def detail(self, row):
        self.client.force_login(self.lead)
        return self.client.get(f"{self.base}/edition/{row['id']}").json()


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class ProvisionalCorrection(gaps.GapCase):
    """A version approved as provisional whose books then changed."""

    def approved(self):
        self.read_books()
        row = self.draft('accounts')
        self.act(row, 'submitted')
        self.assertEqual(self.act(row, 'approved').status_code, 200)
        self.assertTrue(ReportEdition.objects.get(pk=row['id']).result['not_in'])
        moved = gaps.made_up_books()
        moved['accounts'][0]['closing'] = MOVED
        self.read_books(moved)
        return row

    def correct(self, row):
        preparation.request_run(self.lead, self.case.pk, gaps.PERIOD, 'accounts', corrects=str(row['id']))
        self.assertTrue(preparation.process())
        return preparation.check(self.lead, self.case.pk, gaps.PERIOD, 'accounts')

    def test_the_corrected_draft_is_made_with_its_gaps_listed(self):
        row = self.approved()
        answer = self.correct(row)
        self.assertEqual(answer['state'], 'draft', answer)
        self.assertNotEqual(answer['edition'], row['id'])
        made = ReportEdition.objects.get(pk=answer['edition'])
        self.assertTrue(made.result['not_in'])
        old = ReportEdition.objects.get(pk=row['id'])
        self.assertNotEqual(made.result['ledger_sources']['costs']['fingerprint'], old.result['ledger_sources']['costs']['fingerprint'])

    def test_before_the_new_figures_are_checked_it_says_so_and_does_not_wait(self):
        row = self.approved()
        self.checked.return_value = False
        answer = self.correct(row)
        self.assertEqual((answer['state'], answer.get('pressed')), ('approved', True), answer)
        self.assertIn('Check the new figures first, under Ledger checks', answer['message'])
        self.assertEqual(ReportEdition.objects.count(), 1)

    def ledger_words(self):
        return self.card('accounts')['text'], preparation.check(self.lead, self.case.pk, gaps.PERIOD, 'accounts')['message']

    def test_a_refusal_for_the_ledger_checks_is_said_once_and_not_after_they_are_finished(self):
        self.read_books()
        row = self.draft('accounts')
        self.act(row, 'submitted')
        self.assertEqual(self.act(row, 'approved').status_code, 200)
        self.supply('budget', '\n'.join(f'2026-{m:02d}-01,Plan{m},baas,200' for m in range(1, 13)), gaps.PERIOD)
        self.checked.return_value = False
        self.correct(row)
        card, message = self.ledger_words()
        self.assertIn('Finish the ledger checks', message)
        self.assertIn('Approved budget', card)
        self.assertEqual(card.count('Finish the ledger checks'), 1, card)
        self.checked.return_value = True
        card, message = self.ledger_words()
        self.assertEqual(self.card('accounts')['action']['label'], 'Make an updated version')
        for words in (card, message):
            self.assertNotIn('Finish the ledger checks', words)
        self.assertIn('The ledger checks are finished, but no draft has been made yet.', message)

    def test_a_failed_read_during_a_correction_is_said_once_on_the_card(self):
        self.read_books()
        row = self.draft('accounts')
        self.act(row, 'submitted')
        self.assertEqual(self.act(row, 'approved').status_code, 200)
        self.supply('budget', '\n'.join(f'2026-{m:02d}-01,Plan{m},baas,200' for m in range(1, 13)), gaps.PERIOD)
        tomorrow = timezone.now() + timedelta(days=1)
        oauth.IntuitConnection.objects.update(refresh_until=tomorrow + timedelta(days=90))
        with patch('django.utils.timezone.now', return_value=tomorrow), \
                patch('apps.finance.intuit_connection.access_token', return_value='made-up'), \
                patch('adapters.quickbooks_close.capture', side_effect=report_ledger.qb.Unavailable('rate_limit')):
            self.correct(row)
            card = self.card('accounts')['text']
        self.assertEqual(card.count('The last read of QuickBooks'), 1, card)

    def ask_chat(self, row):
        """A corrected draft asked of Chidi and confirmed; the answer once the work is done."""
        room = AssistantConversation.objects.create(case=self.case, actor=self.lead, persona='chidi')
        asked = chat_reports.handle(room, 'Prepare a corrected draft of the January 2026 management accounts', {}, str(uuid4()))
        self.assertEqual(asked.status, 'Your confirmation', asked.answer)
        waiting = chat_reports.handle(room, asked.suggestions[0], asked.state, str(uuid4()))
        self.assertEqual(waiting.status, 'Checking sources', waiting.answer)
        self.assertTrue(preparation.process())
        return chat_reports.refresh(room, waiting.state)

    def test_chat_makes_the_corrected_draft_with_its_gaps_listed(self):
        answer = self.ask_chat(self.approved())
        self.assertIn('Finance prepared a separate draft.', answer.answer)
        self.assertEqual(ReportEdition.objects.count(), 2)

    def test_chat_says_why_no_corrected_draft_was_made(self):
        row = self.approved()
        self.checked.return_value = False
        answer = self.ask_chat(row)
        self.assertIn('Check the new figures first, under Ledger checks', answer.answer)
        self.read_books()   # the reason is out of date now, but still no draft was made
        later = chat_reports.refresh(AssistantConversation.objects.get(actor=self.lead, persona='chidi'), answer.state)
        self.assertIn('No draft was made.', later.answer)
        self.assertNotIn('approved this version', later.answer)
        self.assertEqual(ReportEdition.objects.count(), 1)

    def test_the_card_says_the_books_changed_and_offers_the_updated_version(self):
        row = self.approved()
        card = self.card('accounts')
        self.assertIn('QuickBooks’ figures for January 2026 changed since this version.', card['text'])
        self.assertEqual((card['state_label'], card['action']['label']), ('Provisional', 'Make an updated version'))
        self.assertEqual(self.press('accounts', card['pin']).status_code, 200)
        job = self.work('accounts')
        self.assertEqual(job.state, 'draft', job.findings)
        self.assertNotEqual(job.edition_id, row['id'])


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class CashLine(gaps.GapCase):
    def cash(self, data):
        self.read_books(data)
        row = self.draft('accounts')
        return (next(m['instead'] for m in row['not_in'] if m['key'] == 'cash'), self.amount(row, 'cash48'),
                next(m['instead'] for m in self.card('accounts')['missing'] if m['key'] == 'cash'))

    def test_bank_cash_is_said_to_come_from_the_books_only_when_it_is_in(self):
        said, bank, _ = self.cash(gaps.made_up_books())
        self.assertIsNotNone(bank)
        self.assertIn('Closing bank cash comes from the books.', said)

    def test_without_the_balances_bank_cash_is_said_as_not_in(self):
        data = gaps.made_up_books()
        next(a for a in data['accounts'] if a['number'] == '301')['opening'] = None
        said, bank, card = self.cash(data)
        self.assertIsNone(bank)
        for words in (said, card):
            self.assertIn('Closing bank cash is not in yet.', words)
            self.assertNotIn('comes from the books', words)


class ReturnedForecast(MonthForecastBase):
    def test_the_card_and_the_next_step_say_who_returned_it_and_why(self):
        self.sent_back('return', 'Returned')

    def test_the_card_and_the_next_step_say_who_rejected_it_and_why(self):
        self.sent_back('reject', 'Rejected')

    def sent_back(self, verdict, label):
        self.read(books(savings='500.00'))
        work = self.started()
        self.run_of(work)
        rows = [self.row(), *[self.row(what=f'Sample nothing {n}-{d}', direction=d, amount='0', why='None expected',
                                       expected_on=(month_forecast.period_start(month_forecast.months(PERIOD)[n]) + timedelta(days=9)).isoformat())
                              for n in (1, 2) for d in ('in', 'out')]]
        self.assertEqual(self.save_inputs(work, {'changes': [], 'added': rows}).status_code, 200)
        self.run_of(work)
        read = self.stations(work)
        self.client.force_login(self.lead)
        saved = self.client.post(f'/api/v1/work/{work.pk}/station-record', {'station': 'opening', 'expected_revision': read['expected_revision'],
                                 'case_revision': read['case_revision'], 'payload': {'changes': []}}, content_type='application/json')
        self.assertEqual(saved.status_code, 200, saved.content[:500])
        run = self.run_of(work)
        self.assertEqual(self.card()['state_label'], 'Ready to review')
        forecast.review(self.lead, self.case.pk, run.pk, 'Finance', verdict, None, 'The made-up rent is dated wrong.', rev(self.case))
        who = self.lead.get_full_name() or self.lead.get_username()
        words = f'{label} by {who}: The made-up rent is dated wrong. Change the inputs or opening cash.'
        card = self.card()
        self.assertEqual((card['state_label'], card['text'], card['review']), (label, words, None))
        self.client.force_login(self.lead)
        self.assertEqual(self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']['next_step']['text'], words)
        # a member is told who returned it; the reason can name accounts and amounts
        self.assertEqual(self.card(self.member)['text'], f'{label} by {who}. Change the inputs or opening cash.')
