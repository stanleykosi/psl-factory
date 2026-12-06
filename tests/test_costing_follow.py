"""6 Dec 2026: projects follow the organisation's new costing rule unless they have priced work with the earlier one.

Real services and PostgreSQL. The organisation puts its first costing rule in use; two projects start with it; one of
them is priced (a costing calculation). The organisation then puts a second version in use (10% contingency on the
resource cost, test data only). The unpriced project follows it at once; the priced project keeps its rule and figures
and says so; a new project starts on the new rule; the command lists, applies once and then changes nothing.
"""
import json
import uuid
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from apps.core.models import Audit, Evidence
from apps.core.services import add_evidence
from apps.identity import intake
from apps.identity.models import Grant
from apps.pmo import costing, costing_studio
from apps.pmo.costing_models import CostingRun
from apps.pmo.project_rates import card_roles, configured_rule
from apps.pmo.rate_card import inputs_for
from apps.policy import organisation_rules
from apps.policy.services import resolve
from tests.helpers import rev
from tests import test_costing_setup as setup_tests
from tests.test_costing_setup import CARD, WORKED

CONTINGENCY = {**CARD, 'contingency': {'rate': '0.1', 'base': 'resource_cost'}}
WITH_CONTINGENCY = {'resource_cost': '17325000.00', 'operational_cost': '0.00', 'contingency': '1732500.00',
                    'project_cost': '19057500.00', 'price:standard': '22869000.00', 'price:baseline': '21916125.00',
                    'price:floor': '20963250.00'}


