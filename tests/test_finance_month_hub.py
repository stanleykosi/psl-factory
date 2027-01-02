"""The monthly Finance reports page as the hub for the Finance station lines (FL1 boards, 17 Dec 2026).

Real services and PostgreSQL; nothing external is mocked. The fixed asset schedule line stands for the lines the hub starts (its register is
a real captured register); the reviewer wording of a line in review is checked on a work whose review stage is read as the line reports it.
"""
import copy
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from apps.core import alerts
from apps.core.models import Audit
from apps.core.services import event
from apps.identity.models import Grant
from apps.finance import month_hub
from apps.finance.models import FinanceMonthWork
from apps.identity.team_models import StaffMembership
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_ppe as ppe_flow
from apps.workflows.models import FactoryWork

from .helpers import admit_department
from .ppe_helpers import dated, fixture as ppe_fixture, review as ppe_review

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
        self.assertEqual((month_hub.SETTING['protocol'], month_hub.SETTING['status']), ('finance-month-hub/v2', 'engineering_proposal'))
        month_hub.validate(month_hub.SCHEMA, month_hub.SETTING)
        with self.assertRaises(ValidationError):
            month_hub.validate(month_hub.SCHEMA, {**month_hub.SETTING, 'needs': {'accounts': ['payments']}})

    def test_the_hub_lists_four_inputs_and_four_reports_with_states(self):
        hub = self.board(self.lead)
        self.assertEqual([i['key'] for i in hub['inputs']], ['ledger', 'ppe', 'schedules', 'payroll'])
        self.assertEqual([i['key'] for i in hub['reports']], ['accounts', 'units', 'receivables', 'forecast'])
        ppe = item(hub, 'ppe')
        # 24 Dec 2026: the schedule comes from the books; the register added for the month is offered under the card, never asked for
        self.assertEqual((ppe['state_label'], ppe['action'], ppe['needs']), ('Not started', None, None))
        self.assertTrue(ppe['register']['source'])
        ledger = item(hub, 'ledger')
        self.assertEqual((ledger['action']['kind'], ledger['needs']['upload']), ('where', None))   # no structured file for Finance
        self.assertIn('October 2026', ledger['needs']['title'])
        self.assertNotRegex(ledger['action']['label'] + ledger['needs']['title'] + ledger['needs']['text'], r'\bid\b|_id')
        payroll = item(hub, 'payroll')
        self.assertEqual((payroll['state_label'], payroll['action']['label']), ('Waiting on HR', 'Remind HR'))
        accounts = item(hub, 'accounts')
        # 23 Dec 2026: the accounts wait for the ledger checks only; the fixed asset schedule and the schedules are listed as not in
        self.assertEqual((accounts['state_label'], accounts['progress']), ('Waiting on inputs', {'ready': 0, 'total': 1}))
        self.assertIn('ledger checks', accounts['text'])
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
        self.assertEqual(self.post('ppe/remind').status_code, 200)

        def reminders():
            return [row for row in alerts.items(self.member) if row['url'] == f'/work/{work.pk}']

        self.assertEqual(len(reminders()), 1)
        ppe_review(f, ppe_flow.schedule(work))
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        self.assertEqual(reminders(), [])
        hub = self.board(self.lead)
        ppe = item(hub, 'ppe')
        self.assertEqual((ppe['state'], ppe['state_label']), ('ready', 'Ready'))
        self.assertIsNotNone(ppe['finished']['at'])
        self.assertIn('Prepared by', ppe['text'])
        self.assertEqual(ppe['finished']['by'], f['reviewer'].get_full_name() or f['reviewer'].username)
        self.assertEqual(item(hub, 'accounts')['progress'], {'ready': 0, 'total': 1})   # the ledger checks are still to do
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
        # HR's Start work tile for payroll says Finance is waiting, and HR can start the line from it (offered where the
        # payroll access rule names them; that rule is covered by test_lines_by_role, so it is named here directly)
        with patch('apps.identity.factory_access._named_reader_cases', lambda actor, roles, component: [self.case.pk] if 'hr' in roles else []):
            lines = self.client.get('/api/v1/lines').json()['items']
        payroll = next(line for line in lines if line['key'] == 'finance-payroll/v1')
        self.assertEqual(payroll['description'], 'October 2026 · Finance is waiting for this')
        self.assertTrue(payroll['can_submit_via_api'])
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

    def test_a_reminder_goes_once_the_work_is_finished_or_the_person_cannot_open_it(self):
        work = FactoryWork.objects.get(pk=self.post('ppe/start').json()['work_id'])
        self.assertEqual(self.post('ppe/remind').status_code, 200)
        # the payroll review reminder, as the payroll line records it
        event(self.lead, self.case, 'factory.finance_station', station='reminder', values={'to': self.member.pk}, work=work.pk)

        def reminded(user):
            self.client.force_login(user)
            items = self.client.get('/api/v1/notifications').json()['items']
            return sorted(row['title'] for row in items if row['django_url'] == f'/work/{work.pk}')

        both = ['Fixed asset schedule are waiting for your review', 'Payroll costs are waiting for your review']
        self.assertEqual(reminded(self.member), both)
        before = FactoryWork.objects.get(pk=work.pk).status
        FactoryWork.objects.filter(pk=work.pk).update(status='cancelled')
        self.assertEqual(reminded(self.member), [])
        FactoryWork.objects.filter(pk=work.pk).update(status=before)
        self.assertEqual(reminded(self.member), both)
        StaffMembership.objects.filter(user=self.member).update(active=False)
        Grant.objects.filter(user=self.member).update(active=False)
        self.assertEqual(reminded(self.member), [])

    def test_the_hr_payroll_reminder_goes_when_the_person_leaves_hr_or_the_costs_are_published(self):
        hr = self.hr_person()
        self.assertEqual(self.post('payroll/remind').status_code, 200)

        def reminded():
            self.client.force_login(hr)
            items = self.client.get('/api/v1/notifications').json()['items']
            return [row['title'] for row in items if row['title'] == 'Finance is waiting for payroll costs']

        self.assertEqual(len(reminded()), 1)
        with patch.object(month_hub, 'work_for', return_value=FactoryWork(status='verified')):
            self.assertEqual(reminded(), [])
        StaffMembership.objects.filter(user=hr).update(active=False)
        self.assertEqual(reminded(), [])

    def test_the_business_unit_card_says_when_no_reviewer_is_set(self):
        work = FactoryWork.objects.get(pk=self.post('ppe/start').json()['work_id'])
        row = {'state': '', 'owner': '', 'needs_me': True}
        item_ = month_hub._item('units', 'report')
        with patch.object(month_hub, '_station', lambda w, r: {'index': 4, 'count': 5, 'name': 'Review the report'}), \
                patch.object(month_hub, '_row', lambda actor, w: (w, row)), \
                patch.object(month_hub.reviewers_rules, 'missing', lambda case, key: key == 'bu'):
            shown = month_hub._work_item(self.lead, self.case, PERIOD, 'units', item_, work)
        self.assertEqual(shown['state_label'], 'No reviewer set')

    def test_the_finance_lead_may_review_her_own_work_when_the_line_offers_it(self):
        """19 Dec 2026: PSL has one Finance person. Where the line offers the Finance Lead the review of her own work, the hub says so."""
        work = FactoryWork.objects.get(pk=self.post('ppe/start').json()['work_id'])
        self.assertEqual(work.actor_id, self.lead.pk)
        row = {'state': 'Awaiting native Finance review', 'owner': '', 'needs_me': True, 'department_wait': True}
        review = {'index': 4, 'count': 5, 'name': 'Review the schedule'}
        with patch.object(month_hub, '_station', lambda w, r: review), patch.object(month_hub, '_row', lambda actor, w: (w, row)):
            mine = item(self.board(self.lead), 'ppe')
            theirs = item(self.board(self.member), 'ppe')
        self.assertTrue(mine['review']['you_prepared'])
        self.assertTrue(mine['review']['can_review'])
        self.assertEqual(mine['state_label'], 'Ready to review')
        self.assertTrue(mine['review']['message'].startswith('You prepared this. As Finance Lead you can also approve it. '))
        self.assertEqual((mine['action']['kind'], mine['action']['url']), ('review', f'/work/{work.pk}'))
        self.assertFalse(theirs['review']['you_prepared'])
        self.assertNotIn('As Finance Lead', theirs['review']['message'])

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


    def register_file(self, name='register.json'):
        body = copy.deepcopy(self.f['ppe']['body'])
        dated(self.f, body)
        return SimpleUploadedFile(name, json.dumps(body).encode())

    def test_one_match_is_used_several_are_listed_and_none_asks_for_the_file(self):
        # one register was added for the month: it is offered under the card
        one = item(self.board(self.lead), 'ppe')
        self.assertEqual((one['needs'], bool(one['register']['source'])), (None, True))
        # a month with no register: nothing is missing, one can be added, and a file for another month is refused
        self.client.force_login(self.lead)
        none = self.client.get(f'/api/v1/finance/reports/{self.case.pk}/month/2026-09').json()['hub']
        empty = item(none, 'ppe')
        self.assertEqual((empty['action'], empty['needs'], empty['register']['source']), (None, None, None))
        refused = self.client.post(f'/api/v1/finance/reports/{self.case.pk}/month/2026-09/hub/ppe/source', {'file': self.register_file()})
        self.assertEqual(refused.status_code, 422)
        self.assertIn('not for September 2026', refused.content.decode())
        # a second register for the month is added right there: now two match and Finance picks
        added = self.client.post(f'{self.base}/hub/ppe/source', {'file': self.register_file()})
        self.assertEqual(added.status_code, 201, added.content[:400])
        from apps.core.services import add_evidence
        from apps.finance import register_file
        from apps.finance.models import ScheduleWork
        register = ScheduleWork.objects.get(pk=int(added.json()['source'][1:]))
        reading = {'file': 'register.xlsx', 'read': 2, 'unread': [{'row': 3, 'text': 'Van', 'reason': 'Missing cost'}]}
        add_evidence(self.lead, self.case.pk, register_file.READING,
                     json.dumps(dict(reading, register_evidence_id=register.evidence_id)), register.evidence.source)
        # now two match: both are offered on the card, and a start that names none is still refused
        many = item(self.board(self.lead), 'ppe')
        self.assertIsNone(many['register']['source'])
        self.assertEqual({c['ref']: c['reading'] for c in many['register']['choices']},
                         {one['register']['source']: None, added.json()['source']: reading})
        self.assertEqual(self.post('ppe/start').status_code, 422)
        chosen = added.json()['source']
        started = self.client.post(f'{self.base}/hub/ppe/start', {'source': chosen}, content_type='application/json')
        self.assertEqual(started.status_code, 200, started.content[:400])
        work = FactoryWork.objects.get(pk=started.json()['work_id'])
        self.assertEqual(work.definition, 'finance-ppe/v1')
        # the work is for the register that was picked
        self.assertEqual(work.request['register_reference'], f'asset-register-{PERIOD}')
        self.assertEqual(self.client.post(f'{self.base}/hub/ppe/start', {'source': 'r999999'}, content_type='application/json').status_code, 200)

    def test_ledger_and_schedule_sources_follow_the_same_rule(self):
        from apps.core.services import add_evidence
        from tests.helpers import rev
        case = self.case
        for key, kind, field in (('ledger', 'ledger_source', 'accounting_period'), ('schedules', 'schedule_inventory', 'period')):
            inputs, need = month_hub.source_for(case, PERIOD, key)
            self.assertIsNone(inputs)
            self.assertEqual((need['choices'], bool(need['upload'])), ([], key == 'ledger' or key == 'schedules'))
            first = add_evidence(self.f['actor'], case.pk, kind, json.dumps({field: PERIOD, 'n': 1}), 'test', rev(case))
            inputs, need = month_hub.source_for(case, PERIOD, key)
            self.assertIsNone(need)
            self.assertEqual(inputs['evidence_id'], first.pk)
            add_evidence(self.f['actor'], case.pk, kind, json.dumps({field: PERIOD, 'n': 2}), 'test', rev(case))
            inputs, need = month_hub.source_for(case, PERIOD, key)
            self.assertIsNone(inputs)
            self.assertEqual(len(need['choices']), 2)
            # a record for another month never counts
            add_evidence(self.f['actor'], case.pk, kind, json.dumps({field: '2026-08'}), 'test', rev(case))
            self.assertEqual(len(month_hub.source_for(case, PERIOD, key)[1]['choices']), 2)

    def test_what_just_changed_lists_who_did_what(self):
        self.post('ppe/start')
        hub = self.board(self.lead)
        self.assertEqual(len(hub['changes']), 1)
        self.assertEqual(hub['changes'][0]['what'], 'started the fixed asset schedule')
        self.assertEqual(hub['changes'][0]['who'], self.lead.get_full_name() or self.lead.username)

    def test_accounts_and_business_unit_sources_follow_the_same_rule(self):
        from apps.core.services import add_evidence
        from apps.finance.models import PayrollRequest, PayrollRun
        from tests.helpers import rev
        case, actor = self.case, self.f['actor']

        # a supplied accounting source needs the database's unit envelope (covered by the analysis suites), so these rows are stood in
        rows = []

        class Query(list):
            def select_related(self, *a): return self
            def order_by(self, *a): return Query(sorted(self, key=lambda r: -r.pk))
            def filter(self, **k): return self
            def values_list(self, *a, **k): return []

        class Manager:
            def filter(self, **k): return Query(rows)

        class Stub:
            objects = Manager()

        def source(day):
            row = SimpleNamespace(pk=len(rows) + 1, entity=f'psl-{day}', actor=actor, created_at=timezone.now(),
                                  extracted_at=timezone.now().replace(year=2026, month=10, day=day))
            rows.append(row)
            return row

        def payroll(n, period):
            proof = add_evidence(actor, case.pk, 'payroll_request', f'request {n}', 'test', rev(case))
            request = PayrollRequest.objects.create(case=case, reference=f'pay-{n}', version=1, metadata={'period': period}, evidence=proof, actor=actor)
            return PayrollRun.objects.create(request=request, kind='match', operation_key=f'k{n}', sha256='x' * 64, metadata={}, result={},
                                             retain_until=timezone.now() + timedelta(days=30), actor=actor)

        with patch.object(month_hub, 'FinanceSource', Stub), patch.object(month_hub, 'FinanceAdjustment', Stub):
            self.three_cases(source, payroll)

    def three_cases(self, source, payroll):
        case = self.case
        for key, make in (('accounts', source), ('units', None)):
            # none: nothing to use, so the panel says what is needed (no choices)
            inputs, need = month_hub.source_for(case, PERIOD, key)
            self.assertIsNone(inputs)
            self.assertEqual(need['choices'], [])
            # one: used without asking
            first = make(10) if make else payroll(1, PERIOD)
            inputs, need = month_hub.source_for(case, PERIOD, key)
            self.assertIsNone(need)
            self.assertEqual(inputs['source_id'] if make else inputs['inputs']['payroll_id'], first.pk)
            # several: a pick list with plain names, who added it and when
            make(11) if make else payroll(2, PERIOD)
            inputs, need = month_hub.source_for(case, PERIOD, key)
            self.assertIsNone(inputs)
            self.assertEqual(len(need['choices']), 2)
            self.assertTrue(all(c['by'] and c['title'] and c['at'] for c in need['choices']))
            picked = month_hub.source_for(case, PERIOD, key, need['choices'][1]['ref'])
            self.assertIsNone(picked[1])
