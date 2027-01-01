"""Chidi drafts the month's cash forecast from the books and the issued invoices; Finance adds rows.

Real services and PostgreSQL, the real organisation grant, invoice issue and forecast line. QuickBooks is never called: the month's read is
stored as the report preparation stores it. Every name and amount is made up.
"""
import json
from datetime import datetime, time, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.models import Evidence
from apps.finance import forecast, intuit_connection as oauth, invoices, month_forecast, month_hub, report_ledger
from apps.finance.models import FinanceMonthWork, ForecastRun, ForecastScenario, InvoiceIssue
from apps.finance.report_calculations import period_after, period_start
from apps.finance.report_models import ReportLedgerReading
from apps.identity.factory_access import LEAD_ACTIONS
from apps.identity.services import can
from apps.policy import organisation_rules
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import register_reference, transition
from apps.workflows import factory, factory_forecast
from apps.workflows.models import FactoryWork

from . import settlement_helpers as settlement
from . import test_intuit_connection as grants
from .billing_helpers import evidence, policy
from .helpers import activate, admit_department, rev, setup_case
from .obligation_helpers import issue_identified

TODAY = timezone.localdate()
PERIOD = period_after(TODAY.replace(day=1), -1)
START = period_start(period_after(period_start(PERIOD), 1))
CLOSED = START - timedelta(days=1)


def account(key, number, name, kind, closing):
    return dict(id=key, name=name, number=number, unique=True, type=kind, opening=None, closing=closing, monthly=[], journal=None)


def books(*, complete=True, savings=None, period=PERIOD):
    closed = period_start(period_after(period_start(period), 1)) - timedelta(days=1)
    return dict(period=period, lane='company', start=period + '-01', through=(closed if complete else closed - timedelta(days=10)).isoformat(),
                complete=complete, issues={}, counts=dict(trial=3, accounts=3), sales=[], accounts=[
                    account('1', '1010', 'Sample operating account', 'Bank', '1000.00'),
                    account('2', '1020', 'Sample savings account', 'Bank', savings),
                    account('3', '4000', 'Sample sales', 'Income', '-900.00')])


