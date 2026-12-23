"""Schedules can be finished (P51, P52, P61) and Finance's reviewers are set on screen (P54). Real services, PostgreSQL and the real
policy lifecycle; the month's QuickBooks read is stored as the report preparation stores it. Made-up figures only."""
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings

from apps.core.models import Audit
from apps.finance import month_books, reviewers
from apps.finance.models import FinanceRun
from apps.identity.services import can
from apps.workflows import factory, factory_ppe, factory_schedules
from apps.workflows.models import FactoryWork

from . import test_finance_schedules_holds as holds
from . import test_intuit_connection as grants
from .test_finance_month_books import PERIOD, item
from .test_finance_rules_setup import chart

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

    def draw(self, work):
        """The factory's own steps, up to the next wait for a person; the schedule it drew from the work's current source."""
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        drawn = factory_schedules.schedule(work)
        self.assertIsNotNone(drawn, (work.finding, [(r['account'], r.get('line'), r.get('amount'), r.get('treatment')) for r in self.parent(work).result['rows']],
                                     self.parent(work).result.get('status')))
        return drawn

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

    def test_the_admin_names_the_finance_lead_for_every_review_that_has_no_rule(self):
        admin = self.f['actor']
        first = self.page()['reviewers']
        self.assertFalse(first['can_set'])
        self.assertIn('Ask the Admin', first['note'])
        missing = [r['key'] for r in first['rows'] if not r['set']]
        self.assertTrue(missing)
        self.assertEqual(self.save(self.lead, rule='reviewers', missing=missing).status_code, 403)
        shown = self.page(admin)['reviewers']
        self.assertTrue(shown['can_set'])
        done = self.save(admin, rule='reviewers', missing=missing)
        self.assertEqual(done.status_code, 201, done.content[:600])
        after = done.json()['reviewers']
        self.assertTrue(all(r['set'] for r in after['rows']), after)
        for row in after['rows']:
            if row['key'] in missing:
                self.assertIn(self.lead.get_full_name() or self.lead.get_username(), row['who'])
        self.assertFalse(reviewers.missing(self.case, 'accounts'))
        self.assertEqual(self.save(admin, rule='reviewers', missing=missing).status_code, 409)


del Base   # the line's own tests run in their module, not again here
