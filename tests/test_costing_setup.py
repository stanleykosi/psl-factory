"""7 Dec 2026: Setup's costing rule for all of PSL (CON-SP-RULE, boards SETUP-costing-f-desktop and -phone).

Real services and PostgreSQL. The administration lead, the PMO Lead or Finance enters a daily rate per role, the margins and the
contingency; Finance alone approves the rule and its sample check, and one press of Finance's button approves it and puts it
in use for PSL (design engineer decision 7 Dec 2026, replaces the two-person confirm; PSL to confirm). Nothing is uploaded: the
approval records who and when. Any change is a new draft with no approval, and the version in use stays in use until the draft is. The daily rates are the board's (PSL's June 2026 monthly rates over 20 working days), used as test
data only; the platform's rates are entered by PSL in Setup.
"""
import json
import re
import uuid
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from adapters.costing import calculate
from apps.core.models import Case
from apps.core.services import add_evidence
from apps.identity import intake, staff
from apps.identity.models import Grant
from apps.pmo import costing
from apps.pmo.rate_card import checked, daily_rate, inputs_for, rule_from_rate_card
from apps.policy.services import register_reference, resolve
from tests.helpers import activate, rev
from tests.test_rate_card import CARD as MONTHLY_CARD

BASE = '/api/v1'
PASSWORD = 'a-throwaway-test-passphrase-91'
DAILY = [('pm_ba', 'PM/BA', '60000'), ('senior_developer', 'Senior Developer', '135000'), ('developer', 'Developer', '100000'),
         ('website_developer', 'Website Developer', '60000'), ('senior_uiux', 'Senior UI/UX', '75000'),
         ('uiux', 'UI/UX', '50000'), ('senior_qa', 'Senior QA Tester', '55000'), ('qa', 'QA Tester', '50000'),
         ('security', 'Security Engineer', '80000'), ('infrastructure', 'Infrastructure Engineer', '75000'),
         ('sharepoint', 'SharePoint Engineer', '218750')]
CARD = {'roles': [{'key': k, 'name': n, 'daily_rate': r} for k, n, r in DAILY],
        'margins': {'standard': '0.2', 'baseline': '0.15', 'floor': '0.1'}, 'currency': 'NGN',
        'contingency': {'rate': '0.1', 'base': 'resource_cost'}}
WORKED = {'pm_ba': 100, 'developer': 82, 'uiux': 25, 'qa': 30, 'infrastructure': 5}
# The spreadsheet's worked example on these rates with 10% contingency on the team cost.
PRICED = {'resource_cost': '17325000.00', 'operational_cost': '0.00', 'contingency': '1732500.00',
          'project_cost': '19057500.00', 'price:standard': '22869000.00', 'price:baseline': '21916125.00',
          'price:floor': '20963250.00'}


def costing_projects_list_has_home(test, user, home):
    test.client.force_login(user)
    return any(row.get('case_id') == str(home.pk) or row.get('id') == str(home.pk)
               for row in test.client.get(f'{BASE}/projects').json().get('items', []))