@override_settings(CSRF_TRUSTED_ORIGINS=[grants.ORIGIN])
class MonthForecastBase(TestCase):
    """The set-up and helpers, shared with the walk to approval (tests/test_forecast_approval.py)."""

    def setUp(self):
        actor, project, coverage, prep, proof = settlement.fixture()
        self.project, self.coverage = project, coverage
        self.issuer, self.proof = actor, proof
        # Date this synthetic issuance before both closing dates exercised below.
        issued = datetime.combine(period_start(PERIOD) - timedelta(days=1), time.min, timezone.get_current_timezone())

        def date_issue(instance, add):
            instance.created_at = issued
            return issued

        with patch.object(InvoiceIssue._meta.get_field('created_at'), 'pre_save', date_issue):
            # Due yesterday, as the other samples, but never before the forecast starts: on the 1st that would be a gap of its own.
            invoice = invoices.draft(actor, project.pk, prep.pk, 'INV-EXAMPLE', max(TODAY - timedelta(days=1), START), rev(project))
            self.issue = issue_identified(actor, project, invoice, proof)
        self.admin, self.case = setup_case(username='forecast-owner')
        self.lead, self.member = admit_department(self.admin, self.case, 'finance-lead', member=True)
        self.enterContext(patch.dict('os.environ', dict(grants.CFG, PSL_QBO_TENANT=self.case.tenant)))
        organisation_rules.register(self.admin, self.case, self.admin)
        self.connection = oauth.IntuitConnection.objects.create(home=self.case, status='connected', configuration=oauth.fingerprint(oauth.options()),
                                                                refresh_until=timezone.now() + timedelta(days=2))
        self.configure()

    # --- the rules PSL sets, on made-up terms -------------------------------------------------------------------------------------------

    def configure(self):
        a, c = self.admin, self.case
        fixture = json.loads((settings.BASE_DIR / 'fixtures/finance-forecast.json').read_text(encoding='utf-8'))
        owner = evidence(a, c, 'policy_decision', 'Synthetic explicit forecast policy decision')
        role = register_reference(a, c.pk, 'forecast:finance-role', 'schema:psl/role-assignment/v1', {'role': 'Finance', 'user_id': self.lead.pk}, owner.pk)
        activate(a, c, 'D05.role_principal_assignments', [role.ref], owner)
        policy(a, c, 'D05.decision_action_matrix', {'finance': [
            {'purpose': p, 'role': 'Finance', 'actions': ['approve', 'return', 'reject'], 'allow_preparer_review': False}
            for p in ['forecast', 'forecast_rollover', 'forecast_priority']]})
        oracle = evidence(a, c, 'forecast_oracle', json.dumps(fixture['method']['oracles']))
        policy(a, c, 'D10.forecast_inclusion_rule_id', dict(fixture['method'], oracle_evidence_id=oracle.pk, opening_max_age_days=1))
        value = json.loads((settings.BASE_DIR / 'fixtures/factory-forecast.json').read_text(encoding='utf-8'))
        value.pop('classification')
        # As on production: the saved rule names no one, and the Finance role on the workspace says who prepares and sends.
        value.update(provider='synthetic_factory_v1', preparer_id=None, executor_id=None)
        self.enterContext(patch('apps.policy.execution_settings.organisation_setting', return_value=True))
        profile = draft_operator_policy(a, c.pk, 'OPS.factory_forecast_execution', value, owner.pk, timezone.now() - timedelta(seconds=1))
        transition(a, profile.pk, 'validated')
        transition(a, profile.pk, 'active')

    # --- helpers --------------------------------------------------------------------------------------------------------------------------

    def read(self, data=None):
        data = data or books()
        tag = report_ledger.grant(self.lead, self.case)[2]
        return ReportLedgerReading.objects.create(case=self.case, actor=self.lead, period=data['period'], lane='company', grant=tag, payload=data,
                                                  fingerprint=report_ledger.fingerprint(self.case, data['period'], 'company', tag, data))

    def card(self, user=None, period=PERIOD):
        """The forecast card with the ledger checks done (the hub holds the report until then)."""
        self.client.force_login(user or self.lead)
        with patch('apps.finance.month_hub.SETTING', {**__import__('apps.finance.month_hub', fromlist=['x']).SETTING,
                                                       'needs': {'accounts': [], 'units': [], 'receivables': [], 'forecast': []}}):
            response = self.client.get(f'/api/v1/finance/reports/{self.case.pk}/month/{period}')
        self.assertEqual(response.status_code, 200, response.content[:400])
        return next(r for r in response.json()['hub']['reports'] if r['key'] == 'forecast')

    def start(self, user=None, period=PERIOD):
        self.client.force_login(user or self.lead)
        return self.client.post(f'/api/v1/finance/reports/{self.case.pk}/month/{period}/hub/forecast/start', {}, content_type='application/json')

    def started(self, period=PERIOD):
        response = self.start(period=period)
        self.assertEqual(response.status_code, 200, response.content[:500])
        return FactoryWork.objects.get(pk=response.json()['work_id'])

    def stations(self, work, user=None):
        self.client.force_login(user or self.lead)
        response = self.client.get(f'/api/v1/work/{work.pk}/forecast-stations')
        self.assertEqual(response.status_code, 200, response.content[:500])
        return response.json()

    def save_inputs(self, work, payload, user=None):
        read = self.stations(work)
        self.client.force_login(user or self.lead)
        return self.client.post(f'/api/v1/work/{work.pk}/station-record', {'station': 'inputs', 'expected_revision': read['expected_revision'],
                                'case_revision': read['case_revision'], 'payload': payload}, content_type='application/json')

    def row(self, **changes):
        return {'direction': 'out', 'what': 'Sample office rent', 'amount': '250', 'expected_on': (START + timedelta(days=9)).isoformat(),
                'why': 'Due under the sample lease', **changes}

    def run_of(self, work):
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        return ForecastRun.objects.filter(case=self.case).order_by('-pk').first()



