"""The Schedules line (22 Dec 2026): the hub opens the line it names and the page draws its stations, every hold is said in plain words with the
place that fixes it, confirming the account mapping also reviews the account maps (Setup saves each version without a review of that version),
and Setup holds the report checks PSL sets (never a default).

Real services, PostgreSQL, the real policy lifecycle and the real hub; QuickBooks is never called (tests/test_finance_month_books.py).
"""
import json
import re

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from apps.core.factory_api.finance_stations import maps_to_confirm
from apps.core.models import Evidence
from apps.finance import accounts_stations, analysis, books_rules, finding_words, month_books
from apps.finance.models import FinanceBudget, FinanceReview, FinanceRun
from apps.policy.services import reference_values, resolve, transition
from apps.policy.operator_drafts import draft_operator_policy
from apps.workflows import factory_schedules, line_stations
from apps.workflows.models import FactoryWork

from . import test_finance_month_books as month_tests
from . import test_intuit_connection as grants
from .test_finance_month_books import LATER, PERIOD, item
from . import test_finance_rules_setup as setup_tests

RAW = re.compile(r'D\d\d\.|#\d+|_|mapping #|\bBU\b')


class FindingWordsTests(SimpleTestCase):
    FINDINGS = ['mapping #2 contains unknowns, unallocated values or source exceptions',
                'Current Finance source acceptance is missing',
                'Current Finance rule review missing: D06.account_bu_maps',
                'Current Finance rule review missing: D07.allocation_pool_rules',
                'Source inventory completeness is not explicitly complete',
                'Configure explicit report source-total requirement and tolerance (source conventions v2)',
                'Required source control total is unknown',
                'Source control-total difference exceeds configured tolerance',
                'Configure the BU/company comparison tolerance',
                'BU/company comparison fails for revenue',
                'something nobody has written words for']

    def test_every_finding_is_a_plain_sentence_with_a_place_that_fixes_it(self):
        for found in self.FINDINGS:
            text, url, where = finding_words.explain(found)
            self.assertFalse(RAW.search(text), (found, text))
            self.assertTrue(text[0].isupper() and text.endswith('.'), text)
            self.assertTrue(url.startswith('/') and where, (found, url, where))

    def test_the_named_examples_point_at_finance_rules(self):
        maps = finding_words.explain('Current Finance rule review missing: D06.account_bu_maps')
        self.assertEqual(maps, ('The review of the account maps isn’t recorded for this month.', '/setup/rules/finance#management-accounts', 'Setup › Finance rules'))
        total = finding_words.explain('Configure explicit report source-total requirement and tolerance (source conventions v2)')
        self.assertIn('PSL hasn’t set the source-total check yet', total[0])
        self.assertEqual(total[1], '/setup/rules/finance#management-accounts')

    def test_only_the_exact_counted_finding_is_removed_before_paging(self):
        unknown = 'Unknown or invalid exact source amount; not zero'
        rows = [dict(account=str(i), origin='import', amount=None, findings=[unknown]) for i in range(65)]
        rows[0]['findings'].append('Unmapped account')
        names = {r['account']: 'Same name' for r in rows}
        held, total = finding_words.accounts(rows, names, counting={str(i) for i in range(31)})
        self.assertEqual((len(held), total), (30, 35))
        self.assertEqual(held[0]['why'], 'Not placed on a report line yet.')
        self.assertIn('amount is not known', held[1]['why'])

    def test_the_same_sentence_is_said_once(self):
        both = finding_words.plain(['mapping #2 contains unknowns, unallocated values or source exceptions',
                                    'allocation #3 contains unknowns, unallocated values or source exceptions', 'formula #4 contains unknowns, unallocated values or source exceptions'])
        self.assertEqual(len(both), 3)   # one for each stage's own words
        self.assertEqual(len(finding_words.plain(['Current Finance source acceptance is missing'] * 2)), 1)


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class SchedulesLineTests(TestCase):
    base = month_tests.MonthBooksTests
    read, url, hub, post = base.read, base.url, base.hub, base.post
    setup = setup_tests.FinanceRulesSetupTests
    review_rules = month_tests.MonthBooksTests.review_rules
    page, save, draft, map_rows, set_maps, api, read_later = setup.page, setup.save, setup.draft, setup.map_rows, setup.set_maps, setup.api, setup.read_later

    def setUp(self):
        self.base.setUp(self)
        f = self.f
        value = {'definition': factory_schedules.DEFINITION, 'max_steps': 40, 'max_tokens': 50000, 'tokens_per_call': 100, 'max_children': 100, 'max_depth': 3,
                 'lease_seconds': 30, 'max_age_seconds': 86400, 'required_evidence_kinds': ['income_detail'], 'information_resolver_id': None,
                 'executor_id': None, 'review_role': None, 'provider': 'synthetic_factory_v1', 'enabled': True}
        policy = draft_operator_policy(f['actor'], self.case.pk, 'OPS.factory_schedules_execution', value, f['e']['policy_decision'].pk, timezone.now() - timedelta(seconds=1))
        transition(f['actor'], policy.pk, 'validated')
        transition(f['actor'], policy.pk, 'active')

    def unset_controls(self):
        """The month's convention as Setup first makes it: the fixture's carries report checks, and PSL's are not set."""
        transition(self.f['actor'], resolve(books_rules.CONVENTION, self.case).configuration.pk, 'revoked')

    def prepared(self, reviewer=True, data=None):
        """The maps set in Setup for the month, the income rules, then Chidi's drafted mapping and income detail from the books."""
        self.unset_controls()
        if reviewer:
            self.review_rules(self.lead)   # as PSL would: the named Finance Lead also holds the Finance role in Who does what
        self.set_maps()
        if data:
            self.read(data)   # the month read again, after the maps were set
        saved = self.save(rule='income', version=self.page()['income']['version'], report_line='revenue')
        self.assertEqual(saved.status_code, 201, saved.content[:400])
        made = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')
        return made['mapping']

    def findings(self, run):
        return analysis.certification_findings(FinanceRun.objects.get(pk=run.pk))

    def confirm(self):
        mapping = item(self.hub(), 'schedules')['needs']['mapping']
        return self.post('schedules/confirm', **{k: mapping[k] for k in ('mapping_id', 'source_version', 'review_fingerprint')})

    def test_the_hub_names_the_line_it_opens_and_the_page_draws_its_stations(self):
        run = self.prepared()
        shown = item(self.hub(), 'schedules')
        self.assertEqual(shown['action']['kind'], 'confirm')
        self.assertEqual([s['label'] for s in shown['needs']['stations']],
                         ['Investigate', 'Prepare the schedule', 'Review the schedule', 'Verify', 'Export (optional)'])
        self.assertEqual(self.confirm().status_code, 200)
        ready = item(self.hub(), 'schedules')
        self.assertEqual((ready['action']['kind'], ready['start']['where']), ('start', 'Opens Schedules, station 1 of 5, Investigate.'))
        started = self.post('schedules/start')
        self.assertEqual(started.status_code, 200, started.content[:400])
        work = FactoryWork.objects.get(pk=started.json()['work_id'])
        self.assertEqual(work.request['kind'], 'income')
        detail = self.client.get(f'/api/v1/work/{work.pk}').json()
        self.assertEqual([p['key'] for p in detail['panels']], ['schedules-stations'])
        self.assertEqual(len(line_stations.stations_of(work, ())), 5)

    def test_the_hub_shows_the_drafted_mapping_to_check_before_it_is_confirmed(self):
        self.prepared()
        need = item(self.hub(), 'schedules')['needs']
        mapping = need['mapping']
        self.assertGreater(mapping['total'], 0)
        self.assertGreaterEqual(mapping['unmapped'], 1)
        travel = next(r for r in mapping['rows'] if r['account'] == 'Account travel')
        self.assertIsNone(travel['line'])
        self.assertEqual(mapping['rows'][0]['account'], 'Account travel')   # unmapped first
        placed = next(r for r in mapping['rows'] if r['account'] == 'Account sales')
        self.assertEqual(placed['line'], 'Revenue')

    def test_confirming_the_mapping_also_reviews_the_account_maps_it_was_drawn_with(self):
        run = self.prepared()
        before = self.findings(run)
        self.assertIn('Current Finance rule review missing: ' + month_books.MAPS, before)
        # the Finance Lead already confirmed the mapping itself (as production did): the rule review is still asked for
        self.confirm()
        again = FinanceRun.objects.filter(kind='mapping', source=run.source).order_by('-pk').first()
        self.assertNotIn('Current Finance rule review missing: ' + month_books.MAPS, self.findings(again))
        self.assertFalse(month_books.needs_confirming(self.lead, self.case, again))

    def test_a_person_who_may_not_review_the_maps_is_not_asked_and_nothing_is_recorded(self):
        run = self.prepared(reviewer=False)
        for who in (self.member, self.lead):   # the Finance Lead holds no Finance role here: the authority check refuses, so nothing is asked
            self.assertEqual(month_books.rules_pending(who, self.case, run), [])
        self.assertEqual(self.confirm().status_code, 200)   # the source is still confirmed
        again = FinanceRun.objects.filter(kind='mapping', source=run.source).order_by('-pk').first()
        self.assertFalse(month_books.unconfirmed(self.case, again))
        self.assertIn('Current Finance rule review missing: ' + month_books.MAPS, self.findings(again))

    def test_the_page_says_each_hold_in_plain_words_with_its_fix(self):
        self.prepared()
        self.confirm()
        started = self.post('schedules/start')
        work = FactoryWork.objects.get(pk=started.json()['work_id'])
        read = self.client.get(f'/api/v1/work/{work.pk}/schedules-stations').json()
        self.assertEqual(read['kind'], 'income')
        shown = read['fixes']
        self.assertTrue(any('source-total check' in x['text'] for x in shown), shown)
        for fix in shown:
            self.assertFalse(RAW.search(fix['text']), fix)
            self.assertTrue(fix['url'].startswith('/') and fix['where'])
        page = self.client.get(f'/api/v1/work/{work.pk}/finance-schedule').json()
        self.assertFalse(RAW.search(page['finding']), page['finding'])

    def started_unreviewed(self):
        """The maps were saved and the source confirmed, but no one yet reviewed the account maps (as on production): the work exists and is held."""
        self.prepared(reviewer=False)
        self.confirm()
        work = FactoryWork.objects.get(pk=self.post('schedules/start').json()['work_id'])
        return work, f'/api/v1/work/{work.pk}'

    def test_the_account_maps_hold_has_a_button_that_confirms_them_and_the_station_reads_again(self):
        work, api = self.started_unreviewed()
        read = self.client.get(api + '/schedules-stations').json()
        self.assertEqual(read['confirm']['label'], 'Confirm the account maps for October 2026')
        self.assertFalse(read['confirm']['can'])   # no reviewer is named yet: said in words, no button
        self.assertTrue(read['confirm']['why'])
        refused = self.client.post(api + '/schedule-maps/confirmation', read['confirm']['review'], content_type='application/json')
        self.assertEqual(refused.status_code, 422, refused.content[:300])
        self.assertIn('You may not record the review of the account maps', refused.content.decode())
        self.review_rules(self.lead)   # now the Finance Lead is the named reviewer
        read = self.client.get(api + '/schedules-stations').json()
        self.assertTrue(read['confirm']['can'])
        self.assertFalse(any('account maps' in f['text'] for f in read['fixes']), read['fixes'])   # the button replaces that line
        done = self.client.post(api + '/schedule-maps/confirmation', read['confirm']['review'], content_type='application/json')
        self.assertEqual(done.status_code, 201, done.content[:400])
        work.refresh_from_db()
        run = FinanceRun.objects.get(pk=json.loads(work.source_head.body)['parent_id'])
        self.assertFalse(month_books.maps_unreviewed(self.case))
        self.assertNotIn('Current Finance rule review missing: ' + month_books.MAPS, self.findings(run))
        self.assertIsNone(self.client.get(api + '/schedules-stations').json()['confirm'])
        again = self.client.post(api + '/schedule-maps/confirmation', read['confirm']['review'], content_type='application/json')
        self.assertEqual(again.status_code, 409)

    def test_schedule_confirmation_pins_the_rendered_mapping(self):
        work, api = self.started_unreviewed()
        self.review_rules(self.lead)
        review = self.client.get(api + '/schedules-stations').json()['confirm']['review']
        url = api + '/schedule-maps/confirmation'
        self.assertEqual(self.client.post(url, {}, content_type='application/json').status_code, 422)
        for key, value in review.items():
            with self.subTest(key=key):
                stale = dict(review, **{key: '0' * 64 if isinstance(value, str) else value + 1})
                self.assertEqual(self.client.post(url, stale, content_type='application/json').status_code, 409)
        self.assertTrue(month_books.maps_unreviewed(self.case))

    def test_station_offers_the_changed_confirmed_successor(self):
        work, api = self.started_unreviewed()
        self.review_rules(self.lead)
        data = month_tests.books(changed=True)
        data['accounts'][2]['closing'] = '510.00'
        data['accounts'][3]['closing'] = '290.00'
        self.read(data)
        made = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')['mapping']
        latest = month_books.confirm(self.lead, self.case, PERIOD, month_books.mapping_review(made))
        prior = json.loads(work.source_head.body)['parent_id']
        self.assertNotEqual(prior, latest.pk)
        correction = factory_schedules.newer_source(work, self.lead)
        self.assertEqual(correction['source']['parent_id'], latest.pk)
        self.assertEqual(self.client.get(api + '/schedules-stations').json()['correction']['source'], correction['source'])

    def test_replaced_schedule_source_rejects_an_old_confirmation_before_review(self):
        work, api = self.started_unreviewed()
        self.review_rules(self.lead)
        review = self.client.get(api + '/schedules-stations').json()['confirm']['review']
        work.refresh_from_db()
        data = json.loads(work.source_head.body)
        original = FinanceRun.objects.get(pk=review['mapping_id'])
        replacement = month_books.confirm(self.lead, work.case, original.result['period'], month_books.mapping_review(original))
        self.assertNotEqual(original.pk, replacement.pk)
        data['parent_id'] = replacement.pk
        successor = factory_schedules.capture(work.actor, work.case, data, 'factory.schedules_source')
        work.source_head = successor
        work.revision += 1
        work.save(update_fields=['source_head', 'revision'])
        result = self.client.post(api + '/schedule-maps/confirmation', review, content_type='application/json')
        self.assertEqual(result.status_code, 409)
        work.refresh_from_db()
        self.assertEqual(work.source_head_id, successor.pk)

    def test_the_page_names_the_accounts_that_are_not_placed_and_each_row_in_words(self):
        work, api = self.started_unreviewed()
        read = self.client.get(api + '/schedules-stations').json()
        travel = next(a for a in read['accounts'] if a['account'].lower().startswith('travel') or 'travel' in a['account'].lower())
        self.assertEqual(travel['why'], 'Not placed on a report line yet.')
        self.assertEqual(travel['url'], '/setup/rules/finance#management-accounts')
        self.assertGreaterEqual(read['accounts_total'], len(read['accounts']))
        self.assertEqual((read['no_postings'], read['no_postings_total']), ([], 0))
        self.assertEqual(read['header']['entity'], 'From QuickBooks')
        for row in read['schedules']:
            self.assertNotIn('Treated as', row['purpose'])
            self.assertIn('A breakdown row.', row['purpose'])
            self.assertRegex(row['purpose'], r'\d')
            self.assertNotRegex(row['purpose'], r'\d\.\d\d\d* [A-Z]{3}\b')
            self.assertRegex(row['purpose'], r'· [−₦$£€]|· [A-Z]{3} \d')

    def quiet_books(self, **closings):
        """The complete month with one placed cost account that had nothing posted."""
        data = setup_tests.chart()
        for row in data['accounts']:
            if row['type'] in month_books.PROFIT_TYPES:
                row['monthly'] = [None] * 9 + ['1.00']
            if row['number'] == 'cogs-staff':
                row.update(closing=None, monthly=[])
            row['closing'] = closings.get(row['number'], row['closing'])
        data['counts'] = dict(data['counts'], profit=5, accounts=len(data['accounts']))
        return data

    def held_from_before_the_rule(self):
        """A schedule whose mapping was drafted and confirmed before accounts with no postings counted as 0."""
        with patch.object(month_books, 'counted_as_nothing', return_value=set()):
            self.prepared(data=self.quiet_books())
            self.confirm()
            work = FactoryWork.objects.get(pk=self.post('schedules/start').json()['work_id'])
        return work, f'/api/v1/work/{work.pk}'

    def parent(self, work):
        work.refresh_from_db()
        return FinanceRun.objects.get(pk=json.loads(work.source_head.body)['parent_id'])

    def recorded(self):
        return (FinanceRun.objects.count(), Evidence.objects.count(), FinanceReview.objects.count())

    def offered(self, api):
        """What the page sends when its button is pressed."""
        confirm = self.client.get(api + '/schedules-stations').json()['confirm']
        return dict(confirm['review'], fingerprint=confirm['fingerprint'])

    def press(self, api, body):
        return self.client.post(api + '/schedule-maps/confirmation', body, content_type='application/json')

    def test_an_older_mapping_offers_to_count_the_named_accounts_and_one_press_does_it(self):
        work, api = self.held_from_before_the_rule()
        old = self.parent(work)
        read = self.client.get(api + '/schedules-stations').json()
        self.assertEqual(read['no_postings'], [])
        self.assertEqual(read['no_postings_words'], 'No postings in QuickBooks this month')
        self.assertEqual(read['confirm']['label'], 'Count this account as ₦0 and confirm the mapping')
        self.assertEqual((read['confirm']['accounts'], read['confirm']['can']), (['Contract staff on delivery'], True))
        sent = self.offered(api)
        done = self.press(api, sent)
        self.assertEqual(done.status_code, 201, done.content[:500])
        new = self.parent(work)
        self.assertNotEqual(new.pk, old.pk)
        row = next(r for r in new.result['rows'] if r['account'] == 'cogs-staff')
        self.assertEqual(Decimal(row['amount']), 0)
        self.assertFalse(month_books.unconfirmed(self.case, new))
        self.assertTrue(FinanceRun.objects.filter(pk=old.pk).exists())
        after = self.client.get(api + '/schedules-stations').json()
        self.assertEqual(after['no_postings'], [{'account': 'Contract staff on delivery', 'basis': 'no_postings'}])
        self.assertFalse(any('amount is not known' in a['why'] for a in after['accounts'] if a['account'] == 'Contract staff on delivery'))
        self.assertIsNone(after['confirm'])
        # pressing again changes nothing
        before = self.recorded()
        self.assertEqual(self.press(api, sent).status_code, 409)
        self.assertEqual(self.recorded(), before)

    def test_without_a_current_read_nothing_is_offered_and_a_press_records_nothing(self):
        work, api = self.held_from_before_the_rule()
        parent = self.parent(work)
        sent = self.offered(api)
        before = self.recorded()
        with patch('apps.finance.report_ledger.conn.ready', return_value=False):   # QuickBooks is not connected
            page = self.client.get(api + '/schedules-stations')
            self.assertEqual(page.status_code, 200, page.content[:300])
            self.assertIsNone(page.json()['confirm'])
            refused = self.press(api, sent)
        self.assertEqual(refused.status_code, 422, refused.content[:300])
        self.assertIn('nothing was counted', refused.content.decode())
        self.assertEqual(self.recorded(), before)
        self.assertEqual(self.parent(work).pk, parent.pk)

    def test_without_authority_there_is_no_button_and_a_press_records_nothing(self):
        work, api = self.held_from_before_the_rule()
        parent = self.parent(work)
        sent = self.offered(api)
        offer = maps_to_confirm(self.member, self.case, parent, {'period': PERIOD}, {})
        self.assertFalse(offer['can'])
        self.assertIn('Ask the Finance Lead', offer['why'])
        before = self.recorded()
        with self.assertRaises((PermissionDenied, ValidationError)):
            factory_schedules.confirm_maps(self.member, work.pk, **sent)
        with patch.object(month_books, 'can_count', return_value=False):
            self.client.force_login(self.lead)
            refused = self.press(api, sent)
        self.assertEqual(refused.status_code, 422, refused.content[:300])
        self.assertEqual(self.recorded(), before)
        self.assertEqual(self.parent(work).pk, parent.pk)

    def test_a_drawing_that_would_change_anything_else_is_refused_and_nothing_is_recorded(self):
        work, api = self.held_from_before_the_rule()
        parent = self.parent(work)
        self.read(self.quiet_books(direct_cost='250.00'))
        month_books.prepare(self.lead, self.case, PERIOD, 'schedules')
        sent = self.offered(api)
        before = self.recorded()
        refused = self.press(api, sent)
        self.assertEqual(refused.status_code, 422, refused.content[:300])
        self.assertIn('nothing was changed', refused.content.decode())
        self.assertEqual(self.recorded(), before)
        self.assertEqual(self.parent(work).pk, parent.pk)

    def test_several_holds_are_counted_in_the_banner_never_joined_by_semicolons(self):
        work, api = self.started_unreviewed()
        detail = self.client.get(api + '/finance-schedule').json()
        self.assertRegex(detail['finding'], r'^Held for \d+ reasons?, listed below\.$')
        self.assertNotIn(';', detail['finding'])

    def test_the_monthly_card_says_how_many_reasons_hold_it_and_nothing_else_when_it_only_waits(self):
        work, api = self.started_unreviewed()
        found = self.client.get(api + '/finance-schedule').json()['finding']
        FactoryWork.objects.filter(pk=work.pk).update(status='waiting', finding=found)   # as the worker records it
        count = re.search(r'\d+', found)[0]
        card = item(self.hub(), 'schedules')
        self.assertEqual((card['state'], card['state_label']), ('attention', 'Needs attention'))
        self.assertRegex(card['text'], rf'^Held for {count} reasons?\. Open it to see what each one needs\.$')
        self.assertEqual(card['action']['url'], f'/work/{work.pk}')
        FactoryWork.objects.filter(pk=work.pk).update(finding='Waiting for its next step.')
        self.assertNotIn('Held for', item(self.hub(), 'schedules')['text'])

    def test_setup_holds_the_report_checks_and_never_sets_them_itself(self):
        self.unset_controls()
        self.set_maps()
        first = self.page()['maps']['controls']
        self.assertEqual((first['require_source_total'], first['tolerance'], first['bu_tolerance']), (None, None, None))
        convention = reference_values(resolve(books_rules.CONVENTION, self.case).configuration)[0]
        self.assertNotIn('report_controls', convention)
        bad = self.save(rule='controls', version=first['version'], require_source_total=True, tolerance='-1')
        self.assertEqual(bad.status_code, 422, bad.content[:400])
        self.assertIn('allowed difference', bad.content.decode())
        bad = self.save(rule='controls', version=first['version'], require_source_total=True, tolerance='0.5', bu_tolerance='lots')
        self.assertEqual(bad.status_code, 422, bad.content[:400])
        saved = self.save(rule='controls', version=first['version'], require_source_total=True, tolerance='0.50', bu_tolerance=None)
        self.assertEqual(saved.status_code, 201, saved.content[:400])
        controls = saved.json()['maps']['controls']
        self.assertEqual((controls['require_source_total'], controls['tolerance'], controls['bu_tolerance']), (True, '0.50', None))
        self.assertGreater(controls['version'], first['version'])
        made = reference_values(resolve(books_rules.CONVENTION, self.case).configuration)[0]
        self.assertEqual((made['report_controls'], made['period'], made['currency']), ({'require_source_total': True, 'tolerance': '0.50'}, PERIOD, 'NGN'))
        # a version that changed while editing is refused, and the controls carry to the next month with the maps
        stale = self.save(rule='controls', version=first['version'], require_source_total=False, tolerance='0')
        self.assertEqual(stale.status_code, 409)
        self.read_later()
        self.save(rule='carry', version=self.page()['maps']['version'], period=LATER)
        carried = reference_values(resolve(books_rules.CONVENTION, self.case).configuration)[0]
        self.assertEqual((carried['period'], carried['report_controls']['tolerance']), (LATER, '0.50'))

    def test_only_the_finance_lead_sets_the_report_checks(self):
        self.unset_controls()
        self.set_maps()
        version = self.page()['maps']['controls']['version']
        refused = self.save(self.member, rule='controls', version=version, require_source_total=True, tolerance='1')
        self.assertIn(refused.status_code, (403, 404))
        self.assertIsNone(self.page()['maps']['controls']['require_source_total'])



