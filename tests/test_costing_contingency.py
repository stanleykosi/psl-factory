"""5 Dec 2026: contingency in PSL's costing rule, on real services and PostgreSQL.

PSL's PMO operations document: "Costing should be broken down into resource cost, contingency cost and profit margins
(10%, 15%, 20%)", and the costing sheet can carry operational and third-party costs. PSL has not given its contingency
percentage, so the 10% here is test data only. PSL's costing workbook has no contingency line; by default contingency is a
percentage of the resource cost, and the rule can apply it to resource and operational costs instead (an engineering
proposal, see BUILD-DECISIONS.md).

Worked example (test data): the spreadsheet's 100 PM / BA, 82 Developer, 25 UI/UX, 30 QA Tester and 5 Infrastructure
Engineer days cost NGN 17,325,000; QA running cost NGN 420,000 and AI cost NGN 273,000 make NGN 693,000 of operational
costs. 10% contingency on the resource cost is NGN 1,732,500; total cost NGN 19,750,500; standard price (20% over cost)
NGN 23,700,600. On resource and operational costs it is NGN 1,801,800; total NGN 19,819,800; standard NGN 23,783,760.
"""
import json
import uuid
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import SimpleTestCase, TestCase

from adapters.costing import calculate
from apps.pmo import commercial, costing, proposal_discount as discount
from apps.pmo.coordinator_commercial import commercial_packet
from apps.pmo.rate_card import checked, has_contingency, inputs_for, rule_from_rate_card
from apps.workflows import factory, factory_commercial
from tests.test_factory_commercial import setup
from tests.helpers import rev
from tests.test_proposal_discount import rate_card_values, upload
from tests.test_rate_card import CARD, PROOFS

LEGACY_CARD = {key: value for key, value in CARD.items() if key != 'contingency'}   # a rate card entered before 5 Dec
CONTINGENT = {**CARD, 'contingency': {'rate': '0.1', 'base': 'resource_cost'}}
ON_ALL_COSTS = {**CARD, 'contingency': {'rate': '0.1', 'base': 'resource_and_operational_cost'}}
WORKED = {'pm_ba': 100, 'developer': 82, 'uiux': 25, 'qa': 30, 'infrastructure': 5}
RUNNING = {'qa_operations': 420000, 'ai': 273000}


def rule(card):
    return rule_from_rate_card(card, parameter_evidence=PROOFS, calculator_version='2026-12', source_locator='test',
                               owner_id=None, oracle_owner_id=None)


def priced(card, days=WORKED, running=RUNNING, unknown=None):
    rows = [dict(row, value=None) if row['key'] == unknown else row for row in inputs_for(card, days, running)]
    result = calculate(rule(card), rows)
    return result['status'], {v['key']: v['value'] for v in result['values']}


class ContingencyCalculationTests(SimpleTestCase):
    def test_contingency_is_its_own_line_on_the_resource_cost(self):
        self.assertEqual(priced(CONTINGENT), ('known', {
            'resource_cost': '17325000.00', 'operational_cost': '693000.00', 'contingency': '1732500.00',
            'project_cost': '19750500.00', 'price:standard': '23700600.00', 'price:baseline': '22713075.00',
            'price:floor': '21725550.00'}))

    def test_contingency_can_cover_resource_and_operational_costs(self):
        status, values = priced(ON_ALL_COSTS)
        self.assertEqual((status, values['contingency'], values['project_cost'], values['price:standard']),
                         ('known', '1801800.00', '19819800.00', '23783760.00'))

    def test_operational_and_third_party_costs_are_their_own_inputs(self):
        running = [row['key'] for row in inputs_for(CONTINGENT, {}, {}) if row['key'].startswith('running:')]
        self.assertEqual(running, ['running:infrastructure', 'running:qa_operations', 'running:ai',
                                   'running:third_party_apis', 'running:security_testing', 'running:maintenance'])
        status, values = priced(CONTINGENT, {}, {'third_party_apis': 100000, 'security_testing': 250000,
                                                 'maintenance': 150000})
        self.assertEqual((values['operational_cost'], values['contingency'], values['project_cost']),
                         ('500000.00', '0.00', '500000.00'))

    def test_an_unknown_value_is_never_zero(self):
        status, values = priced(ON_ALL_COSTS, unknown='running:security_testing')
        self.assertEqual((status, values['contingency'], values['project_cost']), ('held', None, None))
        status, values = priced(CONTINGENT, unknown='running:security_testing')   # resource-only base stays known
        self.assertEqual((status, values['contingency'], values['project_cost']), ('held', '1732500.00', None))

    def test_a_missing_or_wrong_contingency_is_refused(self):
        with self.assertRaisesMessage(ValidationError, 'contingency'):
            checked(LEGACY_CARD, require_contingency=True)
        for value in ({'rate': '', 'base': 'resource_cost'}, {'rate': None, 'base': 'resource_cost'},
                      {'rate': '1', 'base': 'resource_cost'}, {'rate': '-0.05', 'base': 'resource_cost'},
                      {'rate': '0.1', 'base': 'price'}, {'base': 'resource_cost'}):
            with self.assertRaises(ValidationError):
                checked({**CARD, 'contingency': value}, require_contingency=True)
        self.assertEqual(checked({**CARD, 'contingency': {'rate': '0.10'}})['contingency'],
                         {'rate': '0.1', 'base': 'resource_cost'})   # resource cost is the default base
        self.assertEqual(checked(CARD)['contingency'], {'rate': '0', 'base': 'resource_cost'})   # recorded 0 stays 0

    def test_a_card_from_before_contingency_rebuilds_its_own_rule_unchanged(self):
        legacy = rule(LEGACY_CARD)
        self.assertFalse(has_contingency(legacy))
        self.assertTrue(has_contingency(rule(CONTINGENT)))
        self.assertEqual(legacy['outputs'], ['project_cost', 'price:standard', 'price:baseline', 'price:floor'])
        self.assertEqual(len([row for row in legacy['inputs'] if row['key'].startswith('running:')]), 3)
        self.assertNotIn('contingency', checked(LEGACY_CARD))
        status, values = priced(LEGACY_CARD, running={})
        self.assertEqual((status, values['project_cost'], values['price:standard']), ('known', '17325000.00', '20790000.00'))