class MonthForecastTests(MonthForecastBase):
    # --- the draft --------------------------------------------------------------------------------------------------------------------------

    def test_the_card_offers_the_start_and_the_draft_comes_from_the_read_and_the_invoices(self):
        self.read()
        before = Evidence.objects.count()
        card = self.card()
        self.assertEqual((card['state'], card['action']['kind'], card['action']['label']), ('ready_to_start', 'start', 'Start the forecast'))
        self.assertEqual(card['text'], month_forecast.basis_line(START))
        self.assertEqual(Evidence.objects.count(), before)   # opening the page writes nothing
        work = self.started()
        scenario = ForecastScenario.objects.get(case=self.case)
        payload = scenario.payload
        self.assertEqual((payload['as_of'], payload['months']), (START.isoformat(), month_forecast.months(PERIOD)))
        self.assertEqual(len(payload['months']), 3)
        self.assertEqual([(o['account'], o['amount'], o['observed_on']) for o in payload['openings']],
                         [('1010', '1000.00', START.isoformat()), ('1020', None, START.isoformat())])   # no balance stays unknown
        self.assertEqual((payload['coverage']['outflows'], payload['coverage']['inflows']), ('unknown', 'partial'))
        self.assertIn(month_forecast.NO_PAYMENTS, payload['coverage']['omissions'])
        # the project invoice is one item, other money in (a receivable must be on the forecast's own case)
        refs = [(i['kind'], i['source_ref'], i['issue_id'], i['amount']) for i in payload['items']]
        self.assertEqual(refs, [('other_inflow', f'invoice:{self.issue.pk}', None, refs[0][3])])
        self.assertEqual(float(refs[0][3]), float(self.issue.invoice.amount))
        self.assertEqual(FinanceMonthWork.objects.get(case=self.case, period=PERIOD, input='forecast').work_id, work.pk)
        run = self.run_of(work)
        self.assertIsNotNone(run, work.finding)
        first = run.result['periods'][0]
        self.assertEqual((first['opening'], first['outflow'], first['closing']), (None, None, None))
        read = self.stations(work)
        self.assertEqual(read['basis'], month_forecast.basis_line(START))
        self.assertEqual([o['label'] for o in read['inputs']['openings']], ['Sample operating account', 'Sample savings account'])
        self.assertTrue(read['inputs']['items'][0]['label'].startswith(f'Invoice {self.issue.number.number}'))
        self.assertIsNone(read['inputs']['money_out_known'])
        self.assertTrue(all(week['outflow'] is None for week in read['weeks']))

    def test_the_open_forecasts_card_speaks_plainly_and_names_what_to_do(self):
        self.read()
        work = self.started()
        self.run_of(work)
        card = self.card()
        self.assertEqual((card['state'], card['text']), ('needs_you', 'Check Chidi’s cash in and out, then save the inputs.'))
        with patch('apps.finance.month_hub._row', lambda actor, w: (w, {'state': 'Await native readiness', 'needs_me': False, 'owner': '',
                                                                        'next_action': 'Exact configured human forecast approval is required'})), \
                patch('apps.workflows.line_stations.progress', side_effect=ValidationError('native binding')):
            self.assertEqual(self.card()['text'], 'Open the forecast to see where it is.')

    def test_pressing_twice_opens_the_same_work(self):
        self.read()
        first = self.start().json()
        again = self.start().json()
        self.assertEqual((again['work_id'], again['created']), (first['work_id'], False))
        self.assertEqual((FactoryWork.objects.filter(definition=factory_forecast.DEFINITION).count(), ForecastScenario.objects.count()), (1, 1))
        self.assertEqual(self.card()['action']['url'], f'/work/{first["work_id"]}')

    def assert_nothing_recorded(self, response, words):
        self.assertEqual(response.status_code, 422, response.content[:400])
        self.assertIn(words, response.content.decode())
        self.assertFalse(ForecastScenario.objects.exists() or FactoryWork.objects.filter(definition=factory_forecast.DEFINITION).exists())
        self.assertFalse(Evidence.objects.filter(case=self.case, kind__in=['forecast_opening', 'forecast_input', 'forecast_receivables']).exists())

    def test_a_start_still_in_the_future_is_refused_in_plain_words(self):
        current = TODAY.strftime('%Y-%m')
        data = dict(books(), period=current)
        self.read(data)
        card = self.card(period=current)
        self.assertIsNone(card['action'])
        self.assertIn('This forecast can start on', card['text'])
        self.assert_nothing_recorded(self.start(period=current), 'This forecast can start on')

    def test_without_a_usable_read_there_is_no_button_and_the_api_refuses(self):
        card = self.card()
        self.assertIsNone(card['action'])
        self.assertIsNone(card['needs'])
        self.assert_nothing_recorded(self.start(), 'has not read the books')
        self.read()
        self.connection.delete()   # QuickBooks switched off
        self.assertIsNone(self.card()['action'])
        self.assert_nothing_recorded(self.start(), 'has not read the books')

    def test_a_read_made_before_the_month_closed_is_not_used(self):
        self.read(books(complete=False))
        card = self.card()
        self.assertIsNone(card['action'])
        self.assertIn('Read the books again', card['text'])
        self.assert_nothing_recorded(self.start(), 'Read the books again')

    # --- which month a forecast belongs to --------------------------------------------------------------------------------------------

    def test_the_next_month_offers_its_own_start_and_a_supplied_forecast_is_found_as_before(self):
        earlier = period_after(period_start(PERIOD), -1)
        self.read(books(period=earlier))
        first = self.started(earlier)
        # the draft starts in PERIOD's month, and still belongs to the month it was made on
        scenario = ForecastScenario.objects.get()
        self.assertEqual((scenario.payload['months'][0], month_forecast.period_of(scenario)), (PERIOD, earlier))
        card = self.card()
        self.assertIsNone(card['action'])
        self.assertIn('once it has read them', card['text'])
        self.read()
        card = self.card()
        self.assertEqual((card['state'], card['action']['label']), ('ready_to_start', 'Start the forecast'))
        second = self.started()
        self.assertNotEqual(second.pk, first.pk)
        self.assertEqual(self.card(period=earlier)['action']['url'], f'/work/{first.pk}')
        self.assertEqual(self.card()['action']['url'], f'/work/{second.pk}')
        # the same figures supplied by a person belong to the month they start in
        proof = evidence(self.lead, self.case, 'forecast_input', json.dumps(scenario.payload))
        supplied = forecast.capture(self.lead, self.case.pk, 'sample-supplied', proof.pk, 'Synthetic supplied forecast', rev(self.case))
        self.assertEqual(month_forecast.period_of(supplied), PERIOD)
        self.assertIn(f'f{supplied.pk}', [c['ref'] for c in month_hub.candidates(self.case, PERIOD, 'forecast')])
        self.assertNotIn(f'f{supplied.pk}', [c['ref'] for c in month_hub.candidates(self.case, earlier, 'forecast')])

    # --- the rows Finance adds -----------------------------------------------------------------------------------------------------------

    def test_home_workspace_uses_the_opening_balance_without_relaxing_supplied_forecasts(self):
        actor, home = self.issuer, self.project
        receipt, lot = settlement.receipt(actor, home, '1.00')
        settlement.assign(actor, home, receipt, self.coverage, self.proof)
        settlement.allocate(actor, home, lot, self.issue, '1.00', self.proof)
        # Use this invoice's own workspace for the monthly opening.
        read = self.read()
        with patch('apps.finance.month_books.current', return_value=({}, read)):
            scenario = month_forecast.prepare(self.lead, home, PERIOD)
        row, = scenario.payload['items']
        self.assertEqual((row['kind'], Decimal(row['amount'])), ('receivable', self.issue.invoice.amount))
        with self.assertRaisesMessage(ValidationError, 'exceeds'):
            forecast.capture(self.lead, home.pk, 'manual', scenario.evidence_id, 'Manual current forecast', rev(home))

    def test_project_collection_after_close_does_not_reduce_opening_receivables(self):
        actor, project = self.issuer, self.project
        receipt, lot = settlement.receipt(actor, project, '1.00')
        settlement.assign(actor, project, receipt, self.coverage, self.proof)
        settlement.allocate(actor, project, lot, self.issue, '1.00', self.proof)
        self.read()
        scenario = month_forecast.prepare(self.lead, self.case, PERIOD)
        self.assertEqual(Decimal(scenario.payload['items'][0]['amount']), self.issue.invoice.amount)
        later = month_forecast._outstanding_at(self.issue, timezone.now() + timedelta(seconds=1))
        self.assertEqual(later, self.issue.invoice.amount - 1)

    def test_unreconciled_planner_blocks_replacement_without_writing_evidence(self):
        from apps.documents.contracts import digest
        from apps.workflows.models import FactoryActivity, FactoryAttempt

        self.read()
        work = self.started()
        activity = FactoryActivity.objects.create(work=work, key=digest(['pending', work.pk]), kind='ACT03',
                                                  plan_revision=work.plan_revision, status='running')
        FactoryAttempt.objects.create(activity=activity, number=1, phase='started', fence=work.fence,
                                      observation={}, result={'schema': 'factory-provider-request/v1', 'operation_key': activity.key})
        before = Evidence.objects.count()
        response = self.save_inputs(work, {'changes': [], 'added': [self.row()]})
        self.assertEqual(response.status_code, 422, response.content[:400])
        self.assertIn('planning response', response.json()['message'])
        self.assertEqual(Evidence.objects.count(), before)
        self.assertEqual(ForecastScenario.objects.count(), 1)

    def test_late_input_cannot_replace_a_newer_scenario(self):
        self.read()
        work = self.started()
        original = ForecastScenario.objects.get()
        self.run_of(work)
        proof = evidence(self.lead, self.case, 'forecast_input', json.dumps(dict(original.payload, entity='updated')))
        latest = forecast.capture(self.lead, self.case.pk, original.reference, proof.pk, 'Revised entity', rev(self.case))
        before = Evidence.objects.count()
        response = self.save_inputs(work, {'changes': [], 'added': [self.row()]})
        self.assertIn(response.status_code, (409, 422))
        self.assertEqual(ForecastScenario.objects.latest('number'), latest)
        self.assertEqual(Evidence.objects.count(), before)

    def test_last_day_of_three_month_horizon_and_exact_amount(self):
        from apps.workflows.finance_forecast_records import weeks

        amount = '123456789012345678901234.12345678'
        self.assertEqual(month_forecast.number(Decimal(amount)), amount)
        result = {'as_of': '2026-07-01', 'periods': [{'month': m, 'opening': '0'} for m in ('2026-07', '2026-08', '2026-09')],
                  'items': [{'kind': 'other_inflow', 'expected_on': '2026-09-30', 'residual': '19'}]}
        result['periods'][0]['opening'] = amount
        last = weeks(result)[-1]
        later = weeks(dict(result, as_of='2026-06-24'))
        self.assertEqual((later[0]['from'], later[-1]), ('2026-07-01', last))
        self.assertEqual((last['week'], last['to'], last['closing']), (14, '2026-09-30', '123456789012345678901253.12345678'))

    def test_added_rows_reach_the_calculation_and_the_earlier_version_stays(self):
        self.read(books(savings='500.00'))
        work = self.started()
        self.run_of(work)
        saved = self.save_inputs(work, {'changes': [], 'added': [self.row(), self.row(direction='in', what='Sample grant', amount=None)]})
        self.assertEqual(saved.status_code, 200, saved.content[:500])
        self.assertEqual(list(ForecastScenario.objects.order_by('number').values_list('number', flat=True)), [1, 2])
        run = self.run_of(work)
        self.assertEqual(run.scenario.number, 2)
        first = run.result['periods'][0]
        self.assertEqual((Decimal(first['opening']), Decimal(first['outflow'])), (1500, 250))
        self.assertEqual([p['outflow'] for p in run.result['periods'][1:]], [None, None])
        self.assertIsNone(first['inflow'])   # an added amount that is not known yet stays unknown
        read = self.stations(work)
        added = [i for i in read['inputs']['items'] if i['added']]
        self.assertEqual([(i['label'], i['amount']) for i in added], [('Sample office rent', '250'), ('Sample grant', None)])
        self.assertTrue(all(i['owner'] for i in read['inputs']['items']))
        self.assertIsNotNone(read['inputs_saved'])
        # sending the same rows again makes no new version; leaving one out removes it
        keep = {'key': added[0]['key'], **self.row()}
        both = [keep, {'key': added[1]['key'], **self.row(direction='in', what='Sample grant', amount=None)}]
        self.assertEqual(self.save_inputs(work, {'changes': [], 'added': both}).status_code, 200)
        self.assertEqual(ForecastScenario.objects.count(), 2)
        self.assertEqual(self.save_inputs(work, {'changes': [], 'added': [keep]}).status_code, 200)
        self.assertEqual([i['label'] for i in self.stations(work)['inputs']['items'] if i['added']], ['Sample office rent'])
        self.assertEqual(ForecastScenario.objects.count(), 3)

    def test_an_added_row_outside_the_forecast_or_without_a_reason_is_refused(self):
        self.read()
        work = self.started()
        self.run_of(work)
        for row in (self.row(expected_on=CLOSED.isoformat()), self.row(why=' '), self.row(what=''), self.row(direction='sideways')):
            response = self.save_inputs(work, {'changes': [], 'added': [row]})
            self.assertEqual(response.status_code, 422)
            if row['direction'] == 'sideways':
                self.assertEqual(response.json()['code'], 'invalid_input')  # the request schema rejects this before the service
        self.assertEqual(ForecastScenario.objects.count(), 1)

    # --- months nothing is recorded for -----------------------------------------------------------------------------------------------

    def in_month(self, n):
        return (period_start(month_forecast.months(PERIOD)[n]) + timedelta(days=9)).isoformat()

    def flows(self, work, key):
        return [p[key] for p in self.run_of(work).result['periods']]

    def test_one_payment_in_the_first_month_leaves_the_others_unknown_and_nil_settles_one(self):
        self.read(books(savings='500.00'))
        with patch('apps.finance.signed_billing.due', return_value=START + timedelta(days=4)):
            work = self.started()
        invoice = float(self.issue.invoice.amount)
        # the invoice falls in the first month: the later months have no money in on record, so they are unknown
        first_in, *later_in = self.flows(work, 'inflow')
        self.assertEqual((float(first_in), later_in), (invoice, [None, None]))
        rent = self.row()
        self.assertEqual(self.save_inputs(work, {'changes': [], 'added': [rent]}).status_code, 200)
        self.assertEqual(self.flows(work, 'outflow'), ['250', None, None])
        closing = self.flows(work, 'closing')
        self.assertEqual((float(closing[0]), closing[1:]), (1500 + invoice - 250, [None, None]))
        read = self.stations(work)
        self.assertEqual([i['why'] for i in read['inputs']['items'] if i['added']], [rent['why']])  # the page sends it back on the next save
        asks = read['asks']
        names = [f'{period_start(m):%B %Y}' for m in month_forecast.months(PERIOD)[1:]]
        self.assertIn(f'No money out recorded for {names[0]} and {names[1]}. Add a payment for each, or add ₦0 where you expect none.', asks)
        # nothing expected in the second month, both ways: that month is 0 and its closing known; the third stays unknown
        nil = [self.row(what=f'Sample nil {d}', direction=d, amount='0', expected_on=self.in_month(1), why='None expected') for d in ('in', 'out')]
        saved = self.save_inputs(work, {'changes': [], 'added': [{'key': 'added-1', **rent}, *nil]})
        self.assertEqual(saved.status_code, 200, saved.content[:500])
        self.assertEqual((self.flows(work, 'inflow')[1:], self.flows(work, 'outflow')[1:]), (['0', None], ['0', None]))
        closing = self.flows(work, 'closing')
        self.assertEqual((Decimal(closing[1]), closing[2]), (Decimal(closing[0]), None))
        self.assertIn(f'No money out recorded for {names[1]}. Add a payment, or add ₦0 if you expect none.', self.stations(work)['asks'])

    def test_an_invoice_overdue_before_the_start_asks_for_a_date_and_is_never_nothing(self):
        self.read(books(savings='500.00'))
        overdue = CLOSED - timedelta(days=5)
        with patch('apps.finance.signed_billing.due', return_value=overdue):
            work = self.started()
        item = ForecastScenario.objects.get().payload['items'][0]
        self.assertEqual((item['expected_on'], float(item['amount'])), (overdue.isoformat(), float(self.issue.invoice.amount)))
        run = self.run_of(work)
        self.assertEqual([(p['inflow'], p['closing']) for p in run.result['periods']], [(None, None)] * 3)
        self.assertEqual([i['key'] for i in run.result['items']], [item['key']])
        read = self.stations(work)
        self.assertTrue(any('before this forecast starts. Give it a new expected date.' in ask for ask in read['asks']), read['asks'])
        self.assertTrue(all(week['inflow'] is None for week in read['weeks']))
        # the new date is calculated
        change = {'key': item['key'], 'expected_on': self.in_month(0), 'why': 'Customer promised the new date'}
        self.assertEqual(self.save_inputs(work, {'changes': [change]}).status_code, 200)
        self.assertEqual(float(self.flows(work, 'inflow')[0]), float(self.issue.invoice.amount))

    def test_a_supplied_forecast_with_complete_coverage_keeps_its_zero_months(self):
        payload = {'months': ['2027-01', '2027-02'], 'items': [], 'coverage': {'inflows': 'complete', 'outflows': 'partial'}}
        self.assertEqual(month_forecast.unrecorded(payload), {'inflow': [], 'outflow': ['2027-01', '2027-02']})

    # --- who may -------------------------------------------------------------------------------------------------------------------------

    def test_only_the_finance_lead_works_the_forecast_and_she_may_review_her_own(self):
        for action in ['finance.forecast.capture', 'finance.forecast.calculate', 'finance.forecast.actual', 'finance.forecast.match']:
            self.assertTrue(can(self.lead, self.case, action), action)
            self.assertFalse(can(self.member, self.case, action), action)
        self.assertFalse({'finance.publish', 'document.publish'} & LEAD_ACTIONS['finance-lead'])
        self.read(books(savings='500.00'))
        self.assertEqual(self.start(self.member).status_code, 403)
        self.assertFalse(ForecastScenario.objects.exists())
        work = self.started()
        run = self.run_of(work)
        self.assertEqual(self.save_inputs(work, {'changes': [], 'added': []}, self.member).status_code, 403)
        with self.assertRaises(PermissionDenied):
            forecast.review(self.member, self.case.pk, run.pk, 'Finance', 'approve', None, 'Synthetic review', rev(self.case))
        review = forecast.review(self.lead, self.case.pk, run.pk, 'Finance', 'approve', None, 'Synthetic review', rev(self.case))
        self.assertTrue(review.authority['self_review'])
