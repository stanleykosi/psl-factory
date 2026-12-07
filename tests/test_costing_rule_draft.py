"""7 Dec 2026 (live): an unconfirmed costing rule draft must never stop the rule in use.

Real services and PostgreSQL. What happened on the live platform: PSL's rule in use was a card saved before 7 Dec (monthly
rates, named owners). Administration changed the rule in Setup, which made a daily-rate draft that the PMO Lead and Finance
had not confirmed. From then on no project could read its costing rule: the estimates showed role keys, every cost was
unknown and Costing waited. The draft superseded the rule in use because only a rule confirmed by role was kept current
while a newer draft waited.

Here, as there: the rule in use prices a project; an admin changes the rule (a draft, no confirmations); the project still
reads the card with its role names, its estimates check against the card and the calculation runs with the rule in use.
Then Finance approves and the draft is put in use: a project that has priced nothing follows the new
version, and the priced project keeps its version and its figures. The rates are test data only.
"""
import json
import uuid
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.core.factory_api import costing_setup
from apps.core.services import add_evidence
from apps.identity import intake
from apps.identity.models import Grant
from apps.pmo import commercial_stations as stations, costing
from apps.pmo.rate_card import RUNNING_COSTS, inputs_for
from apps.policy.services import resolve
from tests import test_costing_setup as setup_tests
from tests.helpers import rev
from tests.test_costing_setup import CARD, PASSWORD, WORKED, with_rate
from tests.test_rate_card import CARD as MONTHLY_CARD

MONTHLY = {**MONTHLY_CARD, 'contingency': {'rate': '0.1', 'base': 'resource_cost'}}


class RuleInUseWhileDraftWaitsTests(TestCase):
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
    monthly_rule = setup_tests.MonthlyCardTests.monthly_rule

    def monthly_in_use(self):
        """The live rule in use: a card saved before 7 Dec 2026 (named owners), confirmed by both of them and put in use for PSL,
        as Setup did then. Setup now approves only Finance-approved drafts, so the test stands in for the earlier Setup."""
        rule = self.monthly_rule(MONTHLY)
        proof = add_evidence(self.pat, self.home.pk, 'p14_review', json.dumps(
            {'verdict': 'confirm', 'as': 'PMO Lead', 'rule_id': rule.pk, 'rule_sha256': rule.sha256}, sort_keys=True), 'test')
        costing.review(self.pat, self.home.pk, rule.pk, None, 'confirm', f'test-{uuid.uuid4().hex}', proof.pk, None)
        check = costing_setup.record_sample(self.fin, self.home, rule)
        proof = add_evidence(self.fin, self.home.pk, 'p14_review', json.dumps(
            {'verdict': 'confirm', 'as': 'Finance', 'rule_id': rule.pk, 'oracle_id': check.pk, 'rule_sha256': rule.sha256},
            sort_keys=True), 'test')
        costing.review(self.fin, self.home.pk, rule.pk, check.pk, 'confirm', f'test-{uuid.uuid4().hex}', proof.pk, None)
        with patch.object(costing_setup, 'current_draft', lambda case, rule_id: costing.rule_for(case, rule_id)):
            self.use(self.ada, rule.pk)
        return rule.pk

    def project(self, number, title):
        project = intake.create_case(self.ada, 'acme', f'ACME-P{number}', title, 'project')
        pm = get_user_model().objects.create_user(f'pm-{uuid.uuid4().hex[:6]}@acme.example', password=PASSWORD)
        Grant.objects.bulk_create([Grant(case=self.home, user=pm, action=action)
                                   for action in ('case.read', 'costing.read', 'costing.source.read')])
        Grant.objects.bulk_create([Grant(case=project, user=pm, action=action) for action in
                                   ('case.read', 'costing.read', 'costing.calculate', 'costing.source.read', 'evidence.add')])
        return project, pm

    def calculate(self, project, pm, card):
        ids = {kind: add_evidence(pm, project.pk, kind, f'{kind} for the test', 'synthetic:test').pk
               for kind in ('plan', 'engineering_estimate', 'security_estimate')}
        inputs = add_evidence(pm, project.pk, 'p14_inputs', json.dumps(inputs_for(card, WORKED, {})), 'synthetic:test')
        return costing.run(pm, project.pk, ids['plan'], ids['engineering_estimate'], ids['security_estimate'], inputs.pk,
                           f'test-{uuid.uuid4().hex}', rev(project))

    def reads_rule(self, project, pm, rule_id, card):
        """The project reads `rule_id` with the card's role names, and its estimates check against that card."""
        self.assertEqual(resolve(costing.COMPONENT, project).status, 'ACTIVE')
        self.assertEqual(costing.configured(project, pm)[1].pk, rule_id)
        roles, _, rule = stations.card(project, pm)
        self.assertEqual(rule.pk, rule_id)
        self.assertEqual(roles, [(row['key'], row['name']) for row in card['roles']])
        estimate = {'roles': [{'role_key': key, 'people': 1, 'days_each': str(days)} for key, days in WORKED.items()],
                    'running_costs': {key: '0' for key, _ in RUNNING_COSTS}, 'milestones': []}
        names = {key: name for key, name in roles}
        self.assertEqual([row['role'] for row in stations.checked_estimates(project, estimate, pm)['roles']],
                         [names[key] for key in WORKED])

    def the_draft_waits_then_is_put_in_use(self, first, card):
        priced, pm = self.project(1, 'Harbourline · fleet tracker')
        quiet, quiet_pm = self.project(2, 'Kora Logistics · portal')
        before = self.calculate(priced, pm, card)
        self.assertEqual((before.rule_id, before.result['status']), (first, 'known'))

        # Administration changes the rule: a new draft, and nobody has confirmed it.
        draft = self.save(with_rate(CARD, 'developer', '110000'), first)['id']
        read = self.read(self.ada)
        self.assertEqual((read['rule']['id'], read['rule']['state'], read['in_use']['id']), (draft, 'draft', first))
        self.assertEqual({row['status'] for row in read['confirmations']}, {'waiting'})

        # Every project keeps the rule in use: the card with its names, the estimates and the calculation.
        self.reads_rule(priced, pm, first, card)
        self.reads_rule(quiet, quiet_pm, first, card)
        again = self.calculate(priced, pm, card)
        self.assertEqual((again.rule_id, again.result['values']), (first, before.result['values']))
        costing.current_run(again)
        late, late_pm = self.project(3, 'Anchoria · app')
        self.reads_rule(late, late_pm, first, card)

        # Finance's one press approves and uses it: projects that priced nothing follow, the priced project keeps its rule.
        self.use(self.fin, draft)
        new = with_rate(CARD, 'developer', '110000')
        self.reads_rule(quiet, quiet_pm, draft, new)
        fresh, fresh_pm = self.project(4, 'Bvndle · app')
        self.reads_rule(fresh, fresh_pm, draft, new)
        self.assertEqual(self.calculate(fresh, fresh_pm, new).rule_id, draft)
        self.reads_rule(priced, pm, first, card)
        kept = self.calculate(priced, pm, card)
        self.assertEqual((kept.rule_id, kept.result['values']), (first, before.result['values']))

    def test_a_draft_never_stops_a_rule_from_before_7_december_in_use(self):
        self.the_draft_waits_then_is_put_in_use(self.monthly_in_use(), MONTHLY)

    def test_a_draft_never_stops_a_daily_rule_in_use(self):
        self.the_draft_waits_then_is_put_in_use(self.version(), CARD)