def with_rate(card, key, rate):
    return {**card, 'roles': [dict(row, daily_rate=rate) if row['key'] == key else row for row in card['roles']]}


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
        # Grants on the home workspace stand in for staff admission, which these tests do not exercise.
        self.pat = self.person('pat@acme.example', 'case.read', 'costing.read', 'costing.source.read',
                               'costing.rule.review', 'evidence.add')
        self.fin = self.person('fin@acme.example', 'case.read', 'costing.read', 'costing.source.read',
                               'costing.oracle.capture', 'costing.oracle.review', 'evidence.add')
        self.proof = add_evidence(self.ada, self.home.pk, 'policy_decision', 'Signed decision.', 'synthetic:test')
        self.appoint({self.pat: 'PMO Lead', self.fin: 'Finance'})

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

    def save(self, card=CARD, predecessor=None, status=201, user=None):
        return self.send(user or self.ada, {'action': 'save', 'card': card, 'predecessor_id': predecessor}, status)

    def confirm(self, user, rule_id, who, status=201):
        return self.send(user, {'action': 'confirm', 'rule_id': rule_id, 'as': who}, status)

    def use(self, user, rule_id, status=201):
        return self.send(user, {'action': 'use', 'rule_id': rule_id}, status)

    def version(self, card=CARD, predecessor=None, use=True):
        """A version saved, then approved by Finance and (unless `use` is False) put in use; Finance's one press does both."""
        rule_id = self.save(card, predecessor)['id']
        if use:
            self.use(self.fin, rule_id)
        else:
            self.confirm(self.fin, rule_id, 'finance')
        return rule_id

    def confirmations(self, read):
        return {row['key']: row for row in read['confirmations']}

    def test_the_organisation_costing_rule_opens_from_the_home_with_nothing_to_choose(self):
        # 6 Dec 2026: Setup reads the home workspace the scopes name; an organisation with no rule yet shows what is missing.
        self.client.force_login(self.ada)
        scopes = self.client.get(f'{BASE}/setup/scopes').json()
        self.assertEqual(scopes['organisation_homes'], [{'organisation': 'acme', 'case_id': str(self.home.pk)}])
        start = self.read(self.ada)
        self.assertEqual((start['is_home'], start['card'], start['rule'], start['sample']), (True, None, None, None))
        self.assertEqual((start['confirmations'], start['in_use']), ([], None))
        self.assertEqual((start['can'], start['use_reason']), ({'edit': True, 'use': False}, 'Enter the daily rates first.'))
        # A plain person on the home who holds no costing authority can neither read the rule's details nor change it.
        plain = self.person('plain@acme.example', 'case.read', 'policy.read', 'costing.read')
        self.client.force_login(plain)
        self.assertEqual(self.client.get(self.url()).status_code, 403)
        self.save(user=plain, status=403)
        # 7 Dec 2026: the PMO Lead and Finance change it (and Administration); a member who reads it does not.
        self.assertTrue(self.read(self.pat)['can']['edit'] and self.read(self.fin)['can']['edit'])
        member = self.person('member@acme.example', 'case.read', 'costing.read', 'costing.source.read', 'evidence.add')
        self.assertEqual((self.read(member)['can']['edit'], self.read(member)['edit_reason']),
                         (False, 'Only the PMO Lead or Finance changes the costing rule.'))
        self.save(user=member, status=403)                                     # a 403 never carries the server's reason

    def test_the_admin_attaches_files_on_the_home_workspace(self):
        # 4 Dec 2026: an upload to the home answered 404 for the admin, whose access comes through a staff role.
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

    def test_the_sample_check_is_the_board_worked_out_by_the_costing_calculator(self):
        rule_id = self.save()['id']
        read = self.read(self.fin)
        self.assertEqual(read['card']['roles'][2], {'key': 'developer', 'name': 'Developer', 'daily_rate': '100000'})
        self.assertNotIn('working_days', read['card'])
        self.assertEqual(read['rule']['state'], 'draft')
        sample = read['sample']
        self.assertEqual([(l['name'], l['days'], l['daily_rate'], l['cost']) for l in sample['lines']],
                         [('Developer', '10', '100000', '1000000.00'), ('QA Tester', '5', '50000', '250000.00')])
        self.assertEqual((sample['team_cost'], sample['contingency_rate'], sample['contingency'], sample['total_cost']),
                         ('1250000.00', '0.1', '125000.00', '1375000.00'))
        self.assertEqual([(p['key'], p['margin'], p['value']) for p in sample['prices']],
                         [('standard', '0.2', '1650000.00'), ('baseline', '0.15', '1581250.00'), ('floor', '0.1', '1512500.00')])
        # The same figures as the calculator gives on the exact saved rule: price = total cost × (1 + margin).
        rule = costing.CostingRule.objects.get(pk=rule_id)
        result = calculate(rule.payload, inputs_for(CARD, {'developer': 10, 'qa': 5}, {}))
        self.assertEqual({v['key']: v['value'] for v in result['values']}['price:baseline'], '1581250.00')
        self.assertEqual(Decimal('1375000') * Decimal('1.15'), Decimal('1581250'))
        # Without a Developer or QA Tester the sample uses the first roles on the card.
        later = self.save({**CARD, 'roles': CARD['roles'][:2]}, rule_id)['id']
        lines = self.read(self.fin)['sample']['lines']
        self.assertEqual([(l['name'], l['days']) for l in lines], [('PM/BA', '10'), ('Senior Developer', '5')])
        self.assertNotEqual(later, rule_id)

    def test_finance_approves_and_uses_in_one_press_and_the_costing_prices_with_it(self):
        rule_id = self.save(user=self.pat)['id']                               # the PMO Lead changed it
        waiting = self.confirmations(self.read(self.fin))
        self.assertEqual(list(waiting), ['finance'])                           # no PMO Lead confirmation any more
        self.assertEqual((waiting['finance']['people'], waiting['finance']['can'], waiting['finance']['yours']),
                         (['Fin'], True, True))
        as_pat = self.read(self.pat)
        self.assertFalse(self.confirmations(as_pat)['finance']['can'])         # she sees "waiting for Finance", no button
        self.assertEqual((as_pat['can']['use'], as_pat['use_reason'], as_pat['rule']['saved_by_you']),
                         (False, 'Waiting for Finance to approve.', True))
        read = self.read(self.fin)
        self.assertEqual((read['can']['use'], read['use_reason'], read['rule']['saved_by_you']), (True, None, False))
        member = self.person('member@acme.example', 'case.read', 'costing.read', 'costing.source.read', 'evidence.add')
        self.assertFalse(self.read(member)['can']['use'])
        self.use(member, rule_id, status=403)
        self.use(self.pat, rule_id, status=403)                                # the editor is not Finance: cannot approve it
        self.use(self.ada, rule_id, status=403)                                # nor can Administration
        self.assertIsNone(self.read(self.ada)['in_use'])
        self.assertEqual(self.confirmations(self.read(self.ada))['finance']['status'], 'waiting')

        self.use(self.fin, rule_id)                                            # one press: approved and in use
        used = self.read(self.ada)
        self.assertEqual((used['rule']['state'], used['in_use']['id']), ('in_use', rule_id))
        self.assertEqual(used['use_reason'], 'This version is in use for PSL.')
        approval = self.confirmations(used)['finance']
        self.assertEqual((approval['status'], approval['by']), ('confirmed', 'Fin'))
        self.assertIsNotNone(approval['at'])
        self.assertEqual([(row['text'], row['by']) for row in used['history']],
                         [('Version 1 put in use for PSL', 'Fin'), ('Version 1 approved by Finance', 'Fin'),
                          ('Version 1 saved', 'Pat')])                         # history keeps every step with who and when
        # The recorded decision names the editor and the approver and when: nothing uploaded.
        from apps.core.models import Evidence
        decision = Evidence.objects.filter(case=self.home, kind='policy_decision').order_by('-pk').first()
        recorded = json.loads(decision.body.split('\n\n', 1)[1])
        self.assertEqual((recorded['edited_by'], recorded['approved']['as'], recorded['approved']['by']), ('Pat', 'Finance', 'Fin'))
        self.assertTrue(recorded['edited_at'] and recorded['approved']['at'])

        # A new project's costing station prices with this rule and its daily rates.
        project = intake.create_case(self.ada, 'acme', 'ACME-P1', 'Kora Logistics · fleet tracker', 'project')
        self.assertFalse(costing_projects_list_has_home(self, self.ada, self.home))
        self.assertEqual(resolve(costing.COMPONENT, project).status, 'ACTIVE')
        self.assertEqual(costing.configured(project, self.ada)[1].pk, rule_id)
        run = price(self, project)
        self.assertEqual((run.rule_id, run.result['status']), (rule_id, 'known'))
        self.assertEqual({v['key']: v['value'] for v in run.result['values']}, PRICED)

    def test_a_finance_editor_is_recorded_as_editor_and_approver_by_one_press(self):
        rule_id = self.save(user=self.fin)['id']                               # Finance changed it
        read = self.read(self.fin)
        self.assertEqual((read['rule']['saved_by_you'], read['can']['use']), (True, True))
        self.assertTrue(self.confirmations(read)['finance']['can'])            # no second person is needed
        self.use(self.fin, rule_id)
        used = self.read(self.ada)
        self.assertEqual((used['rule']['saved_by'], self.confirmations(used)['finance']['by'], used['in_use']['id']),
                         ('Fin', 'Fin', rule_id))
        self.use(self.fin, rule_id, status=422)                                # already in use
        self.assertEqual(self.read(self.ada)['in_use'], {'id': rule_id, 'version': 1})

    def test_the_approval_alone_leaves_the_draft_out_of_use_and_only_the_approver_or_admin_uses_it(self):
        rule_id = self.save()['id']
        self.confirm(self.fin, rule_id, 'finance')
        self.confirm(self.fin, rule_id, 'finance', status=422)                 # once is enough
        self.assertIsNone(self.read(self.ada)['in_use'])
        self.assertEqual((self.read(self.ada)['can']['use'], self.read(self.pat)['can']['use']), (True, False))
        self.use(self.pat, rule_id, status=403)
        self.use(self.ada, rule_id)                                            # Administration may put an approved rule in use
        self.assertEqual(self.read(self.ada)['in_use'], {'id': rule_id, 'version': 1})

    def test_only_finance_approves(self):
        rule_id = self.save(user=self.pat)['id']
        self.confirm(self.pat, rule_id, 'finance', status=403)                 # the PMO Lead who changed it cannot approve it
        self.confirm(self.ada, rule_id, 'finance', status=403)                 # nor can Administration
        other = self.person('other@acme.example', 'case.read', 'costing.read', 'costing.source.read',
                            'costing.oracle.capture', 'costing.oracle.review', 'evidence.add')
        self.confirm(other, rule_id, 'finance', status=403)                    # Who does what does not name them Finance
        self.confirm(self.pat, rule_id, 'pmo_lead', status=422)                # there is no PMO Lead confirmation
        self.assertEqual(self.confirmations(self.read(self.ada))['finance']['status'], 'waiting')
        self.assertIsNone(self.read(self.ada)['in_use'])

    def test_an_edit_clears_both_confirmations_and_the_rule_in_use_stays_until_the_new_one_is_used(self):
        first = self.version()
        project = intake.create_case(self.ada, 'acme', 'ACME-P1', 'Kora Logistics · fleet tracker', 'project')
        self.assertEqual(costing.configured(project, self.ada)[1].pk, first)
        second = self.save(with_rate(CARD, 'developer', '110000'), first)['id']
        read = self.read(self.ada)
        self.assertEqual((read['rule']['id'], read['rule']['version'], read['rule']['state']), (second, 2, 'draft'))
        self.assertEqual({row['key']: row['status'] for row in read['confirmations']}, {'finance': 'waiting'})
        self.assertEqual(read['sample']['lines'][0]['cost'], '1100000.00')
        # The version in use stays in use (and valid) while the draft waits; its history is kept.
        self.assertEqual(read['in_use'], {'id': first, 'version': 1})
        self.assertEqual(resolve(costing.COMPONENT, project).status, 'ACTIVE')
        fresh = intake.create_case(self.ada, 'acme', 'ACME-P2', 'Anchoria · portal', 'project')
        self.assertEqual(costing.configured(fresh, self.ada)[1].pk, first)   # a new project still starts on version 1
        self.assertEqual(costing.configured(project, self.ada)[1].pk, first)
        self.assertIn('Version 1 put in use for PSL', [row['text'] for row in read['history']])
        self.save(CARD, first, status=409)                                     # the draft moved on: stale
        # The older draft can no longer be confirmed or used.
        third = self.save(with_rate(CARD, 'developer', '120000'), second)['id']
        self.confirm(self.fin, second, 'finance', status=422)
        self.use(self.fin, second, status=422)
        self.confirm(self.fin, third, 'finance')
        # A change after the approval clears it again.
        fourth = self.save(with_rate(CARD, 'developer', '125000'), third)['id']
        self.assertEqual({row['status'] for row in self.read(self.ada)['confirmations']}, {'waiting'})
        self.use(self.pat, fourth, status=403)
        self.use(self.fin, fourth)
        self.assertEqual(self.read(self.ada)['in_use']['id'], fourth)
        self.assertEqual(costing.configured(project, self.ada)[1].pk, fourth)  # an unpriced project follows the new rule

    def test_the_pmo_lead_and_finance_change_the_rule_and_only_finance_approves_it(self):
        first = self.save(user=self.pat)['id']                                 # the PMO Lead enters it
        self.use(self.fin, first)                                              # Finance approves and uses it in one press
        second = self.save(with_rate(CARD, 'qa', '52000'), first, user=self.fin)['id']   # Finance changes a rate
        read = self.read(self.ada)
        self.assertEqual((read['rule']['id'], read['rule']['saved_by']), (second, 'Fin'))
        self.assertEqual({row['status'] for row in read['confirmations']}, {'waiting'})   # approval cleared
        self.use(self.pat, second, status=403)                                 # the PMO Lead cannot approve it
        self.use(self.fin, second)                                             # Finance, as editor and approver, in one press
        self.assertEqual(self.read(self.ada)['in_use']['id'], second)

    def test_an_empty_or_zero_rate_and_other_bad_values_are_refused(self):
        for rate in ('', ' ', '0', '0.00'):
            problem = self.save(with_rate(CARD, 'developer', rate), status=422)
            self.assertIn('never counted as zero', str(problem))
            self.assertIn('Developer', str(problem))
        for card in ({**CARD, 'contingency': {'rate': '', 'base': 'resource_cost'}},
                     with_rate(CARD, 'qa', '-5'), with_rate(CARD, 'qa', '12.345'), with_rate(CARD, 'qa', 'abc'),
                     {**CARD, 'margins': {'standard': '0.1', 'baseline': '0.15', 'floor': '0.1'}},
                     {**CARD, 'roles': []}):
            self.save(card, status=422)
        self.assertIsNone(self.read(self.ada)['rule'])
        rule_id = self.save()['id']
        self.save(CARD, rule_id, status=422)                                   # nothing changed: no new version
        self.save({**CARD, 'roles': [dict(row, daily_rate=f'{int(row["daily_rate"]):,}') for row in CARD['roles']]},
                  rule_id, status=422)                                         # "100,000" is the same rate


