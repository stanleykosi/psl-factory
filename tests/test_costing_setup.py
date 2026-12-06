"""4 Dec 2026: Setup builds PSL's costing rule from its rate card and uses it for every new project of the organisation.

Real services and PostgreSQL. The administration lead enters the rate card and publishes; the named rule owner (a PMO
lead) confirms the rule; the named price-check owner (a Finance lead) enters and confirms the examples. The rate card and
PSL's worked example are the PMO costing spreadsheet's, used as test data only.
"""
import re
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from apps.core.models import Case
from apps.core.services import add_evidence
from apps.identity import intake, staff
from apps.identity.models import Grant
from apps.pmo import costing
from apps.policy.services import register_reference, resolve
from tests.helpers import activate, rev
from tests.test_rate_card import CARD as SHEET

BASE = '/api/v1'
PASSWORD = 'a-throwaway-test-passphrase-91'
CARD = {**SHEET, 'roles': [{**r, 'monthly_rate': str(r['monthly_rate'])} for r in SHEET['roles']]}
WORKED = {'pm_ba': 100, 'developer': 82, 'uiux': 25, 'qa': 30, 'infrastructure': 5}


def costing_projects_list_has_home(test, user, home):
    test.client.force_login(user)
    return any(row.get('case_id') == str(home.pk) or row.get('id') == str(home.pk)
               for row in test.client.get(f'{BASE}/projects').json().get('items', []))


def rows(values):
    return [{'key': key, 'value': str(value)} for key, value in values.items()]


