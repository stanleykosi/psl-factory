"""What a rehearsal of the Finance Lead's month found in the reports (2 January 2027). Every name and amount is made up."""
from datetime import timedelta

from django.test import override_settings

from apps.finance import forecast, month_forecast, preparation, report_ledger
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
        forecast.review(self.lead, self.case.pk, run.pk, 'Finance', 'return', None, 'The made-up rent is dated wrong.', rev(self.case))
        who = self.lead.get_full_name() or self.lead.get_username()
        words = f'Returned by {who}: The made-up rent is dated wrong. Change the inputs or opening cash.'
        card = self.card()
        self.assertEqual((card['state_label'], card['text'], card['review']), ('Returned', words, None))
        self.client.force_login(self.lead)
        self.assertEqual(self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']['next_step']['text'], words)
        # a member is told who returned it; the reason can name accounts and amounts
        self.assertEqual(self.card(self.member)['text'], f'Returned by {who}. Change the inputs or opening cash.')