class FinanceHoldersTests(TestCase):
    """A person who holds both the PMO Lead and Finance roles approves as Finance (7 Dec 2026); the PMO Lead role gives nothing."""
    setUp = CostingSetupTests.setUp
    person = CostingSetupTests.person
    appoint = CostingSetupTests.appoint
    url = CostingSetupTests.url
    read = CostingSetupTests.read
    send = CostingSetupTests.send
    save = CostingSetupTests.save
    confirm = CostingSetupTests.confirm
    use = CostingSetupTests.use

    def test_the_pmo_lead_who_also_holds_finance_approves_as_finance_in_one_press(self):
        from datetime import timedelta

        from django.utils import timezone

        for action in ('costing.oracle.capture', 'costing.oracle.review'):
            Grant.objects.create(case=self.home, user=self.pat, action=action)
        window = {'roles': ['Finance', 'PMO Lead'], 'valid_from': (timezone.now() - timedelta(days=1)).isoformat(),
                  'valid_until': (timezone.now() + timedelta(days=30)).isoformat()}
        refs = [register_reference(self.ada, self.home.pk, f'role:{role}:{user.pk}', schema,
                                   {'role': role, 'user_id': user.pk, **extra}, self.proof.pk).ref
                for user, role, schema, extra in (
                    (self.pat, 'PMO Lead', 'schema:psl/role-assignment/v2', {'eligibility': window}),
                    (self.pat, 'Finance', 'schema:psl/role-assignment/v2', {'eligibility': window}),
                    (self.fin, 'Finance', 'schema:psl/role-assignment/v1', {}))]
        activate(self.ada, self.home, 'D05.role_principal_assignments', refs, self.proof)
        rule_id = self.save(user=self.pat)['id']
        self.use(self.pat, rule_id)                                            # she holds Finance as well: one press
        used = self.read(self.pat)
        self.assertEqual((used['rule']['saved_by'], used['confirmations'][0]['by'], used['in_use']['id']), ('Pat', 'Pat', rule_id))


