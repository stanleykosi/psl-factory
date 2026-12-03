"""Department preparation handoff (design engineer decisions, 3 Dec 2026).

1. Invoice from a completed milestone: a PMO person starts it; Finance (the Finance Lead, or a member of her team she
   assigns) prepares it, and the Finance review follows. PMO never gains invoice authority.
2. Payroll: HR staff the payroll access rule names prepare the run; a different HR person reviews it. The CEO may start
   it, and its preparation then goes to HR.

Real services and PostgreSQL; people are placed into their roles through a reviewed scope move, as in production.
"""
import json
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, connection, transaction
from django.test import Client, TestCase
from django.utils import timezone

from apps.agents.models import AgentRun
from apps.identity import teams
from apps.identity.services import require
from apps.identity.team_models import StaffMembership
from apps.workflows import factory
from apps.workflows.factory_preparers import INVOICE_PREPARATION, KIND, STATUS
from apps.workflows.models import FactoryActivity, FactoryWork, HumanTask
from tests.helpers import rev
from tests.test_lines_by_role import organisation, place

INVOICE = 'pmo-finance/v1'
PAYROLL = 'finance-payroll/v1'


class Staff:
    """One organisation (the fixtures' `test-tenant`): PMO Lead, Finance Lead and member, another Finance team, HR Lead
    and member, CEO."""

    def __init__(self, people=None):
        users = get_user_model().objects
        self.root, self.admin, self.home = organisation('test-tenant')
        team = {key: teams.create_team(self.admin, self.home.pk, role, name) for key, role, name in (
            ('pmo', 'pmo-lead', 'PMO'), ('finance', 'finance-lead', 'Finance'), ('other', 'finance-lead', 'Finance two'),
            ('hr', 'hr', 'HR'))}
        people = people or {}
        for key, role, mode, group in (('kemi', 'pmo-lead', 'lead', 'pmo'), ('ada', 'finance-lead', 'lead', 'finance'),
                                       ('bisi', 'finance-lead', 'member', 'finance'),
                                       ('outsider', 'finance-lead', 'member', 'other'),
                                       ('ngozi', 'hr', 'lead', 'hr'), ('amaka', 'hr', 'member', 'hr'),
                                       ('zara', 'hr', 'member', 'hr'), ('folake', 'ceo', 'standalone', None)):
            user = people.get(key) or users.create_user(f'handoff-{key}')
            place(self.admin, self.home, user, role, mode, team[group] if group else None)
            setattr(self, key, user)

    def membership(self, user):
        return StaffMembership.objects.get(user=user, active=True)


def api(user, method, path, body=None):
    client = Client()
    client.force_login(user)
    if method == 'get':
        return client.get('/api/v1' + path)
    return client.post('/api/v1' + path, body or {}, content_type='application/json')


def fresh(user):
    """A new object for the same person: role and reader answers are kept per object, as a request loads them afresh."""
    return get_user_model().objects.get(pk=user.pk)


def holds(user, case, action):
    try:
        require(fresh(user), case, action)
    except PermissionDenied:
        return False
    return True


