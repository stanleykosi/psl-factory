"""3 Dec 2026: PSL's costing rule from its rate card reproduces the PMO's own costing spreadsheet to the naira.

The numbers are the worked examples in "PMO - Costing Template.xlsx" (June 2026 rate card, 20 working days, margins of
20%, 15% and 10%), used here as test data only; the platform's rate card is entered by PSL in Setup. The workbook has no
contingency, so this card records contingency as an explicit 0 (5 Dec 2026): the spreadsheet's figures stand unchanged.
"""
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from adapters.costing import calculate
from apps.pmo.rate_card import inputs_for, rule_from_rate_card

ROLES = [('pm_ba', 'PM / BA', 1200000), ('senior_developer', 'Senior Developer', 2700000),
         ('developer', 'Developer', 2000000), ('website_developer', 'Website Developer', 1200000),
         ('senior_uiux', 'Senior UI/UX', 1500000), ('uiux', 'UI/UX', 1000000), ('senior_qa', 'Senior QA Tester', 1100000),
         ('qa', 'QA Tester', 1000000), ('security', 'Security Engineer', 1600000),
         ('infrastructure', 'Infrastructure Engineer', 1500000), ('sharepoint', 'SharePoint Engineer', 4375000)]
CARD = {'roles': [{'key': k, 'name': n, 'monthly_rate': r} for k, n, r in ROLES], 'working_days': 20,
        'margins': {'standard': '0.2', 'baseline': '0.15', 'floor': '0.1'}, 'currency': 'NGN',
        'contingency': {'rate': '0', 'base': 'resource_cost'}}
PROOFS = {**{f'rate:{k}': 1 for k, _, _ in ROLES}, **{f'margin:{m}': 1 for m in ('standard', 'baseline', 'floor')},
          'contingency:rate': 1}


def rule(card=CARD):
    return rule_from_rate_card(card, parameter_evidence=PROOFS, calculator_version='2026-06', source_locator='test',
                               owner_id=None, oracle_owner_id=None)


def priced(days, running):
    result = calculate(rule(), inputs_for(CARD, days, running))
    return result['status'], {v['key']: v['value'] for v in result['values']}


class RateCardTests(SimpleTestCase):
    def test_people_days_match_the_spreadsheet(self):
        self.assertEqual(priced({'pm_ba': 100, 'developer': 82, 'uiux': 25, 'qa': 30, 'infrastructure': 5}, {}), ('known', {
            'resource_cost': '17325000.00', 'operational_cost': '0.00', 'contingency': '0.00',
            'project_cost': '17325000.00', 'price:standard': '20790000.00', 'price:baseline': '19923750.00',
            'price:floor': '19057500.00'}))

    def test_running_costs_match_the_spreadsheet(self):
        self.assertEqual(priced({}, {'qa_operations': 420000, 'ai': 273000}), ('known', {
            'resource_cost': '0.00', 'operational_cost': '693000.00', 'contingency': '0.00',
            'project_cost': '693000.00', 'price:standard': '831600.00', 'price:baseline': '796950.00',
            'price:floor': '762300.00'}))

    def test_daily_rates_are_monthly_over_working_days(self):
        rates = {p['key']: p['value'] for p in rule()['parameters']}
        self.assertEqual((rates['rate:sharepoint'], rates['rate:pm_ba'], rates['margin:floor']), ('218750', '60000', '1.1'))

    def test_unknown_or_wrong_values_are_refused(self):
        for change in ({'working_days': 0}, {'margins': {'standard': '0.1', 'baseline': '0.15', 'floor': '0.1'}},
                       {'margins': {'standard': '20', 'baseline': '0.15', 'floor': '0.1'}},
                       {'roles': [{'key': 'pm', 'name': 'PM', 'monthly_rate': 0}]},
                       {'roles': [{'key': 'pm', 'name': 'PM', 'monthly_rate': 'abc'}]}):
            with self.assertRaises(ValidationError):
                rule({**CARD, **change})
        with self.assertRaises(ValidationError):   # every parameter needs its decision proof
            rule_from_rate_card(CARD, parameter_evidence={}, calculator_version='v', source_locator='t', owner_id=None,
                                oracle_owner_id=None)

    def test_a_role_with_no_days_costs_nothing_and_an_unknown_day_count_holds(self):
        status, values = priced({}, {})
        self.assertEqual(values['project_cost'], '0.00')
        held = calculate(rule(), [dict(row, value=None) if row['key'] == 'days:qa' else row
                                  for row in inputs_for(CARD, {}, {})])
        self.assertEqual(held['status'], 'held')   # unknown is never zero


class IndicativeWeeksTests(SimpleTestCase):
    """7 Dec 2026: the SOW's indicative length on a card of daily rates assumes a 5-day week (a planning hint, PSL to confirm)."""

    def test_weeks_from_working_days_or_an_assumed_five_day_week(self):
        from apps.pmo.commercial_stations import indicative_weeks

        payload = {'roles': [{'role_key': 'developer', 'days': 11}, {'role_key': 'qa', 'days': 4}]}
        self.assertEqual(indicative_weeks(payload, 22), 2)     # a monthly card: a week is 22 / 4 = 5.5 working days
        self.assertEqual(indicative_weeks(payload, None), 3)   # a daily card: 11 days over an assumed 5-day week
        self.assertIsNone(indicative_weeks({'roles': []}, None))