class MonthlyCardTests(TestCase):
    """A card saved before 7 Dec 2026 (monthly rates, 20 working days) reads as daily rates to the kobo, and its rule and
    costings reproduce exactly: a daily card of those rates prices the same, and a frozen costing is never recalculated."""
    setUp = CostingSetupTests.setUp
    person = CostingSetupTests.person
    appoint = CostingSetupTests.appoint
    url = CostingSetupTests.url
    read = CostingSetupTests.read
    send = CostingSetupTests.send
    save = CostingSetupTests.save
    confirm = CostingSetupTests.confirm

    def monthly_rule(self, card):
        """The rule as Setup saved a monthly card before 7 Dec 2026 (named owners, a signed decision per parameter)."""
        stored = add_evidence(self.ada, self.home.pk, 'p14_rate_card', json.dumps(checked(card), sort_keys=True),
                              'rate-card/v1')
        keys = [f'rate:{r["key"]}' for r in card['roles']] + ['margin:standard', 'margin:baseline', 'margin:floor',
                                                               'contingency:rate']
        proof = add_evidence(self.ada, self.home.pk, 'p14_parameter', '{"decision_evidence_id": 1}', 'rate-card/v1')
        rule = rule_from_rate_card(card, parameter_evidence=dict.fromkeys(keys, proof.pk), calculator_version='v1',
                                   source_locator=f'Rate card entered in Setup (evidence {stored.pk})',
                                   owner_id=self.pat.pk, oracle_owner_id=self.fin.pk, owner_role='PMO Lead',
                                   oracle_role='Finance')
        evidence = add_evidence(self.ada, self.home.pk, 'p14_rule', json.dumps(rule, sort_keys=True), 'rate-card/v1')
        previous = costing.CostingRule.objects.filter(case=self.home).order_by('-version').first()
        return costing.capture_rule(self.ada, self.home.pk, 'psl-rate-card', evidence.pk, None,
                                    previous.pk if previous else None)

    def test_a_monthly_card_reads_as_its_daily_rates_and_prices_the_same(self):
        monthly = {**MONTHLY_CARD, 'contingency': {'rate': '0.1', 'base': 'resource_cost'}}
        # A rate that does not divide evenly: 1,000,003 over 21 working days is 47,619.190476..., 47,619.19 to the kobo.
        odd = {**monthly, 'working_days': 21,
               'roles': monthly['roles'][:-1] + [{'key': 'sharepoint', 'name': 'SharePoint Engineer', 'monthly_rate': 1000003}]}
        for card in (monthly, odd):
            with self.subTest(working_days=card['working_days']):
                old = self.monthly_rule(card)
                read = self.read(self.ada)
                shown = {row['key']: row['daily_rate'] for row in read['card']['roles']}
                self.assertEqual({k: Decimal(v) for k, v in shown.items()},
                                 {row['key']: daily_rate(row['monthly_rate'], card['working_days']) for row in card['roles']})
                self.assertNotIn('working_days', read['card'])
                # The mapped rates are exactly the rule's own daily rate parameters.
                parameters = {p['key'][5:]: p['value'] for p in old.payload['parameters'] if p['key'].startswith('rate:')}
                self.assertEqual(shown, parameters)
                # Its confirmations still name its own people; confirming it needs a new draft.
                people = {row['key']: (row['people'], row['can'], row['reason']) for row in read['confirmations']}
                self.assertEqual(people['finance'][0], ['Fin'])
                self.assertFalse(people['finance'][1])
                self.assertIn('Change any value', people['finance'][2])
                # Saving the shown rates as they are changes nothing, so no new version is made.
                daily = {'roles': read['card']['roles'], 'margins': card['margins'], 'currency': 'NGN',
                         'contingency': card['contingency']}
                problem = self.save(daily, old.pk, status=422)
                self.assertIn('Nothing changed', str(problem))
                # A daily card of the shown rates prices every input exactly as the monthly card's rule.
                new = rule_from_rate_card(daily, parameter_evidence=dict.fromkeys(
                    [p['key'] for p in old.payload['parameters']], 1), calculator_version='v2', source_locator='test',
                    owner_id=None, oracle_owner_id=None, by_role=True)
                days = {**WORKED, 'sharepoint': 7, 'senior_qa': 3}
                inputs = inputs_for(card, days, {'ai': 273000, 'third_party_apis': 1000})
                self.assertEqual(calculate(new, inputs), calculate(old.payload, inputs))
                self.assertEqual([dict(p, evidence_id=1) for p in new['parameters']],
                                 [dict(p, evidence_id=1) for p in old.payload['parameters']])
                self.assertEqual(new['nodes'], old.payload['nodes'])

    def test_a_card_from_before_contingency_still_reads_with_its_sample(self):
        legacy = {k: v for k, v in MONTHLY_CARD.items() if k != 'contingency'}   # saved before 5 Dec 2026
        self.monthly_rule(legacy)
        read = self.read(self.ada)
        self.assertNotIn('contingency', read['card'])
        sample = read['sample']
        self.assertEqual((sample['team_cost'], sample['contingency'], sample['total_cost']), ('1250000.00', None, '1250000.00'))
        self.assertEqual(sample['prices'][0]['value'], '1500000.00')

    def test_the_monthly_rule_is_never_rewritten_by_a_new_daily_version(self):
        monthly = {**MONTHLY_CARD, 'contingency': {'rate': '0.1', 'base': 'resource_cost'}}
        old = self.monthly_rule(monthly)
        before = old.payload
        self.save({**CARD}, old.pk)
        old.refresh_from_db()
        self.assertEqual(old.payload, before)                                   # the confirmed rule is never rewritten
        self.assertEqual(costing.CostingRule.objects.filter(case=self.home).count(), 2)


