"""An amount the calculation can't use is refused at the save, and a stopped calculation says why (1 Jan 2027). All figures are made up."""
from unittest.mock import patch

from apps.finance import forecast_gaps
from apps.finance.models import ForecastScenario
from apps.identity.models import Grant
from apps.policy.services import active_component, transition
from apps.workflows import factory_forecast

from .test_finance_month_forecast import MonthForecastBase, books

FINE = 'Use at most 2 decimals for'


class ForecastAmountTests(MonthForecastBase):
    def setUp(self):
        super().setUp()
        self.read(books(savings='500.00'))
        self.work = self.started()
        self.run_of(self.work)

    def test_a_row_with_too_many_decimals_is_refused_by_name_and_nothing_is_saved(self):
        saved = self.save_inputs(self.work, {'changes': [], 'added': [self.row(amount='100.125')]})
        self.assertEqual(saved.status_code, 422, saved.content[:500])
        self.assertIn(f'{FINE} Sample office rent.', saved.content.decode())
        self.assertEqual(ForecastScenario.objects.count(), 1)
        item = self.stations(self.work)['inputs']['items'][0]
        changed = self.save_inputs(self.work, {'changes': [{'key': item['key'], 'amount': '100.125', 'why': 'Tax share'}]})
        self.assertEqual(changed.json()['message'], f'{FINE} {item["label"]}.')
        # trailing zeros are not decimals, and the amount is kept as written
        self.assertEqual(self.save_inputs(self.work, {'changes': [], 'added': [self.row(amount='100.130')]}).status_code, 200)
        self.assertEqual(self.stations(self.work)['decimals'], 2)

    def test_an_opening_balance_with_too_many_decimals_is_refused_by_name(self):
        self.assertEqual(self.save_inputs(self.work, {'changes': []}).status_code, 200)
        self.run_of(self.work)
        read = self.stations(self.work)
        account = read['inputs']['openings'][0]
        response = self.client.post(f'/api/v1/work/{self.work.pk}/station-record', {
            'station': 'opening', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
            'payload': {'changes': [{'account': account['account'], 'amount': '900.005', 'why': 'Statement'}]}}, content_type='application/json')
        self.assertEqual(response.status_code, 422, response.content[:500])
        self.assertIn(f'{FINE} {account["label"]}.', response.content.decode())
        self.assertIsNone(self.stations(self.work)['opening_saved'])

    def test_a_stopped_calculation_says_why_and_where_on_the_page_the_next_step_and_the_card(self):
        # an amount saved before this check existed
        with patch('apps.workflows.finance_forecast_records.amount_rule', return_value=None):
            self.assertEqual(self.save_inputs(self.work, {'changes': [], 'added': [self.row(amount='100.125')]}).status_code, 200)
        self.run_of(self.work)
        self.assertEqual(self.work.status, 'blocked', self.work.finding)
        why = (f'{factory_forecast.NOT_WORKED_OUT}: use at most 2 decimals for Sample office rent. Correct it in Money in and out and save.')
        self.assertEqual(self.stations(self.work)['not_worked_out'], why)
        tracking = self.client.get(f'/api/v1/work/{self.work.pk}/tracking').json()
        self.assertEqual(tracking['line']['next_step']['text'], why)
        self.assertEqual((tracking['line']['next_step']['for_you'], tracking['line']['next_step']['button']), (True, 'Go to the forecast'))
        self.assertEqual(self.card()['text'], why)
        # corrected, it is worked out and the reason goes
        self.assertEqual(self.save_inputs(self.work, {'changes': [], 'added': [
            {'key': 'added-1', **self.row(amount='100.13')}]}).status_code, 200)
        self.run_of(self.work)
        self.assertIsNone(self.stations(self.work)['not_worked_out'])

    def test_more_than_eight_decimals_is_refused_by_name_with_the_method_limit(self):
        saved = self.save_inputs(self.work, {'changes': [], 'added': [self.row(amount='100.123456789')]})
        self.assertEqual(saved.json()['message'], f'{FINE} Sample office rent.', saved.content[:500])
        item = self.stations(self.work)['inputs']['items'][0]
        changed = self.save_inputs(self.work, {'changes': [{'key': item['key'], 'amount': '100.123456789', 'why': 'Tax share'}]})
        self.assertEqual(changed.json()['message'], f'{FINE} {item["label"]}.')
        self.assertEqual(self.save_inputs(self.work, {'changes': []}).status_code, 200)
        self.run_of(self.work)
        read = self.stations(self.work)
        account = read['inputs']['openings'][0]
        response = self.client.post(f'/api/v1/work/{self.work.pk}/station-record', {
            'station': 'opening', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
            'payload': {'changes': [{'account': account['account'], 'amount': '-900.123456789', 'why': 'Statement'}]}},
            content_type='application/json')
        self.assertEqual(response.json()['message'], f'{FINE} {account["label"]}.', response.content[:500])

    def words(self, status, finding):
        self.work.status, self.work.finding = status, finding
        said = factory_forecast.not_worked_out(self.lead, self.work, ForecastScenario.objects.get(), 'calculate', '')
        return said and said[0]

    def test_each_cause_of_a_stop_says_what_can_put_it_right(self):
        stopped = factory_forecast.NOT_WORKED_OUT
        cases = [
            ('blocked', "['BUDGET_EXHAUSTED: aggregate work allowance includes retries and plan, child and reading records']",
             f'{stopped}: {factory_forecast.ALLOWANCE_USED}'),
            ('blocked', "['OPS.factory_forecast_execution: REVOKED ']", f'{stopped}: {factory_forecast.SETTING_OFF}'),
            ('configuration_needed', "['configuration_needed: select a factory coordinator']", f'{stopped}: {factory_forecast.SETTING_OFF}'),
            ('blocked', "['policy_changed: explicit revalidation required; budget is not reset']",
             f'{stopped}: {factory_forecast.SETTINGS_CHANGED}'),
            ('owner_needed', "['owner_needed: Configure the forecast preparer']", f'{stopped}: {factory_forecast.NOBODY_ABLE}'),
            ('blocked', 'The read operation timed out', f'{stopped}: {factory_forecast.TRY_AGAIN}'),
            ('blocked', "['Unsupported citation']", f'{stopped}: {factory_forecast.TRY_AGAIN}'),
            ('blocked', 'FORBIDDEN: model choice is outside current capabilities', f'{stopped}: {factory_forecast.TRY_AGAIN}'),
            ('waiting_effect', 'Original planning response uncertain; check its receipt without sending another request',
             f'{stopped}: {factory_forecast.ANSWER_UNKNOWN}'),
        ]
        for status, finding, expected in cases:
            with self.subTest(finding):
                self.assertEqual(self.words(status, finding), expected)
                self.assertNotIn('Money in and out', expected)
        self.assertIsNone(self.words('waiting', 'Checking the source evidence.'))
        said = self.words('waiting', 'owner_needed: Waiting for a Finance Lead: Who does what names no Finance Lead for this project. '
                                     'Name one in Setup, Who does what; the work carries on the next time it runs.')
        self.assertTrue(said.startswith('Waiting for a Finance Lead: Who does what'), said)

    def test_a_forecast_nobody_can_approve_says_why_on_the_next_step_and_the_card(self):
        self.assertEqual(self.save_inputs(self.work, {'changes': []}).status_code, 200)
        self.run_of(self.work)
        read = self.stations(self.work)
        opening = self.client.post(f'/api/v1/work/{self.work.pk}/station-record', {
            'station': 'opening', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
            'payload': {'changes': []}}, content_type='application/json')
        self.assertEqual(opening.status_code, 200, opening.content[:500])
        self.run_of(self.work)
        with patch('apps.finance.forecast_gaps.hold', return_value=forecast_gaps.NO_METHOD):
            self.assertEqual(self.stations(self.work)['hold'], forecast_gaps.NO_METHOD)
            tracking = self.client.get(f'/api/v1/work/{self.work.pk}/tracking').json()
            self.assertEqual(tracking['line']['next_step']['text'], forecast_gaps.NO_METHOD)
            card = self.card()
        self.assertEqual(card['text'], forecast_gaps.NO_METHOD)
        self.assertEqual(card['state_label'], 'Needs attention')

    def next_step(self):
        self.client.force_login(self.lead)
        return self.client.get(f'/api/v1/work/{self.work.pk}/tracking').json()['line']['next_step']

    def says(self, words):
        """The next step and the card give the page's reason, and neither says it is the Finance Lead's to put right here."""
        step = self.next_step()
        self.assertEqual((step['text'], step['for_you'], step['button']), (words, False, None))
        card = self.card()
        self.assertEqual((card['text'], card['state']), (words, 'attention'))

    def colleague_saves(self):
        from django.contrib.auth import get_user_model
        colleague = get_user_model().objects.create_user('synthetic-colleague')
        for action in ('case.read', 'finance.read', 'factory.read', 'evidence.add', 'finance.forecast.capture'):
            Grant.objects.create(case=self.case, user=colleague, action=action)
        saved = self.save_inputs(self.work, {'changes': [], 'added': [self.row()]}, user=colleague)
        self.assertEqual(saved.status_code, 200, saved.content[:500])
        return Grant.objects.filter(case=self.case, user=colleague, action='finance.forecast.capture')

    def test_the_person_who_saved_it_losing_access_is_said_before_it_is_worked_out(self):
        access = self.colleague_saves()
        access.update(active=False)
        self.run_of(self.work)
        self.assertEqual(self.work.status, 'blocked', self.work.finding)
        words = f'{factory_forecast.NOT_WORKED_OUT}: {factory_forecast.SAVER_LOST}'
        self.assertEqual(self.stations(self.work)['not_worked_out'], words)
        self.says(words)
        # given back, the same work runs on and the reason goes
        access.update(active=True)
        self.run_of(self.work)
        self.assertIsNone(self.stations(self.work)['not_worked_out'])

    def test_the_person_who_saved_it_losing_access_is_said_once_it_waits_for_review(self):
        access = self.colleague_saves()
        self.assertIsNotNone(self.run_of(self.work))
        access.update(active=False)
        words = f'{factory_forecast.NOT_APPROVABLE}: {factory_forecast.SAVER_LOST}'
        self.assertEqual(self.stations(self.work)['not_worked_out'], words)
        self.says(words)

    def test_a_setting_withdrawn_while_it_waits_for_review_is_said(self):
        self.assertEqual(self.save_inputs(self.work, {'changes': []}).status_code, 200)
        self.run_of(self.work)
        read = self.stations(self.work)
        opening = self.client.post(f'/api/v1/work/{self.work.pk}/station-record', {
            'station': 'opening', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
            'payload': {'changes': []}}, content_type='application/json')
        self.assertEqual(opening.status_code, 200, opening.content[:500])
        self.run_of(self.work)
        self.assertEqual(self.stations(self.work)['stage'], 'review')
        self.assertIsNone(self.stations(self.work)['hold'])
        transition(self.admin, active_component('OPS.factory_forecast_execution', self.case).pk, 'revoked')
        self.run_of(self.work)
        words = f'{factory_forecast.NOT_APPROVABLE}: {factory_forecast.SETTING_OFF}'
        read = self.stations(self.work)
        self.assertEqual((read['hold'], read['decisions']['approve']), (words, []))
        self.says(words)