class CostingSetupTests(TestCase):
    def setUp(self):
        out = StringIO()
        call_command('start_organisation', '--tenant', 'acme', '--admin-username', 'ada@acme.example',
                     '--admin-name', 'Ada Admin', '--admin-email', 'ada@acme.example', stdout=out)
        staff.accept(re.search(r'/staff/join#(\S+)', out.getvalue()).group(1), PASSWORD)
        call_command('start_organisation', '--tenant', 'acme', '--confirm-admin', 'ada@acme.example', stdout=StringIO())
        users = get_user_model().objects
        self.ada = users.get(username='ada@acme.example')
        self.home = Case.objects.get(tenant='acme')
        # The named owners: grants on the home workspace stand in for staff admission, which these tests do not exercise.
        self.pat = self.person('pat@acme.example', 'case.read', 'costing.read', 'costing.source.read',
                               'costing.rule.review', 'evidence.add')
        # Entering examples is a grant, not a lead action, until PSL decides otherwise (see the PR note).
        self.fin = self.person('fin@acme.example', 'case.read', 'costing.read', 'costing.source.read',
                               'costing.oracle.capture', 'costing.oracle.review', 'evidence.add')
        self.proof = add_evidence(self.ada, self.home.pk, 'policy_decision', 'Signed decision.', 'synthetic:test')
        self.appoint({self.pat: 'PMO', self.fin: 'Finance'})

    def person(self, username, *actions):
        user = get_user_model().objects.create_user(username, first_name=username.split('@')[0].title(), password=PASSWORD)
        Grant.objects.bulk_create([Grant(case=self.home, user=user, action=action) for action in actions])
        return user

    def appoint(self, assignments):
        refs = [register_reference(self.ada, self.home.pk, f'role:{role}', 'schema:psl/role-assignment/v1',
                                   {'role': role, 'user_id': user.pk}, self.proof.pk).ref
                for user, role in assignments.items()]
        activate(self.ada, self.home, 'D05.role_principal_assignments', refs, self.proof)

    def url(self):
        return f'{BASE}/setup/{self.home.pk}/costing-rule'

    def read(self, user):
        self.client.force_login(user)
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def send(self, user, body, status=201):
        self.client.force_login(user)
        response = self.client.post(self.url(), {**body, 'revision': rev(self.home)}, content_type='application/json')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def rate_card(self, card=CARD, status=201):
        return self.send(self.ada, {
            'action': 'rate_card', 'card': card, 'predecessor_id': None, 'evidence_id': self.proof.pk,
            'owner_id': self.pat.pk, 'owner_role': 'PMO', 'price_check_owner_id': self.fin.pk,
            'price_check_role': 'Finance'}, status)

    def examples(self, rule_id, user=None, expected=None, status=201):
        expected = expected or {'resource_cost': '17325000.00', 'operational_cost': '0.00', 'contingency': '0.00',
                                'project_cost': '17325000.00', 'price:standard': '20790000.00',
                                'price:baseline': '19923750.00', 'price:floor': '19057500.00'}
        return self.send(user or self.fin, {
            'action': 'examples', 'rule_id': rule_id, 'predecessor_id': None,
            'normal': {'days': rows(WORKED), 'running': rows({'qa_operations': 0}), 'expected': rows(expected)},
            'exception': {'days': rows({'pm_ba': 10, 'qa': 4}), 'running': [], 'unknown': 'days:qa'}}, status)

    def confirm(self, user, action, rule_id, oracle_id=None, status=201, verdict='confirm'):
        body = {'action': action, 'rule_id': rule_id, 'verdict': verdict}
        if oracle_id:
            body['oracle_id'] = oracle_id
        return self.send(user, body, status)

    def publish(self, user, rule_id, oracle_id, status=201):
        return self.send(user, {'action': 'publish', 'rule_id': rule_id, 'oracle_id': oracle_id,
                                'evidence_id': self.proof.pk}, status)

    def test_the_organisation_costing_rule_opens_from_the_home_with_nothing_to_choose(self):
        # 6 Dec 2026: Setup reads the home workspace the scopes name; an organisation with no rule yet shows what is missing.
        self.client.force_login(self.ada)
        scopes = self.client.get(f'{BASE}/setup/scopes').json()
        self.assertEqual(scopes['organisation_homes'], [{'organisation': 'acme', 'case_id': str(self.home.pk)}])
        start = self.read(self.ada)
        self.assertEqual((start['is_home'], start['card'], start['rule'], start['examples']), (True, None, None, None))
        self.assertEqual(start['publication']['state'], 'not_published')
        self.assertTrue(start['can']['rate_card'])
        # A plain person on the home who holds no costing authority can neither read the rule's details nor change it.
        plain = self.person('plain@acme.example', 'case.read', 'policy.read', 'costing.read')
        self.client.force_login(plain)
        self.assertEqual(self.client.get(self.url()).status_code, 403)
        self.send(plain, {'action': 'rate_card', 'card': CARD, 'predecessor_id': None, 'evidence_id': self.proof.pk,
                          'owner_id': self.pat.pk, 'owner_role': 'PMO', 'price_check_owner_id': self.fin.pk,
                          'price_check_role': 'Finance'}, 403)

    def test_the_admin_attaches_the_signed_decision_on_the_home_workspace(self):
        # 4 Dec 2026: the rate card's proof upload answered 404 for the admin, whose access comes through a staff role.
        from unittest.mock import patch
        from django.core.files.uploadedfile import SimpleUploadedFile
        from adapters import case_uploads
        self.enterContext(patch.object(case_uploads, 'put', return_value=None))
        self.client.force_login(self.ada)
        response = self.client.post(f'{BASE}/cases/{self.home.pk}/files',
                                    {'file': SimpleUploadedFile('decision.pdf', b'%PDF-1.4 signed', 'application/pdf')})
        self.assertIn(response.status_code, (200, 201), response.content)
        self.assertEqual(response.json()['name'], 'decision.pdf')
        self.assertEqual(self.client.get(f'{BASE}/cases/{self.home.pk}/files').status_code, 200)
        self.client.force_login(self.person('nobody@acme.example'))
        response = self.client.post(f'{BASE}/cases/{self.home.pk}/files',
                                    {'file': SimpleUploadedFile('x.pdf', b'%PDF-1.4', 'application/pdf')})
        self.assertEqual(response.status_code, 404)

    def test_the_admin_reads_every_rule_and_reviews_who_does_what(self):
        # 4 Dec 2026: the Rules page said "Can't be read" for the admin, whose access comes through a staff role, and the
        # review buttons of a saved Who does what draft were missing.
        self.client.force_login(self.ada)
        items = self.client.get(f'{BASE}/setup/{self.home.pk}/rules').json()['items']
        # The costing rule is the admin's to read; Finance and Delivery rules stay with those departments.
        costing_row = next(row for row in items if row['component'].startswith('P14'))
        self.assertNotEqual(costing_row['status'], 'UNAVAILABLE', items)
        versions = self.client.get(f'{BASE}/setup/{self.home.pk}/policy-configurations',
                                   {'component': 'D05.role_principal_assignments'})
        self.assertEqual(versions.status_code, 200, versions.content)
        active = [row for row in versions.json()['items'] if row['state'] == 'active']
        self.assertTrue(active and active[0]['actions'] == ['revoked'], versions.json())

    def test_rate_card_to_a_new_project_priced_the_way_the_spreadsheet_prices_it(self):
        start = self.read(self.ada)
        self.assertEqual((start['card'], start['rule'], start['is_home']), (None, None, True))
        self.assertTrue(start['can']['rate_card'])
        self.assertFalse(start['can']['publish'])

        rule_id = self.rate_card()['id']
        read = self.read(self.ada)
        self.assertEqual(read['card']['working_days'], 20)
        self.assertEqual(read['card']['roles'][0], {'key': 'pm_ba', 'name': 'PM / BA', 'monthly_rate': '1200000'})
        self.assertEqual((read['rule']['status'], read['rule']['owner']['name'], read['rule']['owner']['appointed']),
                         ('waiting', 'Pat', True))
        self.assertFalse(self.read(self.pat)['can']['examples'])
        self.assertTrue(self.read(self.fin)['can']['examples'])

        oracle_id = self.examples(rule_id)['id']
        examples = self.read(self.fin)['examples']
        normal, exception = examples['items']
        self.assertTrue(normal['matches'] and exception['matches'])
        self.assertEqual({row['key']: row['value'] for row in normal['actual']}['price:standard'], '20790000.00')
        self.assertEqual((exception['actual_status'], exception['actual'][0]['value']), ('held', None))
        self.assertIn('QA Tester (days)', ' '.join(exception['findings']))

        self.assertTrue(self.read(self.pat)['can']['rule_review'])
        self.assertFalse(self.read(self.pat)['can']['oracle_review'])
        self.confirm(self.pat, 'rule_review', rule_id)
        self.confirm(self.fin, 'oracle_review', rule_id, oracle_id)
        done = self.read(self.ada)
        self.assertEqual((done['rule']['status'], done['examples']['status']), ('confirmed', 'confirmed'))
        self.assertTrue(done['can']['publish'])
        self.assertEqual(done['publication']['state'], 'not_published')

        self.publish(self.ada, rule_id, oracle_id)
        self.assertEqual(self.read(self.ada)['publication']['state'], 'current')
        self.assertFalse(self.read(self.ada)['can']['publish'])

        project = intake.create_case(self.ada, 'acme', 'ACME-P1', 'Kora Logistics · fleet tracker', 'project')
        # 4 Dec 2026: copying the organisation's rules moves the project's version on; the caller holds the current one.
        self.assertEqual(project.revision, Case.objects.get(pk=project.pk).revision)
        self.assertFalse(costing_projects_list_has_home(self, self.ada, self.home))
        self.assertEqual(resolve(costing.COMPONENT, project).status, 'ACTIVE')
        from apps.pmo.rate_card import inputs_for
        from adapters.costing import calculate

        rule = costing.CostingRule.objects.get(pk=rule_id)
        result = calculate(rule.payload, inputs_for(CARD, WORKED, {}))
        self.assertEqual({v['key']: v['value'] for v in result['values']}['project_cost'], '17325000.00')
        _, configured, _, _ = costing.configured(project, self.ada)
        self.assertEqual(configured.pk, rule_id)

    def test_only_the_named_people_confirm_and_nothing_is_used_before_both_confirm(self):
        rule_id = self.rate_card()['id']
        oracle_id = self.examples(rule_id)['id']
        self.confirm(self.fin, 'rule_review', rule_id, status=403)              # not the rule's owner
        self.confirm(self.ada, 'rule_review', rule_id, status=403)
        self.confirm(self.pat, 'oracle_review', rule_id, oracle_id, status=403)  # the owner never confirms the price check
        self.publish(self.ada, rule_id, oracle_id, status=422)                   # nothing confirmed yet
        self.confirm(self.pat, 'rule_review', rule_id)
        self.publish(self.ada, rule_id, oracle_id, status=422)                   # the price check is still waiting
        self.assertEqual(self.read(self.ada)['publication']['state'], 'not_published')
        self.confirm(self.fin, 'oracle_review', rule_id, oracle_id)
        self.publish(self.pat, rule_id, oracle_id, status=403)                   # the owner cannot configure rules
        self.assertEqual(resolve(costing.COMPONENT, self.home).status, 'MISSING')

    def test_wrong_expected_prices_and_the_wrong_person_are_refused(self):
        rule_id = self.rate_card()['id']
        self.examples(rule_id, user=self.pat, status=403)
        wrong = {'resource_cost': '17325000.00', 'operational_cost': '0', 'contingency': '0', 'project_cost': '1',
                 'price:standard': '2', 'price:baseline': '3', 'price:floor': '4'}
        oracle_id = self.examples(rule_id, expected=wrong)['id']
        self.assertFalse(self.read(self.fin)['examples']['items'][0]['matches'])
        self.confirm(self.pat, 'rule_review', rule_id)
        self.confirm(self.fin, 'oracle_review', rule_id, oracle_id, status=422)  # examples must match the rule

    def test_a_recorded_contingency_still_needs_a_matching_price_check(self):
        self.rate_card({**CARD, 'contingency': {'rate': '', 'base': 'resource_cost'}}, 422)
        self.assertIsNone(self.read(self.ada)['rule'])
        card = {**CARD, 'contingency': {'rate': '0.1', 'base': 'resource_cost'}}
        rule_id = self.rate_card(card)['id']
        read = self.read(self.fin)
        self.assertEqual(read['card']['contingency'], {'rate': '0.1', 'base': 'resource_cost'})
        self.assertTrue(read['rule']['has_contingency'])
        self.assertIn({'key': 'contingency', 'label': 'Contingency'}, read['outputs'])
        self.assertIn('third_party_apis', [row['key'] for row in read['running']])
        expected = {'resource_cost': '17325000.00', 'operational_cost': '0.00', 'contingency': '1732500.00',
                    'project_cost': '19057500.00', 'price:standard': '22869000.00', 'price:baseline': '21916125.00',
                    'price:floor': '20963250.00'}
        without = {k: v for k, v in expected.items() if k != 'contingency'}
        self.examples(rule_id, expected=without, status=422)                            # the check must prove contingency
        oracle_id = self.examples(rule_id, expected=expected)['id']
        normal = self.read(self.fin)['examples']['items'][0]
        self.assertTrue(normal['matches'])
        self.assertIn({'key': 'contingency', 'label': 'Contingency', 'value': '1732500.00'}, normal['actual'])
        self.confirm(self.pat, 'rule_review', rule_id)
        self.confirm(self.fin, 'oracle_review', rule_id, oracle_id)
        self.assertEqual(self.read(self.ada)['examples']['status'], 'confirmed')

    def test_rate_card_without_contingency_can_be_checked_and_published(self):
        card = {k: v for k, v in CARD.items() if k != 'contingency'}
        rule_id = self.rate_card(card)['id']
        read = self.read(self.pat)
        self.assertNotIn('contingency', read['card'])
        self.assertFalse(read['rule']['has_contingency'])
        self.assertTrue(read['can']['rule_review'])
        self.assertIn('third_party_apis', [row['key'] for row in read['running']])
        expected = {'resource_cost': '17325000.00', 'operational_cost': '693000.00', 'project_cost': '18018000.00',
                    'price:standard': '21621600.00', 'price:baseline': '20720700.00', 'price:floor': '19819800.00'}
        oracle_id = self.send(self.fin, {
            'action': 'examples', 'rule_id': rule_id, 'predecessor_id': None,
            'normal': {'days': rows(WORKED), 'running': rows({'qa_operations': 420000, 'third_party_apis': 273000}),
                       'expected': rows(expected)},
            'exception': {'days': rows(WORKED), 'running': [], 'unknown': 'running:third_party_apis'},
        })['id']
        normal, exception = self.read(self.fin)['examples']['items']
        self.assertTrue(normal['matches'])
        self.assertEqual({val['key']: val['value'] for val in normal['actual']}, expected)
        self.assertEqual(exception['actual_status'], 'held')
        self.confirm(self.pat, 'rule_review', rule_id)
        self.assertTrue(self.read(self.fin)['can']['oracle_review'])
        self.confirm(self.fin, 'oracle_review', rule_id, oracle_id)
        self.publish(self.ada, rule_id, oracle_id)
        self.assertEqual(self.read(self.ada)['publication']['state'], 'current')

    def test_a_bad_card_and_a_missing_owner_are_refused(self):
        body = {'action': 'rate_card', 'card': {**CARD, 'working_days': 0}, 'predecessor_id': None,
                'evidence_id': self.proof.pk, 'owner_id': self.pat.pk, 'owner_role': 'PMO',
                'price_check_owner_id': self.fin.pk, 'price_check_role': 'Finance'}
        self.send(self.ada, body, 422)
        self.send(self.ada, {**body, 'card': CARD, 'price_check_owner_id': self.pat.pk}, 422)   # same person for both
        stranger = get_user_model().objects.create_user('stranger')
        self.send(self.ada, {**body, 'card': CARD, 'owner_id': stranger.pk}, 422)
        self.send(self.pat, {**body, 'card': CARD}, 403)                                       # not allowed to enter it
        self.assertEqual(self.read(self.ada)['rule'], None)


