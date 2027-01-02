"""The Finance lines start from Chidi's records of the month's QuickBooks read and from ordinary register files (18 Dec 2026).

Real services and PostgreSQL, the real organisation grant and the real line starts. QuickBooks is never called: the month's read is stored
as the report preparation stores it (and, once, through `report_ledger.obtain` with the QuickBooks reply replaced). The model that reads a
register file is replaced by its reply; the file's text is really extracted.
"""
import io
import json
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from adapters import quickbooks_reports as qb
from adapters.ledger import SuppliedQuickBooksReadAdapter
from apps.core.evidence_access import restricted
from apps.core.models import Audit, Case, Evidence
from apps.core.read_observation import observation_scope
from apps.finance import generation, intuit_connection as oauth, ledger, month_books, month_hub, ppe, preparation, report_ledger, reports
from apps.finance.models import (FinanceRun, FinancialImport, FinanceMonthWork, LedgerCheck, LedgerDecision, LedgerStationRecord,
                                 ScheduleWork)
from apps.finance.month_finished import differences, same
from apps.finance.report_models import ReportEdition, ReportInput, ReportLedgerReading, ReportPreparation
from apps.identity.factory_access import finance_lead_membership
from apps.identity.services import subject_actions
from apps.policy import organisation_rules
from apps.policy.ledger_drafts import draft_ledger_policy
from apps.policy.ledger_validators import AUTH, RULES
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_ledger, factory_ppe, factory_schedules, factory_views
from apps.workflows import factory_ledger_observation_proof as ledger_proof
from apps.workflows.models import FactoryWork

from . import test_intuit_connection as grants
from .helpers import admit_department, grant_fixture_actions, rev
from .ppe_helpers import fixture as ppe_fixture, review as ppe_review
from .read_memo_helpers import refused_once_removed, same_read
from .test_finance_asset_books import asset_accounts
from .test_finance_month_forecast import MonthForecastBase
from .test_ledger_stations import xlsx

PERIOD = '2026-10'
LATER = '2026-11'
TODAY = timezone.localdate()


def account(key, number, kind, closing, opening=None):
    return dict(id=key, name=f'Account {number}', number=number, unique=True, type=kind, opening=opening, closing=closing,
                monthly=[], journal=None)


def sale(ref, day, amount):
    return dict(ref=ref * 32, date=day, account='1', journal='JE-' + ref, line='1', amount=amount)


def books(*, sales=True, complete=True, changed=False):
    """A month's company read as apps/finance/report_ledger stores it. The bank account has no closing balance in the read."""
    data = dict(period=PERIOD, lane='company', start='2026-10-01', through='2026-10-31', complete=complete, issues={},
                counts=dict(trial=4, accounts=5, JournalEntry=3 + changed), accounts=[
                    account('1', 'sales', 'Income', '-1000.00'), account('2', 'direct_cost', 'Cost of Goods Sold', '200.00'),
                    account('3', 'asset', 'Fixed Asset', '500.00'), account('4', 'travel', 'Expense', '300.00'),
                    account('5', 'bank', 'Bank', None, '100.00')])
    if sales:
        data['sales'] = [sale('a', '2026-10-05', '600.00'), sale('b', '2026-10-20', '400.00'), sale('c', '2026-09-10', '50.00')]
    return data


def day(at):
    at = timezone.localtime(at)
    return f'{at.day} {at:%b %Y}'