class FollowOrganisationCostingRuleTests(TestCase):
    setUp = setup_tests.CostingSetupTests.setUp
    person = setup_tests.CostingSetupTests.person
    appoint = setup_tests.CostingSetupTests.appoint
    url = setup_tests.CostingSetupTests.url
    read = setup_tests.CostingSetupTests.read
    send = setup_tests.CostingSetupTests.send
    examples = setup_tests.CostingSetupTests.examples
    confirm = setup_tests.CostingSetupTests.confirm
    publish = setup_tests.CostingSetupTests.publish

    def card(self, card, predecessor=None):
        return self.send(self.ada, {
            'action': 'rate_card', 'card': card, 'predecessor_id': predecessor, 'evidence_id': self.proof.pk,
            'owner_id': self.pat.pk, 'owner_role': 'PMO', 'price_check_owner_id': self.fin.pk,
            'price_check_role': 'Finance'})['id']

    def version(self, card, predecessor=None, expected=None, use=True):
        rule_id = self.card(card, predecessor)
        oracle_id = self.examples(rule_id, expected=expected)['id']
        self.confirm(self.pat, 'rule_review', rule_id)
        self.confirm(self.fin, 'oracle_review', rule_id, oracle_id)
        if use:
            self.publish(self.ada, rule_id, oracle_id)
        return rule_id, oracle_id

    def price(self, project):
        """A costing calculation on the project with its current rule (the project's own grants stand in for staff)."""
        pm = self.person(f'pm-{uuid.uuid4().hex[:6]}@acme.example', 'case.read', 'costing.read', 'costing.source.read')
        Grant.objects.bulk_create([Grant(case=project, user=pm, action=action) for action in
                                   ('case.read', 'costing.read', 'costing.calculate', 'costing.source.read',
                                    'evidence.add')])
        ids = {kind: add_evidence(pm, project.pk, kind, f'{kind} for the test', 'synthetic:test').pk
               for kind in ('plan', 'engineering_estimate', 'security_estimate')}
        inputs = add_evidence(pm, project.pk, 'p14_inputs', json.dumps(inputs_for(CARD, WORKED, {})),
                              'synthetic:test')
        project.refresh_from_db()
        return costing.run(pm, project.pk, ids['plan'], ids['engineering_estimate'], ids['security_estimate'],
                           inputs.pk, f'test-{uuid.uuid4().hex}', rev(project))

    def rule_of(self, project):
        _, rule, _, _ = costing.configured(project, self.ada)
        return rule.pk

    def test_unpriced_projects_follow_the_new_rule_and_priced_projects_keep_theirs(self):
        first, _ = self.version(CARD)
        quiet = intake.create_case(self.ada, 'acme', 'ACME-P1', 'Kora Logistics · fleet tracker', 'project')
        priced = intake.create_case(self.ada, 'acme', 'ACME-P2', 'Anchoria · portal', 'project')
        self.assertEqual((self.rule_of(quiet), self.rule_of(priced)), (first, first))
        self.assertFalse(costing_studio.priced(quiet))
        run = self.price(priced)
        figures = run.result
        self.assertTrue(costing_studio.priced(priced))
        self.assertIsNone(costing_studio.earlier_rule_note(priced))

        second, _ = self.version(CONTINGENCY, first, WITH_CONTINGENCY)
        head = costing_studio.organisation_source(self.home)

        # Not priced: on the new version at once, through the set-up account, with the organisation's change recorded.
        self.assertEqual(resolve(costing.COMPONENT, quiet).status, 'ACTIVE')
        self.assertEqual(self.rule_of(quiet), second)
        self.assertEqual(costing_studio.pinned(quiet).pk, head.pk)
        roles, card = card_roles(configured_rule(quiet, self.ada))
        self.assertEqual(card['contingency'], {'rate': '0.1', 'base': 'resource_cost'})
        self.assertTrue(roles)
        self.assertIsNone(costing_studio.earlier_rule_note(quiet))
        decision = Evidence.objects.filter(case=quiet, kind='policy_decision').order_by('-pk').first()
        self.assertIn('The organisation changed its rule', decision.body)
        self.assertIn('Ada Admin', decision.body)
        copied = Audit.objects.filter(case=quiet, action='policy.organisation_rule_copied').order_by('-pk').first()
        self.assertEqual(copied.data['source'], head.pk)
        self.assertTrue(Audit.objects.filter(case=quiet, action='policy.organisation_rules_requested',
                                             actor=self.ada).exists())

        # Priced: keeps the earlier rule and its figures, and says the organisation's rule changed.
        self.assertEqual(costing_studio.pinned(priced).configuration.case_id, self.home.pk)
        self.assertNotEqual(costing_studio.pinned(priced).pk, head.pk)
        self.assertFalse(Audit.objects.filter(case=priced, action='policy.organisation_rule_copied',
                                              data__source=head.pk).exists())
        run.refresh_from_db()
        self.assertEqual((run.rule_id, run.result), (first, figures))
        self.assertEqual(CostingRun.objects.filter(case=priced).count(), 1)
        self.assertRegex(costing_studio.earlier_rule_note(priced),
                         r'^PSL’s costing rule changed on \d{1,2} \w+ \d{4}; this project still uses the earlier rule\.$')

        # A new project starts on the organisation's current rule.
        fresh = intake.create_case(self.ada, 'acme', 'ACME-P3', 'Bvndle App', 'project')
        self.assertEqual(self.rule_of(fresh), second)

    def test_the_command_lists_then_applies_once_and_leaves_other_organisations_alone(self):
        first, _ = self.version(CARD)
        quiet = intake.create_case(self.ada, 'acme', 'ACME-P1', 'Kora Logistics · fleet tracker', 'project')
        priced = intake.create_case(self.ada, 'acme', 'ACME-P2', 'Anchoria · portal', 'project')
        self.price(priced)
        # As on the live data from before this change: the new version is in use but nothing moved the projects.
        self.version(CONTINGENCY, first, WITH_CONTINGENCY, use=False)
        rule_id = costing.CostingRule.objects.filter(case=self.home).order_by('-pk').first().pk
        with patch.object(organisation_rules, 'apply_to_existing_projects', return_value=[]):
            self.publish(self.ada, rule_id, costing.CostingOracle.objects.get(rule_id=rule_id).pk)
        self.assertNotEqual(resolve(costing.COMPONENT, quiet).status, 'ACTIVE')

        out = StringIO()
        call_command('follow_organisation_costing_rule', '--tenant', 'acme', stdout=out)
        listing = out.getvalue()
        self.assertIn('Kora Logistics · fleet tracker: moves to the organisation’s current costing rule.', listing)
        self.assertIn('Anchoria · portal: keeps its earlier costing rule (it has priced work).', listing)
        self.assertIn('1 project(s) would move. Nothing was changed', listing)
        self.assertNotEqual(resolve(costing.COMPONENT, quiet).status, 'ACTIVE')

        out = StringIO()
        call_command('follow_organisation_costing_rule', '--tenant', 'acme', '--apply', stdout=out)
        self.assertIn('1 project(s) moved', out.getvalue())
        self.assertEqual(resolve(costing.COMPONENT, quiet).status, 'ACTIVE')
        self.assertEqual(self.rule_of(quiet), rule_id)
        self.assertIsNotNone(costing_studio.earlier_rule_note(priced))

        audits = Audit.objects.count()
        out = StringIO()
        call_command('follow_organisation_costing_rule', '--tenant', 'acme', '--apply', stdout=out)
        self.assertIn('Kora Logistics · fleet tracker: already uses the organisation’s current costing rule.',
                      out.getvalue())
        self.assertIn('Nothing to change.', out.getvalue())
        self.assertEqual(Audit.objects.count(), audits)

        # Test data of the same key is a separate organisation: it has no rule set here, so nothing is touched.
        with self.assertRaisesMessage(CommandError, 'no home workspace'):
            call_command('follow_organisation_costing_rule', '--tenant', 'acme', '--synthetic', '--apply',
                         stdout=StringIO())
        self.assertEqual(Audit.objects.count(), audits)