class CostingSetupThroughTeamRolesTests(CostingSetupTests):
    """4 Dec 2026: the same path with the PMO Lead and Finance Lead admitted as team leads (no stored grants), named by
    PSL's own role names, and department leads reading the organisation's rules in Setup without changing them."""

    def setUp(self):
        out = StringIO()
        call_command('start_organisation', '--tenant', 'acme', '--admin-username', 'ada@acme.example',
                     '--admin-name', 'Ada Admin', '--admin-email', 'ada@acme.example', stdout=out)
        staff.accept(re.search(r'/staff/join#(\S+)', out.getvalue()).group(1), PASSWORD)
        call_command('start_organisation', '--tenant', 'acme', '--confirm-admin', 'ada@acme.example', stdout=StringIO())
        from apps.identity import teams

        users = get_user_model().objects
        self.ada = users.get(username='ada@acme.example')
        self.home = Case.objects.get(tenant='acme')
        self.pat = self.lead(teams.create_team(self.ada, self.home.pk, 'pmo-lead', 'PMO'), 'pat@acme.example', 'pmo-lead')
        self.fin = self.lead(teams.create_team(self.ada, self.home.pk, 'finance-lead', 'Finance'), 'fin@acme.example',
                             'finance-lead')
        self.assertFalse(Grant.objects.filter(user__in=[self.pat, self.fin], case=self.home).exists())
        self.proof = add_evidence(self.ada, self.home.pk, 'policy_decision', 'Signed decision.', 'synthetic:test')
        self.appoint({self.pat: 'PMO Lead', self.fin: 'Finance'})

    def lead(self, team, username, role):
        self.home.refresh_from_db(fields=['revision'])
        _, token = staff.invite_person(self.ada, self.home.pk, username, username.split('@')[0].title(), username,
                                       self.home.revision, role=role, mode='lead', team_id=team.pk)
        staff.accept(token, PASSWORD)
        return get_user_model().objects.get(username=username)

    def rate_card(self, card=CARD, status=201):
        return self.send(self.ada, {
            'action': 'rate_card', 'card': card, 'predecessor_id': None, 'evidence_id': self.proof.pk,
            'owner_id': self.pat.pk, 'owner_role': 'PMO Lead', 'price_check_owner_id': self.fin.pk,
            'price_check_role': 'Finance'}, status)

    def test_department_leads_read_the_organisation_rules_but_never_change_them(self):
        from django.core.exceptions import PermissionDenied

        from apps.identity.services import require

        for lead in (self.pat, self.fin):
            self.client.force_login(lead)
            self.assertEqual(self.client.get(f'{BASE}/setup/{self.home.pk}/rules').status_code, 200)
            require(lead, self.home, 'policy.read')
            for action in ('policy.configure', 'policy.activate'):
                with self.assertRaises(PermissionDenied):
                    require(lead, self.home, action)