def item(hub, key):
    return next(row for row in hub['inputs'] + hub['reports'] if row['key'] == key)


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class MonthBooksTests(TestCase):
    def setUp(self):
        self.f = f = ppe_fixture()
        self.case = f['case']
        self.lead, self.member = admit_department(f['actor'], self.case, 'finance-lead', member=True)
        self.enterContext(patch.dict('os.environ', dict(grants.CFG, PSL_QBO_TENANT=self.case.tenant)))
        organisation_rules.register(f['actor'], self.case, f['actor'])
        oauth.IntuitConnection.objects.create(home=self.case, status='connected', configuration=oauth.fingerprint(oauth.options()),
                                              refresh_until=timezone.now() + timedelta(days=2))
        self.tag = report_ledger.grant(self.lead, self.case)[2]
        for definition, component, kinds in ((factory_ppe.DEFINITION, 'OPS.factory_ppe_execution', ['ppe_register']),
                                             (factory_ledger.DEFINITION, 'OPS.factory_ledger_execution', [factory_ledger.KIND])):
            value = {'definition': definition, 'max_steps': 40, 'max_tokens': 50000, 'tokens_per_call': 100, 'max_children': 100, 'max_depth': 3,
                     'lease_seconds': 30, 'max_age_seconds': 86400, 'required_evidence_kinds': kinds, 'information_resolver_id': None,
                     'executor_id': None, 'review_role': None, 'provider': 'synthetic_factory_v1', 'enabled': True}
            policy = draft_operator_policy(f['actor'], self.case.pk, component, value, f['e']['policy_decision'].pk, timezone.now() - timedelta(seconds=1))
            transition(f['actor'], policy.pk, 'validated')
            transition(f['actor'], policy.pk, 'active')

    # --- helpers --------------------------------------------------------------------------------------------------------------------------

    def read(self, data=None):
        data = data or books()
        return ReportLedgerReading.objects.create(case=self.case, actor=self.lead, period=PERIOD, lane='company', grant=self.tag, payload=data,
                                                  fingerprint=report_ledger.fingerprint(self.case, PERIOD, 'company', self.tag, data))

    def ledger_rules(self, max_age_seconds=3600):
        f = self.f
        rules = {'entity': 'synthetic-company', 'realm': grants.CFG['PSL_QBO_REALM_ID'], 'provider': 'quickbooks', 'mode': 'supplied_read_only',
                 'max_age_seconds': max_age_seconds, 'evidence_kind': 'quickbooks_verification', 'treatment_evidence_ids': [f['e']['policy_decision'].pk],
                 'incumbent_user_references': ['psl-finance-qbo']}
        p = draft_ledger_policy(f['actor'], self.case.pk, RULES, rules, f['e']['policy_decision'].pk, timezone.now() - timedelta(seconds=1))
        transition(f['actor'], p.pk, 'validated')
        transition(f['actor'], p.pk, 'active')

    def url(self, period=PERIOD):
        return f'/api/v1/finance/reports/{self.case.pk}/month/{period}'

    def hub(self, user=None, period=PERIOD):
        self.client.force_login(user or self.lead)
        response = self.client.get(self.url(period))
        self.assertEqual(response.status_code, 200, response.content[:400])
        return response.json()['hub']

    def post(self, tail, user=None, period=PERIOD, **body):
        self.client.force_login(user or self.lead)
        return self.client.post(f'{self.url(period)}/hub/{tail}', body, content_type='application/json')

    def chidi(self, kind):
        return list(Evidence.objects.filter(case=self.case, kind=kind, source__startswith=month_books.ORIGIN).order_by('pk'))

    # --- the ledger ---------------------------------------------------------------------------------------------------------------------

    def test_a_stored_read_offers_the_ledger_and_schedules_from_the_books_without_writing(self):
        self.ledger_rules()
        self.read()
        before = Evidence.objects.count()
        hub = self.hub()
        ledger_item, schedules = item(hub, 'ledger'), item(hub, 'schedules')
        self.assertEqual((ledger_item['action']['kind'], ledger_item['action']['label']), ('start', 'Check the ledger'))
        self.assertIn('Chidi read the books from QuickBooks', ledger_item['text'])
        self.assertIsNone(ledger_item['needs'])
        self.assertEqual((schedules['action']['kind'], schedules['action']['label']), ('prepare', 'Draft the mapping'))
        self.assertEqual(Evidence.objects.count(), before)   # opening the page writes nothing

    def test_a_month_nobody_has_read_says_to_read_the_books_and_asks_for_nothing_else(self):
        """2 Jan 2027: the page's own "Read the books" comes first; no missing record is named and no button leads away from it."""
        self.ledger_rules()
        hub = self.hub()
        self.assertEqual((hub['books']['state'], hub['books']['can_read'], hub['headline']), ('none', True, None))
        for key in ('ledger', 'schedules'):
            shown = item(hub, key)
            self.assertEqual((shown['state'], shown['action'], shown['needs']), ('not_started', None, None), key)
            self.assertEqual(shown['text'], 'Read the books for October 2026 first. Chidi prepares this from them.')
        refused = self.post('ledger/start')   # nothing starts without a read, and the answer says so plainly
        self.assertEqual(refused.status_code, 422, refused.content[:300])
        self.assertIn('Chidi has no reading of the books for October 2026 yet.', refused.content.decode())
        self.assertFalse(FactoryWork.objects.filter(definition='finance-ledger/v1').exists())

    def test_a_read_too_old_to_use_asks_for_a_new_one(self):
        self.ledger_rules()
        self.read()
        ReportLedgerReading.objects.update(created_at=timezone.now() - timedelta(days=400))
        hub = self.hub()
        self.assertTrue(hub['books']['can_read'])
        for key in ('ledger', 'schedules'):
            shown = item(hub, key)
            self.assertEqual((shown['action'], shown['needs'], shown['text']),
                             (None, None, 'Chidi needs a new read of the books for October 2026. Read them again first.'), key)

    def test_starting_the_ledger_makes_chidis_reading_and_runs_to_its_first_station(self):
        self.ledger_rules()
        self.read()
        started = self.post('ledger/start')
        self.assertEqual(started.status_code, 200, started.content[:400])
        work = FactoryWork.objects.get(pk=started.json()['work_id'])
        self.assertEqual(work.definition, 'finance-ledger/v1')
        source, = self.chidi('ledger_source')
        body = SuppliedQuickBooksReadAdapter().source(source, ledger.SOURCE)   # the ledger line's own validator
        self.assertEqual((body['accounting_period'], body['transaction_date'], body['realm']), (PERIOD, '2026-10-31', '123'))
        self.assertEqual((body['outcome'], body['target_reference'], body['incumbent_user_reference']), ('reported_posted', None, 'psl-finance-qbo'))
        copy = Evidence.objects.get(pk=body['posting_evidence_id'])
        self.assertEqual(copy.kind, month_books.READ_KIND)
        self.assertTrue(restricted(copy))   # the balances stay with Finance
        self.assertEqual(json.loads(copy.body)['reading_id'], ReportLedgerReading.objects.get().pk)
        self.assertTrue(source.source.startswith(month_books.ORIGIN))
        factory.run_until_wait(work.pk)
        lineage = factory_ledger.lineage(work)
        self.assertIsNotNone(lineage, FactoryWork.objects.get(pk=work.pk).finding)
        self.assertEqual((lineage.evidence_id, lineage.payload), (source.pk, body))
        shown = item(self.hub(), 'ledger')
        self.assertEqual((shown['work_id'], shown['station']['name']), (work.pk, 'Check a transaction'))
        self.assertEqual(FinanceMonthWork.objects.get(input='ledger').work_id, work.pk)

    # --- station 1 confirms Chidi's reading of the month (19 Dec 2026) -----------------------------------------------------------------

    def month_line(self, data=None):
        """Chidi's month reading started as the ledger line, and the line run to its first station."""
        self.ledger_rules()
        self.read(data)
        work = FactoryWork.objects.get(pk=self.post('ledger/start').json()['work_id'])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.person = self.confirmer()
        return work

    def review_rules(self, *also):
        """The Finance reviewers the ledger review authority names: the fixture's reviewer, and anyone else the test names."""
        f = self.f
        value = {'independent_reviewer': True, 'user_ids': [f['reviewer'].pk, *(user.pk for user in also)]}
        leads = [user for user in also if finance_lead_membership(user, self.case)]
        if leads:
            # As PSL would: a named Finance Lead also holds the Finance role in Who does what (D05), which every decision checks.
            from apps.policy.services import active_component, register_reference
            from .helpers import activate
            proof = f['e']['policy_decision']
            refs = [register_reference(f['actor'], self.case.pk, f'month-books-review:{user.pk}', 'schema:psl/role-assignment/v1',
                                       {'role': 'Finance', 'user_id': user.pk}, proof.pk).ref for user in leads]
            previous = active_component('D05.role_principal_assignments', self.case)
            activate(f['actor'], self.case, 'D05.role_principal_assignments', [*previous.envelope['value'], *refs], proof)
        p = draft_ledger_policy(f['actor'], self.case.pk, AUTH, value, f['e']['policy_decision'].pk, timezone.now() - timedelta(seconds=1))
        transition(f['actor'], p.pk, 'validated')
        transition(f['actor'], p.pk, 'active')

    def confirmer(self):
        """A Finance person granted ledger.verify (the Finance Lead role carries none of its own)."""
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.create_user('month-confirmer')
        grant_fixture_actions(self.case, user)
        return user

    def detail(self, work, user=None):
        self.client.force_login(user or self.person)
        response = self.client.get(f'/api/v1/work/{work.pk}/incumbent-reference')
        self.assertEqual(response.status_code, 200, response.content[:400])
        return response.json()

    def command(self, work, body, user=None):
        page = self.detail(work, user)
        payload = {'expected_revision': page['expected_revision'], 'case_revision': page['case_revision'], **body}
        return self.client.post(f'/api/v1/work/{work.pk}/incumbent-reference', payload, content_type='application/json')

    def test_station_one_shows_what_chidi_read_and_needs_no_lookup_or_proof(self):
        work = self.month_line()
        page = self.detail(work)
        reading = page['month_reading']
        self.assertEqual((reading['company'], reading['month'], reading['accounts'], reading['entries'], reading['through'], reading['complete']),
                         (self.case.title, 'October 2026', 4, 3, '2026-10-31', True))
        self.assertEqual(reading['checked_at'], json.loads(Evidence.objects.get(kind=month_books.READ_KIND).body)['checked_at'])
        self.assertFalse(page['proof_required'])
        self.assertIsNone(page['amount'])
        self.assertTrue(page['can_observe'])
        self.assertNotIn('Await exact', page['finding'])
        self.assertEqual(page['finding'], 'Waiting for a Finance person to confirm Chidi’s reading of the October 2026 books.')

    def test_confirming_the_month_records_chidis_reading_as_the_observation_through_the_native_check(self):
        self.review_rules()
        work = self.month_line()
        done = self.command(work, {'action': 'confirm_month'})
        self.assertEqual(done.status_code, 201, done.content[:400])
        lineage = factory_ledger.lineage(work)
        check = lineage.checks.get()
        self.assertEqual((check.actor_id, check.status, check.payload['state'], check.payload['target_reference']), (self.person.pk, 'candidate', 'found', None))
        copy = Evidence.objects.get(pk=lineage.payload['posting_evidence_id'])
        self.assertEqual(copy.kind, month_books.READ_KIND)
        self.assertEqual(check.evidence.source, f'chidi:quickbooks-month-confirmed:{copy.pk}')
        self.assertEqual(check.payload['observed_at'], json.loads(copy.body)['checked_at'])
        self.assertEqual(Audit.objects.filter(action='factory.ledger_observation_proof_attached').count(), 0)
        basis = self.detail(work, self.f['reviewer'])['observation_basis']
        self.assertEqual((basis['kind'], basis['amount']), ('quickbooks_read', None))
        self.assertEqual(Audit.objects.get(action='factory.ledger_observation_basis').data['reading'], copy.pk)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(self.detail(work)['stage'], 'review')

    def test_the_person_who_confirmed_the_month_cannot_review_it_but_someone_else_can(self):
        self.review_rules()
        work = self.month_line()
        self.assertEqual(self.command(work, {'action': 'confirm_month'}).status_code, 201)
        factory.run_until_wait(work.pk)
        mine = self.detail(work)
        self.assertEqual((mine['review_options'], mine['review_hold_code']), ([], 'independent_reviewer_required'))
        proof = Evidence.objects.filter(case=self.case, kind='policy_decision').first()
        check = factory_ledger.lineage(work).checks.get()
        refused = self.command(work, {'action': 'review', 'check_id': check.pk, 'evidence_id': proof.pk, 'verdict': 'approve', 'reason': ''})
        self.assertIn(refused.status_code, (403, 422))
        self.assertFalse(check.decisions.exists())
        other = self.detail(work, self.f['reviewer'])
        self.assertEqual(other['review_options'], ['approve', 'reject'])
        approved = self.command(work, {'action': 'review', 'check_id': check.pk, 'evidence_id': proof.pk, 'verdict': 'approve', 'reason': ''}, self.f['reviewer'])
        self.assertEqual(approved.status_code, 201, approved.content[:400])
        self.assertEqual(check.decisions.get().actor_id, self.f['reviewer'].pk)

    def test_the_finance_lead_with_only_the_role_confirms_the_month_and_reviews_it(self):
        """19 Dec 2026: PSL has one Finance person. The Finance Lead confirms the month (ledger.verify, 0143) and, through her
        role alone, reviews her own confirmation (ledger.review, 0144); the decision records it as her self-review."""
        from apps.identity.models import Grant
        self.review_rules(self.lead)
        work = self.month_line()
        for user in (self.lead, self.member):
            Grant.objects.filter(user=user, case_id=work.case_id).delete()
        self.assertTrue(self.detail(work, self.lead)['can_observe'])
        self.assertFalse(self.detail(work, self.member)['can_observe'])
        refused = self.command(work, {'action': 'confirm_month'}, self.member)
        self.assertIn(refused.status_code, (403, 422))
        self.assertFalse(factory_ledger.lineage(work).checks.exists())
        done = self.command(work, {'action': 'confirm_month'}, self.lead)
        self.assertEqual(done.status_code, 201, done.content[:400])
        check = factory_ledger.lineage(work).checks.get()
        self.assertEqual((check.actor_id, check.status), (self.lead.pk, 'candidate'))
        factory.run_until_wait(work.pk)
        mine = self.detail(work, self.lead)
        self.assertEqual((mine['review_options'], mine['review_hold_code']), (['approve', 'reject'], None),
                         {k: mine.get(k) for k in ('stage', 'finding', 'self_review', 'viewer_finance_lead')})
        self.assertTrue(mine['viewer_finance_lead'])
        self.assertTrue(mine['self_review'])
        # 20 Dec 2026 (P26): the owner decision behind the reviewer rule is picked first, and each decision carries its reference and date.
        self.assertEqual(mine['suggested_evidence_id'], self.f['e']['policy_decision'].pk)
        self.assertTrue(mine['review_evidence'] and all({'reference', 'at'} <= set(row) for row in mine['review_evidence']))
        # The Finance team member holds no review of her own; she sees no options and is refused.
        member = self.detail(work, self.member)
        self.assertEqual(member['review_options'], [])
        self.assertFalse(member['viewer_finance_lead'])
        proof = Evidence.objects.filter(case=self.case, kind='policy_decision').first()
        review = {'action': 'review', 'check_id': check.pk, 'evidence_id': proof.pk, 'verdict': 'approve', 'reason': ''}
        self.assertIn(self.command(work, review, self.member).status_code, (403, 404, 422))
        self.assertFalse(check.decisions.exists())
        approved = self.command(work, review, self.lead)
        self.assertEqual(approved.status_code, 201, approved.content[:400])
        decision = check.decisions.get()
        self.assertEqual(decision.actor_id, self.lead.pk)
        self.assertTrue(decision.authority['self_review'])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        # 20 Dec 2026 (P28): the finished check offers no decision, and a page view (a read-only observation, which may not lock) reads it
        # as finished: the line moves on to the trial balance instead of "a record this work relied on has changed".
        after = self.detail(work, self.lead)
        self.assertEqual((after['stage'], after['review_options'], after['suggested_evidence_id']), ('complete', [], None))
        self.assertIsNotNone(after['verified'])
        from apps.core.read_observation import observation_scope
        with observation_scope():
            panel = factory_ledger.projection(self.lead, work)
        self.assertEqual((panel['native']['stage'], panel['readiness_changed']), ('complete', False), panel['finding'])
        tracking = self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']
        self.assertEqual(tracking['current_station'], 'trial', tracking['next_step'])
        self.assertEqual([s['status'] for s in tracking['stations'][:2]], ['done', 'done'])
        # 20 Dec 2026: the trial balance station opens with the trial balance Chidi read from QuickBooks for the month (accrual basis,
        # checked against QuickBooks' total line when read); accepting it records it as the file. The bank account has no closing
        # balance in the read, so it is not in the month's trial balance.
        later = self.client.get(f'/api/v1/work/{work.pk}/ledger-stations').json()
        trial = later['trial']
        self.assertEqual((trial['source'], trial['file']['by'], trial['file']['format'], trial['file']['rows'], trial['basis'],
                          trial['accepted_rows'], trial['left_out'], trial['suspects'], trial['held']),
                         ('quickbooks', 'Chidi', 'quickbooks', 4, 'Accrual', 4, [], [], None))
        self.assertEqual(trial['totals'], {side: {'file': '1000.00', 'chidi': '1000.00', 'difference': '0.00'} for side in ('debit', 'credit')})
        self.assertTrue(later['viewer']['can_prepare'])
        accept = {'action': 'accept', 'expected_revision': later['expected_revision'], 'case_revision': later['case_revision']}
        accepted = self.client.post(f'/api/v1/work/{work.pk}/ledger-stations', accept, content_type='application/json')
        self.assertEqual(accepted.status_code, 201, accepted.content[:400])
        kept = self.client.get(f'/api/v1/work/{work.pk}/ledger-stations').json()['trial']
        self.assertEqual((kept['source'], kept['file']['by'], kept['file']['rows'], kept['file']['fingerprint'], kept['basis'], kept['left_out']),
                         ('quickbooks', 'Chidi', 4, trial['file']['fingerprint'], 'Accrual', []))
        self.assertIsNotNone(kept['accepted'])
        tracking = self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']
        self.assertEqual(tracking['current_station'], 'units', tracking['next_step'])
        from apps.finance.month_hub import ledger_checked
        original = ReportLedgerReading.objects.get()
        self.assertTrue(ledger_checked(self.lead, self.case, PERIOD, original))
        # 24 Dec 2026 (P73): a later read with the same figures leaves the month finished
        self.assertTrue(ledger_checked(self.lead, self.case, PERIOD, self.read()))

    def finished_month(self, data=None):
        self.review_rules(self.lead)
        work = self.month_line(data)
        self.assertEqual(self.command(work, {'action': 'confirm_month'}, self.lead).status_code, 201)
        factory.run_until_wait(work.pk)
        check = factory_ledger.lineage(work).checks.get()
        approved = self.command(work, {'action': 'review', 'check_id': check.pk, 'evidence_id': self.f['e']['policy_decision'].pk,
                                       'verdict': 'approve', 'reason': ''}, self.lead)
        self.assertEqual(approved.status_code, 201, approved.content[:400])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        return work

    @contextmanager
    def later(self, **ahead):
        """The same clock, moved on, for every module the finished month is read through."""
        at = timezone.now() + timedelta(**ahead)
        with patch('django.utils.timezone.now', return_value=at):
            yield

    def state(self, key='ledger'):
        row = item(self.hub(), key)
        return row['state'], row['text'], row['action'] and row['action']['label']

    def test_a_full_monthly_page_reads_each_ledger_answer_once(self):
        """A month with its ledger check and fixed asset schedule approved, schedules held and a forecast drafted: the page is the
        same JSON as with nothing remembered, for far fewer queries (509 before, about 220 now), and the next request asks access again."""
        data = books()
        data['accounts'] += asset_accounts()
        data['controls'] = {'values': {'fixed_assets': '1700.00'}, 'checks': {'assets': True}}
        work = self.finished_month(data)
        self.rich_month()
        hub = self.hub()
        self.assertEqual([item(hub, key)['state'] for key in ('ledger', 'ppe', 'schedules', 'forecast')],
                         ['ready', 'ready', 'attention', 'needs_you'])   # the schedules are held, and the card says so
        _, queries = same_read(self, self.url())
        self.assertLess(queries, 300)
        same_read(self, self.url(LATER))
        self.client.force_login(self.member)
        same_read(self, self.url())
        self.client.force_login(self.lead)
        with observation_scope():
            mine = ledger.report(self.lead, self.case.pk, factory_ledger.lineage(work).pk, True)
            mine['source']['provider'] = 'changed by a caller'
            with CaptureQueriesContext(connection) as again:
                self.assertEqual(ledger.report(self.lead, self.case.pk, mine['lineage_id'], True)['source']['provider'], 'quickbooks')
            self.assertEqual(len(again), 0)
            outsider = self.outsider()
            calls = (lambda: ledger.report(outsider, self.case.pk, mine['lineage_id'], True),
                     lambda: factory_ledger.verify(work, outsider))
            with subject_actions(outsider, self.case, ['case.read', 'finance.read', 'ledger.read', 'ledger.private.read']):
                for call in calls:
                    call()
            for call in calls:
                with self.assertRaises(PermissionDenied):   # never someone else's answer, nor one from inside the scope
                    call()
        refused_once_removed(self, self.lead, self.case, self.url())

    def outsider(self):
        from django.contrib.auth import get_user_model
        return get_user_model().objects.create_user('month-outsider')

    def rich_month(self):
        """The fixed asset schedule reviewed, the account mapping confirmed with the schedules started, and a forecast drafted."""
        f = self.f
        base = f'{self.url()}/assets'
        self.client.force_login(self.lead)
        page = self.client.get(base).json()
        choices = [{'id': row['id'], 'asset': row['asset'], 'part': row['part']} for row in page['accounts']]
        for choice in choices:
            if choice['id'] in ('3', '604'):
                choice.update(asset='furniture', part='cost')
            elif choice['id'] == '606':
                choice.update(asset=None, part='outside')
        page = self.client.post(f'{base}/accounts', {'shown': page['accounts_pin'], 'choices': choices}, content_type='application/json').json()
        approved = self.client.post(f'{base}/approve', {'pin': page['pin']}, content_type='application/json')
        self.assertEqual(approved.status_code, 200, approved.content[:400])
        value = {'definition': factory_schedules.DEFINITION, 'max_steps': 40, 'max_tokens': 50000, 'tokens_per_call': 100, 'max_children': 100,
                 'max_depth': 3, 'lease_seconds': 30, 'max_age_seconds': 86400, 'required_evidence_kinds': [factory_schedules.KIND],
                 'information_resolver_id': None, 'executor_id': None, 'review_role': None, 'provider': 'synthetic_factory_v1', 'enabled': True}
        policy = draft_operator_policy(f['actor'], self.case.pk, 'OPS.factory_schedules_execution', value, f['e']['policy_decision'].pk,
                                       timezone.now() - timedelta(seconds=1))
        transition(f['actor'], policy.pk, 'validated')
        transition(f['actor'], policy.pk, 'active')
        self.assertEqual(self.post('schedules/prepare').status_code, 200)
        shown = item(self.hub(), 'schedules')['needs']['mapping']
        self.assertEqual(self.post('schedules/confirm', **{k: shown[k] for k in ('mapping_id', 'source_version', 'review_fingerprint')}).status_code, 200)
        factory.run_until_wait(self.post('schedules/start').json()['work_id'])
        self.admin = f['actor']
        MonthForecastBase.configure(self)
        started = self.post('forecast/start')
        self.assertEqual(started.status_code, 200, started.content[:400])
        factory.run_until_wait(started.json()['work_id'])

    def test_an_approved_month_stays_finished_when_time_passes(self):
        """P73: the ledger rules' hour, and the day of the read, limit the approval, not the month after it."""
        work = self.finished_month()
        read = ReportLedgerReading.objects.get()
        with self.later(days=45):
            self.assertEqual(self.state()[0], 'ready')
            self.assertTrue(month_hub.ledger_checked(self.lead, self.case, PERIOD, read))
            panel = factory_ledger.projection(self.lead, work)
            self.assertEqual((panel['native']['stage'], panel['readiness_changed']), ('complete', False), panel['finding'])
            self.assertTrue(factory_ledger.verify(work, self.lead)['verified'])
        with self.later(days=1, hours=2):   # another day, with the connection still signed in: the lines still work from the approved read
            self.assertEqual(month_books.current(self.lead, self.case, PERIOD)[1].pk, read.pk)

    def test_a_month_not_approved_in_time_still_expires(self):
        self.review_rules(self.lead)
        work = self.month_line()
        self.assertEqual(self.command(work, {'action': 'confirm_month'}, self.lead).status_code, 201)
        factory.run_until_wait(work.pk)
        check = factory_ledger.lineage(work).checks.get()
        with self.later(hours=3):
            with self.assertRaisesMessage(ValidationError, 'Incumbent observation expired'):
                ledger.current(check)
            with self.assertRaisesMessage(ValidationError, 'Incumbent observation expired'):
                factory_ledger.verify(work, self.lead)
        read = ReportLedgerReading.objects.get()
        self.assertFalse(month_hub.ledger_checked(self.lead, self.case, PERIOD, read))
        with self.later(days=1):
            self.assertIsNone(month_books.current(self.lead, self.case, PERIOD))

    def test_a_new_rule_or_a_change_of_staff_does_not_reopen_an_approved_month(self):
        work = self.finished_month()
        self.ledger_rules()   # the same rules saved again: a new version
        self.assertEqual(self.state()[0], 'ready')
        self.review_rules(self.member)   # another reviewer from now on
        self.assertEqual(self.state()[0], 'ready')
        self.assertTrue(factory_ledger.verify(work, self.lead)['verified'])

    def test_removing_an_empty_account_keeps_the_month_approved(self):
        data = books()
        data['accounts'].append(account('6', 'unused', 'Bank', '0.00', '0'))
        self.finished_month(data)
        later = self.read(books())
        self.assertEqual(self.state()[0], 'ready')
        self.assertTrue(month_hub.ledger_checked(self.lead, self.case, PERIOD, later))
        data['accounts'][-1]['closing'] = '1'
        self.assertFalse(month_hub.ledger_checked(self.lead, self.case, PERIOD, self.read(data)))

    def test_an_account_holding_nothing_never_reopens_a_month_and_a_real_change_does(self):
        """Decision 1: QuickBooks leaving an empty account out and listing it at 0.00 are the same money, month by month too."""
        from apps.finance.month_finished import changed_since
        unknown = self.read(books())
        explicit = books()
        explicit['accounts'][4]['closing'] = '0.00'   # the bank left out of the closing trial balance, then listed at nothing
        explicit['accounts'][0]['monthly'] = ['0.00']
        explicit['accounts'].append(account('6', 'opened_later', 'Expense', '0.00', None))
        zero = self.read(explicit)
        self.assertIsNone(changed_since(unknown))
        self.assertIsNone(changed_since(zero))
        for spot, value in (('closing', '0.01'), ('monthly', ['0.00', '5.00'])):
            moved = books()
            moved['accounts'][4][spot] = value
            latest = self.read(moved)
            self.assertEqual(changed_since(unknown), latest, spot)

    def test_a_later_read_reopens_the_month_only_when_the_figures_differ(self):
        self.finished_month()
        first = ReportLedgerReading.objects.get()
        # a rename, a new account with nothing in the month, and more journal entries: the same money
        same = books(changed=True)
        same['accounts'][0]['name'] = 'Sales, renamed'
        same['accounts'].append(account('6', 'new', 'Expense', None))
        same['accounts'].append(account('7', 'new bank', 'Bank', '0.00', '0'))
        second = self.read(same)
        self.assertEqual(self.state()[0], 'ready')
        self.assertTrue(month_hub.ledger_checked(self.lead, self.case, PERIOD, second))
        # a partial read proves nothing: the month stays finished, and the partial read itself is not covered
        partial = books(complete=False)
        partial['accounts'][0]['closing'] = '-900.00'
        third = self.read(partial)
        self.assertEqual(self.state()[0], 'ready')
        self.assertFalse(month_hub.ledger_checked(self.lead, self.case, PERIOD, third))
        # one amount moves
        moved = books()
        moved['accounts'][0]['closing'], moved['accounts'][1]['closing'] = '-1100.00', '300.00'
        fourth = self.read(moved)
        state, text, action = self.state()
        self.assertEqual((state, action), ('attention', 'Check the new figures'))
        self.assertTrue(text.startswith('QuickBooks’ figures for October 2026 changed after this was approved. Check the new figures.'), text)
        self.assertTrue(text.endswith('2 accounts are different.'), text)
        for read in (first, fourth):
            self.assertFalse(month_hub.ledger_checked(self.lead, self.case, PERIOD, read))
        # and back again: the approved figures stand
        self.read()
        self.assertEqual(self.state()[0], 'ready')

    def test_a_read_serves_on_later_days_for_as_long_as_the_age_rule_allows_and_never_past_31_days_without_one(self):
        self.stay_connected()
        self.read(self.quiet_books())
        read = ReportLedgerReading.objects.get()
        with self.later(days=30):   # no rule yet: 31 days
            self.assertEqual(month_books.current(self.lead, self.case, PERIOD)[1].pk, read.pk)
        with self.later(days=32):
            self.assertIsNone(month_books.current(self.lead, self.case, PERIOD))
        self.ledger_rules(max_age_seconds=604800)
        mapping = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')['mapping']
        with self.later(days=6):   # decision 6: the label stays for as long as the read is used
            self.assertEqual(month_books.current(self.lead, self.case, PERIOD)[1].pk, read.pk)
            self.assertEqual(month_books.mapped_without_postings(mapping), {'quiet_cost'})
        with self.later(days=8):
            self.assertIsNone(month_books.current(self.lead, self.case, PERIOD))
            # the stored mapping still counts the account as 0, so it keeps saying why
            self.assertEqual(month_books.mapped_without_postings(mapping), {'quiet_cost'})
        self.ledger_rules(max_age_seconds=31536000)   # a longer rule never passes 31 days
        with self.later(days=32):
            self.assertIsNone(month_books.current(self.lead, self.case, PERIOD))

    def test_a_read_of_part_of_a_month_still_serves_only_on_its_day(self):
        self.read(books(complete=False))
        self.assertIsNotNone(month_books.current(self.lead, self.case, PERIOD))
        with self.later(days=1):
            self.assertIsNone(month_books.current(self.lead, self.case, PERIOD))

    def stay_connected(self):
        oauth.IntuitConnection.objects.update(refresh_until=timezone.now() + timedelta(days=90))

    def changed_after_approval(self):
        self.stay_connected()
        work = self.finished_month()
        moved = books()
        moved['accounts'][0]['closing'], moved['accounts'][1]['closing'] = '-1100.00', '300.00'
        return work, self.read(moved)

    def test_the_new_figures_can_be_checked_from_the_stored_read_on_a_later_day(self):
        work, corrected = self.changed_after_approval()
        self.ledger_rules(max_age_seconds=604800)
        self.read(books(complete=False))   # a later partial read proves nothing and is not what is checked
        with self.later(days=1):
            started = self.post('ledger/start')
            self.assertIn(started.status_code, (200, 201), started.content[:400])
        self.assertEqual(Evidence.objects.filter(case=self.case, kind='ledger_source').latest('pk').source, month_books.origin(corrected))

    def test_past_the_age_rule_the_new_figures_ask_for_a_new_read_and_name_the_last_one(self):
        work, corrected = self.changed_after_approval()
        with self.later(days=2):
            day = timezone.localtime(corrected.created_at)
            refused = self.post('ledger/start')
            self.assertEqual(refused.status_code, 422, refused.content[:400])
            self.assertIn(f'The books were last read on {day.day} {day:%b %Y}. Read them again to check the new figures.',
                          refused.json()['message'])
            self.assertTrue(self.hub()['books']['can_read'])
        self.assertNotIn('can_read', self.hub()['books'])

    def test_a_changed_month_is_checked_again_on_the_same_line_and_keeps_its_history(self):
        work = self.finished_month()
        before = factory_ledger.lineage(work)
        page = self.client.get(f'/api/v1/work/{work.pk}/ledger-stations').json()
        accept = {'action': 'accept', 'expected_revision': page['expected_revision'], 'case_revision': page['case_revision']}
        self.assertEqual(self.client.post(f'/api/v1/work/{work.pk}/ledger-stations', accept, content_type='application/json').status_code, 201)
        with self.assertRaisesMessage(ValidationError, 'have not changed'):
            work.refresh_from_db()
            self.case.refresh_from_db()
            factory_ledger.correct(self.lead, work.pk, work.revision, self.case.revision, before.evidence_id, before.pk, 'Again', reopened=True)
        moved = books()
        moved['accounts'][0]['closing'], moved['accounts'][1]['closing'] = '-1100.00', '300.00'
        corrected = self.read(moved)
        # A second, supplied candidate prevents the generic selector from auto-picking.
        from apps.core.services import add_evidence
        add_evidence(self.lead, self.case.pk, 'ledger_source', before.evidence.body, 'synthetic:supplied-ledger')
        self.assertIsNone(month_hub.source_for(self.case, PERIOD, 'ledger')[0])
        started = self.post('ledger/start')
        self.assertIn(started.status_code, (200, 201), started.content[:400])
        work.refresh_from_db()
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        again = factory_ledger.lineage(work)
        self.assertEqual((again.predecessor_id, again.checks.count()), (before.pk, 0))
        self.assertEqual(again.evidence.source, month_books.origin(corrected))
        self.assertEqual(before.checks.get().decisions.get().verdict, 'approve')
        self.assertFalse(month_hub.ledger_checked(self.lead, self.case, PERIOD, ReportLedgerReading.objects.latest('pk')))
        self.assertEqual(self.command(work, {'action': 'confirm_month'}, self.lead).status_code, 201)
        factory.run_until_wait(work.pk)
        check = again.checks.get()
        review = {'action': 'review', 'check_id': check.pk, 'evidence_id': self.f['e']['policy_decision'].pk, 'verdict': 'approve', 'reason': ''}
        self.assertEqual(self.command(work, review, self.lead).status_code, 201)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        self.assertEqual(self.state()[0], 'ready')
        # the later stations start over from the new reading; the trial balance accepted before stays as history only
        trial = self.client.get(f'/api/v1/work/{work.pk}/ledger-stations').json()['trial']
        self.assertEqual((trial['totals']['debit']['chidi'], trial['accepted']), ('1100.00', None))
        self.assertEqual(LedgerStationRecord.objects.filter(work=work, station='trial_accept').count(), 1)

    # --- a month whose books changed, or whose reading grew old (2 Jan 2027) -------------------------------------------------------------

    def moved(self):
        data = books()
        data['accounts'][0]['closing'], data['accounts'][1]['closing'] = '-1100.00', '300.00'
        return data

    def fresh(self, work):
        work.refresh_from_db()
        self.case.refresh_from_db()
        return work.revision, self.case.revision

    def refused(self, work, words):
        """Every press on the old reading is refused, and records nothing."""
        lineage = factory_ledger.lineage(work)
        check = lineage.checks.latest('pk')
        proof = self.f['e']['policy_decision'].pk
        counts = lambda: (LedgerCheck.objects.count(), LedgerDecision.objects.count(), Evidence.objects.count(),
                          FactoryWork.objects.get(pk=work.pk).revision)
        before = counts()
        for press in (lambda v, c: ledger_proof.confirm_month(self.lead, work.pk, v, c),
                      lambda v, c: factory_ledger.command(self.lead, work.pk, v, c, 'observe', lineage.pk, proof),
                      lambda v, c: factory_ledger.command(self.lead, work.pk, v, c, 'review', check.pk, proof, 'approve'),
                      lambda v, c: factory_ledger.command(self.lead, work.pk, v, c, 'review', check.pk, proof, 'reject', reason='No'),
                      lambda v, c: factory_ledger.recheck(self.person, work.pk, v, c, 'Again')):
            with self.assertRaisesMessage(ValidationError, words):
                press(*self.fresh(work))
        self.assertEqual(counts(), before)
        page = self.detail(work, self.lead)
        self.assertEqual((page['can_observe'], page['review_options']), (False, []))

    def start_newest(self, work):
        """Start the check again from the newest reading and confirm it."""
        before = factory_ledger.lineage(work).pk
        started = self.post('ledger/start')
        self.assertIn(started.status_code, (200, 201), started.content[:400])
        work.refresh_from_db()
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(factory_ledger.lineage(work).predecessor_id, before)
        self.assertEqual(self.command(work, {'action': 'confirm_month'}, self.lead).status_code, 201)
        factory.run_until_wait(work.pk)

    def check_newest(self, work):
        self.start_newest(work)
        self.approve(work)

    def approve(self, work):
        work.refresh_from_db()
        check = factory_ledger.lineage(work).checks.latest('pk')
        done = self.command(work, {'action': 'review', 'check_id': check.pk, 'evidence_id': self.f['e']['policy_decision'].pk,
                                   'verdict': 'approve', 'reason': ''}, self.lead)
        self.assertEqual(done.status_code, 201, done.content[:400])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)

    def open_check(self):
        """A month confirmed and not yet approved."""
        self.stay_connected()
        self.review_rules(self.lead)
        work = self.month_line()
        self.assertEqual(self.command(work, {'action': 'confirm_month'}, self.lead).status_code, 201)
        factory.run_until_wait(work.pk)
        return work

    def stray_press(self, work):
        """What the old button did before it was closed: a second, unreviewed check on the reading already approved."""
        with patch('apps.workflows.factory_ledger.refuse_old_reading'):
            ledger_proof.confirm_month(self.lead, work.pk, *self.fresh(work))
        factory.run_until_wait(work.pk)

    def test_an_old_reading_takes_no_new_check_or_decision_once_the_figures_differ(self):
        work, _ = self.changed_after_approval()
        self.refused(work, 'QuickBooks’ figures for October 2026 changed after this reading. Check the new figures first.')
        from apps.finance import ledger_stations
        with self.assertRaisesMessage(ValidationError, 'The reference check has to be finished first.'):
            ledger_stations.review_units(self.lead, work, self.fresh(work)[1], 'approve', '')

    def test_an_approved_unchanged_month_cannot_be_undone_by_a_press(self):
        self.stay_connected()
        work = self.finished_month()
        self.refused(work, 'October 2026 is approved. It opens again only if QuickBooks’ figures change.')
        self.read(self.moved())
        self.read()   # back to the approved figures: the month is still approved
        self.assertEqual(self.state()[0], 'ready')

    def test_a_month_left_open_by_a_stray_press_can_still_be_approved_or_started_again(self):
        self.stay_connected()
        work = self.finished_month()
        self.stray_press(work)
        self.assertEqual(factory_ledger.lineage(work).checks.count(), 2)
        self.approve(work)
        self.stray_press(work)
        with self.later(hours=2):   # past the age rule (the database keeps the real clock, so the approval is not tried here)
            self.read()   # the same figures, read again
            page = self.detail(work, self.lead)
            self.assertEqual((page['check_again']['changed'], page['check_again']['can_start']), (False, True), page['check_again'])
            self.assertEqual(self.state()[2], 'Check the newest reading')
            self.start_newest(work)

    def test_an_open_check_on_other_figures_cannot_be_approved_and_starts_again(self):
        work = self.open_check()
        self.read(self.moved())
        check = factory_ledger.lineage(work).checks.get()
        with self.assertRaisesMessage(ValidationError, 'changed after this reading'):
            factory_ledger.command(self.lead, work.pk, *self.fresh(work), 'review', check.pk, self.f['e']['policy_decision'].pk, 'approve')
        state, text, action = self.state()
        self.assertEqual((state, action), ('attention', 'Check the new figures'))
        self.assertEqual(text, 'QuickBooks’ figures for October 2026 changed after Chidi read them for this check. Check the new figures.')
        page = self.detail(work, self.lead)
        self.assertEqual((page['check_again']['approved'], page['books_changes']), (False, None))
        self.check_newest(work)

    def test_an_open_check_past_the_age_rule_starts_again_from_a_newer_reading_of_the_same_figures(self):
        work = self.open_check()
        with self.later(hours=2):
            self.assertFalse(self.detail(work, self.lead)['check_again']['can_start'])   # nothing newer to check yet
            self.read()
            self.assertEqual(self.state()[2], 'Check the newest reading')
            self.start_newest(work)

    def send_back(self, work):
        check = factory_ledger.lineage(work).checks.get()
        sent = self.command(work, {'action': 'review', 'check_id': check.pk, 'evidence_id': self.f['e']['policy_decision'].pk,
                                   'verdict': 'reject', 'reason': 'Read it again'}, self.lead)
        self.assertEqual(sent.status_code, 201, sent.content[:400])
        factory.run_until_wait(work.pk)

    def next_step(self, work):
        self.client.force_login(self.lead)
        return self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']['next_step']

    def station(self, work):
        self.client.force_login(self.lead)
        return self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']['current_station']

    def test_new_figures_sent_back_and_read_again_name_the_month_they_differ_from(self):
        work, _ = self.changed_after_approval()
        self.assertEqual(self.station(work), 'observe')
        self.start_newest(work)
        check = factory_ledger.lineage(work).checks.latest('pk')
        sent = self.command(work, {'action': 'review', 'check_id': check.pk, 'evidence_id': self.f['e']['policy_decision'].pk,
                                   'verdict': 'reject', 'reason': 'Read it again'}, self.lead)
        self.assertEqual(sent.status_code, 201, sent.content[:400])
        factory.run_until_wait(work.pk)
        self.read(self.moved())
        again = self.detail(work, self.lead)['check_again']
        self.assertEqual((again['changed'], again['count']), (False, 2))
        self.assertEqual(self.state()[1], 'This check was sent back, and Chidi has a newer reading of the same figures. Check the newest reading. '
                         f"2 accounts are different from the month approved on {day(parse_datetime(again['approved_at']))}.")

    def test_a_sent_back_check_says_to_read_again_and_starts_again_on_the_same_figures(self):
        work = self.open_check()
        self.send_back(work)
        asked = 'Read the books again from the monthly reports page.'
        page = self.detail(work, self.lead)['check_again']
        self.assertEqual((page['changed'], page['can_start'], page['why'], page['new_read_at'], page['words']),
                         (False, False, asked, None, 'This check was sent back, and there is no newer reading yet.'))
        self.assertIn(f'case={self.case.pk}', page['monthly_url'])   # the way there is a link, not only words
        self.assertEqual(self.station(work), 'observe')   # the page opens where the button is
        self.assertEqual((self.state()[0], item(self.hub(), 'ledger')['action']['enabled']), ('attention', False))
        # the card is on the monthly page, so it points at the button there instead of sending the reader to the page
        self.assertEqual(item(self.hub(), 'ledger')['action']['why'], 'Press Read the books again above.')
        self.assertTrue(self.hub()['books']['can_read'])   # the way out is offered although the reading is fresh
        self.read()
        page = self.detail(work, self.lead)['check_again']
        self.assertEqual((page['can_start'], page['words']),
                         (True, 'This check was sent back, and Chidi has a newer reading of the same figures.'))
        self.assertNotIn('can_read', self.hub()['books'])
        self.assertEqual(self.state()[2], 'Check the newest reading')
        step = self.next_step(work)
        self.assertEqual((step['for_you'], step['text']), (True, f'{page["words"]} Check the newest reading.'))
        self.assertEqual((self.station(work), page['monthly_url']), ('observe', None))
        self.check_newest(work)

    def test_past_the_age_rule_with_nothing_newer_or_only_old_readings_asks_for_a_new_read(self):
        work = self.open_check()
        with self.later(hours=2):
            page = self.detail(work, self.lead)['check_again']
            self.assertEqual((page['can_start'], page['heading']), (False, 'October 2026 needs a new reading'))
            self.assertEqual(page['words'], 'This reading is older than the ledger rules allow, and there is no newer one.')
            self.assertIn(f'case={self.case.pk}', page['monthly_url'])
            self.assertTrue(self.hub()['books']['can_read'])
        newer = self.read()
        with self.later(hours=4):   # the newer reading is too old as well: nothing is called ready
            page = self.detail(work, self.lead)['check_again']
            seen = day(newer.created_at)
            self.assertEqual((page['can_start'], page['heading'], page['words'], page['why']), (
                False, 'October 2026 needs a new reading', 'Both readings of October 2026 are older than the ledger rules allow.',
                f'The books were last read on {seen}. Read the books again from the monthly reports page.'))
            self.assertIn(f'case={self.case.pk}', page['monthly_url'])
            self.assertTrue(self.hub()['books']['can_read'])
            self.read()
            self.start_newest(work)

    def test_a_finished_month_still_opens_past_the_age_rule(self):
        self.stay_connected()
        work = self.finished_month()
        with self.later(hours=2):
            page = self.detail(work, self.lead)
            self.assertIsNotNone(page['verified'])
            self.assertIsNone(page['check_again'])

    def test_figures_that_change_before_chidi_finishes_can_be_checked_at_once(self):
        work = self.open_check()
        check = factory_ledger.lineage(work).checks.get()
        approved = self.command(work, {'action': 'review', 'check_id': check.pk, 'evidence_id': self.f['e']['policy_decision'].pk,
                                       'verdict': 'approve', 'reason': ''}, self.lead)
        self.assertEqual(approved.status_code, 201, approved.content[:400])
        work.refresh_from_db()
        self.assertNotEqual(work.status, 'verified')
        self.read(self.moved())
        self.assertTrue(self.detail(work, self.lead)['check_again']['can_start'])
        started = self.post('ledger/start')
        self.assertIn(started.status_code, (200, 201), started.content[:400])
        self.assertEqual(Evidence.objects.filter(case=self.case, kind='ledger_source').count(), 2)

    def test_a_stray_press_past_the_age_rule_leads_to_a_new_read(self):
        self.stay_connected()
        work = self.finished_month()
        self.stray_press(work)
        with self.later(hours=2):
            self.assertEqual(self.state()[:2], ('attention', 'This reading is older than the ledger rules allow, and there is no newer one.'))
            self.assertTrue(self.hub()['books']['can_read'])
            step = self.next_step(work)
            self.assertEqual((step['for_you'], step['text'].endswith('Read the books again from the monthly reports page.')), (False, True))
        self.read()
        with self.later(hours=4):   # an approved month's readings do not go stale elsewhere, but this check would refuse them
            self.assertFalse(self.detail(work, self.lead)['check_again']['can_start'])
            self.read()
            self.start_newest(work)

    def test_who_cannot_start_it_sees_why_before_pressing(self):
        work, _ = self.changed_after_approval()
        member = self.detail(work, self.member)['check_again']
        self.assertEqual((member['can_start'], member['why']), (False, 'The Finance Lead checks the new figures.'))
        card = item(self.hub(self.member), 'ledger')['action']
        self.assertEqual((card['enabled'], card['why']), (False, 'The Finance Lead checks the new figures.'))
        with self.later(days=2):
            page = self.detail(work, self.lead)['check_again']
            self.assertFalse(page['can_start'])
            self.assertIn('Read them again to check the new figures.', page['why'])
            self.assertIn(f'case={self.case.pk}', page['monthly_url'])
            self.assertFalse(item(self.hub(), 'ledger')['action']['enabled'])
            # the list still shows, beside the switched-off button
            self.assertEqual(self.detail(work, self.lead)['books_changes']['count'], 2)

    def test_pressing_twice_or_with_only_part_of_a_month_starts_nothing_more(self):
        self.stay_connected()
        work = self.finished_month()
        revision = self.fresh(work)[0]
        self.read(books(complete=False))
        self.assertEqual(self.post('ledger/start').status_code, 200)
        self.assertEqual(self.fresh(work)[0], revision)
        self.read(self.moved())
        first = self.post('ledger/start')
        self.assertIn(first.status_code, (200, 201), first.content[:400])
        revision = self.fresh(work)[0]
        second = self.post('ledger/start')   # Chidi has not read the new source yet
        self.assertEqual(second.status_code, 200, second.content[:400])
        self.assertEqual(self.fresh(work)[0], revision)

    def test_the_changes_are_listed_against_the_approved_reading_for_the_finance_lead_only(self):
        work, _ = self.changed_after_approval()

        def listed():
            changes = self.detail(work, self.lead)['books_changes']
            self.assertEqual((changes['count'], [a['name'] for a in changes['accounts']]), (2, ['Account direct_cost', 'Account sales']))
            self.assertEqual(changes['accounts'][1]['changes'], [{'what': 'Year to date', 'was': '1000.00', 'now': '1100.00',
                                                                  'difference': '100.00'}])
            other = self.detail(work, self.member)
            self.assertEqual(other['books_changes']['count'], 2)
            self.assertFalse({'accounts', 'profit'} & set(other['books_changes']))
            self.assertNotIn('Account sales', json.dumps(other))

        listed()   # before starting again
        tracking = self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']
        self.assertEqual((tracking['next_step']['for_you'], tracking['current_station']), (False, 'observe'))
        self.client.force_login(self.lead)
        step = self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']['next_step']
        self.assertEqual((step['for_you'], step['text']),
                         (True, 'QuickBooks’ figures for October 2026 changed after this was approved. Check the new figures.'))
        self.assertNotEqual(factory_views.presentation(self.lead, work, queue=True)['state'], 'QuickBooks’ figures changed')
        self.post('ledger/start')
        factory.run_until_wait(work.pk)
        listed()   # on the new check
        self.assertIsNone(self.detail(work, self.lead)['check_again'])
        self.assertEqual(self.command(work, {'action': 'confirm_month'}, self.lead).status_code, 201)
        factory.run_until_wait(work.pk)
        listed()   # at its review
        # the books move again before it is approved: after a second restart the list is still against the approved reading
        again = self.moved()
        again['accounts'][3]['closing'] = '350.00'
        self.read(again)
        self.assertEqual(self.detail(work, self.lead)['books_changes']['count'], 3)
        self.post('ledger/start')
        factory.run_until_wait(work.pk)
        self.assertEqual(self.detail(work, self.lead)['books_changes']['count'], 3)
        self.assertEqual(self.command(work, {'action': 'confirm_month'}, self.lead).status_code, 201)
        factory.run_until_wait(work.pk)
        self.approve(work)
        self.assertEqual(self.detail(work, self.lead)['books_changes']['count'], 3)
        self.assertEqual(self.state()[0], 'ready')

    def test_what_differs_between_two_reads_is_listed_exactly_when_the_month_reopens(self):
        def read(*changes, extra=(), drop=()):
            data = books()
            data['counts'] = dict(data['counts'], profit=3)
            for row in data['accounts']:
                if row['type'] in month_books.PROFIT_TYPES:
                    row['monthly'] = [None] * 9 + [row['closing']]
            for index, field, value in changes:
                data['accounts'][index][field] = value
            data['accounts'] = [a for a in data['accounts'] if a['id'] not in drop] + list(extra)
            return data

        base = read()
        found = lambda after: differences(base, after)
        rows = lambda after: [(a['name'], [c['what'] for c in a['changes']], a['notes']) for a in found(after)['accounts']]
        september = [None] * 8 + ['50.00', '-1000.00']
        self.assertEqual(rows(read((0, 'monthly', [None] * 9 + ['-900.00']))), [('Account sales', ['This month'], [])])
        self.assertEqual(rows(read((0, 'closing', '-1100.00'))), [('Account sales', ['Year to date'], [])])
        self.assertEqual(rows(read((4, 'closing', '90.00'))), [('Account bank', ['Balance'], [])])
        self.assertEqual(rows(read((0, 'monthly', september))), [('Account sales', [], ['An earlier month changed'])])
        self.assertEqual(rows(read((4, 'opening', '5.00'))), [('Account bank', [], ['Opening balance changed'])])
        self.assertEqual(rows(read((3, 'type', 'Other Expense'))), [('Account travel', [], ['Kind of account changed'])])
        new = account('6', 'new', 'Expense', '40.00') | {'monthly': [None] * 9 + ['40.00']}
        self.assertEqual(rows(read(extra=[new])), [('Account new', ['This month', 'Year to date'], ['Not in the approved reading'])])
        self.assertEqual(rows(read(drop=('4',)))[0][2], ['No longer in QuickBooks’ answer'])
        self.assertEqual(found(read((0, 'name', 'Renamed')))['accounts'], [])
        # a rise in sales reads as a rise, and the profit moves by what the listed changes add up to
        rise = found(read((0, 'closing', '-1100.00'), (0, 'monthly', [None] * 9 + ['-1100.00'])))
        self.assertEqual([c['difference'] for c in rise['accounts'][0]['changes']], ['100.00', '100.00'])
        self.assertEqual([p['difference'] for p in rise['profit']], ['100.00', '100.00'])
        # a quiet month is 0; a blank that nothing explains is not known, and so is the profit that needs it
        quiet = found(read((3, 'closing', None), (3, 'monthly', [])))
        self.assertEqual(quiet['accounts'][0]['changes'][0]['now'], '0.00')
        self.assertEqual(quiet['profit'][1]['difference'], '300.00')   # nothing posted all year keeps the year's profit known
        blank = found(read((3, 'closing', None)))
        self.assertEqual(blank['accounts'][0]['changes'], [{'what': 'Year to date', 'was': '300.00', 'now': None, 'difference': None}])
        self.assertIsNone(blank['profit'][1]['now'])
        for after in (read(), read((0, 'closing', '-1.00')), read((2, 'closing', '501.00'))):
            self.assertEqual(not found(after)['accounts'], same(base, after))

    def test_a_finance_member_who_confirmed_the_month_still_cannot_review_it(self):
        """Only the Finance Lead may review her own work: anyone else who confirmed, even when named as a reviewer, is held by
        the independence setting. (A Finance team member holds no ledger.verify of her own, so the fixture's granted confirmer
        stands in: a workspace with staff assignments refuses direct grants to a staff member.)"""
        from apps.identity.models import Grant
        work = self.month_line()
        confirmer = self.person
        self.review_rules(confirmer)
        done = self.command(work, {'action': 'confirm_month'}, confirmer)
        self.assertEqual(done.status_code, 201, done.content[:400])
        check = factory_ledger.lineage(work).checks.get()
        self.assertEqual(check.actor_id, confirmer.pk)
        factory.run_until_wait(work.pk)
        mine = self.detail(work, confirmer)
        self.assertEqual((mine['review_options'], mine['review_hold_code'], mine['self_review']), ([], 'independent_reviewer_required', False))
        proof = Evidence.objects.filter(case=self.case, kind='policy_decision').first()
        review = {'action': 'review', 'check_id': check.pk, 'evidence_id': proof.pk, 'verdict': 'approve', 'reason': ''}
        self.assertIn(self.command(work, review, confirmer).status_code, (403, 422))
        # Someone outside Finance is refused too, holding only their own role.
        from apps.identity import staff, teams
        team = teams.create_team(self.f['actor'], self.case.pk, 'pmo-lead', 'Books review pmo')
        _, token = staff.invite_person(self.f['actor'], self.case.pk, 'books-review-pmo', 'books-review-pmo', 'books-review-pmo@example.invalid',
                                      rev(self.case), role='pmo-lead', mode='lead', team_id=team.pk)
        pmo = staff.accept(token, 'synthetic-department-password')
        Grant.objects.filter(user=pmo, case=self.case).delete()
        self.client.force_login(pmo)
        page = self.client.get(f'/api/v1/work/{work.pk}/incumbent-reference')
        if page.status_code == 200:
            self.assertEqual(page.json()['review_options'], [])
            body = {'expected_revision': page.json()['expected_revision'], 'case_revision': page.json()['case_revision'], **review}
            self.assertIn(self.client.post(f'/api/v1/work/{work.pk}/incumbent-reference', body, content_type='application/json').status_code,
                          (403, 404, 422))
        else:
            self.assertIn(page.status_code, (403, 404))
        self.assertFalse(check.decisions.exists())
        # The named reviewer, not the member, approves.
        approved = self.command(work, review, self.f['reviewer'])
        self.assertEqual(approved.status_code, 201, approved.content[:400])
        self.assertNotIn('self_review', check.decisions.get().authority)

    def test_books_that_are_not_complete_cannot_be_confirmed_and_stay_uncertain(self):
        self.review_rules()
        work = self.month_line(books(complete=False))
        page = self.detail(work)
        self.assertFalse(page['month_reading']['complete'])
        self.assertEqual(page['source']['outcome'], 'uncertain')
        refused = self.command(work, {'action': 'confirm_month'})
        self.assertEqual(refused.status_code, 422)
        self.assertIn('is not complete', refused.json()['message'])
        self.assertFalse(factory_ledger.lineage(work).checks.exists())

    def test_an_old_reading_is_not_confirmed_as_current(self):
        self.review_rules()
        work = self.month_line()
        # three hours later: past the ledger rules' hour, so the reading is no longer current
        with patch('apps.workflows.factory_ledger_observation_proof.timezone') as clock:
            clock.now.return_value = timezone.now() + timedelta(hours=3)
            refused = self.command(work, {'action': 'confirm_month'})
        self.assertEqual(refused.status_code, 422)
        self.assertIn('older than the ledger check rules allow', refused.json()['message'])

    def test_a_supplied_single_transaction_is_not_a_month_reading_and_keeps_its_own_check(self):
        """The emailed transaction path is unchanged: no month reading, a proof is asked for, and confirm_month is refused."""
        work = self.month_line()
        lineage = factory_ledger.lineage(work)
        self.assertIsNotNone(month_books.month_reading(lineage))   # Chidi's own month reading is one
        single = lineage.payload | {'source_reference': 'invoice-1042', 'target_reference': '42'}
        lineage.payload = single
        self.assertIsNone(month_books.month_reading(lineage))
        # a person's own record that only copies the month's words is not Chidi's reading
        lineage.payload = lineage.payload | {'source_reference': f'quickbooks-month-{PERIOD}', 'target_reference': None}
        lineage.evidence.source = 'supplied:private-ledger-api'
        self.assertIsNone(month_books.month_reading(lineage))
        self.assertFalse(ledger.month_read(lineage))

    def test_a_newer_read_is_a_new_version_and_the_same_read_is_never_a_duplicate(self):
        self.ledger_rules()
        first = self.read()
        month_books.prepare(self.lead, self.case, PERIOD, 'ledger')
        month_books.prepare(self.lead, self.case, PERIOD, 'ledger')
        self.assertEqual(len(self.chidi('ledger_source')), 1)
        choice, = month_hub.candidates(self.case, PERIOD, 'ledger')
        self.assertEqual(choice['by'], 'Chidi')
        self.assertTrue(choice['title'].startswith('Read from QuickBooks by Chidi, '))
        second = self.read(books(changed=True))
        self.assertNotEqual(first.pk, second.pk)
        month_books.prepare(self.lead, self.case, PERIOD, 'ledger')
        older, newer = self.chidi('ledger_source')
        self.assertEqual(newer.version, older.version + 1)
        self.assertIn(f':{second.pk}:', newer.source)
        # one record for the month: only the newest version is offered, so nobody has to choose between Chidi's copies
        choices = month_hub.candidates(self.case, PERIOD, 'ledger')
        self.assertEqual([c['ref'] for c in choices], [f'e{newer.pk}'])
        self.assertEqual(month_hub.source_for(self.case, PERIOD, 'ledger')[0]['evidence_id'], newer.pk)
        # the same trial balance read again keeps the mapping already drafted from it
        month_books.prepare(self.lead, self.case, PERIOD, 'schedules')
        runs = FinanceRun.objects.filter(case=self.case, kind='mapping', source__batch__evidence__source__startswith=month_books.ORIGIN).count()
        month_books.prepare(self.lead, self.case, PERIOD, 'schedules')
        self.assertEqual(FinanceRun.objects.filter(case=self.case, kind='mapping', source__batch__evidence__source__startswith=month_books.ORIGIN).count(), runs)

    def test_identical_trial_balance_does_not_reuse_a_partial_read_for_a_closed_month(self):
        self.ledger_rules()
        self.read(books(complete=False) | {'through': '2026-10-25'})
        first = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')['mapping']
        latest = self.read()
        second = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')['mapping']
        self.assertEqual(first.source.batch_id, second.source.batch_id)
        self.assertNotEqual(first.source_id, second.source_id)
        self.assertEqual(first.source.unit_state['status'], 'declared_major_currency')
        self.assertEqual((first.source.completeness, second.source.completeness), ('partial', 'complete'))
        self.assertEqual(second.source.evidence.source, month_books.origin(latest))
        self.assertEqual(json.loads(second.source.evidence.body)['through'], '2026-10-31')
        self.assertEqual(month_books.prepare(self.lead, self.case, PERIOD, 'schedules')['mapping'].pk, second.pk)

    def test_unknown_amounts_stay_unknown(self):
        self.ledger_rules()
        self.read(books(complete=False))
        made = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')
        copy = Evidence.objects.get(kind=month_books.READ_KIND)
        bank = next(a for a in json.loads(copy.body)['accounts'] if a['number'] == 'bank')
        self.assertEqual((bank['closing'], bank['opening']), (None, '100.00'))
        batch = FinancialImport.objects.get(evidence__source__startswith=month_books.ORIGIN)
        row = next(r for r in batch.rows if r['account'] == 'bank')
        self.assertIsNone(row['amount'])
        self.assertIn({'line': row['line'], 'field': 'amount', 'message': 'Unknown amount; not zero'}, batch.findings)
        mapped = next(r for r in made['mapping'].result['rows'] if r['account'] == 'bank')
        self.assertIsNone(mapped['amount'])
        self.assertIn('Unknown or invalid exact source amount; not zero', mapped['findings'])
        self.assertEqual(made['mapping'].source.completeness, 'partial')   # an open month is not called complete
        # an open month's ledger reading is uncertain, never "posted"
        source = month_books.prepare(self.lead, self.case, PERIOD, 'ledger')['ledger_source']
        self.assertEqual(json.loads(source.body)['outcome'], 'uncertain')

    def quiet_books(self, **change):
        """A complete month where one cost account had no posting at all, beside a balance-sheet account with no balance."""
        data = books()
        for row in data['accounts']:
            if row['type'] != 'Bank' and row['type'] != 'Fixed Asset':
                row['monthly'] = [None] * 9 + ['1.00']
        data['accounts'] += [account('6', 'quiet_cost', 'Expense', None), account('7', 'typed_zero', 'Expense', '0.00')]
        data['counts'] = dict(data['counts'], profit=3, accounts=7)
        data.update(change)
        return data

    def amounts(self, mapping):
        return {r['account']: (r['amount'], r['findings']) for r in mapping.result['rows']}

    def test_a_cost_account_with_no_postings_in_the_month_is_nothing_and_says_so(self):
        self.ledger_rules()
        self.read(self.quiet_books())
        mapping = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')['mapping']
        rows = self.amounts(mapping)
        self.assertEqual(Decimal(rows['quiet_cost'][0]), 0)
        self.assertNotIn('Unknown or invalid exact source amount; not zero', rows['quiet_cost'][1])
        self.assertIsNone(rows['bank'][0])   # a balance-sheet account stays unknown
        self.assertIn('Unknown or invalid exact source amount; not zero', rows['bank'][1])
        # only the account with no postings is labelled; a zero QuickBooks gave is just a zero
        self.assertEqual(month_books.mapped_without_postings(mapping), {'quiet_cost'})

    def test_a_mapping_drafted_before_the_rule_is_not_labelled_and_is_drawn_again_from_the_same_read(self):
        self.ledger_rules()
        self.read(self.quiet_books())
        with patch.object(month_books, 'counted_as_nothing', return_value=set()):   # as the books were drawn before the rule
            old = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')['mapping']
        self.assertIsNone(self.amounts(old)['quiet_cost'][0])
        self.assertEqual(month_books.mapped_without_postings(old), set())
        new = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')['mapping']
        self.assertNotEqual(new.source_id, old.source_id)
        self.assertEqual(month_books.mapped_without_postings(new), {'quiet_cost'})
        self.assertTrue(FinanceRun.objects.filter(pk=old.pk).exists())
        self.assertTrue(month_books.only_counted(old, new, {'quiet_cost'}))
        self.assertFalse(month_books.only_counted(old, new, set()))

    def test_no_postings_is_not_assumed_when_the_read_does_not_say_so(self):
        for data in (self.quiet_books(complete=False),                      # partial month
                     self.quiet_books(issues={'income': 'unavailable'}),    # the profit and loss failed
                     self.quiet_books(counts={'trial': 4, 'accounts': 7}),  # no profit and loss read
                     self.quiet_books(period='2026-11')):                   # the figures stop before the month
            self.assertEqual(month_books.no_postings(data), set(), data['period'])
        self.assertEqual(month_books.no_postings(self.quiet_books()), {'6', '7'})

    def test_truncated_months_and_stale_readings_cannot_create_zeroes(self):
        data = self.quiet_books()
        quiet = next(a for a in data['accounts'] if a['id'] == '6')
        quiet['monthly'] = [None] * 9
        self.assertNotIn('6', month_books.no_postings(data))
        self.ledger_rules()
        self.read(self.quiet_books())
        mapping = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')['mapping']
        read = month_books.read_of(mapping)
        with patch('apps.finance.report_ledger.timezone.now', return_value=read.created_at + timedelta(days=1)):
            self.assertIsNone(month_books.current(self.lead, self.case, PERIOD))
            self.assertEqual(month_books.mapped_without_postings(mapping), {'quiet_cost'})
            self.assertIsNone(month_books.month_activity(mapping, mapping.result['rows'][0]['report_line'])['amount'])
            self.assertIn('quiet_cost,,NGN', month_books.trial_balance_csv(read))

    def test_an_incomplete_read_keeps_the_cost_account_unknown(self):
        self.ledger_rules()
        self.read(self.quiet_books(complete=False))
        mapping = month_books.prepare(self.lead, self.case, PERIOD, 'schedules')['mapping']
        self.assertIsNone(self.amounts(mapping)['quiet_cost'][0])
        self.assertEqual(month_books.mapped_without_postings(mapping), set())

    def test_without_a_read_there_is_no_mapping_and_no_zero(self):
        self.ledger_rules()
        with self.assertRaisesMessage(ValidationError, 'has not read the books'):
            month_books.prepare(self.lead, self.case, PERIOD, 'schedules')['mapping']
        self.assertFalse(FinanceRun.objects.filter(case=self.case, source__batch__evidence__source__startswith=month_books.ORIGIN).exists())
        self.assertEqual(month_books.no_postings({'period': PERIOD, 'accounts': []}), set())

    def test_without_the_ledger_rules_the_hub_says_what_to_set_and_links_to_it(self):
        self.read()
        shown = item(self.hub(), 'ledger')
        where = '/setup/rules/finance#ledger-sources'
        self.assertEqual((shown['action']['kind'], shown['action']['url']), ('where', where))
        self.assertIn('Chidi has read the books for October 2026', shown['needs']['text'])
        self.assertEqual(shown['needs']['items'][0]['state'], 'confirm')
        self.assertEqual((shown['needs']['items'][0]['title'], shown['needs']['items'][0]['url']), ('The ledger check rules', where))
        self.assertEqual(shown['needs']['where'], {'label': 'Open Setup › Finance rules', 'url': where})
        self.assertIsNone(shown['needs']['upload'])   # 18 Dec 2026: the structured file is not offered to Finance
        self.assertEqual(self.post('ledger/start').status_code, 422)
        self.assertEqual(self.chidi('ledger_source'), [])

    def test_a_finished_read_makes_the_records_at_once(self):
        """The hook in report_ledger.obtain: the reply from QuickBooks is replaced; everything after it is real."""
        self.ledger_rules()
        job = ReportPreparation.objects.create(actor=self.lead, case=self.case, period=PERIOD, kind='accounts', state='running', revision=1,
                                               available=timezone.now())
        with patch('apps.finance.intuit_connection.access_token', return_value='sample-access'), \
                patch('adapters.quickbooks_close.capture', return_value=books()) as reply:
            report_ledger.obtain(job)
        reply.assert_called_once()
        self.assertEqual(len(self.chidi('ledger_source')), 1)
        self.assertEqual(len(self.chidi('income_detail')), 1)
        self.assertTrue(FinanceRun.objects.filter(kind='mapping', source__batch__evidence__source__startswith=month_books.ORIGIN).exists())

    # --- the account mapping and the schedules ------------------------------------------------------------------------------------------

    def test_the_mapping_is_drafted_finance_confirms_it_then_the_schedules_start(self):
        self.read()
        prepared = self.post('schedules/prepare')
        self.assertEqual(prepared.status_code, 200, prepared.content[:400])
        run = FinanceRun.objects.filter(kind='mapping', source__batch__evidence__source__startswith=month_books.ORIGIN).get()
        self.assertEqual(run.source.actor_id, self.lead.pk)
        # anything the account maps do not place stays unmapped, for Finance to confirm; nothing is guessed
        travel = next(r for r in run.result['rows'] if r['account'] == 'travel')
        self.assertEqual((travel['mapping_key'], travel['report_line']), (None, None))
        detail, = self.chidi('income_detail')
        rows = json.loads(detail.body)['rows']
        self.assertEqual([(r['amount'], r['source_accounts']) for r in rows], [('-600.00', ['sales']), ('-400.00', ['sales'])])   # October only
        # a non-lead Finance member without finance.review cannot confirm the mapping
        member_shown = item(self.hub(self.member), 'schedules')
        self.assertEqual((member_shown['action']['kind'], member_shown['action']['label'], member_shown['action']['enabled']),
                         ('confirm', 'Confirm the account mapping', False))
        self.assertEqual(member_shown['action']['why'], 'Only the Finance Lead or a Finance reviewer named in the Finance rules confirms the mapping.')
        member_confirm = {k: member_shown['needs']['mapping'][k] for k in ('mapping_id', 'source_version', 'review_fingerprint')}
        self.assertEqual(self.post('schedules/confirm', user=self.member, **member_confirm).status_code, 403)
        self.assertTrue(month_books.unconfirmed(self.case, run))
        # the Finance Lead confirms the drafted account mapping directly on the monthly reports page
        shown = item(self.hub(), 'schedules')
        self.assertEqual((shown['action']['kind'], shown['action']['label'], shown['action']['enabled']), ('confirm', 'Confirm the account mapping', True))
        self.assertIn({'state': 'finance', 'title': 'Account travel', 'text': 'Not mapped. Finance to confirm.'}, shown['needs']['items'])
        self.assertEqual(self.post('schedules/start').status_code, 422)
        confirm_body = {k: shown['needs']['mapping'][k] for k in ('mapping_id', 'source_version', 'review_fingerprint')}
        confirmed = self.post('schedules/confirm', **confirm_body)
        self.assertEqual(confirmed.status_code, 200, confirmed.content[:400])
        redrawn = FinanceRun.objects.filter(kind='mapping', source=run.source).order_by('-pk').first()
        self.assertEqual(redrawn.source_id, run.source_id)
        self.assertFalse(month_books.unconfirmed(self.case, redrawn))
        ready = item(self.hub(), 'schedules')
        self.assertEqual((ready['action']['kind'], ready['action']['label']), ('start', 'Prepare the schedules'))
        started = self.post('schedules/start')
        self.assertEqual(started.status_code, 200, started.content[:400])
        work = FactoryWork.objects.get(pk=started.json()['work_id'])
        self.assertEqual((work.definition, work.request['kind']), ('finance-schedules/v1', 'income'))
        intake = json.loads(work.source_head.body)
        self.assertEqual((intake['evidence_id'], intake['parent_id']), (detail.pk, redrawn.pk))

    # --- the fixed asset register from a file -------------------------------------------------------------------------------------------

    def model(self, reading):
        self.enterContext(patch.dict('os.environ', {'OPENROUTER_MODEL': 'test-model', 'OPENROUTER_API_KEY': 'test-key'}))
        return self.enterContext(patch('apps.agents.register_reader.openrouter.completion', return_value=(reading, 'gen', 'test-model')))

    def upload(self, name, data, period=LATER):
        self.client.force_login(self.lead)
        return self.client.post(f'{self.url(period)}/hub/ppe/source', {'file': SimpleUploadedFile(name, data)})

    def test_an_excel_register_is_read_into_a_draft_that_finance_confirms_and_someone_else_reviews(self):
        serial = lambda day: (day - date(1899, 12, 30)).days
        data = xlsx([['Item', 'Category', 'Cost', 'Date bought', 'Disposed'],
                     ['Dell laptop', 'IT equipment', 450000, serial(date(2026, 9, 1)), None],
                     ['Office chairs', 'Furniture', 120000, serial(date(2026, 11, 10)), None],
                     ['Generator', 'Plant', 'about 2m', serial(date(2026, 8, 1)), None]], dates=(3,))
        from apps.agents import register_reader
        text = register_reader.text_of('register.xlsx', data)
        lines = text.splitlines()
        sent = self.model({'rows': [
            {'item': 'Dell laptop', 'category': 'IT equipment', 'cost': '450000', 'bought': '2026-09-01', 'disposed': None, 'quote': lines[1]},
            {'item': 'Office chairs', 'category': 'Furniture', 'cost': '120000', 'bought': '2026-11-10', 'disposed': None, 'quote': lines[2]},
            {'item': 'Generator', 'category': 'Plant', 'cost': '2000000', 'bought': '2026-08-01', 'disposed': None, 'quote': lines[3]}]})
        added = self.upload('register.xlsx', data)
        self.assertEqual(added.status_code, 201, added.content[:400])
        self.assertEqual(added.json()['unread'], 1)
        self.assertIn('2026-11-10', json.loads(sent.call_args.args[2])['document'])   # Excel dates are read as dates
        register = ScheduleWork.objects.get(pk=int(added.json()['source'][1:]))
        assets = {a['asset_id']: a for a in register.payload['assets']}
        self.assertEqual(set(assets), {'dell-laptop', 'office-chairs'})
        self.assertEqual((assets['dell-laptop']['opening_cost'], assets['dell-laptop']['opening_accumulated']), ('450000', None))
        self.assertEqual([(e['kind'], e['asset_id'], e['cost_delta']) for e in register.payload['events']], [('addition', 'office-chairs', '120000')])
        # depreciation is never read or set: PSL confirms it
        self.assertTrue(all(a[k] is None for a in assets.values() for k in ('life', 'residual', 'fraction')))
        self.assertEqual(register.payload['completeness'], 'partial')
        shown = item(self.hub(period=LATER), 'ppe')
        self.assertEqual((shown['needs'], shown['register']['source']), (None, added.json()['source']))
        self.assertEqual(shown['reading']['read'], 2)
        self.assertEqual(shown['reading']['unread'], [{'row': 3, 'text': lines[3], 'reason': 'The cost is not clear.'}])
        # Finance confirms Chidi's draft at the Register station; a second person reviews it
        started = self.post('ppe/start', period=LATER)
        self.assertEqual(started.status_code, 200, started.content[:400])
        work = FactoryWork.objects.get(pk=started.json()['work_id'])
        factory.run_until_wait(work.pk)
        self.assertEqual(item(self.hub(period=LATER), 'ppe')['station']['name'], 'Register')
        self.client.force_login(self.lead)
        read = self.client.get(f'/api/v1/work/{work.pk}/ppe-stations').json()
        sent = self.client.post(f'/api/v1/work/{work.pk}/station-record', {'station': 'register', 'expected_revision': read['expected_revision'],
                                'case_revision': read['case_revision']}, content_type='application/json')
        self.assertEqual(sent.status_code, 200, sent.content[:300])
        with self.assertRaises(PermissionDenied):
            ppe.review(self.lead, self.case.pk, register.pk, 'register', 'approve', self.f['e']['finance_review'].pk, 'My own check', rev(self.case))
        reviewed = ppe_review(self.f, register, 'register')
        self.assertNotEqual(reviewed.actor_id, register.actor_id)
        self.assertEqual(reviewed.verdict, 'approve')

    def test_a_pdf_register_is_read_and_an_unclear_row_is_listed_not_guessed(self):
        from reportlab.pdfgen.canvas import Canvas
        from apps.agents import register_reader
        out = io.BytesIO()
        canvas = Canvas(out)
        for n, line in enumerate(['Fixed asset register, November 2026', 'Projector | AV equipment | 85,000 | 12 Nov 2026',
                                  'Printer | Office equipment | 60,000 | 03/11/2026']):
            canvas.drawString(72, 760 - 20 * n, line)
        canvas.save()
        data = out.getvalue()
        lines = register_reader.text_of('register.pdf', data).splitlines()
        projector, printer = (next(line for line in lines if word in line) for word in ('Projector', 'Printer'))
        self.model({'rows': [
            {'item': 'Projector', 'category': 'AV equipment', 'cost': '85000', 'bought': '2026-11-12', 'disposed': None, 'quote': projector},
            {'item': 'Printer', 'category': 'Office equipment', 'cost': '60000', 'bought': '2026-11-03', 'disposed': None, 'quote': printer},
            {'item': 'Scanner', 'category': 'Office equipment', 'cost': '40000', 'bought': '2026-11-04', 'disposed': None, 'quote': 'Scanner | 40,000'}]})
        added = self.upload('register.pdf', data)
        self.assertEqual(added.status_code, 201, added.content[:400])
        register = ScheduleWork.objects.get(pk=int(added.json()['source'][1:]))
        self.assertEqual([a['asset_id'] for a in register.payload['assets']], ['projector'])
        self.assertEqual(register.payload['assets'][0]['category'], 'av-equipment')
        reading = item(self.hub(period=LATER), 'ppe')['reading']
        self.assertEqual([(u['row'], u['reason']) for u in reading['unread']], [
            (2, 'The date bought could be read either way round (day and month).'), (3, 'Chidi could not find this row in the file.')])

    def test_a_register_file_needs_the_register_rules_and_a_readable_row(self):
        self.model({'rows': [{'item': 'Desk', 'category': 'Furniture', 'cost': 'n/a', 'bought': '2026-11-02', 'disposed': None, 'quote': 'Desk,Furniture,n/a,2026-11-02'}]})
        refused = self.upload('register.csv', b'Item,Category,Cost,Date bought\nDesk,Furniture,n/a,2026-11-02\n')
        self.assertEqual(refused.status_code, 422)
        self.assertIn('could not read any asset', refused.content.decode())
        self.assertFalse(ScheduleWork.objects.filter(reference=f'asset-register-{LATER}').exists())
        self.assertEqual(self.upload('register.docx', b'not a register').status_code, 422)

    # --- who may do it ------------------------------------------------------------------------------------------------------------------

    def test_a_pmo_member_cannot_trigger_any_of_it(self):
        from apps.identity import staff, teams
        self.ledger_rules()
        self.read()
        team = teams.create_team(self.f['actor'], self.case.pk, 'pmo-lead', 'Books check pmo')
        _, token = staff.invite_person(self.f['actor'], self.case.pk, 'books-pmo', 'books-pmo', 'books-pmo@example.invalid', rev(self.case),
                                      role='pmo-lead', mode='lead', team_id=team.pk)
        pmo = staff.accept(token, 'synthetic-department-password')
        before = Evidence.objects.count()
        self.client.force_login(pmo)
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        for tail in ('ledger/start', 'schedules/prepare', 'schedules/confirm'):
            body = {'mapping_id': 1, 'source_version': 1, 'review_fingerprint': '0' * 64} if tail == 'schedules/confirm' else {}
            self.assertEqual(self.post(tail, pmo, **body).status_code, 404, tail)
        self.assertEqual(self.client.post(f'{self.url(LATER)}/hub/ppe/source', {'file': SimpleUploadedFile('r.csv', b'Item\n')}).status_code, 404)
        self.assertIsNone(month_books.offer(pmo, self.case, PERIOD, 'ledger'))
        self.assertEqual(Evidence.objects.count(), before)

    # --- the smaller fixes --------------------------------------------------------------------------------------------------------------

    def test_the_page_opens_on_the_organisation_and_workspace_names_are_distinct(self):
        for title in ('Aardvark app', 'Ogun Fresh Farms · order and delivery app', 'Ogun Fresh Farms · order and delivery app'):
            Case.objects.create(kind='project', title=title, tenant=self.case.tenant, synthetic=True)
        self.client.force_login(self.lead)
        spaces = self.client.get('/api/v1/finance/reports').json()['finance']
        self.assertEqual(spaces[0]['id'], str(self.case.pk))   # the organisation's own workspace, before any project
        names = [s['name'] for s in spaces]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(sum(n.startswith('Ogun Fresh Farms · order and delivery app') for n in names), 2)

    def test_a_waiting_report_names_what_it_waits_for(self):
        ready = {key: False for key in month_hub.INPUTS}
        waiting = month_hub.report_item(self.lead, self.case, PERIOD, 'accounts', ready, {}, [{'kind': 'accounts', 'state': 'waiting', 'revision': 1}])
        # 23 Dec 2026: the accounts wait for the ledger checks and a read of the month only, and a waiting preparation does not hide that
        self.assertEqual(waiting['text'], 'Needs the ledger checks and a complete read of October 2026 from QuickBooks.')
        self.assertEqual(waiting['holds'], ['Ledger checks'])
        running = month_hub.report_item(self.lead, self.case, PERIOD, 'accounts', ready, {}, [{'kind': 'accounts', 'state': 'running', 'revision': 1}])
        self.assertEqual(running['text'], 'Chidi is preparing this from the available records.')
        done = month_hub.report_item(self.lead, self.case, PERIOD, 'receivables', ready, {}, [{'kind': 'receivables', 'state': 'waiting', 'revision': 1}])
        self.assertEqual(done['text'], 'Chidi needs the unpaid invoices, the payments against them and the accounts that hold what customers '
                                       'owe. Open it to see what is still missing.')


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class PressReadsFirst(TestCase):
    """2 January 2027: "Prepare the draft" reads QuickBooks, when the reading is not from today, before the draft and never after it.
    The ledger check is really approved, the press goes through the API and Chidi's worker does the rest; QuickBooks' reply is replaced."""
    setUp = MonthBooksTests.setUp
    read = MonthBooksTests.read
    ledger_rules = MonthBooksTests.ledger_rules
    url = MonthBooksTests.url

    @staticmethod
    def month():
        """The month's read, with an income account QuickBooks gives every month for, so a draft has something to hold."""
        data = books()
        data['accounts'][0]['monthly'] = ['0.00'] * 10
        return data
    hub = MonthBooksTests.hub
    post = MonthBooksTests.post
    month_line = MonthBooksTests.month_line
    confirmer = MonthBooksTests.confirmer
    review_rules = MonthBooksTests.review_rules
    detail = MonthBooksTests.detail
    command = MonthBooksTests.command
    finished_month = MonthBooksTests.finished_month
    later = MonthBooksTests.later
    stay_connected = MonthBooksTests.stay_connected
    rich_month = MonthBooksTests.rich_month

    @contextmanager
    def next_day(self):
        """An approved month, looked at a day later: the card, the press, then the worker. Only private file storage is stood in for."""
        objects = {}
        for target, operation in (('put', objects.__setitem__), ('read', objects.__getitem__)):
            self.enterContext(patch('adapters.case_uploads.' + target, side_effect=operation))
        self.stay_connected()
        self.finished_month(self.month())
        with self.later(days=1):
            yield

    @contextmanager
    def quickbooks(self, data=None, *, fails=None, token='sample-access', during=None):
        def capture(*args, **kwargs):
            self.assertFalse(ReportEdition.objects.filter(version__gt=self.versions).exists())   # read first, draft after
            if during:
                during()
            if fails:
                raise fails
            return data or self.month()
        self.versions = ReportEdition.objects.count()
        access = {'side_effect': token} if isinstance(token, Exception) else {'return_value': token}
        with patch('apps.finance.intuit_connection.access_token', **access), \
                patch('adapters.quickbooks_close.capture', side_effect=capture) as reply, \
                patch('apps.agents.finance_preparation.route', side_effect=AssertionError('no AI request for a press')):
            yield reply

    def card(self, key='accounts'):
        return item(self.hub(), key)

    def press(self, kind='accounts', pin=None):
        pin = pin or self.card(kind)['pin']
        self.client.force_login(self.lead)
        response = self.client.post(f'{self.url()}/draft/{kind}', {'pin': pin}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content[:400])
        return response.json()

    def job(self, kind='accounts'):
        return ReportPreparation.objects.get(case=self.case, period=PERIOD, kind=kind)

    def run_worker(self):
        while preparation.process():
            pass

    def latest(self):
        return ReportLedgerReading.objects.filter(case=self.case).latest('pk')

    def test_the_same_figures_are_read_once_before_the_draft_and_the_month_stays_finished(self):
        with self.next_day():
            before = self.latest()
            with self.quickbooks() as reply:
                self.press()
                reply.assert_not_called()   # nothing slow inside the press
                self.run_worker()
            reply.assert_called_once()
            self.assertGreater(self.latest().pk, before.pk)
            self.assertEqual((ReportEdition.objects.filter(kind='accounts').count(), self.job().state), (1, 'draft'))
            self.assertEqual(self.card('ledger')['state'], 'ready')
            row = ReportEdition.objects.get(kind='accounts')
            self.assertFalse(generation.outdated(row))

    def test_changed_figures_make_no_draft_and_say_what_to_do(self):
        moved = self.month()
        moved['accounts'][0]['closing'], moved['accounts'][1]['closing'] = '-1100.00', '300.00'
        with self.next_day():
            shown = self.latest()
            with self.quickbooks(moved):
                self.press()
                self.run_worker()
            self.assertGreater(self.latest().pk, shown.pk)
            self.assertFalse(ReportEdition.objects.exists() or ReportInput.objects.exists())
            day = timezone.localtime(shown.created_at)
            words = (f'QuickBooks’ figures for October 2026 changed since they were read on {day.day} {day:%B %Y}. '
                     'Check the new figures first, under Ledger checks.')
            self.assertEqual(preparation.check(self.lead, self.case.pk, PERIOD, 'accounts')['message'],
                             'No draft was made. ' + words + ' To try again, use the report’s card on the monthly Finance page.')
            card = self.card()
            self.assertEqual((card['text'], card['action']), (words, None))
            self.assertEqual(self.card('ledger')['action']['label'], 'Check the new figures')

    def test_reading_the_books_under_a_review_says_what_frees_it(self):
        with self.next_day():
            with self.quickbooks():
                self.press()
                self.run_worker()
            row = ReportEdition.objects.get(kind='accounts')
            view = reports.read(self.lead, row)
            self.client.force_login(self.lead)
            sent = self.client.post(f'/api/v1/finance/reports/{self.case.pk}/edition/{row.pk}',
                                    {'action': 'submitted', 'note': 'Please check', 'pin': view['pin']}, content_type='application/json')
            self.assertEqual(sent.status_code, 200, sent.content[:400])
            kept = self.latest().pk
            asked = preparation.request_run(self.lead, self.case.pk, PERIOD, 'accounts', refresh_books=True)
            self.assertEqual(asked['message'], 'The books were not read. Version 1 of the management accounts is waiting for review. '
                                               'Approve or return it first, then read the books again.')
            self.assertEqual(self.latest().pk, kept)

    def test_books_that_cannot_be_read_keep_the_reading_and_draft_nothing(self):
        with self.next_day():
            kept = self.latest()
            pin = self.card()['pin']
            day = timezone.localtime(kept.created_at)
            for reply, words in ((dict(fails=qb.Unavailable('rate_limit')), report_ledger.ERRORS['rate_limit']),
                                 (dict(token=ValidationError('Intuit is unavailable.')), report_ledger.ERRORS['unavailable'])):
                with self.quickbooks(**reply):
                    self.press(pin=pin)
                    self.run_worker()
                reason = self.job().findings['press']['reason']
                self.assertTrue(reason.startswith('No draft was made. Chidi could not read QuickBooks on '), reason)
                self.assertTrue(reason.endswith(f'{words} The reading of {day.day} {day:%B %Y} is kept.'), reason)
                self.assertEqual((self.latest().pk, ReportEdition.objects.count(), ReportInput.objects.count()), (kept.pk, 0, 0))
                card = self.card()
                self.assertIn(reason, card['text'])
                self.assertEqual((card['pin'], card['action']['label']), (pin, 'Prepare the draft'))

    def test_a_connection_that_lapsed_says_who_reconnects_it(self):
        with self.next_day():
            self.press()
            oauth.IntuitConnection.objects.update(status='reconnect_required')
            with self.quickbooks() as reply:
                self.run_worker()
            reply.assert_not_called()
            self.assertIn(report_ledger.ERRORS['reconnect'], self.job().findings['press']['reason'])

    def test_an_ordinary_preparation_still_stores_its_failed_read(self):
        with self.next_day():
            kept = self.latest()
            preparation.request_run(self.lead, self.case.pk, PERIOD, 'accounts', refresh_books=True)
            job, _ = preparation.claim()
            with self.quickbooks(fails=qb.Unavailable('rate_limit')):
                self.assertEqual(report_ledger.obtain(job), 'rate_limit')
            self.assertGreater(self.latest().pk, kept.pk)
            self.assertEqual(self.latest().payload, {'error': 'rate_limit'})

    def test_a_restart_after_the_read_drafts_once_without_reading_again(self):
        with self.next_day():
            self.press()
            job, _ = preparation.claim()
            with self.quickbooks() as reply:
                report_ledger.obtain(job)   # the read is stored, then the worker stops
                ReportPreparation.objects.filter(pk=job.pk).update(available=timezone.now())
                self.run_worker()
            reply.assert_called_once()
            self.assertEqual((ReportEdition.objects.count(), self.job().state), (1, 'draft'))

    def test_a_confirmed_mapping_is_not_asked_for_again_after_the_days_read(self):
        data = self.month()
        data['accounts'] += asset_accounts()
        data['controls'] = {'values': {'fixed_assets': '1700.00'}, 'checks': {'assets': True}}
        objects = {}
        for target, operation in (('put', objects.__setitem__), ('read', objects.__getitem__)):
            self.enterContext(patch('adapters.case_uploads.' + target, side_effect=operation))
        self.stay_connected()
        self.finished_month(data)
        self.rich_month()
        with self.later(days=1):
            before = item(self.hub(), 'schedules')
            with self.quickbooks(data) as reply:
                self.press()
                self.run_worker()
            reply.assert_called_once()
            self.assertEqual(self.job().state, 'draft', self.job().findings)
            after = item(self.hub(), 'schedules')
            self.assertEqual((after['state'], after['action']), (before['state'], before['action']))
