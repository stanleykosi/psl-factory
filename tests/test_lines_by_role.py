"""D-217 (2 Dec 2026): Start work offers lines by base role, and a start outside the person's roles is refused.

Real services and PostgreSQL. People are placed into their roles through a reviewed scope move, as in production.
"""
import json
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.identity import intake, scope_moves, teams
from apps.identity.actions import ACTIONS
from apps.identity.factory_access import ALL_LINES, LINE_REFUSAL, LineNotInRole, ROLE_LINES, startable_lines
from apps.identity.models import Grant
from apps.workflows.factory_definitions import DEFINITIONS
from apps.workflows.factory_views import INTAKES, intake_catalogue
from apps.workflows.models import FactoryWork
from tests.helpers import rev

# Independently enumerated from the design engineer's decision, not derived from ROLE_LINES.
BID = 'received-bid'
PRE_SALE = {BID, 'engagement/v1', 'commercial/v1', 'planning/v1'}
PMO = {'pmo-issues/v1', 'pmo-minutes/v1', 'pmo-escalation/v1', 'pmo-weekly-report/v1', 'pmo-change/v1', 'pmo-emergency/v1'}
DELIVERY = {'delivery-release/v1', 'delivery-hypercare/v1', 'delivery-go-live/v1', 'delivery-archive/v1',
            'delivery-handover/v1', 'delivery-closure/v1'}
MEMBER = PRE_SALE | PMO | DELIVERY | {'pmo-finance/v1'}
LEAD = MEMBER | {'pmo-leadership-report/v1'}
FINANCE = {'finance-ledger/v1', 'finance-schedules/v1', 'finance-ppe/v1', 'finance-forecast/v1', 'finance-accounts/v1',
           'pmo-finance/v1', 'finance-bu/v1'}
HR = {'finance-payroll/v1'}
CTO = {'pmo-change/v1', 'pmo-emergency/v1', 'delivery-release/v1', 'delivery-hypercare/v1', 'delivery-go-live/v1'}
# D-242 (9 Dec 2026): RFP response is removed from Start work; its process ID and definition stay.
REMOVED = 'rfp-response/v1'
EVERY = ({line for line, *_ in INTAKES} | {BID}) - {REMOVED}


def place(admin, case, user, role, mode, team=None):
    Grant.objects.get_or_create(case=case, user=user, action='case.read')
    case.refresh_from_db()
    team_id = team.pk if team else None
    preview = scope_moves.prepare(admin, case, user.pk, role, mode, team_id)
    scope_moves.apply(admin, case.pk, user.pk, role, mode, team_id, preview['fingerprint'], str(uuid4()),
                      'Synthetic role placement (D-217 test)')


def organisation(tenant):
    """An admin who may place people, and one project to hold their places, in `tenant` (synthetic)."""
    users = get_user_model().objects
    root = users.create_superuser(f'{tenant}-root')
    admin = users.create_user(f'{tenant}-admin')
    intake.provision(root, admin, tenant, {
        'format': 'psl.tenant-access/v3', 'create_cases': True, 'manage_access': True, 'kinds': ['project'],
        'allowed_actions': sorted(set(ACTIONS)), 'initial_actions': sorted(set(ACTIONS)), 'classification': 'synthetic',
        'staff_lifecycle': {'invite_minutes': 60, 'allow_invite': True, 'allow_deactivation': True,
                            'allow_profile_edit': True, 'allow_roster': True},
    }, timezone.now() + timedelta(days=1), True, 'Synthetic D-217 placements')
    case = intake.create_case(admin, tenant, f'{tenant.upper()}-HOME', 'Synthetic home project', 'project')
    return root, admin, case


def bid_authority(root, user, tenant):
    from apps.pmo import rfp_fresh_intake
    actions = sorted(rfp_fresh_intake.GRANTS)
    return intake.provision(root, user, tenant, {
        'format': 'psl.tenant-access/v3', 'create_cases': True, 'manage_access': False, 'kinds': ['project'],
        'allowed_actions': actions, 'initial_actions': actions, 'classification': 'synthetic',
    }, timezone.now() + timedelta(days=1), True, 'Synthetic: logs received bids (D-217 test)')