class InvoiceHandoffTests(TestCase):
    def started(self, starter):
        from tests.factory_helpers import fixture
        f = fixture(username='handoff-invoice', start=False)
        staff = Staff()
        case = f['case']
        case.refresh_from_db()
        response = api(getattr(staff, starter), 'post', '/work', {
            'line': INVOICE, 'case_id': str(case.pk), 'case_revision': case.revision,
            'idempotency_key': f'invoice-{starter}', 'reference': 'FACTORY-INVOICE', 'background': True,
            'intake': {'mode': 'completion', 'coverage_id': f['coverage'].pk, 'handoff_id': f['handoff'].pk}})
        self.assertEqual(response.status_code, 200, response.content)
        return f, staff, FactoryWork.objects.get(pk=response.json()['work_id'])

    def test_a_pmo_start_waits_for_finance_and_the_finance_lead_prepares(self):
        f, staff, work = self.started('kemi')
        case = f['case']
        # PMO never holds invoice authority; the work waits for Finance and nothing runs as the starter.
        for action in ('finance.billing.prepare', 'finance.invoice.draft', 'finance.invoice.review'):
            self.assertFalse(holds(staff.kemi, case, action), action)
        self.assertEqual((work.status, work.preparer_id), (STATUS, None))
        task = HumanTask.objects.get(case=case, kind=KIND)
        self.assertEqual((task.status, task.required_role, task.context['work']), ('open', 'Finance', work.pk))
        factory.run_until_wait(work.pk)
        self.assertFalse(FactoryActivity.objects.filter(work=work).exists())
        self.assertFalse(AgentRun.objects.filter(case=case, actor=staff.kemi).exists())
        # The starter follows progress; Finance has it on its list.
        detail = api(staff.kemi, 'get', f'/work/{work.pk}').json()
        self.assertEqual((detail['state'], detail['owner'], detail['status_label']), ('waiting', 'Finance', 'With Finance to prepare'))
        self.assertEqual((detail['preparation']['waiting'], detail['preparation']['can_take']), (True, False))
        self.assertIn(work.pk, [row['id'] for row in api(staff.kemi, 'get', '/work?queue=waiting&limit=50').json()['items']])
        needs = api(staff.ada, 'get', '/work?queue=needs_me&limit=50').json()['items']
        self.assertIn((work.pk, 'With Finance to prepare'), [(row['id'], row['status_label']) for row in needs])
        options = api(staff.ada, 'get', f'/work/{work.pk}/preparer').json()
        self.assertEqual((options['can_take'], options['can_assign']), (True, True))
        self.assertEqual([row['membership_id'] for row in options['members']], [staff.membership(staff.bisi).pk])
        # Neither the PMO starter nor a Finance member may take it; Ada does.
        for person in (staff.kemi, staff.bisi):
            response = api(person, 'post', f'/work/{work.pk}/preparer', {'expected_revision': work.revision})
            self.assertIn(response.status_code, (403, 404), response.content)
        taken = api(staff.ada, 'post', f'/work/{work.pk}/preparer', {'expected_revision': work.revision})
        self.assertEqual(taken.status_code, 200, taken.content)
        work.refresh_from_db()
        self.assertEqual((work.status, work.preparer_id, work.execution_actor.pk), ('ready', staff.ada.pk, staff.ada.pk))
        task.refresh_from_db()
        self.assertEqual((task.status, task.claimed_by_id), ('completed', staff.ada.pk))
        again = api(staff.ada, 'post', f'/work/{work.pk}/preparer', {'expected_revision': work.revision})
        self.assertEqual(again.status_code, 422, again.content)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertTrue(work.invoice_id, work.finding)
        self.assertEqual((work.preparation.actor_id, work.invoice.actor_id), (staff.ada.pk, staff.ada.pk))
        detail = api(staff.kemi, 'get', f'/work/{work.pk}').json()
        self.assertEqual((detail['preparation']['preparer'], detail['preparation']['waiting']), (staff.ada.username, False))
        # The Finance review follows, by someone other than the preparer.
        from tests.obligation_helpers import factory_identified
        from tests.factory_helpers import approve
        factory_identified(dict(f, work=work))
        review = approve(f)
        self.assertNotIn(review.actor_id, (staff.ada.pk, staff.kemi.pk))

    def test_the_finance_lead_assigns_the_preparation_to_her_team_member(self):
        from apps.core.models import Case
        f, staff, work = self.started('kemi')
        case = f['case']
        for person, member in ((staff.ada, staff.outsider), (staff.ada, staff.ngozi), (staff.kemi, staff.bisi),
                               (staff.bisi, staff.bisi)):
            response = api(person, 'post', f'/work/{work.pk}/preparer',
                           {'expected_revision': work.revision, 'membership_id': staff.membership(member).pk})
            self.assertIn(response.status_code, (403, 404, 422), (person.username, member.username, response.content))
        self.assertFalse(holds(staff.bisi, case, 'finance.billing.prepare'))
        response = api(staff.ada, 'post', f'/work/{work.pk}/preparer',
                       {'expected_revision': work.revision, 'membership_id': staff.membership(staff.bisi).pk})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(api(staff.bisi, 'get', f'/work/{work.pk}').status_code, 200)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertTrue(work.invoice_id, work.finding)
        self.assertEqual((work.preparation.actor_id, work.invoice.actor_id), (staff.bisi.pk, staff.bisi.pk))
        # The invoice preparation actions on this project only, nothing else, and only while she is in Finance.
        for action in sorted(INVOICE_PREPARATION):
            self.assertTrue(holds(staff.bisi, case, action), action)
        for action in ('finance.invoice.review', 'finance.invoice.issue', 'payroll.read', 'factory.manage'):
            self.assertFalse(holds(staff.bisi, case, action), action)
        other = Case.objects.create(tenant='test-tenant', title='Another project', kind='project', synthetic=True)
        self.assertFalse(holds(staff.bisi, other, 'finance.billing.prepare'))
        guard = 'SELECT psl_schedules_grants(%s,%s,ARRAY[%s])'
        with connection.cursor() as cursor:
            cursor.execute(guard % ('%s', '%s', "'case.read','finance.read','finance.invoice.draft'"), [case.pk, staff.bisi.pk])
            self.assertTrue(cursor.fetchone()[0])
            cursor.execute(guard % ('%s', '%s', "'finance.invoice.review'"), [case.pk, staff.bisi.pk])
            self.assertFalse(cursor.fetchone()[0])
        teams.revoke(staff.admin, staff.home.pk, staff.membership(staff.bisi).pk, 'Synthetic member left Finance')
        self.assertFalse(holds(staff.bisi, case, 'finance.invoice.draft'))
        with connection.cursor() as cursor:
            cursor.execute(guard % ('%s', '%s', "'case.read','finance.read','finance.invoice.draft'"), [case.pk, staff.bisi.pk])
            self.assertFalse(cursor.fetchone()[0])

    def test_a_finance_start_runs_as_finance_without_a_handoff(self):
        f, staff, work = self.started('ada')
        self.assertEqual((work.status, work.preparer_id), ('ready', None))
        self.assertFalse(HumanTask.objects.filter(case=f['case'], kind=KIND).exists())
        self.assertNotIn('preparation', api(staff.ada, 'get', f'/work/{work.pk}').json())
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.invoice.actor_id, staff.ada.pk)

    def test_the_preparer_is_named_once_while_the_work_waits(self):
        f, staff, work = self.started('kemi')
        with self.assertRaises(DatabaseError), transaction.atomic():
            FactoryWork.objects.filter(pk=work.pk).update(preparer=staff.kemi)
        api(staff.ada, 'post', f'/work/{work.pk}/preparer', {'expected_revision': work.revision})
        with self.assertRaises(DatabaseError), transaction.atomic():
            FactoryWork.objects.filter(pk=work.pk).update(preparer=staff.bisi)


