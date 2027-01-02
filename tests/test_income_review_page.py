"""What the Schedules line shows for an income schedule: the lines and totals in words, who may see account names, where the check
stands, and what the monthly card and the work page say meanwhile. The signed record is never changed by any of it.

Real services and PostgreSQL; QuickBooks is never called. All names and figures are made up.
"""
import json
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.factory_api.finance_stations import drawn_from_books, income_totals
from apps.core.factory_api.schedule_work import evidence_rows
from apps.core.services import add_evidence
from apps.finance import month_books, schedules
from apps.finance.models import FinanceRun
from apps.finance.report_models import ReportLedgerReading
from apps.workflows import factory, factory_progress, factory_schedules, line_stations
from apps.workflows.models import FactoryProgress, FactoryWork

from . import test_finance_schedules_finish as finish
from . import test_intuit_connection as grants
from .schedule_helpers import policy
from .test_finance_month_books import PERIOD, item


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class IncomeReviewTests(TestCase):
    Base = finish.SchedulesFinishTests
    base, read, url, hub, post, setup = Base.base, Base.read, Base.url, Base.hub, Base.post, Base.setup
    page, save, draft, map_rows, set_maps, api, read_later = Base.page, Base.save, Base.draft, Base.map_rows, Base.set_maps, Base.api, Base.read_later
    review_rules, setUp, unset_controls, confirm = Base.review_rules, Base.setUp, Base.unset_controls, Base.confirm
    quiet_books, parent, year_to_date_books, set_check, set_all_maps, started, draw = (
        Base.quiet_books, Base.parent, Base.year_to_date_books, Base.set_check, Base.set_all_maps, Base.started, Base.draw)

    def drawn(self, data=None):
        work, api = self.started(data or self.year_to_date_books())
        schedule = self.draw(work)
        self.reviewer = self.f['reviewer']
        policy(self.f, 'SCHEDULES.review_authority', {'independent_reviewer': True, 'assignments': [
            {'user_id': self.reviewer.pk, 'role': 'Finance', 'purposes': ['income', 'inventory']}]})
        return work, api, schedule

    def stations(self, api, user=None):
        self.client.force_login(user or self.lead)
        response = self.client.get(api + '/schedules-stations')
        self.assertEqual(response.status_code, 200, response.content[:500])
        return response.json()

    def decide(self, work, schedule, verdict):
        work.refresh_from_db()
        self.case.refresh_from_db()
        proof = add_evidence(self.f['actor'], self.case.pk, 'finance_review', f'Made-up {verdict} note {timezone.now()}', 'made-up-review')
        self.case.refresh_from_db()
        return factory_schedules.review(self.reviewer, work.pk, work.revision, self.case.revision, schedule.pk, verdict, proof.pk,
                                        'A made-up review note.')

    def card(self, user=None):
        return item(self.hub(user), 'schedules')

    # --- the lines and totals ---------------------------------------------------------------------------------------------------------

    def test_lines_and_totals_read_as_money_earned_with_their_journal_and_day(self):
        _, api, schedule = self.drawn()
        read = self.stations(api)
        lines = [r['line'] for r in read['schedules']]
        self.assertEqual([(x['account'], x['journal'], x['line'], x['day'], x['amount'], x['group']) for x in lines], [
            ('Account sales', 'JE-a', '1', '2026-10-05', '600.00', 'breakdown'),
            ('Account sales', 'JE-b', '1', '2026-10-20', '400.00', 'breakdown')])
        income = read['income']
        self.assertEqual((income['count'], income['total'], income['quickbooks_total'], income['result'], income['total_after']),
                         (2, '1000.00', '1000.00', 'same', None))
        self.assertEqual(float(income['difference']), 0)
        self.assertEqual((income['label'], income['currency'], income['unit'], income['by_account']),
                         ('Income in October 2026, from QuickBooks', 'NGN', None, False))
        self.assertIsNotNone(income['allowed'])
        self.assertEqual((read['decision'], read['check']), (None, {'state': 'not_reviewed', 'at': None}))
        self.assertEqual(read['rules'], 'confirmed')

    def test_the_named_reviewer_without_the_read_sees_no_account_name_or_journal(self):
        _, api, _ = self.drawn()
        read = self.stations(api, self.reviewer)
        for row in read['schedules']:
            line = row['line']
            self.assertEqual((line['account'], line['journal'], line['line'], line['day']), (month_books.HIDDEN_ACCOUNT, None, None, None))
            self.assertIn(month_books.HIDDEN_ACCOUNT, row['purpose'])
        self.assertEqual(read['income']['total'], '1000.00')
        text = json.dumps(read)
        for hidden in ('JE-a', 'Account sales', 'qbo-'):
            self.assertNotIn(hidden, text)

    def test_the_finance_lead_sees_names_however_old_the_read_is(self):
        _, api, _ = self.drawn()
        ReportLedgerReading.objects.filter(case=self.case).update(created_at=timezone.now() - timedelta(days=400))
        read = self.stations(api)
        self.assertEqual(read['schedules'][0]['line']['account'], 'Account sales')

    def test_the_figures_come_from_the_saved_result_and_unknown_is_never_zero(self):
        work, _, schedule = self.drawn()
        parent = self.parent(work)
        body = json.loads(json.dumps(schedule.payload))
        saved = dict(schedule.result)

        def totals(**result):
            schedule.result = dict(saved, **result)
            return income_totals(parent, body, schedule)
        within = totals(child_total='-999.60', child_residual='-0.40')
        self.assertEqual((within['result'], within['difference'], within['total']), ('within', '0.40', '999.60'))
        apart = totals(child_residual='-250.00', findings=['child_parent_difference'])
        self.assertEqual((apart['result'], apart['difference']), ('apart', '250.00'))
        unknown = totals(child_total=None, child_residual=None)
        self.assertEqual((unknown['result'], unknown['total'], unknown['difference']), ('unknown', None, None))
        older = totals(parent_basis=None, parent_label=None)
        self.assertEqual(older['label'], 'Income for the year so far')
        body['rows'][0]['amount'], body['rows'][1]['relationship'] = '100.00', 'additive'
        after = totals(adjusted_total='-1100.00')
        self.assertEqual((after['count'], after['total_after']), (1, '1100.00'))   # a credit or added row is not a breakdown row
        body['rows'][0]['relationship'] = 'additive'
        self.assertIsNone(totals(child_total='0')['total'])   # no breakdown rows: not 0
        body = {**schedule.payload, 'rows': [dict(r, key=f'sales-{PERIOD}') for r in schedule.payload['rows'][:1]]}
        self.assertTrue(totals()['by_account'])

    def test_a_mapping_from_a_supplied_file_keeps_the_signs_as_written(self):
        work, _, schedule = self.drawn()
        parent = self.parent(work)
        with patch.object(month_books, 'read_of', return_value=None):
            totals = income_totals(parent, schedule.payload, schedule)
        self.assertEqual((totals['total'], totals['quickbooks_total']), ('-1000.00', '-1000.00'))

    def test_a_credit_note_stays_negative(self):
        data = self.year_to_date_books()
        data['sales'][1]['amount'], data['sales'][0]['amount'] = '-200.00', '1200.00'
        _, api, _ = self.drawn(data)
        read = self.stations(api)
        self.assertEqual(sorted(r['line']['amount'] for r in read['schedules']), ['-200.00', '1200.00'])
        self.assertEqual((read['income']['total'], read['income']['result']), ('1000.00', 'same'))

    def test_reading_changes_nothing_that_was_signed(self):
        work, api, schedule = self.drawn()
        self.decide(work, schedule, 'approve')

        def signed():
            work.refresh_from_db()
            schedule.refresh_from_db()
            state = factory_schedules.snapshot(work, {'required_evidence_kinds': [], 'max_age_seconds': 86400}, self.lead)[0]
            return (schedule.payload, schedule.result, schedule.snapshot, schedule.sha256, state['hash'],
                    month_books.mapping_review(self.parent(work))['review_fingerprint'])
        before = signed()
        self.stations(api)
        self.stations(api, self.reviewer)
        self.client.get(api + '/finance-schedule')
        self.card()
        self.assertEqual(signed(), before)
        self.assertTrue(schedules.approved(schedule))   # the approval stands

    # --- the check ----------------------------------------------------------------------------------------------------------------

    def test_the_check_says_where_it_stands(self):
        work, api, schedule = self.drawn()
        state = lambda: self.stations(api)['check']['state']
        self.decide(work, schedule, 'approve')
        self.assertEqual(state(), 'checking')
        FactoryProgress.objects.filter(work=work).update(status='held')
        self.assertEqual(state(), 'not_running')
        factory_progress.wake_waiting(work.pk)
        factory.run_until_wait(work.pk)
        checked = self.stations(api)
        self.assertEqual(checked['check']['state'], 'checked')
        self.assertEqual(checked['decision']['verdict'], 'approve')
        self.decide(work, schedule, 'revoke')
        withdrawn = self.stations(api)
        self.assertEqual((withdrawn['check']['state'], withdrawn['decision']['verdict']), ('withdrawn', 'revoke'))
        self.decide(work, schedule, 'approve')
        again = self.stations(api)
        self.assertEqual(again['check']['state'], 'checked')
        self.assertLess(again['check']['at'], again['decision']['at'])   # checked before the newest approval

    # --- the monthly card and the work page -----------------------------------------------------------------------------------------

    def test_after_approval_the_card_says_the_factory_is_checking(self):
        work, _, schedule = self.drawn()
        self.card()   # remembers the row for a minute
        self.decide(work, schedule, 'approve')
        for status in ('waiting', 'ready'):
            FactoryWork.objects.filter(pk=work.pk).update(status=status)
            shown = self.card()
            self.assertEqual(shown['state'], 'in_progress', shown)
            self.assertRegex(shown['text'], r'^Approved by .+, \d+ \w+ \d\d:\d\d\. The factory is checking the result and its receipts\. '
                                            r'Nothing is needed from you now\.$')
            self.assertEqual(shown['action']['label'], 'Open')
        FactoryProgress.objects.filter(work=work).update(status='held')
        held = self.card()
        self.assertEqual((held['state'], held['text']),
                         ('needs_you', 'The last check is not running. Open it and choose Continue background work in the More menu.'))

    def test_while_the_app_works_neither_the_card_nor_the_work_page_asks_the_reader(self):
        work, api = self.started(self.year_to_date_books())
        FactoryWork.objects.filter(pk=work.pk).update(status='ready')
        shown = self.card()
        self.assertEqual((shown['state'], shown['text']),
                         ('in_progress', 'Chidi is investigating the supplied detail. Nothing is needed from you now.'))
        self.client.force_login(self.lead)
        step = self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']['next_step']
        self.assertEqual((step['for_you'], step['text']), (False, shown['text']))

    def test_returned_and_withdrawn_are_said_plainly(self):
        work, api, schedule = self.drawn()
        self.decide(work, schedule, 'return')
        shown = self.card()
        self.assertEqual(shown['state'], 'attention')
        self.assertRegex(shown['text'], r'^Returned by .+, \d+ \w+ \d\d:\d\d\. Correct it, then it goes back for review\.$')
        self.client.force_login(self.lead)
        self.assertEqual(self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']['next_step']['text'], shown['text'])

    def test_a_withdrawn_verified_schedule_is_not_called_changed_records(self):
        work, _, schedule = self.drawn()
        self.decide(work, schedule, 'approve')
        self.decide(work, schedule, 'revoke')
        shown = self.card()
        self.assertRegex(shown['text'], r'withdrew the approval, .+\. It needs a new decision\.$')
        self.decide(work, schedule, 'approve')
        factory_progress.wake_waiting(work.pk)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified')
        self.decide(work, schedule, 'revoke')
        shown = self.card()
        self.assertEqual(shown['state'], 'attention')
        self.assertRegex(shown['text'], r'withdrew the approval')
        self.client.force_login(self.lead)
        line = self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']
        self.assertEqual((line['next_step']['text'], line['current_station']), (shown['text'], 'review'))

    def test_after_a_withdrawal_the_page_opens_at_review(self):
        work, _, schedule = self.drawn()
        self.decide(work, schedule, 'approve')
        self.decide(work, schedule, 'revoke')
        for user in (self.lead, self.reviewer):
            self.client.force_login(user)
            line = self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']
            self.assertEqual(line['current_station'], 'review')
            self.assertEqual({s['key']: s['status'] for s in line['stations']}['prepare'], 'done')

    def test_a_stopped_check_is_not_spoken_of_before_anything_is_approved(self):
        work, _ = self.started(self.year_to_date_books())
        FactoryProgress.objects.filter(work=work).update(status='held')
        shown = self.card()
        self.client.force_login(self.lead)
        step = self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']['next_step']
        self.assertEqual(shown['text'], step['text'])
        self.assertNotIn('last check', shown['text'])

    def test_the_read_says_whether_the_detail_came_from_the_books(self):
        work, api, _ = self.drawn()
        for user in (self.lead, self.reviewer):   # the reviewer sees no journal, and is still told the truth about the source
            self.assertTrue(self.stations(api, user)['drawn_from_books'])
        work.refresh_from_db()
        data, evidence, _, body = factory_schedules.source(work, self.lead, False)
        self.assertTrue(drawn_from_books(evidence, dict(data, payload=body)))
        supplied = json.loads(json.dumps(body))
        supplied['rows'][0]['amount'] = '-1.00'
        self.assertFalse(drawn_from_books(evidence, dict(data, payload=supplied)))
        with patch.object(month_books, 'made_by_chidi', return_value=False):   # a person's own file, on a mapping from the books
            read = self.stations(api)
        self.assertFalse(read['drawn_from_books'])
        self.assertIsNotNone(read['income']['label'])

    # --- evidence and mapping words -----------------------------------------------------------------------------------------------

    def test_evidence_is_named_in_words(self):
        _, api, _ = self.drawn()
        make = lambda kind, source, text: add_evidence(self.f['actor'], self.case.pk, kind, text, source)
        typed = make('finance_review', f'hub-confirm:{PERIOD}:1', 'Typed by hand.')
        record = make('finance_adjustment', 'made-up', 'An adjustment.')
        self.client.force_login(self.lead)
        evidence = self.client.get(api + '/finance-schedule').json()['evidence']
        labels = {row['id']: row['label'] for row in evidence}
        self.assertRegex(labels[typed.pk], r'^Finance review note · ')
        self.assertRegex(labels[record.pk], r'^Adjustment record · ')
        self.assertTrue(any(v.startswith('Account mapping for October 2026 confirmed · ') for v in labels.values()), labels)
        for row in evidence:
            self.assertNotRegex(row['label'], r'_|version|#')
            self.assertTrue(row['at'])
        cited = [row for row in self.case.evidence.filter(source__startswith='hub-confirm:').order_by('pk') if row.pk != typed.pk][:1]
        cited[0].created_at = timezone.now() - timedelta(hours=3)
        earlier = evidence_rows(self.case, cited)[0]['label']
        self.assertNotEqual(earlier, labels[cited[0].pk])

    def test_mapping_words_for_each_treatment_name_and_reader(self):
        accounts = [{'id': str(n), 'number': number, 'unique': True, 'name': name} for n, (number, name) in enumerate(
            [('6100', 'Bank charges'), ('6120', 'Bank charges'), ('4000', ''), ('', None)], 1)]
        _, api = self.started(self.year_to_date_books())
        work = FactoryWork.objects.get()
        run = self.parent(work)
        data = ReportLedgerReading(payload={'accounts': accounts})
        with patch.object(month_books, 'opened_read', return_value=data):
            say = month_books.account_words(self.lead, run)
        self.assertEqual([say(k) for k in ('6100', '6120', '4000', 'qbo-4', 'qbo-99')], [
            'Bank charges (6100)', 'Bank charges (6120)', 'Account 4000', 'Line 4 of the trial balance, no name given',
            'An account not in this month’s books'])
        words = month_books.mapping_words(self.case)
        row = lambda **extra: dict(report_line='opex', metric='opex', treatment='company', bu=None, pool=None) | extra
        self.assertEqual(words(row()), ('Operating expenses', 'Company level'))
        self.assertEqual(words(row(treatment='pool', pool='shared-costs')), ('Operating expenses', 'Shared costs'))
        self.assertEqual(words(row(report_line='asset', metric='asset')), ('Assets', 'Company-wide'))
        self.assertEqual(words(row(report_line=None)), (None, 'Not set'))

    def test_the_mapping_reads_carry_words_and_name_accounts_the_books_do_not_have(self):
        _, api = self.started(self.year_to_date_books())
        run = self.parent(FactoryWork.objects.get())
        absent = dict(run.result['rows'][0], origin='missing_source', account='9999', findings=['Mapped source account is absent; fallback'])
        run.result['rows'].append(absent)
        mine, theirs = (month_books.mapping_view(user, run) for user in (self.lead, self.f['reviewer']))
        self.assertIn('Account sales', [r['account'] for r in mine['rows']])
        self.assertEqual({r['account'] for r in theirs['rows']}, {month_books.HIDDEN_ACCOUNT})
        self.assertEqual(mine['absent'], [{'account': 'Account 9999', 'why':
                                           'Placed on a report line, but not in this month’s books. It is not counted as zero.'}])
        self.assertEqual(theirs['absent'][0]['account'], month_books.HIDDEN_ACCOUNT)
        self.client.force_login(self.lead)
        rows = self.client.get(f'/api/v1/projects/{self.case.pk}/accounting-mappings/{run.pk}').json()['rows']
        sales = next(r for r in rows if r['account'] == 'sales')
        self.assertEqual((sales['account_name'], sales['line_label'], sales['report_line']), ('Account sales', 'Revenue', 'revenue'))
        self.assertTrue(all(r['unit_label'] for r in rows))