def price(test, project, *, card=CARD, days=WORKED):
    """A costing calculation on the project with its current rule (the project's own grants stand in for staff)."""
    pm = test.person(f'pm-{uuid.uuid4().hex[:6]}@acme.example', 'case.read', 'costing.read', 'costing.source.read')
    Grant.objects.bulk_create([Grant(case=project, user=pm, action=action) for action in
                               ('case.read', 'costing.read', 'costing.calculate', 'costing.source.read', 'evidence.add')])
    ids = {kind: add_evidence(pm, project.pk, kind, f'{kind} for the test', 'synthetic:test').pk
           for kind in ('plan', 'engineering_estimate', 'security_estimate')}
    inputs = add_evidence(pm, project.pk, 'p14_inputs', json.dumps(inputs_for(card, days, {})), 'synthetic:test')
    project.refresh_from_db()
    return costing.run(pm, project.pk, ids['plan'], ids['engineering_estimate'], ids['security_estimate'], inputs.pk,
                       f'test-{uuid.uuid4().hex}', rev(project))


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

    def test_department_leads_read_the_organisation_rules_but_never_change_them(self):
        from django.core.exceptions import PermissionDenied

        from apps.identity.services import require

        for lead in (self.pat, self.fin):
            self.client.force_login(lead)
            self.assertEqual(self.client.get(f'{BASE}/setup/{self.home.pk}/rules').status_code, 200)
            require(lead, self.home, 'policy.read')
            for action in ('policy.configure', 'policy.activate', 'costing.capture'):
                with self.assertRaises(PermissionDenied):
                    require(lead, self.home, action)