class RoleLineMapTests(TestCase):
    def test_the_map_is_the_decision_and_covers_all_25_lines(self):
        self.assertEqual(len(EVERY), 25)
        self.assertEqual(ALL_LINES, EVERY)
        self.assertEqual(ROLE_LINES[('pmo-lead', 'member')], MEMBER)
        self.assertEqual(ROLE_LINES[('pmo-lead', 'lead')], LEAD)
        self.assertEqual(ROLE_LINES[('finance-lead', 'lead')], FINANCE)
        self.assertEqual(ROLE_LINES[('finance-lead', 'member')], FINANCE)
        self.assertEqual(ROLE_LINES[('hr', 'lead')], HR)
        self.assertEqual(ROLE_LINES[('hr', 'member')], HR)
        self.assertEqual(ROLE_LINES[('cto', 'standalone')], CTO)
        self.assertEqual(ROLE_LINES[('ceo', 'standalone')], EVERY)
        self.assertEqual(ROLE_LINES[('admin', 'lead')], set())
        self.assertEqual(ROLE_LINES[('admin', 'member')], set())
        self.assertTrue(all(REMOVED not in lines for lines in ROLE_LINES.values()))

    def test_the_chooser_uses_design_names_and_plain_hints_in_department_order(self):
        catalogue = intake_catalogue()
        self.assertEqual([row['definition'] for row in catalogue][0], BID)
        self.assertEqual(catalogue[0]['title'], 'Log a received bid')
        for row in catalogue[1:]:
            self.assertEqual(row['title'], DEFINITIONS[row['definition']]['title'])
        departments = [row['department'] for row in catalogue]
        order = ['Pre-sale', 'PMO', 'Delivery', 'Finance', 'HR']
        self.assertEqual(sorted(departments, key=order.index), departments)
        titles = {row['definition']: (row['title'], row['description']) for row in catalogue}
        self.assertEqual(titles['pmo-finance/v1'], ('Invoice preparation and delivery', 'From a completed milestone'))
        self.assertEqual(titles['pmo-weekly-report/v1'], ('Reviewed weekly client report', 'Friday report for a client'))
        self.assertEqual(titles['pmo-minutes/v1'], ('Formal minutes and action handoff', 'After a meeting'))
        self.assertEqual(titles['pmo-issues/v1'], ('Issue investigation and owner follow-up', 'Log and chase an issue'))
        self.assertEqual(titles['pmo-change/v1'], ('Request a change', 'Add or change a module'))
        self.assertEqual(titles['planning/v1'], ('Planning and delivery handoff', 'After an engagement is logged'))
        self.assertEqual(titles['commercial/v1'][0], 'Costing and commercial submission')
        for row in catalogue:
            words = row['description'].split()
            self.assertTrue(2 <= len(words) <= 6, row)
            for jargon in ('native', 'exact', 'incumbent'):
                self.assertNotIn(jargon, row['description'].lower())


class LinesByRoleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.root, cls.admin, cls.case = organisation('lines-role')
        cls.project = intake.create_case(cls.admin, 'lines-role', 'LINES-ROLE-WORK', 'Synthetic work project', 'project')
        pmo = teams.create_team(cls.admin, cls.case.pk, 'pmo-lead', 'Project management')
        finance = teams.create_team(cls.admin, cls.case.pk, 'finance-lead', 'Finance')
        hr = teams.create_team(cls.admin, cls.case.pk, 'hr', 'People')
        admins = teams.create_team(cls.admin, cls.case.pk, 'admin', 'Admin')
        cls.people = {}
        for key, role, mode, team in (('kemi', 'pmo-lead', 'lead', pmo), ('member', 'pmo-lead', 'member', pmo),
                                      ('ada', 'finance-lead', 'lead', finance), ('finance', 'finance-lead', 'member', finance),
                                      ('ngozi', 'hr', 'lead', hr), ('cto', 'cto', 'standalone', None),
                                      ('folake', 'ceo', 'standalone', None), ('office', 'admin', 'lead', admins),
                                      ('lapsed', 'pmo-lead', 'member', pmo)):
            user = users.create_user(f'lines-{key}')
            place(cls.admin, cls.case, user, role, mode, team)
            cls.people[key] = user
        # A person who never held a staff role keeps grant-only rules (set-up and helper accounts).
        cls.people['plain'] = users.create_user('lines-plain')
        Grant.objects.bulk_create([Grant(case=cls.project, user=cls.people['plain'], action=a) for a in ACTIONS])
        from apps.identity.team_models import StaffMembership
        StaffMembership.objects.filter(user=cls.people['lapsed']).update(active=False)
        Grant.objects.bulk_create([Grant(case=cls.project, user=cls.people['lapsed'], action=a) for a in ACTIONS])

    def lines(self, key):
        self.client.force_login(self.people[key])
        response = self.client.get('/api/v1/lines')
        self.assertEqual(response.status_code, 200, response.content)
        return {row['key'] for row in response.json()['items']}

    def test_each_role_sees_exactly_its_lines(self):
        self.assertEqual(startable_lines(self.people['member']), MEMBER)
        self.assertEqual(startable_lines(self.people['kemi']), LEAD)
        self.assertEqual(startable_lines(self.people['ada']), FINANCE)
        self.assertEqual(startable_lines(self.people['ngozi']), HR)
        self.assertEqual(startable_lines(self.people['cto']), CTO)
        self.assertEqual(startable_lines(self.people['folake']), EVERY)
        self.assertEqual(startable_lines(self.people['office']), set())
        self.assertEqual(startable_lines(self.people['lapsed']), set())
        self.assertIsNone(startable_lines(self.people['plain']))
        # What is listed is the role's lines that the person can use on some project. Members, HR and Admin hold no
        # starting action through their role; payroll and BU need the person named as a reader; bids need authority.
        self.assertEqual(self.lines('member'), set())
        # 2 Dec 2026: the PMO Lead's role reads the invoice line's Finance source, so she is offered it too.
        self.assertEqual(self.lines('kemi'), LEAD - {BID})
        self.assertIn('commercial/v1', self.lines('kemi'))
        self.assertEqual(self.lines('ada'), {'pmo-finance/v1'})
        self.assertEqual(set(self.client.get('/api/v1/me').json()['startable_lines']), {
            'pmo-finance/v1','finance-payments/v1','finance-report-accounts/v1','finance-report-units/v1',
            'finance-report-receivables/v1','finance-report-forecast/v1'})
        self.assertEqual(self.lines('finance'), set())
        self.assertEqual(self.lines('ngozi'), set())
        # The CTO's role carries no starting action of its own; her lines open where a project grants them.
        self.assertEqual(self.lines('cto'), set())
        self.assertEqual(self.lines('folake'), EVERY - {BID, 'finance-bu/v1', 'finance-payroll/v1'})
        self.assertEqual(self.lines('office'), set())
        self.assertEqual(self.lines('lapsed'), set())
        self.assertEqual(self.lines('plain'), EVERY - {BID})
        self.client.force_login(self.people['kemi'])
        self.assertEqual(set(self.client.get('/api/v1/me').json()['startable_lines']), LEAD - {BID})

    def test_chooser_intersects_role_lines_with_current_project_access(self):
        self.assertIn('pmo-change/v1', startable_lines(self.people['cto']))
        self.assertNotIn('pmo-finance/v1', startable_lines(self.people['cto']))
        self.assertEqual(self.lines('cto'), set())
        self.assertEqual(self.client.get('/api/v1/me').json()['startable_lines'], [])

        self.client.force_login(self.people['kemi'])
        items = {row['key']: row for row in self.client.get('/api/v1/lines').json()['items']}
        change = items['pmo-change/v1']
        self.assertEqual(change['title'], 'Request a change')
        self.assertEqual(change['submit_url'], '/api/v1/work')
        projects = self.client.get(change['project_options_url'])
        self.assertEqual(projects.status_code, 200, projects.content)
        self.assertTrue(projects.json()['items'])
        self.assertNotIn('pmo-change/v1', self.lines('ada'))

    def test_a_start_outside_the_role_is_refused_on_the_api_and_by_the_work_record(self):
        from apps.core.services import add_evidence
        evidence = add_evidence(self.admin, self.case.pk, 'engagement_source', 'Synthetic client request', 'brief')
        self.client.force_login(self.people['cto'])
        body = {'line': 'engagement/v1', 'case_id': str(self.case.pk), 'case_revision': rev(self.case),
                'idempotency_key': 'cto-engagement', 'reference': 'CTO-ENGAGEMENT', 'background': False,
                'intake': {'route': 'B', 'evidence_id': evidence.pk}}
        refused = self.client.post('/api/v1/work', body, content_type='application/json')
        self.assertEqual(refused.status_code, 403, refused.content)
        self.assertEqual(refused.json()['code'], 'line_not_in_role')
        self.assertEqual(refused.json()['message'], LINE_REFUSAL)
        projects = self.client.get('/api/v1/lines/projects', {'line': 'engagement/v1'})
        self.assertEqual((projects.status_code, projects.json()['code']), (403, 'line_not_in_role'))
        # The work record itself refuses too, whatever path creates it.
        with self.assertRaises(LineNotInRole):
            FactoryWork.objects.create(case=self.case, actor=self.people['ada'], key='ada-issues', definition='pmo-issues/v1',
                                       request={}, request_hash='0' * 64, business_key='ada-issues')
        self.assertFalse(FactoryWork.objects.filter(actor=self.people['cto']).exists())
        # The role permits this type of work, even with no matching project grants yet.
        allowed = self.client.get('/api/v1/lines/projects', {'line': 'pmo-change/v1'})
        self.assertEqual(allowed.status_code, 200, allowed.content)
        self.assertEqual(allowed.json()['items'], [])

    def test_the_finance_lead_no_longer_starts_the_leadership_report(self):
        self.client.force_login(self.people['ada'])
        response = self.client.get('/api/v1/lines/projects', {'line': 'pmo-leadership-report/v1'})
        self.assertEqual((response.status_code, response.json()['code']), (403, 'line_not_in_role'))

    def test_received_bids_follow_the_role(self):
        from apps.pmo import rfp_fresh_intake
        from tests.test_rfp_intake_upload import pdf_file
        for key in ('folake', 'ada'):
            bid_authority(self.root, self.people[key], 'lines-role')
        self.assertIn(BID, self.lines('folake'))
        self.assertNotIn(BID, self.lines('ada'))
        self.assertFalse(rfp_fresh_intake.available(self.people['ada']).exists())
        for key, status in (('ada', 403), ('folake', 200)):
            authority = rfp_fresh_intake.TenantAuthority.objects.filter(user=self.people[key]).latest('pk')
            self.client.force_login(self.people[key])
            with patch('adapters.case_uploads.put'):
                recorded = self.client.post('/api/v1/received-bids', {
                    'definition': BID, 'authority': authority.pk, 'start_key': uuid4(), 'reference': f'BID-{key}',
                    'received_at': (timezone.now() - timedelta(minutes=5)).isoformat(), 'deadline_status': 'unknown',
                    'document': pdf_file()})
            self.assertEqual(recorded.status_code, status, recorded.content)
            if status == 403:
                self.assertEqual(recorded.json()['code'], 'line_not_in_role')