class ContingencyOnProjectsTests(TestCase):
    def make(self, card, legacy=False):
        self.assertEqual(connection.vendor, 'postgresql')
        values = rate_card_values(card)
        if legacy:   # a rule version confirmed before contingency existed
            with patch('apps.pmo.rate_card.require_contingency'):
                f = setup(costing={'values': values})
        else:
            f = setup(costing={'values': values})
        factory.run_until_wait(f['work'].pk)
        f['work'].refresh_from_db()
        f['run'] = factory_commercial.calculation(f['work'])
        f['revision'] = factory_commercial.proposal(f['work'])
        self.assertIsNotNone(f['revision'], f['work'].finding)
        return f

    def test_a_rule_without_contingency_cannot_be_confirmed(self):
        with self.assertRaisesMessage(ValidationError, 'contingency'):
            setup(costing={'values': rate_card_values(LEGACY_CARD)})

    def test_a_version_confirmed_before_contingency_keeps_its_figures_and_shows_no_breakdown(self):
        f = self.make(LEGACY_CARD, legacy=True)
        costing.current_run(f['run'])   # still a usable costing
        figures = discount.figures(f['revision'])
        self.assertEqual((figures['project_cost'], figures['price_before'], figures['label']),
                         ('17325000.00', '20790000.00', 'healthy'))
        self.assertIsNone(figures['breakdown'])   # not part of that rule version: never shown as 0

    def test_the_proposal_shows_contingency_as_its_own_line(self):
        f = self.make(CONTINGENT)
        figures = discount.figures(f['revision'])
        self.assertEqual(figures['breakdown'], {'resource_cost': '17325000.00', 'operational_cost': '0.00',
                                                'contingency': '1732500.00', 'contingency_percent': '10.00',
                                                'contingency_base': 'resource_cost'})
        self.assertEqual((figures['project_cost'], figures['price_before'], figures['price_floor'], figures['label']),
                         ('19057500.00', '22869000.00', '20963250.00', 'healthy'))

    def test_contingency_stays_out_of_the_client_document(self):
        f = self.make(CONTINGENT)
        row = discount.record(f['actor'], f['case'].pk, f['revision'].pk, 'percent', '3', 'The client asked for 3% off.',
                              [upload(f)], uuid.uuid4(), rev(f['case']))
        self.assertEqual(row.figures['breakdown']['contingency'], '1732500.00')   # PSL's own record keeps it
        w = f['work']
        for role in commercial.ROLES:
            w.refresh_from_db()
            factory_commercial.decide(f['actor'], w.pk, w.revision, 'commercial', role, 'approve', 0, 'Checked the price')
        factory.run_until_wait(w.pk)
        w.refresh_from_db()
        version = factory_commercial.document(w)
        self.assertIsNotNone(version, w.finding)
        client = json.dumps(version.payload)
        self.assertIn('Agreed price: NGN 22,182,930.00', client)   # the client sees the price only
        binding = costing.CostingBinding.objects.get(run=f['run'])
        packet = ' '.join(commercial_packet(f['revision'], f['actor']).lines.values())
        for text in (client, binding.costing.body, packet):
            for hidden in ('ontingency', '1,732,500', '1732500', '17,325,000', '17325000', '19,057,500', '19057500'):
                self.assertNotIn(hidden, text)
