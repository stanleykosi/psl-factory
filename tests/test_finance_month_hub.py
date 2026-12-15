"""The monthly Finance reports page as the hub for the Finance station lines (FL1 boards, 17 Dec 2026).

Real services and PostgreSQL; nothing external is mocked. The fixed asset schedule line stands for the lines the hub starts (its register is
a real captured register); the reviewer wording of a line in review is checked on a work whose review stage is read as the line reports it.
"""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Audit
from apps.finance import month_hub
from apps.finance.models import FinanceMonthWork
from apps.identity.team_models import StaffMembership
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_ppe as ppe_flow
from apps.workflows.models import FactoryWork

from .helpers import admit_department
from .ppe_helpers import fixture as ppe_fixture, review as ppe_review

PERIOD = '2026-10'


def item(board, key):
    return next(row for row in board['inputs'] + board['reports'] if row['key'] == key)


class HubTests(TestCase):
    def setUp(self):
        self.f = f = ppe_fixture()
        self.case = f['case']
        self.lead, self.member = admit_department(f['actor'], self.case, 'finance-lead', member=True)
        self.base = f'/api/v1/finance/reports/{self.case.pk}/month/{PERIOD}'
        value = {'definition': ppe_flow.DEFINITION, 'max_steps': 40, 'max_tokens': 50000, 'tokens_per_call': 100, 'max_children': 100, 'max_depth': 3,
                 'lease_seconds': 30, 'max_age_seconds': 86400, 'required_evidence_kinds': ['ppe_register'], 'information_resolver_id': None,
                 'executor_id': None, 'review_role': None, 'provider': 'synthetic_factory_v1', 'enabled': True}
        policy = draft_operator_policy(f['actor'], self.case.pk, 'OPS.factory_ppe_execution', value, f['e']['policy_decision'].pk,
                                       timezone.now() - timedelta(seconds=1))
        transition(f['actor'], policy.pk, 'validated')
        transition(f['actor'], policy.pk, 'active')
        ppe_review(f, f['register'], 'register', 'revoke')

    def board(self, user):
        self.client.force_login(user)
        response = self.client.get(self.base)
        self.assertEqual(response.status_code, 200, response.content[:300])
        return response.json()['hub']

    def post(self, tail, user=None):
        self.client.force_login(user or self.lead)
        return self.client.post(f'{self.base}/hub/{tail}', {}, content_type='application/json')

    def test_the_setting_is_a_typed_versioned_proposal(self):
        self.assertEqual((month_hub.SETTING['protocol'], month_hub.SETTING['status']), ('finance-month-hub/v1', 'engineering_proposal'))
        month_hub.validate(month_hub.SCHEMA, month_hub.SETTING)
        with self.assertRaises(ValidationError):
            month_hub.validate(month_hub.SCHEMA, {**month_hub.SETTING, 'needs': {'accounts': ['payments']}})

    def test_the_hub_lists_four_inputs_and_four_reports_with_states(self):
        hub = self.board(self.lead)
        self.assertEqual([i['key'] for i in hub['inputs']], ['ledger', 'ppe', 'schedules', 'payroll'])
        self.assertEqual([i['key'] for i in hub['reports']], ['accounts', 'units', 'receivables', 'forecast'])
        ppe = item(hub, 'ppe')
        self.assertEqual((ppe['state_label'], ppe['action']['kind'], ppe['action']['label']), ('Not started', 'start', 'Prepare it'))
        self.assertIn('station 1 of 5', ppe['start']['where'])
        ledger = item(hub, 'ledger')
        self.assertEqual(ledger['action']['kind'], 'where')
        self.assertIn('October 2026', ledger['needs']['title'])
        self.assertNotRegex(ledger['action']['label'] + ledger['needs']['title'] + ledger['needs']['text'], r'\bid\b|_id')
        payroll = item(hub, 'payroll')
        self.assertEqual((payroll['state_label'], payroll['action']['label']), ('Waiting on HR', 'Remind HR'))
        accounts = item(hub, 'accounts')
        self.assertEqual((accounts['state_label'], accounts['progress']), ('Waiting on inputs', {'ready': 0, 'total': 3}))
        self.assertIn('fixed asset schedule', accounts['text'])
        self.assertEqual(item(hub, 'receivables')['state_label'], 'Ready to start')
        self.assertEqual(hub['ready'], {'inputs': 0, 'reports': 0})
        self.assertEqual(hub['headline'], {'tone': 'danger', 'label': '2 inputs missing'})

    def test_starting_an_input_creates_the_work_for_that_month_and_reuses_it(self):
        first = self.post('ppe/start')
        self.assertEqual(first.status_code, 200, first.content[:400])
        body = first.json()
        work = FactoryWork.objects.get(pk=body['work_id'])
        self.assertEqual((body['url'], body['created'], work.definition), (f'/work/{work.pk}', True, 'finance-ppe/v1'))
        link = FinanceMonthWork.objects.get()
        self.assertEqual((link.case_id, link.period, link.input, link.work_id), (self.case.pk, PERIOD, 'ppe', work.pk))
        again = self.post('ppe/start').json()
        self.assertEqual((again['work_id'], again['created']), (work.pk, False))
        self.assertEqual(FactoryWork.objects.filter(case=self.case, definition='finance-ppe/v1').count(), 1)
        shown = item(self.board(self.lead), 'ppe')
        self.assertEqual(shown['work_id'], work.pk)
        self.assertEqual((shown['action']['kind'], shown['action']['url']), ('open', f'/work/{work.pk}'))
        self.assertEqual(shown['station']['name'], 'Register')
        # the same month for the other person reaches the same work, and another month is a different one
        self.assertEqual(self.post('ppe/start', self.member).json()['work_id'], work.pk)
        self.assertEqual(self.client.post(f'/api/v1/finance/reports/{self.case.pk}/month/2026-09/hub/ppe/start', {},
                                          content_type='application/json').status_code, 422)

    def test_finishing_the_line_turns_the_item_ready_and_moves_the_report_forward(self):
        f = self.f
        work = FactoryWork.objects.get(pk=self.post('ppe/start').json()['work_id'])
        factory.run_until_wait(work.pk)
        self.client.force_login(self.lead)
        before = item(self.board(self.lead), 'ppe')
        self.assertNotEqual(before['state'], 'ready')
        self.assertEqual((before['state'], before['action']['url']), ('in_progress', f'/work/{work.pk}'))
        read = self.client.get(f'/api/v1/work/{work.pk}/ppe-stations').json()
        sent = self.client.post(f'/api/v1/work/{work.pk}/station-record', {'station': 'register', 'expected_revision': read['expected_revision'],
                                'case_revision': read['case_revision']}, content_type='application/json')
        self.assertEqual(sent.status_code, 200, sent.content[:300])
        ppe_review(f, f['register'], 'register')
        factory.run_until_wait(work.pk)
        ppe_review(f, ppe_flow.schedule(work))
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        hub = self.board(self.lead)
        ppe = item(hub, 'ppe')
        self.assertEqual((ppe['state'], ppe['state_label']), ('ready', 'Ready'))
        self.assertIsNotNone(ppe['finished']['at'])
        self.assertIn('Prepared by', ppe['text'])
        self.assertEqual(ppe['finished']['by'], f['reviewer'].get_full_name() or f['reviewer'].username)
        self.assertEqual(item(hub, 'accounts')['progress'], {'ready': 1, 'total': 3})
        self.assertEqual(hub['ready']['inputs'], 1)

    def test_remind_hr_sends_one_alert_to_the_hr_people(self):
        hr = self.hr_person()
        reply = self.post('payroll/remind')
        self.assertEqual(reply.status_code, 200, reply.content[:300])
        self.assertEqual(reply.json()['sent'], ['Funke Adebayo'])
        self.assertEqual(Audit.objects.filter(action=month_hub.REMINDER).count(), 1)
        self.client.force_login(hr)
        alerts = self.client.get('/api/v1/notifications').json()['items']
        mine = [a for a in alerts if a['title'] == 'Finance is waiting for payroll costs']
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]['subject'], self.case.title)
        # the finance person now sees who was asked
        shown = item(self.board(self.lead), 'payroll')
        self.assertEqual(shown['ask']['name'], 'Funke Adebayo')
        self.assertEqual(shown['ask']['asked']['by'], self.lead.get_full_name() or self.lead.username)
        # HR itself starts payroll from its own Start work: the line is offered to HR and never to Finance from the hub
        from apps.identity.factory_access import ROLE_LINES
        self.assertIn('finance-payroll/v1', ROLE_LINES[('hr', 'member')])
        self.assertEqual(self.post('payroll/start').status_code, 422)

    def test_a_pmo_member_cannot_see_or_start_the_finance_items(self):
        pmo = self.other_department('pmo-lead')
        self.client.force_login(pmo)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        self.assertEqual(self.post('ppe/start', pmo).status_code, 404)
        self.assertEqual(self.post('payroll/remind', pmo).status_code, 404)
        self.assertFalse(FinanceMonthWork.objects.exists())

    def test_the_preparer_cannot_review_their_own_work_and_the_reviewer_is_named(self):
        work = FactoryWork.objects.get(pk=self.post('ppe/start').json()['work_id'])
        row = {'state': 'Awaiting native Finance review', 'owner': '', 'needs_me': False, 'department_wait': True}
        review = {'index': 4, 'count': 5, 'name': 'Review the schedule'}
        with patch.object(month_hub, '_station', lambda w, r: review), \
                patch.object(month_hub, '_row', lambda actor, w: (w, {**row, 'needs_me': actor.pk == self.member.pk})):
            mine = item(self.board(self.lead), 'ppe')
            theirs = item(self.board(self.member), 'ppe')
        self.assertTrue(mine['review']['you_prepared'])
        self.assertIn('you can’t review it', mine['review']['message'])
        self.assertEqual((mine['action']['kind'], mine['action']['label']), ('remind', f'Remind {self.member.first_name or self.member.username}'))
        self.assertEqual(theirs['state_label'], 'Ready to review')
        self.assertEqual((theirs['action']['kind'], theirs['action']['label']), ('review', 'Review the fixed asset schedule'))
        self.assertTrue(theirs['review']['can_review'])
        self.assertEqual(theirs['review']['preparer'], self.lead.get_full_name() or self.lead.username)
        # asking the reviewer sends one alert to them and not to the preparer
        self.assertEqual(self.post('ppe/remind').json()['sent'], [self.member.get_full_name() or self.member.username])
        # with no other Finance person the page says who to invite and where
        StaffMembership.objects.filter(user=self.member).update(active=False)
        with patch.object(month_hub, '_station', lambda w, r: review), patch.object(month_hub, '_row', lambda actor, w: (w, row)):
            alone = item(self.board(self.lead), 'ppe')
        self.assertEqual((alone['action']['kind'], alone['action']['url']), ('setup', '/setup/your-team'))
        self.assertIn('Invite a Finance member in Setup → Your team', alone['review']['message'])
        self.assertEqual(self.post('ppe/remind').status_code, 422)
        self.assertEqual(work.definition, 'finance-ppe/v1')

    def other_department(self, role):
        from apps.identity import staff, teams
        from tests.helpers import rev
        team = teams.create_team(self.f['actor'], self.case.pk, role, 'Hub check ' + role)
        username = 'hub-' + role
        _, token = staff.invite_person(self.f['actor'], self.case.pk, username, username, username + '@example.invalid', rev(self.case),
                                      role=role, mode='lead', team_id=team.pk)
        return staff.accept(token, 'synthetic-department-password')

    def hr_person(self):
        from apps.identity import staff, teams
        from tests.helpers import rev
        team = teams.create_team(self.f['actor'], self.case.pk, 'hr', 'Hub check hr')
        _, token = staff.invite_person(self.f['actor'], self.case.pk, 'hub-hr', 'Funke Adebayo', 'hub-hr@example.invalid', rev(self.case),
                                      role='hr', mode='lead', team_id=team.pk)
        user = staff.accept(token, 'synthetic-department-password')
        return user
