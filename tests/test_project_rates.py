"""4 Dec 2026: a different rate for one role on one project, on real services and PostgreSQL.

PSL's worked example (test data only): PM / BA 100 days, Developer 82, UI/UX 25, QA Tester 30, Infrastructure Engineer 5
on the June 2026 card gives a project cost of NGN 17,325,000 and a standard price of NGN 20,790,000. On this project the
Developer is agreed at NGN 2,500,000 a month instead of the card's NGN 2,000,000: NGN 125,000 a day instead of 100,000,
so 82 days cost NGN 2,050,000 more. Project cost NGN 19,375,000; standard price (20% over cost) NGN 23,250,000.
"""
import json
import uuid
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import TestCase

from apps.core.services import add_evidence
from apps.pmo import costing, project_rates as rates
from apps.pmo.project_rate_models import ProjectRate, ProjectRateDecision
from apps.pmo.rate_card import checked
from apps.workflows import factory, factory_commercial
from tests.helpers import rev
from tests.test_factory_commercial import setup
from tests.test_proposal_discount import rate_card_values, upload
from tests.test_rate_card import CARD


def outputs(run):
    return {row['key']: row['value'] for row in run.result['values']}


class ProjectRateTests(TestCase):
    def make(self, card=CARD):
        self.assertEqual(connection.vendor, 'postgresql')
        f = setup(costing={'values': rate_card_values(card), 'extra': (('ceo', 'CEO'), ('pm2', 'PM'))})
        add_evidence(f['actor'], f['case'].pk, 'p14_rate_card', json.dumps(checked(card), sort_keys=True), 'rate-card/v1')
        factory.run_until_wait(f['work'].pk)
        f['work'].refresh_from_db()
        f['run'] = factory_commercial.calculation(f['work'])
        self.assertIsNotNone(f['run'], f['work'].finding)
        return f

    def ask(self, f, role='developer', monthly='2500000', actor=None):
        actor = actor or f['actor']
        return rates.request(actor, f['case'].pk, role, monthly, 'Specialist contractor agreed for this project.',
                             [upload(f, actor, 'quote.pdf')], uuid.uuid4(), rev(f['case']))

    def test_an_approved_developer_rate_reprices_the_project_and_the_card_stays_for_other_roles(self):
        f = self.make()
        self.assertEqual(outputs(f['run'])['project_cost'], '17325000.00')
        roles, card = rates.card_roles(rates.configured_rule(f['case'], f['actor']))
        self.assertEqual(len(roles), 11)
        self.assertEqual(card['working_days'], 20)

        row = self.ask(f)
        self.assertEqual((row.role_name, str(row.card_monthly), str(row.monthly_rate)), ('Developer', '2000000.00', '2500000.00'))
        self.assertEqual(row.evidence.kind, rates.EVIDENCE_KIND)
        costing.current_run(f['run'])   # waiting for a decision: nothing changes yet
        with self.assertRaisesMessage(ValidationError, 'already waiting'):
            self.ask(f, monthly='2600000')

        # The PM here is also the Head of PMO, so the CEO decides; never the person who asked.
        self.assertEqual(rates.reviewer_role(f['case'], f['actor'].pk), 'CEO')
        self.assertEqual(rates.reviewer_role(f['case'], f['pm2'].pk), 'Head of PMO')
        with self.assertRaisesMessage(PermissionDenied, 'You asked for this rate'):
            rates.decide(f['actor'], f['case'].pk, row.pk, 'approve', 'Fine', rev(f['case']))
        with self.assertRaises(PermissionDenied):
            rates.decide(f['owner'], f['case'].pk, row.pk, 'approve', 'Fine', rev(f['case']))
        with self.assertRaises(ValidationError):
            rates.decide(f['ceo'], f['case'].pk, row.pk, 'approve', '  ', rev(f['case']))
        self.assertFalse(ProjectRateDecision.objects.exists())

        rates.decide(f['ceo'], f['case'].pk, row.pk, 'approve', 'Agreed with the contractor.', rev(f['case']))
        with self.assertRaisesMessage(ValidationError, 'already has a decision'):
            rates.decide(f['ceo'], f['case'].pk, row.pk, 'return', 'Again', rev(f['case']))
        with self.assertRaisesMessage(ValidationError, 'A project rate changed'):
            costing.current_run(f['run'])

        w = f['work']
        factory.run_until_wait(w.pk)
        w.refresh_from_db()
        run = factory_commercial.calculation(w)
        self.assertNotEqual(run.pk, f['run'].pk)
        self.assertEqual((outputs(run)['project_cost'], outputs(run)['price:standard']), ('19375000.00', '23250000.00'))
        self.assertEqual(run.snapshot['project_rates'], [[row.pk, '2500000.00']])
        costing.current_run(run)
        self.assertEqual(run.rule_id, f['run'].rule_id)   # the card rule itself is unchanged
        with self.assertRaisesMessage(ValidationError, 'already at this rate'):
            self.ask(f, monthly='2500000')

    def test_contingency_follows_the_projects_own_rate(self):
        # 5 Dec 2026: 10% contingency on the resource cost (test data only; PSL has not given its percentage).
        f = self.make({**CARD, 'contingency': {'rate': '0.1', 'base': 'resource_cost'}})
        before = outputs(f['run'])
        self.assertEqual((before['resource_cost'], before['contingency'], before['project_cost']),
                         ('17325000.00', '1732500.00', '19057500.00'))
        row = self.ask(f)
        rates.decide(f['ceo'], f['case'].pk, row.pk, 'approve', 'Agreed with the contractor.', rev(f['case']))
        w = f['work']
        factory.run_until_wait(w.pk)
        w.refresh_from_db()
        after = outputs(factory_commercial.calculation(w))
        self.assertEqual((after['resource_cost'], after['contingency'], after['project_cost'], after['price:standard']),
                         ('19375000.00', '1937500.00', '21312500.00', '25575000.00'))

    def test_on_a_card_of_daily_rates_the_rate_asked_for_is_a_days(self):
        # 7 Dec 2026: the card holds daily rates; the Developer agreed at NGN 125,000 a day instead of 100,000 prices the
        # project exactly as the monthly example above (NGN 2,500,000 a month over 20 working days).
        from tests.test_costing_setup import CARD as DAILY

        f = self.make({**DAILY, 'contingency': {'rate': '0', 'base': 'resource_cost'}})
        self.assertEqual(outputs(f['run'])['project_cost'], '17325000.00')
        roles, card = rates.card_roles(rates.configured_rule(f['case'], f['actor']))
        self.assertEqual((rates.rate_unit(card), {k: str(r) for k, _, r in roles}['developer']), ('day', '100000.00'))
        with self.assertRaisesMessage(ValidationError, 'daily rate'):
            self.ask(f, monthly='0')
        row = self.ask(f, monthly='125000')
        self.assertEqual((str(row.card_monthly), str(row.monthly_rate), row.working_days), ('100000.00', '125000.00', 1))
        self.client.force_login(f['actor'])
        read = self.client.get(f'/api/v1/work/{f["work"].pk}/project-rates').json()
        self.assertEqual((read['rate_unit'], read['working_days']), ('day', None))
        rates.decide(f['ceo'], f['case'].pk, row.pk, 'approve', 'Agreed with the contractor.', rev(f['case']))
        w = f['work']
        factory.run_until_wait(w.pk)
        w.refresh_from_db()
        after = outputs(factory_commercial.calculation(w))
        self.assertEqual((after['project_cost'], after['price:standard']), ('19375000.00', '23250000.00'))

    def test_return_withdraw_and_a_signed_sow_fixes_the_rates(self):
        f = self.make()
        row = self.ask(f, role='qa', monthly='1200000')
        with self.assertRaisesMessage(PermissionDenied, 'Only the person who asked'):
            rates.decide(f['ceo'], f['case'].pk, row.pk, 'withdraw', 'No', rev(f['case']))
        rates.decide(f['ceo'], f['case'].pk, row.pk, 'return', 'Send the signed quote.', rev(f['case']))
        self.assertEqual(rates.pins(f['case'], row.rule), [])
        again = self.ask(f, role='qa', monthly='1200000')
        rates.decide(f['actor'], f['case'].pk, again.pk, 'withdraw', 'Not needed after all.', rev(f['case']))
        costing.current_run(f['run'])
        with self.assertRaisesMessage(ValidationError, 'Choose a role'):
            self.ask(f, role='astronaut')
        with self.assertRaisesMessage(ValidationError, 'monthly rate'):
            self.ask(f, monthly='0')

        # A signed SOW is guarded by the database; the signed state stands in here (rates.signed reads Baseline.signed).
        with patch.object(rates, 'signed', return_value=True), self.assertRaisesMessage(ValidationError, 'signed'):
            self.ask(f)
        self.assertEqual(ProjectRate.objects.filter(case=f['case']).count(), 2)

    def test_the_panel_shows_card_and_project_rates_and_the_request_goes_through_the_api(self):
        f = self.make()
        self.client.force_login(f['actor'])
        url = f'/api/v1/work/{f["work"].pk}/project-rates'
        read = self.client.get(url).json()
        self.assertTrue(read['rates_visible'] and read['can_request'], read)
        developer = next(r for r in read['roles'] if r['key'] == 'developer')
        self.assertEqual((developer['card_monthly'], developer['project_monthly'], developer['differs']),
                         ('2000000.00', '2000000.00', False))
        body = {'action': 'request', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
                'role_key': 'developer', 'monthly_rate': '2500000', 'reason': 'Specialist contractor.',
                'upload_ids': [upload(f, name='quote.pdf')], 'operation_key': str(uuid.uuid4())}
        response = self.client.post(url, body, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        read = self.client.get(url).json()
        waiting = next(r for r in read['roles'] if r['key'] == 'developer')['waiting']
        self.assertEqual((waiting['monthly_rate'], waiting['can_decide'], waiting['can_withdraw'], waiting['decider']),
                         ('2500000.00', False, True, 'The project’s CEO'))
        self.client.force_login(f['ceo'])
        read = self.client.get(url).json()
        self.assertTrue(next(r for r in read['roles'] if r['key'] == 'developer')['waiting']['can_decide'], read)