class RoleLineStartTests(TestCase):
    """The lines the decision opens are startable for real: costing (PMO Lead), BU totals (Finance Lead, CEO), payroll
    (CEO). Each starts on a project built by the line's own test fixture in the `test-tenant` organisation."""

    def placed(self, key, role, mode):
        root, admin, case = organisation('test-tenant')
        team = teams.create_team(admin, case.pk, role, role) if mode != 'standalone' else None
        user = get_user_model().objects.create_user(f'start-{key}')
        place(admin, case, user, role, mode, team)
        return root, user

    def start(self, user, case, line, intake_value):
        self.client.force_login(user)
        case.refresh_from_db()
        response = self.client.post('/api/v1/work', {
            'line': line, 'case_id': str(case.pk), 'case_revision': case.revision, 'idempotency_key': f"{line.replace('/', '-')}-{user.pk}",
            'background': False, 'intake': intake_value}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        work = FactoryWork.objects.get(pk=response.json()['work_id'])
        self.assertEqual((work.actor_id, work.definition), (user.pk, line))
        return work

    def test_the_pmo_lead_starts_costing(self):
        from apps.pmo import commercial_intake
        from adapters.commercial_intake import FIELDS
        from tests.costing_helpers import fixture
        _, kemi = self.placed('kemi', 'pmo-lead', 'lead')
        f = fixture()
        values = {key: None for key in FIELDS}
        values.update({key: f['sources'][key].pk for key in commercial_intake.PUBLIC})
        values.update(inputs=f['inputs'].pk, rule_id=f['rule'].pk, oracle_id=f['oracle'].pk,
                      context_id=f['sources']['requirements'].pk)
        head = commercial_intake.capture(f['actor'], f['case'].pk, values)
        self.client.force_login(kemi)
        self.assertIn(str(f['case'].pk), {row['case_id'] for row in self.client.get(
            '/api/v1/lines/projects', {'line': 'commercial/v1'}).json()['items']})
        self.start(kemi, f['case'], 'commercial/v1', {'head_id': head.pk})

    def bu(self, readers):
        from apps.policy.bu_validators import SOURCE
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.policy.services import transition
        from tests import bu_helpers
        original = bu_helpers.policy

        def policy(f, key, value):
            if key == SOURCE:
                value = dict(value, reader_ids=sorted({*value['reader_ids'], *(user.pk for user in readers)}))
            return original(f, key, value)

        with patch.object(bu_helpers, 'policy', policy):
            f = bu_helpers.fixture()
        profile = json.loads(Path(settings.BASE_DIR, 'fixtures/factory-bu.json').read_text())
        profile.pop('classification')
        config = draft_operator_policy(f['preparer'], f['case'].pk, 'OPS.factory_bu_execution', profile,
                                       f['e']['policy_decision'].pk, timezone.now())
        transition(f['preparer'], config.pk, 'validated')
        transition(f['preparer'], config.pk, 'active')
        return f

    @staticmethod
    def event(source):
        return {'inputs': {'mode': 'event', 'payroll_id': None, 'source_id': source.pk, 'rule_ids': [], 'comparison': None}}

    def test_the_finance_lead_starts_bu_totals_and_it_waits_on_a_reviewer_who_is_not_her(self):
        from apps.finance import bu as domain
        from apps.workflows import factory
        from tests import bu_helpers
        _, ada = self.placed('ada', 'finance-lead', 'lead')
        f = self.bu([ada])
        source = bu_helpers.source(f)
        self.client.force_login(ada)
        # The native source task still runs, but is no longer a duplicate Start work choice.
        self.assertNotIn('finance-bu/v1', {row['key'] for row in self.client.get('/api/v1/lines').json()['items']})
        self.assertIn('finance-report-units/v1',self.client.get('/api/v1/me').json()['startable_lines'])
        work = self.start(ada, f['case'], 'finance-bu/v1', self.event(source))
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertNotIn(work.status, ('verified', 'failed', 'cancelled'), work.finding)
        self.assertEqual(work.status, 'waiting', work.finding)
        reviewer = f['bu_config']['authority']['assignments'][0]['user_id']
        self.assertNotEqual(reviewer, ada.pk)
        # She cannot review her own source: the independent reviewer is still required.
        with self.assertRaises((PermissionDenied, ValidationError)):
            domain.review(ada, f['case'].pk, source.pk, source.kind, 'approve', 'ada-self-review',
                          f['e']['bu_review'].pk, rev(f['case']))

    def test_the_ceo_starts_bu_totals_where_named(self):
        from tests import bu_helpers
        _, folake = self.placed('folake', 'ceo', 'standalone')
        f = self.bu([folake])
        self.start(folake, f['case'], 'finance-bu/v1', self.event(bu_helpers.source(f)))

    def test_bu_totals_stay_closed_to_a_finance_lead_who_is_not_named(self):
        from tests import bu_helpers
        _, ada = self.placed('ada', 'finance-lead', 'lead')
        f = self.bu([])
        source = bu_helpers.source(f)
        self.client.force_login(ada)
        self.assertNotIn('finance-bu/v1', {row['key'] for row in self.client.get('/api/v1/lines').json()['items']})
        response = self.client.post('/api/v1/work', {
            'line': 'finance-bu/v1', 'case_id': str(f['case'].pk), 'case_revision': rev(f['case']),
            'idempotency_key': 'unnamed', 'background': False, 'intake': self.event(source)},
            content_type='application/json')
        self.assertEqual(response.status_code, 404, response.content)

    def test_the_ceo_starts_payroll_where_named(self):
        from apps.policy.payroll_validators import ACCESS
        from tests import payroll_helpers
        _, folake = self.placed('folake', 'ceo', 'standalone')
        original = payroll_helpers.policy

        def policy(f, key, value):
            if key == ACCESS:
                value = dict(value, reader_ids=[*value['reader_ids'], folake.pk])
            return original(f, key, value)

        with patch.object(payroll_helpers, 'policy', policy):
            f = payroll_helpers.fixture(employee_ids=['E001', 'E002'])
        self.client.force_login(folake)
        self.assertIn('finance-payroll/v1', {row['key'] for row in self.client.get('/api/v1/lines').json()['items']})
        self.start(folake, f['case'], 'finance-payroll/v1', {
            'request_id': f['request'].pk,
            'inputs': {'input_ids': [row.pk for row in f['inputs']], 'hr_snapshot_id': None}})