class IncomeAmountWords(SimpleTestCase):
    def test_amounts_read_like_the_rest_of_finance(self):
        from apps.core.factory_api.finance_stations import income_amount

        self.assertEqual(income_amount('-945157.00', 'NGN'), '−₦945,157')
        self.assertEqual(income_amount('1200.50', 'NGN'), '₦1,200.50')
        self.assertEqual(income_amount('1200.00', 'USD'), '$1,200')
        self.assertEqual(income_amount('1200', 'CHF'), 'CHF 1,200')
        self.assertEqual(income_amount(None, 'NGN'), 'Amount not available')
        self.assertEqual(income_amount('abc', 'NGN'), 'Amount not available')

@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class YearSoFarTests(TestCase):
    """23 Dec 2026: a trial balance gives income and costs for the year so far. Income of 5,000 for the year, 1,000 of it in October; the
    same for a cost."""
    base, line = SchedulesLineTests.base, SchedulesLineTests
    read, url, hub, post, review_rules = line.read, line.url, line.hub, line.post, line.review_rules
    page, save, draft, map_rows, set_maps, api, read_later = line.page, line.save, line.draft, line.map_rows, line.set_maps, line.api, line.read_later
    setUp, unset_controls, prepared = line.setUp, line.unset_controls, line.prepared

    def year_books(self):
        data = setup_tests.chart()
        for row in data['accounts']:
            if row['type'] in month_books.PROFIT_TYPES:
                year = {'1': -5000, '7': 5000}.get(row['id'], 0)
                row.update(closing=f'{year}.00', monthly=[f'{year * 4 / 45:.2f}'] * 9 + [f'{year / 5:.2f}'])
        return data

    def test_the_budget_compares_the_month_with_the_month_and_leaves_the_stored_amounts(self):
        run = FinanceRun.objects.get(pk=self.prepared(data=self.year_books()).pk)
        by_account = {a['id']: month_books.account_key(a) for a in self.year_books()['accounts']}
        line = {r['account']: r['report_line'] for r in run.result['rows']}
        income, cost = line[by_account['1']], line[by_account['7']]
        notes = accounts_stations.notes_of(run)[0]
        totals = {n['name']: Decimal(n['total']) for n in notes if n['total'] is not None}
        self.assertEqual(totals[income], -5000)   # the notes and the stored mapping are the trial balance: the year so far
        by_name = {n['name']: n for n in notes}
        self.assertEqual((Decimal(by_name[income]['month']), Decimal(by_name[cost]['month'])), (-1000, 1000))
        self.assertEqual(totals[cost], 5000)
        self.assertNotIn('month', by_name['asset'])   # a balance sheet line is its closing balance, with no month beside it
        read = month_books.read_of(run)
        budget = FinanceBudget(pk=0, reference='B', number=1, findings=[], rows=[dict(scope='company', period=PERIOD, metric=income, amount='-900')])
        with patch.object(accounts_stations.FinanceBudget.objects, 'filter') as found:
            found.return_value.first.return_value = budget
            compared = accounts_stations.budget_of(SimpleNamespace(data={'budget': 0}), notes, read.period)['rows']
        self.assertEqual((Decimal(compared[0]['actual']), Decimal(compared[0]['difference'])), (-1000, -100))
        self.assertEqual(run.result, FinanceRun.objects.get(pk=run.pk).result)