class PayrollHandoffTests(TestCase):
    def payroll(self, ceo=False):
        """A payroll project whose access rule names Ngozi (HR Lead) and Amaka (HR member), and Folake (CEO) if asked."""
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.policy.payroll_validators import ACCESS, AUTH
        from apps.policy.services import transition
        from tests import payroll_helpers
        users = get_user_model().objects
        people = {key: users.create_user(f'handoff-{key}') for key in ('ngozi', 'amaka', 'folake')}
        original = payroll_helpers.policy

        def policy(f, key, value):
            if key == ACCESS and ceo:
                value = dict(value, reader_ids=[*value['reader_ids'], people['folake'].pk])
            if key == AUTH:
                # Both HR people may review; the independence rule still refuses the preparer.
                value = dict(value, assignments=[*value['assignments'], {
                    'user_id': people['ngozi'].pk, 'role': 'Finance', 'purposes': ['input', 'combine', 'match', 'aggregate']}])
            return original(f, key, value)

        def principal(role):
            return {'preparer': people['ngozi'], 'reviewer': people['amaka']}.get(role) or users.create_user(f'handoff-{role}')

        with patch.object(payroll_helpers, 'policy', policy):
            f = payroll_helpers.fixture(employee_ids=['E001', 'E002'], principal=principal)
        value = json.loads(Path(settings.BASE_DIR, 'fixtures/factory-payroll.json').read_text())
        value.pop('classification')
        config = draft_operator_policy(f['owner'], f['case'].pk, 'OPS.factory_payroll_execution', value,
                                       f['e']['policy_decision'].pk, timezone.now())
        transition(f['owner'], config.pk, 'validated')
        transition(f['owner'], config.pk, 'active')
        staff = Staff(people)
        return f, staff

    def start(self, user, f, snapshot=True):
        case = f['case']
        case.refresh_from_db()
        response = api(user, 'post', '/work', {
            'line': PAYROLL, 'case_id': str(case.pk), 'case_revision': case.revision,
            'idempotency_key': f'payroll-{user.pk}', 'reference': 'Payroll handoff', 'background': True,
            'intake': {'request_id': f['request'].pk, 'inputs': {'input_ids': [row.pk for row in f['inputs']],
                                                               'hr_snapshot_id': f['hr'].pk if snapshot else None}}})
        self.assertEqual(response.status_code, 200, response.content)
        return FactoryWork.objects.get(pk=response.json()['work_id'])

    def review(self, user, work, subject, subject_id, f):
        work.refresh_from_db()
        work.case.refresh_from_db()
        return api(user, 'post', f'/work/{work.pk}/reviews', {
            'kind': 'payroll', 'expected_revision': work.revision, 'case_revision': work.case.revision, 'subject': subject,
            'subject_id': subject_id, 'verdict': 'approve', 'operation_key': f'{user.pk}-{subject}-{subject_id}',
            'evidence_id': f['e']['payroll_review'].pk, 'note': 'Synthetic independent HR review'})

    def combine(self, f):
        from apps.finance.payroll_models import PayrollRun
        return PayrollRun.objects.filter(request=f['request'], kind='combine').order_by('-pk').first()

    def test_a_named_hr_member_prepares_and_another_hr_person_reviews(self):
        f, staff = self.payroll()
        case = f['case']
        for action in ('factory.execute', 'agent.payroll', 'payroll.combine', 'payroll.match', 'payroll.aggregate',
                       'payroll.review'):
            self.assertTrue(holds(staff.ngozi, case, action), action)
        for action in ('payroll.publish', 'factory.manage', 'payroll.capture'):
            self.assertFalse(holds(staff.ngozi, case, action), action)
        # Not named by the rule: nothing. The CEO is not named here either.
        for person in (staff.zara, staff.folake):
            self.assertFalse(holds(person, case, 'payroll.combine'), person.username)
        work = self.start(staff.ngozi, f)
        self.assertEqual((work.status, work.execution_actor.pk), ('ready', staff.ngozi.pk))
        self.assertFalse(HumanTask.objects.filter(case=case, kind=KIND).exists())
        factory.run_until_wait(work.pk)
        self.assertTrue(AgentRun.objects.filter(case=case, actor=staff.ngozi).exists())
        for row in f['inputs']:
            response = self.review(staff.amaka, work, 'input', row.pk, f)
            self.assertEqual(response.status_code, 200, response.content)
        factory.run_until_wait(work.pk)
        combined = self.combine(f)
        self.assertEqual(combined.actor_id, staff.ngozi.pk)
        # Never the preparer; a different HR person reviews.
        self.assertEqual(self.review(staff.ngozi, work, 'run', combined.pk, f).status_code, 403)
        self.assertEqual(self.review(staff.amaka, work, 'run', combined.pk, f).status_code, 200)
        factory.run_until_wait(work.pk)
        from apps.finance.payroll_models import PayrollRun
        self.assertEqual(PayrollRun.objects.get(request=f['request'], kind='match').actor_id, staff.ngozi.pk)
        # Payroll work is on the named readers' own lists.
        self.assertIn(work.pk, [row['id'] for row in api(staff.ngozi, 'get', '/work?queue=mine&limit=50').json()['items']])

    def test_a_ceo_start_goes_to_hr_and_the_hr_lead_assigns_it(self):
        f, staff = self.payroll(ceo=True)
        case = f['case']
        for action in ('payroll.combine', 'payroll.review', 'agent.payroll'):
            self.assertFalse(holds(staff.folake, case, action), action)
        work = self.start(staff.folake, f, snapshot=False)
        self.assertEqual(work.status, STATUS)
        task = HumanTask.objects.get(case=case, kind=KIND)
        self.assertEqual(task.required_role, 'HR')
        factory.run_until_wait(work.pk)
        self.assertFalse(AgentRun.objects.filter(case=case, actor=staff.folake).exists())
        listed = api(staff.ngozi, 'get', '/work?queue=needs_me&limit=50').json()['items']
        self.assertIn((work.pk, 'With HR to prepare'), [(row['id'], row['status_label']) for row in listed])
        self.assertEqual(api(staff.folake, 'post', f'/work/{work.pk}/preparer', {'expected_revision': work.revision}).status_code, 403)
        self.assertEqual(api(staff.zara, 'get', f'/work/{work.pk}').status_code, 404)
        options = api(staff.ngozi, 'get', f'/work/{work.pk}/preparer').json()
        # Zara is in Ngozi's team but the payroll access rule does not name her.
        self.assertEqual([row['membership_id'] for row in options['members']], [staff.membership(staff.amaka).pk])
        refused = api(staff.ngozi, 'post', f'/work/{work.pk}/preparer',
                      {'expected_revision': work.revision, 'membership_id': staff.membership(staff.zara).pk})
        self.assertEqual(refused.status_code, 422, refused.content)
        assigned = api(staff.ngozi, 'post', f'/work/{work.pk}/preparer',
                       {'expected_revision': work.revision, 'membership_id': staff.membership(staff.amaka).pk})
        self.assertEqual(assigned.status_code, 200, assigned.content)
        work.refresh_from_db()
        self.assertEqual(work.execution_actor.pk, staff.amaka.pk)
        factory.run_until_wait(work.pk)
        self.assertTrue(AgentRun.objects.filter(case=case, actor=staff.amaka).exists())
        for row in f['inputs']:
            self.assertEqual(self.review(staff.ngozi, work, 'input', row.pk, f).status_code, 200)
        factory.run_until_wait(work.pk)
        combined = self.combine(f)
        self.assertEqual(combined.actor_id, staff.amaka.pk)
        self.assertEqual(self.review(staff.amaka, work, 'run', combined.pk, f).status_code, 403)
        self.assertEqual(self.review(staff.folake, work, 'run', combined.pk, f).status_code, 403)
        self.assertEqual(self.review(staff.ngozi, work, 'run', combined.pk, f).status_code, 200)
        detail = api(staff.folake, 'get', f'/work/{work.pk}').json()
        self.assertEqual((detail['owner'], detail['preparation']['preparer']), (staff.amaka.username, staff.amaka.username))
        self.assertNotIn('background', detail['actions'])


class PreparerGuardDriftTests(TestCase):
    """The migration's database definitions are the live ones."""

    def definition(self, signature):
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_get_functiondef(%s::regprocedure)', [signature])
            return cursor.fetchone()[0]

    def test_live_guards_match_the_migration(self):
        from importlib import import_module
        migration = import_module('apps.workflows.migrations.0110_factory_preparer')
        schedules = self.definition('psl_schedules_grants(uuid,bigint,text[])')
        self.assertIn("w.preparer_id=uid AND w.definition='pmo-finance/v1'", schedules)
        self.assertEqual(set(migration.ASSIGNED_ACTIONS) - INVOICE_PREPARATION, set())
        self.assertIn("'factory_preparation'", self.definition('psl_factory_task_identity()'))
        self.assertIn('preparer_needed', self.definition('psl_factory_preparer_guard()'))
