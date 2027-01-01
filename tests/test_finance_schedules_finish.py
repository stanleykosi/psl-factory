"""Schedules can be finished (P51, P52, P61) and Finance's reviewers are set on screen (P54). Real services, PostgreSQL and the real
policy lifecycle; the month's QuickBooks read is stored as the report preparation stores it. Made-up figures only."""
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.test import TestCase, TransactionTestCase, override_settings

from apps.core.models import Audit
from apps.finance import analysis, month_books, reviewers
from apps.finance.models import FinanceRun
from apps.identity.services import can
from apps.policy.services import resolve, transition
from apps.workflows import factory, factory_ppe, factory_schedules
from apps.workflows.models import FactoryWork

from . import test_finance_schedules_holds as holds
from . import test_intuit_connection as grants
from .test_finance_month_books import LATER, PERIOD, item
from .test_finance_rules_setup import chart
from .read_memo_helpers import same_read

Base = holds.SchedulesLineTests


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class SchedulesFinishTests(TestCase):
    base, setup = Base.base, Base.setup
    read, url, hub, post = Base.read, Base.url, Base.hub, Base.post
    page, save, draft, map_rows, set_maps, api, read_later = Base.page, Base.save, Base.draft, Base.map_rows, Base.set_maps, Base.api, Base.read_later
    review_rules, setUp, unset_controls, prepared, confirm = Base.review_rules, Base.setUp, Base.unset_controls, Base.prepared, Base.confirm
    quiet_books, parent, offered, press, recorded = Base.quiet_books, Base.parent, Base.offered, Base.press, Base.recorded

    def year_to_date_books(self):
        """Income accounts whose trial balance is the year so far and whose month is what was sold."""
        data = self.quiet_books()
        for row in data['accounts']:
            if row['number'] == 'sales':
                row.update(closing='-5000.00', monthly=[None] * 9 + ['-1000.00'])
            if row['number'] == 'saas':
                row['monthly'] = []
        # a trial balance that adds up to zero, so the source-total check the maps require is met
        others = sum(Decimal(r['closing'] or 0) for r in data['accounts'] if r['number'] != 'bank')
        next(r for r in data['accounts'] if r['number'] == 'bank')['closing'] = str(-others)
        return data

    def set_check(self, tolerance='0'):
        saved = self.save(rule='controls', version=self.page()['maps']['controls']['version'], require_source_total=True, tolerance=tolerance,
                          bu_tolerance=None)
        self.assertEqual(saved.status_code, 201, saved.content[:400])

    def set_all_maps(self):
        """The maps with every account placed: a schedule is compared only with a complete mapping."""
        self.read(chart())
        version = self.page()['maps']['version']
        rows = self.map_rows(self.draft(PERIOD))
        for row in rows:
            if row['line'] is None:   # the clearing account: a balance, so it is no part of a month's income or cost
                row.update(line='asset', treatment='company', unit=None, pool=None)
        saved = self.save(rule='maps', version=version, period=PERIOD, rows=rows)
        self.assertEqual(saved.status_code, 201, saved.content[:600])

    def started(self, data):
        """As production: the maps and the source-total check set, the month read, the mapping confirmed and the schedules started."""
        self.unset_controls()
        self.review_rules(self.lead)
        self.set_all_maps()
        self.set_check()
        self.read(data)
        saved = self.save(rule='income', version=self.page()['income']['version'], report_line='revenue')
        self.assertEqual(saved.status_code, 201, saved.content[:400])
        month_books.prepare(self.lead, self.case, PERIOD, 'schedules')
        self.confirm()
        work = FactoryWork.objects.get(pk=self.post('schedules/start').json()['work_id'])
        return work, f'/api/v1/work/{work.pk}'

    def shown(self, run, **query):
        """The mapping's own rows, as the page reads them before its button works: it names the mapping it is about to confirm."""
        query = query or {'confirming': month_books.mapping_review(run)['review_fingerprint']}
        return self.client.get(f'/api/v1/projects/{self.case.pk}/accounting-mappings/{run.pk}', query)

    def draw(self, work):
        """The factory's own steps, up to the next wait for a person; the schedule it drew from the work's current source."""
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        drawn = factory_schedules.schedule(work)
        self.assertIsNotNone(drawn, (work.finding, [(r['account'], r.get('line'), r.get('amount'), r.get('treatment')) for r in self.parent(work).result['rows']],
                                     self.parent(work).result.get('status')))
        return drawn

    def test_an_income_schedule_with_a_confirmation_on_offer_reads_the_same_and_takes_no_locks(self):
        _, api = self.started(self.quiet_books())
        self.client.force_login(self.lead)
        _, schedule_queries = same_read(self, api + '/finance-schedule')
        self.set_check('1')
        self.client.force_login(self.lead)
        station, stations_queries = same_read(self, api + '/schedules-stations')
        self.assertTrue(station['confirm']['can'])
        self.assertLessEqual(stations_queries, 180)   # 443 before, 133 after
        self.assertLessEqual(schedule_queries, 130)   # 257 before, 90 after

    def test_the_month_is_compared_with_the_month_after_counting_accounts_as_nothing(self):
        with patch.object(month_books, 'counted_as_nothing', return_value=set()):
            work, api = self.started(self.year_to_date_books())
        self.assertEqual(self.press(api, self.offered(api)).status_code, 201)
        drawn = self.draw(work)
        self.assertEqual((drawn.result['status'], drawn.result['findings']), ('ready', []))
        self.assertEqual(Decimal(drawn.result['parent_amount']), Decimal('-1000'))
        self.assertEqual(drawn.result['parent_label'], 'Income in October 2026, from QuickBooks')
        # the mapping itself still carries the trial balance's year to date
        sales = next(r for r in self.parent(work).result['rows'] if r['account'] == 'sales')
        self.assertEqual(Decimal(sales['amount']), Decimal('-5000'))

    def test_accounts_are_still_counted_in_one_press_when_the_check_was_saved_after_the_maps_were_confirmed(self):
        with patch.object(month_books, 'counted_as_nothing', return_value=set()):
            work, api = self.started(self.year_to_date_books())
        self.set_check('1')   # saved after the confirmation, so the drafted mapping is no longer current
        old = self.parent(work)
        self.assertFalse(month_books.is_current(old))
        self.client.force_login(self.lead)
        seen = self.shown(old)
        self.assertEqual(seen.status_code, 200, seen.content[:300])
        self.assertEqual([r['account'] for r in seen.json()['rows']], [r['account'] for r in old.result['rows']])
        # Any other reader of a mapping that is no longer current is refused, as before: without naming it, or naming another one.
        for other in ({'after_row': 0}, {'confirming': '0' * 64}):
            self.assertEqual(self.shown(old, **other).status_code, 422, other)
        done = self.press(api, self.offered(api))
        self.assertEqual(done.status_code, 201, done.content[:500])
        self.assertTrue(month_books.is_current(self.parent(work)))
        drawn = self.draw(work)
        self.assertEqual((drawn.result['status'], drawn.result['findings']), ('ready', []))
        self.assertEqual(Decimal(drawn.result['parent_amount']), Decimal('-1000'))

    def test_a_schedule_held_against_the_year_so_far_is_compared_again_by_the_finance_lead(self):
        work, api = self.started(self.year_to_date_books())
        with patch.object(month_books, 'month_activity', return_value=None):
            old = self.draw(work)
        self.assertEqual(old.result['status'], 'held')
        self.assertFalse(can(self.lead, self.case, 'factory.manage'))
        self.client.force_login(self.lead)
        offer = factory_schedules.newer_source(work, self.lead)
        self.assertEqual(offer['label'], 'Compare October 2026 again')
        work.refresh_from_db()
        self.case.refresh_from_db()
        body = {'expected_revision': work.revision, 'case_revision': self.case.revision, 'line': work.definition,
                'reason': 'Compare the month with the month.', 'source': offer['source']}
        before = work.source_head_id
        self.client.force_login(self.member)
        refused = self.client.post(api + '/corrections', body, content_type='application/json')
        self.assertIn(refused.status_code, (403, 404, 422), refused.content[:300])
        self.client.force_login(self.lead)
        done = self.client.post(api + '/corrections', body, content_type='application/json')
        self.assertEqual(done.status_code, 200, done.content[:400])
        work.refresh_from_db()
        self.assertNotEqual(work.source_head_id, before)
        self.assertTrue(Audit.objects.filter(action='factory.schedules_intake', actor=self.lead, data__evidence_id=work.source_head_id).exists())
        drawn = self.draw(work)
        self.assertNotEqual(drawn.pk, old.pk)
        self.assertEqual(drawn.result['status'], 'ready')

    def test_a_team_member_without_the_line_s_actions_may_not_correct_either_line(self):
        work, _ = self.started(self.quiet_books())
        for definition, action in ((factory_schedules.DEFINITION, 'schedules.prepare'), (factory_ppe.DEFINITION, 'ppe.capture')):
            self.assertTrue(factory_schedules.corrector(self.lead, self.case, definition, action))
            self.assertFalse(can(self.member, self.case, action))
            with self.assertRaises(PermissionDenied):
                factory_schedules.corrector(self.member, self.case, definition, action)

    def test_after_the_check_is_saved_one_press_confirms_the_maps_again_and_an_older_page_is_refused(self):
        work, api = self.started(self.quiet_books())
        old = self.parent(work)
        self.set_check('1')
        read = self.client.get(api + '/schedules-stations').json()
        self.assertRegex(read['confirm']['said'], r'^The source-total check was changed on \d+ \w+\. Confirm the maps again\.$')
        self.assertTrue(read['confirm']['can'])
        self.assertEqual(item(self.hub(), 'schedules')['text'], factory_schedules.CHANGED)
        self.assertEqual(self.shown(old).status_code, 200)   # the page asks the person to open the mapping before the button works
        sent = read['confirm']['review']
        # a page showing something else than what would be confirmed is refused
        wrong = self.press(api, dict(sent, review_fingerprint='0' * 64))
        self.assertEqual(wrong.status_code, 409, wrong.content[:300])
        self.assertEqual(self.parent(work).pk, old.pk)
        done = self.press(api, sent)
        self.assertEqual(done.status_code, 201, done.content[:500])
        new = self.parent(work)
        self.assertNotEqual(new.pk, old.pk)
        self.assertTrue(month_books.is_current(new))
        self.assertFalse(month_books.unconfirmed(self.case, new))
        self.assertEqual(new.result['rows'], old.result['rows'])
        self.assertEqual(self.press(api, sent).status_code, 409)

    def test_a_mapping_the_rules_in_force_would_draw_differently_is_not_shown(self):
        work, _ = self.started(self.quiet_books())
        old = self.parent(work)
        version = self.page()['maps']['version']
        rows = self.map_rows(self.draft(PERIOD))
        moved = next(r for r in rows if r['line'] == 'asset')
        moved['line'] = 'liability'
        saved = self.save(rule='maps', version=version, period=PERIOD, rows=rows)
        self.assertEqual(saved.status_code, 201, saved.content[:400])
        self.client.force_login(self.lead)
        refused = self.shown(old)
        self.assertEqual((refused.status_code, refused.json()['code']), (422, 'action_unavailable'))

    def test_a_mapping_is_refused_in_words_when_a_rule_it_was_drawn_with_is_withdrawn(self):
        work, _ = self.started(self.quiet_books())
        old = self.parent(work)
        for component in ('D06.unit_sign_currency_period', 'D06.account_bu_maps'):
            with self.subTest(component), transaction.atomic():
                transition(self.f['actor'], resolve(component, self.case).configuration.pk, 'revoked')
                self.client.force_login(self.lead)
                refused = self.shown(old)
                self.assertEqual((refused.status_code, refused.json()['code']), (422, 'action_unavailable'))
                transaction.set_rollback(True)

    def test_someone_else_who_may_confirm_sees_the_mapping_after_the_person_who_drew_it_left(self):
        work, _ = self.started(self.quiet_books())
        old = self.parent(work)
        self.assertEqual(old.actor, self.lead)
        self.lead.is_active = False
        self.lead.save(update_fields=['is_active'])
        with self.assertRaises(PermissionDenied):
            analysis.ensure_current(FinanceRun.objects.get(pk=old.pk))
        other = self.f['actor']
        self.assertTrue(month_books.can_confirm(other, self.case))
        self.client.force_login(other)
        self.assertEqual(self.shown(old).status_code, 200)
        self.assertEqual(self.shown(old, after_row=0).status_code, 403)   # any other reading of it is refused, as before
        self.client.force_login(self.member)   # may not confirm it
        self.assertIn(self.shown(old).status_code, (403, 404))

    def test_the_monthly_page_confirms_a_draft_made_before_the_check_was_saved(self):
        self.prepared()
        self.confirm()
        self.set_check()
        shown = item(self.hub(), 'schedules')
        self.assertRegex(str(shown['needs']), r'(source-total check was|finance rules for the month were) changed on')
        self.assertEqual(self.confirm().status_code, 200)
        run = month_books.latest_mapping(self.case, PERIOD)
        self.assertTrue(month_books.is_current(run))
        self.assertFalse(month_books.needs_confirming(self.lead, self.case, run))

    def carry_the_maps(self):
        """Finance uses the same account maps for the next month: the rules are then set for that month only."""
        saved = self.save(rule='carry', version=self.page()['maps']['version'], period=LATER)
        self.assertEqual(saved.status_code, 201, saved.content[:400])
        self.client.force_login(self.lead)

    def page_body(self, work):
        """What the Schedules page's confirm button sends for the mapping the work uses."""
        run = self.parent(work)
        self.case.refresh_from_db()
        return {'work_revision': work.revision, 'case_revision': self.case.revision, 'source_head_id': work.source_head_id,
                **month_books.mapping_review(run)}

    def assert_refused_in_words(self, response, words):
        self.assertEqual(response.status_code, 422, response.content[:400])
        said = response.json()['message']
        self.assertIn(words, said)
        self.assertNotIn('REVOKED', said)
        self.assertNotIn('D06', said)

    def test_the_schedules_page_draws_nothing_while_the_maps_are_set_for_another_month(self):
        work, api = self.started(self.quiet_books())
        self.carry_the_maps()
        before = self.recorded()
        self.assert_refused_in_words(self.press(api, self.page_body(work)),
                                     'The account maps are set for November 2026, not October 2026.')
        with self.assertRaisesMessage(ValidationError, 'set for November 2026, not October 2026'):
            factory_schedules.redraw_before_confirming(self.lead, work.pk)
        self.assertEqual(before, self.recorded())
        self.assertIsNone(month_books.latest_mapping(self.case, LATER))

    def test_the_monthly_page_draws_nothing_while_the_maps_are_set_for_another_month(self):
        self.prepared()
        self.carry_the_maps()
        before = self.recorded()
        self.assert_refused_in_words(self.confirm(), 'The account maps are set for November 2026, not October 2026.')
        self.assertEqual(before, self.recorded())
        self.assertIsNone(month_books.latest_mapping(self.case, LATER))

    def test_neither_page_draws_while_a_mapping_rule_is_withdrawn(self):
        work, api = self.started(self.quiet_books())
        sent = self.parent(work)
        for component in ('D06.unit_sign_currency_period', 'D06.account_bu_maps'):
            with self.subTest(component), transaction.atomic():
                transition(self.f['actor'], resolve(component, self.case).configuration.pk, 'revoked')
                self.client.force_login(self.lead)
                before = self.recorded()
                self.assert_refused_in_words(self.press(api, self.page_body(work)), 'Set them in Setup › Finance rules › Management accounts.')
                self.assert_refused_in_words(self.post('schedules/confirm', **month_books.mapping_review(sent)),
                                             'Set them in Setup › Finance rules › Management accounts.')
                self.assertEqual(before, self.recorded())
                transaction.set_rollback(True)

    def test_a_mapping_labelled_with_another_month_than_its_books_is_never_confirmed(self):
        self.prepared()
        run = month_books.latest_mapping(self.case, PERIOD)
        self.carry_the_maps()
        self.case.refresh_from_db()
        # as the monthly page left it before: October's books drawn on the maps carried to November
        wrong = analysis.map_source(self.lead, self.case.pk, run.source_id, [], self.case.revision)
        self.assertEqual(wrong.result['period'], LATER)
        self.case.refresh_from_db()
        before = self.recorded()
        with self.assertRaisesMessage(ValidationError, 'drawn from the books for October 2026, not November 2026'):
            month_books.confirm(self.lead, self.case, LATER, month_books.mapping_review(wrong))
        self.assertEqual(before, self.recorded())

    def test_changed_account_rows_cannot_be_confirmed_on_the_old_schedule(self):
        work, api = self.started(self.quiet_books())
        old = self.parent(work)
        read = self.read(self.quiet_books(sales='-2000.00', bank='2000.00'))
        self.case.refresh_from_db()
        new = month_books.mapping(self.lead, self.case, read)
        self.assertNotEqual(new.pk, old.pk)
        self.client.force_login(self.lead)
        station = self.client.get(api + '/schedules-stations').json()
        self.assertFalse(station['confirm']['can'])
        self.assertEqual(station['confirm']['review']['mapping_id'], old.pk)
        before = self.recorded()
        forged = dict(station['confirm']['review'], **month_books.mapping_review(new))
        self.assertEqual(self.press(api, forged).status_code, 409)
        self.assertEqual(before, self.recorded())
        self.assertEqual(self.parent(work).pk, old.pk)

    def test_legacy_comparison_with_identical_month_amount_is_not_reoffered(self):
        from apps.finance import schedules
        work, _ = self.started(self.year_to_date_books())
        with patch.object(month_books, 'month_activity', return_value=None):
            old = self.draw(work)
        with patch.object(month_books, 'month_activity', return_value={'amount': old.result['parent_amount']}):
            self.assertFalse(schedules.stale_comparison(old))
            self.assertIsNone(factory_schedules.newer_source(work, self.lead))

    def test_repair_adds_only_the_uncovered_schedule_purpose(self):
        from .schedule_helpers import policy
        admin = self.f['actor']
        existing = {'user_id': self.member.pk, 'role': 'Finance', 'purposes': ['inventory']}
        policy(self.f, 'SCHEDULES.review_authority', {'independent_reviewer': True, 'assignments': [existing]})
        shown = self.page(admin)['reviewers']
        missing = [r['key'] for r in shown['rows'] if not r['set']]
        self.assertIn('schedules', missing)
        response = self.save(admin, rule='reviewers', missing=missing, expected_lead_ids=shown['lead_user_ids'])
        self.assertEqual(response.status_code, 201, response.content[:300])
        value = reviewers._rule(self.case, 'schedules')[1]
        self.assertTrue(value['independent_reviewer'])
        self.assertEqual(value['assignments'], [existing, {'user_id': self.lead.pk, 'role': 'Finance', 'purposes': ['income']}])
        self.assertFalse(reviewers.missing(self.case, 'schedules'))

    def test_the_admin_names_the_finance_lead_for_every_review_that_has_no_rule(self):
        admin = self.f['actor']
        first = self.page()['reviewers']
        self.assertFalse(first['can_set'])
        self.assertIn('Ask the Admin', first['note'])
        missing = [r['key'] for r in first['rows'] if not r['set']]
        self.assertTrue(missing)
        self.assertEqual(self.save(self.lead, rule='reviewers', missing=missing, expected_lead_ids=first['lead_user_ids']).status_code, 403)
        shown = self.page(admin)['reviewers']
        self.assertTrue(shown['can_set'])
        self.assertEqual(shown['lead_user_ids'], [self.lead.pk])
        stale = self.save(admin, rule='reviewers', missing=missing, expected_lead_ids=[self.member.pk])
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.page(admin)['reviewers'], shown)
        done = self.save(admin, rule='reviewers', missing=missing, expected_lead_ids=first['lead_user_ids'])
        self.assertEqual(done.status_code, 201, done.content[:600])
        after = done.json()['reviewers']
        self.assertTrue(all(r['set'] for r in after['rows']), after)
        for row in after['rows']:
            # A review read from the decision matrix names whoever holds the Finance role, which this hand-set fixture gives to others.
            if row['key'] in missing and row['key'] not in reviewers.MATRIX_PURPOSES:
                self.assertIn(self.lead.get_full_name() or self.lead.get_username(), row['who'])
        self.assertFalse(reviewers.missing(self.case, 'accounts'))
        self.assertEqual(self.save(admin, rule='reviewers', missing=missing, expected_lead_ids=first['lead_user_ids']).status_code, 409)


del Base   # the line's own tests run in their module, not again here


class ReviewerRaceTests(TransactionTestCase):
    def test_two_confirmations_activate_each_missing_rule_only_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import connections
        from apps.finance import books_rules

        from apps.policy import organisation_rules
        from .helpers import admit_department, setup_case

        admin, case = setup_case()
        admit_department(admin, case, 'finance-lead')
        organisation_rules.register(admin, case, admin)
        shown = reviewers.state(admin, case)
        self.assertTrue(shown['can_set'])
        missing = [row['key'] for row in shown['rows'] if not row['set']]
        body = {'missing': missing, 'expected_lead_ids': shown['lead_user_ids']}
        ready = Barrier(2)

        def confirm():
            try:
                ready.wait(timeout=30)
                books_rules.set_reviewers(admin, case, body)
                return 'saved'
            except books_rules.Stale:
                return 'stale'
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(lambda _: confirm(), range(2)), ['saved', 'stale'])
        self.assertEqual(Audit.objects.filter(case=case, action='policy.finance_reviewers_set').count(), 1)
