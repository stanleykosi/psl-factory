"""6 Dec 2026: projects follow the organisation's new costing rule unless they have priced work with the earlier one.

Real services and PostgreSQL. The organisation puts its first costing rule in use; two projects start with it; one of
them is priced (a costing calculation). The organisation then puts a second version in use (10% contingency on the
resource cost, test data only). The unpriced project follows it at once; the priced project keeps its rule and figures
and says so; a new project starts on the new rule; the command lists, applies once and then changes nothing.
"""
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from apps.core.models import Audit, Evidence
from apps.identity import intake
from apps.pmo import costing, costing_studio
from apps.pmo.costing_models import CostingRun
from apps.pmo.project_rates import card_roles, configured_rule
from apps.policy import organisation_rules
from apps.policy.services import resolve
from tests import test_costing_setup as setup_tests
from tests.test_costing_setup import CARD

FIRST = {**CARD, 'contingency': {'rate': '0', 'base': 'resource_cost'}}   # the first version records no contingency
CONTINGENCY = CARD                                                          # the second: 10% of the team cost


class FollowOrganisationCostingRuleTests(TestCase):
    setUp = setup_tests.CostingSetupTests.setUp
    person = setup_tests.CostingSetupTests.person
    appoint = setup_tests.CostingSetupTests.appoint
    url = setup_tests.CostingSetupTests.url
    read = setup_tests.CostingSetupTests.read
    send = setup_tests.CostingSetupTests.send
    save = setup_tests.CostingSetupTests.save
    confirm = setup_tests.CostingSetupTests.confirm
    use = setup_tests.CostingSetupTests.use
    version = setup_tests.CostingSetupTests.version

    def price(self, project):
        return setup_tests.price(self, project)

    def rule_of(self, project):
        _, rule, _, _ = costing.configured(project, self.ada)
        return rule.pk

    def test_unpriced_projects_follow_the_new_rule_and_priced_projects_keep_theirs(self):
        first = self.version(FIRST)
        quiet = intake.create_case(self.ada, 'acme', 'ACME-P1', 'Kora Logistics · fleet tracker', 'project')
        priced = intake.create_case(self.ada, 'acme', 'ACME-P2', 'Anchoria · portal', 'project')
        self.assertEqual((self.rule_of(quiet), self.rule_of(priced)), (first, first))
        self.assertFalse(costing_studio.priced(quiet))
        run = self.price(priced)
        figures = run.result
        self.assertTrue(costing_studio.priced(priced))
        self.assertIsNone(costing_studio.earlier_rule_note(priced))

        second = self.version(CONTINGENCY, first)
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
        self.assertIn('Organisation set-up', decision.body)   # Finance asks; the set-up account runs the policy steps
        copied = Audit.objects.filter(case=quiet, action='policy.organisation_rule_copied').order_by('-pk').first()
        self.assertEqual(copied.data['source'], head.pk)
        self.assertTrue(Audit.objects.filter(case=quiet, action='policy.organisation_rules_requested',
                                             actor=self.fin).exists())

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
        first = self.version(FIRST)
        quiet = intake.create_case(self.ada, 'acme', 'ACME-P1', 'Kora Logistics · fleet tracker', 'project')
        priced = intake.create_case(self.ada, 'acme', 'ACME-P2', 'Anchoria · portal', 'project')
        self.price(priced)
        # As on the live data from before this change: the new version is in use but nothing moved the projects.
        rule_id = self.version(CONTINGENCY, first, use=False)
        with patch.object(organisation_rules, 'apply_to_existing_projects', return_value=[]):
            self.use(self.ada, rule_id)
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
