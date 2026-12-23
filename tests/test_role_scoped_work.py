from datetime import timedelta
import os
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connection, transaction
from django.http import Http404
from django.test import Client, TestCase
from django.utils import timezone
from jsonschema import Draft202012Validator, FormatChecker

from apps.agents import chat_operations
from apps.core.factory_api.urls import contract
from apps.core.services import add_evidence
from apps.documents import controlled
from apps.identity import intake, role_factory_decisions, role_native_decisions, role_work, scope_moves, staff, teams
from apps.identity.models import Grant
from apps.identity.services import require
from apps.identity.staff_models import StaffInvitation
from apps.identity.team_models import StaffAssignment, StaffMembership, StaffReviewUse
from apps.policy.services import active_component, register_reference, transition
from tests.document_helpers import DEFINITION, drafted
from tests.helpers import activate, rev


PASSWORD = 'Synthetic feedback after review 42!'


class RoleScopedWorkTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.root = users.create_superuser('team-fixture-root')
        cls.admin = users.create_user('team-fixture-admin')
        access = ['case.read', 'action.manage', 'action.own', 'action.work', 'evidence.add', 'document.read',
                  'document.draft', 'document.template', 'document.request_review', 'document.review_controlled',
                  'policy.configure', 'policy.activate', 'factory.read', 'report.read']
        cls.delegation_value = {'format':'psl.tenant-access/v3', 'create_cases':True, 'manage_access':True,
                                'kinds':['project'], 'allowed_actions':access, 'initial_actions':access,
                                'classification':'synthetic', 'staff_lifecycle':{'invite_minutes':30, 'allow_invite':True,
                                    'allow_deactivation':True, 'allow_profile_edit':True, 'allow_roster':True}}
        cls.expiry = timezone.now() + timedelta(hours=2)
        cls.delegation = intake.provision(cls.root, cls.admin, 'synthetic-team-scope', cls.delegation_value,
                                         cls.expiry, True, 'Synthetic workspace invitation authority')
        cls.case = intake.create_case(cls.admin, 'synthetic-team-scope', 'role-work', 'Synthetic project', 'project')
        cls.other = intake.create_case(cls.admin, 'synthetic-team-scope', 'role-work-other', 'Other synthetic project', 'project')
        cls.team = teams.create_team(cls.admin, cls.case.pk, 'pmo-lead', 'Planning team')
        cls.peer_team = teams.create_team(cls.admin, cls.case.pk, 'pmo-lead', 'Delivery team')

    def invitation(self, role, mode, team=None, *, username=None):
        username = username or 'synthetic-' + uuid4().hex[:12]
        actor = self.admin
        if mode=='member':
            current = StaffMembership.objects.filter(team=team, role=role, mode='lead', active=True).first()
            actor = (current or self.admitted(role,'lead',team)).user
        return staff.invite_person(actor,self.case.pk,username,username,f'{username}@example.test',rev(self.case),
                                   role=role,mode=mode,team_id=team.pk if team else None)

    def admitted(self, role='pmo-lead', mode='member', team=None):
        if role == 'pmo-lead' and team is None:
            team = self.team
        _, token = self.invitation(role, mode, team)
        return StaffMembership.objects.select_related('user').get(user=staff.accept(token, PASSWORD))

    def test_direct_grant_matches_project_visibility_and_rechecks_each_command(self):
        from apps.core.models import Case
        from apps.identity.services import _has_direct_grant, _legacy_actions

        support = Case.objects.create(tenant=self.case.tenant, kind='support', title='Support')
        for user in (self.root, self.admitted().user, self.admitted('cto', 'standalone').user):
            if user != self.root:
                with self.assertRaises(DatabaseError), transaction.atomic():
                    Grant.objects.create(user=user, case=self.case, action='synthetic.direct')
                self.assertFalse(_has_direct_grant(user, self.case, 'synthetic.direct'))
            for case in (self.other, support):
                grant = Grant.objects.create(user=user, case=case, action='synthetic.direct')
                expected = 'synthetic.direct' in _legacy_actions(user, case)
                with self.assertNumQueries(1):
                    self.assertEqual(_has_direct_grant(user, case, 'synthetic.direct'), expected)
                self.assertFalse(_has_direct_grant(user, case, 'synthetic.missing'))
                Grant.objects.filter(pk=grant.pk).update(active=False)
                self.assertFalse(_has_direct_grant(user, case, 'synthetic.direct'))
            Grant.objects.filter(user=user, case=support, action='synthetic.direct').update(active=True)
            get_user_model().objects.filter(pk=user.pk).update(is_active=False)
            self.assertFalse(_has_direct_grant(user, support, 'synthetic.direct'))

    def test_nominee_lookup_checks_distinct_people_together_and_rechecks_changes(self):
        from apps.policy.role_assignments import validate_collection

        values = [{'role': 'PM', 'user_id': self.root.pk}, {'role': 'CEO', 'user_id': self.root.pk},
                  {'role': 'Finance', 'user_id': self.admin.pk}]
        with self.assertNumQueries(1):
            validate_collection(values)
        get_user_model().objects.filter(pk=self.root.pk).update(is_active=False)
        with self.assertRaises(ValidationError):
            validate_collection(values)
        validate_collection(values, runtime=True)
        with self.assertRaises(ValidationError):
            validate_collection(values + [{'role': 'PM', 'user_id': 99999999}], runtime=True)

    def assign(self, member, title):
        return role_work.assign_action(self.admin, self.case.pk, member.pk, reference=f'TASK-{uuid4()}',
                                      description=title, reason='Reviewed synthetic assignment', expected=rev(self.case))

    @patch.dict(os.environ, {'OPENROUTER_MODEL': 'scope-test-model'})
    def test_department_heads_members_and_hr_use_their_own_records(self):
        from apps.agents import assistant
        from apps.agents.assistant_presentation import open_conversation
        from apps.core.models import Case

        lead = self.admitted(mode='lead')
        member = self.admitted()
        finance = self.admitted('finance-lead', 'lead', teams.create_team(self.admin, self.case.pk, 'finance-lead', 'Accounts'))
        hr = self.admitted('hr', 'lead', teams.create_team(self.admin, self.case.pk, 'hr', 'People'))
        for tenant, sample, title in [('another-organisation', True, 'Outside organisation'),
                                      (self.case.tenant, False, 'Outside test environment')]:
            Case.objects.create(tenant=tenant, synthetic=sample, kind='project', title=title)
        add_evidence(self.admin, self.other.pk, 'requirements', 'North handover needs a review.', 'team review')
        for viewer, persona, expected in [(lead, 'tola', [self.case, self.other]), (member, 'tola', [self.case]),
                                           (finance, 'chidi', [self.case, self.other]), (hr, 'zainab', [self.case])]:
            self.assertSetEqual(set(assistant.cases_for(viewer.user, persona)), set(expected))
            for other_agent in set(assistant.PERSONAS) - {persona}:
                self.assertFalse(assistant.cases_for(viewer.user, other_agent).exists())
        # 4 Dec 2026: anyone may open a conversation across all their projects; it reads only what they may read.
        member_chat = open_conversation(member.user, 'tola', None, uuid4(), 'department')
        self.assertEqual(member_chat.case_id, self.case.pk)
        with self.assertRaises(PermissionDenied):
            open_conversation(member.user, 'tola', self.other, uuid4(), 'department')
        self.assertNotIn('North handover', str(assistant.tool_context(member_chat, question='Other synthetic project')))
        open_conversation(hr.user, 'zainab', None, uuid4(), 'department')
        with self.assertRaises(ValidationError):
            self.admitted(mode='lead', team=self.peer_team)
        chat = open_conversation(lead.user, 'tola', self.case, uuid4(), 'department')
        turn = assistant.reserve(lead.user, chat.pk, uuid4(), 'What does Other synthetic project require?')

        def answer(model, persona, question, records, *args, **kwargs):
            handover = next(row for row in records if 'North handover' in row['fact'])
            return {'answer': 'North handover needs a review.', 'citations': [handover['handle']], 'next_work': ''}

        with patch('adapters.openrouter.answer', side_effect=answer) as provider:
            assistant.answer_claim(assistant.claim_turn(turn.pk), 'scope-test-model')
        turn.refresh_from_db()
        self.assertEqual(turn.status, 'answered')
        facts = str(provider.call_args.args[3])
        self.assertIn('North handover', facts)
        self.assertNotIn('Outside organisation', facts)
        self.client.force_login(lead.user)
        thread = f'/assistant/conversations/{chat.pk}'
        current = self.checked(self.api(thread), '/assistant/conversations/{conversation_id}')
        [message] = current['messages']
        self.assertEqual(message['answer'], 'North handover needs a review.')
        self.assertEqual(message['sources'][0]['django_url'], f'/projects/{self.other.pk}/documents')
        self.assertEqual(self.api(f'/projects/{self.other.pk}').status_code, 200)
        self.client.force_login(member.user)
        self.assertEqual(self.api(thread).status_code, 404)
        self.assertEqual(self.api(f'/projects/{self.other.pk}').status_code, 404)
        # 2 Dec 2026: the PMO Lead reads Finance (the invoice line's source); Finance preparation stays closed.
        with self.assertRaises(PermissionDenied):
            require(lead.user, self.other, 'finance.billing.prepare')
        finance_chat = open_conversation(finance.user, 'chidi', self.case, uuid4(), 'department')
        self.assertNotIn('North handover', str(assistant.tool_context(finance_chat)))
        hr_chat = open_conversation(hr.user, 'zainab', self.case, uuid4())
        self.assertIn('live HR system is not connected', str(assistant.tool_context(hr_chat)))
        teams.revoke(self.admin, self.case.pk, lead.pk, 'Administrator changed the PMO head')
        self.client.force_login(lead.user)
        self.assertEqual(self.api(thread).status_code, 404)
        self.assertTrue(self.admitted(mode='lead', team=self.peer_team).active)

    def test_operational_role_can_ask_without_per_project_approval(self):
        from apps.agents import assistant

        tenant = 'operational-role-fixture'
        intake.provision(self.root, self.admin, tenant, {**self.delegation_value, 'classification':'operational'},
                         self.expiry, True, 'Isolated database permission test')
        case = intake.create_case(self.admin, tenant, 'new-role-home', 'Account workspace', 'project')
        team = teams.create_team(self.admin, case.pk, 'pmo-lead', 'Operations')
        _, token = staff.invite_person(self.admin, case.pk, 'operational-test-head', 'Department head',
            'head@example.test', rev(case), role='pmo-lead', mode='lead', team_id=team.pk)
        person = staff.accept(token, PASSWORD)
        project = intake.create_case(self.admin, tenant, 'new-incoming', 'Incoming project', 'project')
        self.client.force_login(person)
        opened = self.checked(self.api('/assistant/conversations', {
            'agent': 'tola', 'scope': 'department', 'idempotency_key': str(uuid4()),
        }), '/assistant/conversations', 'post')
        self.assertEqual(opened['scope'], 'department')
        self.assertEqual(opened['agent'], 'tola')
        self.assertEqual(opened['title'], 'All your projects')
        path = f"/assistant/conversations/{opened['conversation_id']}"
        self.assertIn(project, assistant.cases_for(person, 'tola'))
        sent = self.checked(self.api(path + '/messages', {
            'text': 'Which projects can I see?', 'idempotency_key': str(uuid4()),
        }), '/assistant/conversations/{conversation_id}/messages', 'post', status=202)
        self.assertEqual(sent['status'], 'answered')
        thread = self.checked(self.api(path), '/assistant/conversations/{conversation_id}')
        [message] = thread['messages']
        self.assertEqual(message['id'], sent['message_id'])
        self.assertIn(project.title, message['answer'])
        self.assertIn(case.title, message['answer'])
        self.assertNotIn(self.case.title, message['answer'])
        self.assertNotIn(self.other.title, message['answer'])
        self.assertIsNone(message['started_work_id'])

    def test_pmo_head_uniqueness_separates_synthetic_and_operational_workspaces(self):
        from django.db import DatabaseError, transaction
        from apps.core.models import Case
        from apps.identity.team_models import StaffMembership

        tenant = 'pmo-head-scope-split'
        users = get_user_model().objects
        sample_admin = users.create_user('sample-pmo-head-admin')
        live_admin = users.create_user('live-pmo-head-admin')
        intake.provision(self.root, sample_admin, tenant, {**self.delegation_value, 'classification': 'synthetic'},
                         self.expiry, True, 'Sample scope delegation')
        intake.provision(self.root, live_admin, tenant, {**self.delegation_value, 'classification': 'operational'},
                         self.expiry, True, 'Operational scope delegation')
        sample_case = intake.create_case(sample_admin, tenant, 'sample-pmo-home', 'Sample PMO home', 'project')
        live_case = intake.create_case(live_admin, tenant, 'live-pmo-home', 'Live PMO home', 'project')
        sample_team = teams.create_team(sample_admin, sample_case.pk, 'pmo-lead', 'Sample PMO')
        live_team = teams.create_team(live_admin, live_case.pk, 'pmo-lead', 'Live PMO')

        _, sample_tok = staff.invite_person(sample_admin, sample_case.pk, 'sample-pmo-head-split', 'Sample PMO Head',
            'sample-head@example.test', rev(sample_case), role='pmo-lead', mode='lead', team_id=sample_team.pk)
        staff.accept(sample_tok, PASSWORD)
        # Same tenant, different classification: allowed.
        _, live_tok = staff.invite_person(live_admin, live_case.pk, 'live-pmo-head-split', 'Live PMO Head',
            'live-head@example.test', rev(live_case), role='pmo-lead', mode='lead', team_id=live_team.pk)
        live_head = staff.accept(live_tok, PASSWORD)
        from importlib import import_module
        from django.db import connection
        reverse = import_module('apps.identity.migrations.0026_pmo_head_synthetic_scope').OLD_GUARD
        with self.assertRaisesMessage(DatabaseError, 'Reconcile operational and synthetic PMO heads'), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(reverse)
        self.assertEqual(StaffMembership.objects.filter(case__tenant=tenant, role='pmo-lead',
                                                       mode='lead', active=True).count(), 2)
        # Same tenant and classification: blocked by both application check and PostgreSQL trigger.
        with self.assertRaises(ValidationError):
            staff.invite_person(live_admin, live_case.pk, 'extra-pmo-head-split', 'Extra PMO Head',
                'extra-head@example.test', rev(live_case), role='pmo-lead', mode='lead', team_id=live_team.pk)
        extra_user = users.create_user('extra-pmo-head-direct')
        extra_inv, _ = staff.invite_person(live_head, live_case.pk, 'extra-pmo-member-tmp', 'Extra Member',
            'extra-tmp@example.test', rev(live_case), role='pmo-lead', mode='member', team_id=live_team.pk)
        with self.assertRaises(DatabaseError), transaction.atomic():
            StaffMembership.objects.create(case=live_case, user=extra_user, role='pmo-lead', mode='lead',
                                           team=live_team, invitation=extra_inv)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Case.objects.filter(pk=sample_case.pk).update(synthetic=False)

    def api(self, path, data=None, *, client=None):
        client = client or self.client
        return client.get('/api/v1'+path) if data is None else client.post('/api/v1'+path, data, content_type='application/json')

    def checked(self, response, path, method='get', *, status=200):
        self.assertEqual(response.status_code, status, response.content[:500])
        self.assertIn('no-store', response['Cache-Control'])
        schema = contract()['paths']['/api/v1'+path][method]['responses'][str(status)]['content']['application/json']['schema']
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(response.json())
        return response.json()

    def sign_in(self, client, username):
        session = self.checked(self.api('/session', {'username': username, 'password': PASSWORD}, client=client),
                               '/session', 'post')
        self.assertTrue(session['signed_in'])
        self.assertEqual(session['next_url'], '/my-work')

    def join(self, client, token, role, mode, team):
        preview = self.checked(self.api('/accounts/invitations/preview', {'token': token}, client=client),
                               '/accounts/invitations/preview', 'post')
        access = preview['workspaces'][0]['access']
        self.assertIn(teams.scope_label(role, mode), access)
        self.assertIn(teams.MODE_LABELS[mode], access)
        if team:
            self.assertIn(team.name, access)
        result = self.checked(self.api('/accounts/invitations/accept', {
            'token': token, 'password': PASSWORD, 'confirm': PASSWORD,
        }, client=client), '/accounts/invitations/accept', 'post', status=201)
        self.assertTrue(result['complete'])
        self.assertEqual(result['next_url'], '/sign-in')

    def invitation_options(self, team=None):
        path = f'/setup/{self.case.pk}/invitations'
        query = f'?team_id={team.pk}' if team else ''
        options = self.checked(self.api(path + query), '/setup/{case_id}/invitations')
        if team:
            self.assertEqual(options['teams'], [{'id': team.pk, 'name': team.name}])
            self.assertEqual(options['lead_role'], team.role)
        pins = {key: options[key] for key in ('authority_id', 'membership_id', 'revision')}
        return path, pins

    def test_admin_lands_on_my_work_without_business_approval_access(self):
        user = get_user_model().objects.create_user('staff-only-administrator',password=PASSWORD)
        value = {**self.delegation_value,'allowed_actions':['case.read','action.manage','evidence.add','action.own','action.work'],
                 'initial_actions':['case.read','action.manage','evidence.add']}
        intake.provision(self.root,user,'synthetic-staff-start',value,self.expiry,True,'Synthetic staff-only role')
        case = intake.create_case(user,'synthetic-staff-start','starter','Starter workspace','project')
        self.sign_in(self.client, user.username)
        profile = self.checked(self.api('/me'), '/me')
        self.assertEqual(profile['work_desk_url'], '/my-work')
        self.assertEqual(profile['positions'][0]['name'], 'Admin')
        self.assertTrue({'my_work', 'projects', 'assistant', 'overview', 'setup'} <=
                        {destination['key'] for destination in profile['destinations']})
        projects = self.checked(self.api('/projects'), '/projects')
        self.assertEqual([item['case_id'] for item in projects['items']], [str(case.pk)])
        self.assertEqual(self.api(f'/projects/{self.case.pk}').status_code, 404)
        dashboard = self.checked(self.api('/role-dashboard'),'/role-dashboard')
        self.assertEqual([(item['role'],item['mode']) for item in dashboard['positions']],[('admin','administrator')])
        self.assertEqual(dashboard['decisions'],[])
        self.assertEqual(dashboard['approval_desks'],[])
        self.assertEqual(dashboard['positions'][0]['manage_url'], '/setup/your-team')
        roster = self.checked(self.api(f'/setup/{case.pk}/teams'), '/setup/{case_id}/teams')
        self.assertEqual(roster['teams'], [])
        for action in ('finance.read','finance.invoice.review','issue.escalation_decide'):
            with self.assertRaises(PermissionDenied):
                require(user,case,action)
        for role, label in (('pmo-lead','PMO Lead'),('finance-lead','Finance Lead')):
            team = teams.create_team(user,case.pk,role,label)
            _, token = staff.invite_person(user,case.pk,f'staff-start-{role}',label,f'{role}@example.test',
                                            rev(case),role=role,mode='lead',team_id=team.pk)
            staff.accept(token,PASSWORD,role_required=True)
            client = Client()
            self.sign_in(client, f'staff-start-{role}')
            [position] = self.checked(self.api('/me', client=client), '/me')['positions']
            self.assertEqual(position['name'], label)
            self.assertEqual(position['invite_url'], '/setup/your-team')
            self.assertIsNone(position['manage_url'])
            [managed] = self.checked(self.api('/setup/my-teams', client=client), '/setup/my-teams')['teams']
            self.assertEqual(managed['team_id'], team.pk)
            self.assertTrue(managed['can_invite'])
            self.assertEqual(self.api(f'/setup/{case.pk}/teams', client=client).status_code, 403)

    def test_role_accounts_keep_the_full_factory_shell_and_scoped_destinations(self):
        finance_team = teams.create_team(self.admin, self.case.pk, 'finance-lead', 'Finance')
        hr_team = teams.create_team(self.admin, self.case.pk, 'hr', 'People')
        positions = [
            (self.admitted(mode='lead'), ['tola'], 'engagement/v1'),
            (self.admitted('finance-lead', 'lead', finance_team), ['chidi'], 'finance-report-accounts/v1'),
            (self.admitted('hr', 'lead', hr_team), ['zainab'], None),
            (self.admitted('cto', 'standalone'), [], None),
            (self.admitted('ceo', 'standalone'), [], 'engagement/v1'),
            (self.admitted(), ['tola'], None),
        ]
        for position, agents, starter in positions:
            with self.subTest(role=position.role, mode=position.mode):
                self.client.force_login(position.user)
                profile = self.checked(self.api('/me'), '/me')
                [scope] = profile['positions']
                self.assertEqual(scope['name'], teams.scope_label(position.role, position.mode))
                self.assertEqual(profile['work_desk_url'], '/my-work')
                managed = self.checked(self.api('/setup/my-teams'), '/setup/my-teams')['teams']
                if position.mode == 'lead':
                    self.assertEqual(scope['invite_url'], '/setup/your-team')
                    self.assertEqual([team['team_id'] for team in managed if team['can_invite']], [position.team_id])
                else:
                    self.assertIsNone(scope['invite_url'])
                    self.assertEqual(managed, [])
                keys = {entry['key'] for entry in profile['destinations']}
                self.assertTrue({'my_work', 'projects', 'overview', 'assistant', 'setup'} <= keys)
                self.assertNotIn('role_dashboard', keys)
                self.assertEqual(profile['assistant_agents'], agents)
                self.assertFalse(Grant.objects.filter(user=position.user, case=self.case, active=True).exists())
                self.checked(self.api('/overview'), '/overview')
                self.checked(self.api('/work'), '/work')
                self.checked(self.api('/assistant/conversations'), '/assistant/conversations')
                chooser = self.checked(self.api('/lines'), '/lines')
                # D-217 requires both an eligible role and the line's project-specific actions.
                offered = {item['key'] for item in chooser['items']}
                self.assertEqual('engagement/v1' in offered, position.role == 'ceo' or
                                 (position.role == 'pmo-lead' and position.mode == 'lead'))
                reports = {item['kind'] for item in chooser['report_lines']}
                if position.role == 'finance-lead':
                    self.assertEqual(reports, {'accounts', 'units', 'receivables', 'forecast'})
                    self.assertIn('finance-report-accounts/v1', profile['startable_lines'])
                    self.assertNotIn('finance-accounts/v1', profile['startable_lines'])
                else:
                    self.assertEqual(reports, set())
                self.assertEqual('finance-accounts/v1' in offered, position.role == 'ceo')
                projects = self.checked(self.api('/projects'), '/projects')['items']
                management = position.mode == 'standalone' or (
                    position.mode == 'lead' and position.role in ('pmo-lead', 'finance-lead'))
                expected = {str(self.case.pk)} if agents or management else set()
                if management:
                    expected.add(str(self.other.pk))
                self.assertEqual({row['case_id'] for row in projects}, expected)
                self.assertEqual(self.api(f'/projects/{self.other.pk}').status_code, 200 if management else 404)
                home = self.checked(self.api(f'/projects/{self.case.pk}'), '/projects/{case_id}')
                self.assertEqual([entry['agent'] for entry in home['assistant']], agents)
                if starter:
                    self.assertIn(starter, profile['startable_lines'])
                    # Finance launches the report, and authorised projects still expose its accounting inputs.
                    line = 'finance-accounts/v1' if position.role == 'finance-lead' else starter
                    options = self.checked(self.api('/lines/projects?line=' + line), '/lines/projects')
                    self.assertIn(str(self.case.pk), {item['case_id'] for item in options['items']})
                else:
                    self.assertEqual(profile['startable_lines'], [])

    def test_pmo_lead_can_start_native_work_and_team_scope_survives_navigation(self):
        from apps.workflows.models import FactoryWork

        preparer = self.admitted(mode='lead')
        teammate = self.admitted()
        finance = teams.create_team(self.admin, self.case.pk, 'finance-lead', 'Accounts')
        outsider = self.admitted('finance-lead', 'lead', finance)
        member = self.admitted()
        evidence = add_evidence(self.admin, self.case.pk, 'engagement_source', 'Synthetic client request', 'client brief')
        self.client.force_login(preparer.user)
        started = self.checked(self.api('/work', {
            'line': 'engagement/v1', 'case_id': str(self.case.pk), 'case_revision': rev(self.case),
            'idempotency_key': 'role-navigation-engagement', 'background': False,
            'intake': {'route': 'B', 'evidence_id': evidence.pk},
        }), '/work', 'post')
        work = FactoryWork.objects.get(case=self.case, actor=preparer.user, definition='engagement/v1')
        self.assertEqual(started['work_id'], work.pk)
        queue = self.checked(self.api('/work?queue=mine'), '/work')
        [created] = [item for item in queue['items'] if item['id'] == work.pk]
        self.assertEqual(created['django_url'], f'/work/{work.pk}')
        self.assertEqual(created['reference'], work.request['reference'])
        for position, available in ((preparer, True), (teammate, True), (outsider, False), (member, True)):
            self.client.force_login(position.user)
            self.assertEqual(self.api(f'/work/{work.pk}').status_code, 200 if available else 404)
        require(preparer.user, self.case, 'delivery.planning_decide')
        require(preparer.user, self.case, 'factory.execute')
        with self.assertRaises(PermissionDenied):
            require(member.user, self.case, 'factory.execute')
        for action in ('finance.billing.prepare', 'finance.invoice.review', 'document.review'):
            with self.assertRaises(PermissionDenied):
                require(preparer.user, self.case, action)
        teams.revoke(self.admin, self.case.pk, teammate.pk, 'Synthetic membership ended')
        self.client.force_login(teammate.user)
        self.assertEqual(self.api(f'/work/{work.pk}').status_code, 404)
        self.assertEqual(self.checked(self.api('/me'), '/me')['assistant_agents'], [])

    @patch.dict(os.environ, {'OPENROUTER_MODEL': 'synthetic', 'OPENROUTER_API_KEY': 'synthetic'})
    def test_lead_can_review_own_file_draft_without_case_wide_document_review(self):
        from apps.agents.upload_jobs import run_once
        from apps.documents.models import Review

        lead = self.admitted(mode='lead')
        finance = teams.create_team(self.admin, self.case.pk, 'finance-lead', 'Accounts')
        other = self.admitted('finance-lead', 'lead', finance)
        source = b'Synthetic confirmed meeting date.'
        self.client.force_login(lead.user)
        files = f'/cases/{self.case.pk}/files'
        with patch('adapters.case_uploads.put'):
            upload = self.checked(self.client.post('/api/v1' + files, {
                'file': SimpleUploadedFile('brief.txt', source, content_type='text/plain'),
            }), '/cases/{case_id}/files', 'post')
        job = self.checked(self.api(f"{files}/{upload['upload_id']}/drafts", {'role': 'A01'}),
                           '/cases/{case_id}/files/{upload_id}/drafts', 'post', status=202)
        self.assertEqual(job['upload_id'], upload['upload_id'])
        path = f"/cases/{self.case.pk}/file-drafts/{job['job_id']}"
        with patch('adapters.case_uploads.read', return_value=source), patch('adapters.openrouter.review',
                return_value={'summary': 'Synthetic meeting', 'quotes': ['1'], 'gaps': []}):
            self.assertTrue(run_once())
        listing = self.checked(self.api(files), '/cases/{case_id}/files')
        [item] = listing['jobs']
        self.assertEqual(item['job_id'], job['job_id'])
        draft = item['draft']
        self.assertEqual(draft['summary'], 'Synthetic meeting')
        review = {'summary': draft['summary'], 'draft': draft['pin'], 'gaps': draft['questions'], 'note': 'Read original'}
        self.client.force_login(other.user)
        self.assertEqual(self.client.get(upload['download_url']).status_code, 404)
        self.assertEqual(self.api(path).status_code, 404)
        self.assertEqual(self.api(path + '/review', review).status_code, 404)
        self.client.force_login(lead.user)
        reviewed = self.checked(self.api(path + '/review', review), '/cases/{case_id}/file-drafts/{job_id}/review', 'post')
        self.assertEqual(reviewed['status'], 'reviewed')
        self.assertTrue(Review.objects.filter(actor=lead.user, evidence_id=reviewed['reviewed_evidence_id'],
                                              evidence__kind='agent_review_note').exists())
        with self.assertRaises(PermissionDenied):
            require(lead.user, self.case, 'document.review')

    def update(self, row, operation):
        path = f'/role-work/{row.pk}'
        value = self.checked(self.api(path), '/role-work/{assignment_id}')
        return self.api(path+'/actions', {'operation':operation, 'expected':value['revision'], 'case_expected':value['case_revision'],
            'action_revision':value['action_revision'], 'reason':'Exact synthetic progress and outcome evidence'})

    def admission_in(self, actor, case, role, permissions):
        base = self.delegation_value.copy()
        base.update(create_cases=False, initial_actions=['case.read'], allowed_actions=sorted(permissions | {'case.read'}))
        delegation = intake.provision(self.root, actor, case.tenant, base, self.expiry, True, 'Synthetic delegated team desk')
        team = teams.create_team(actor, case.pk, role, 'Synthetic reviewers')
        name = 'scoped-reviewer-' + uuid4().hex[:10]
        _, token = staff.invite(actor,case.pk,name,'Synthetic reviewer',f'{name}@example.test',[],rev(case),
            role_scope={'role':role,'mode':'lead','team_id':team.pk}, expected_authority=delegation.pk)
        user = staff.accept(token,PASSWORD)
        return StaffMembership.objects.select_related('user').get(user=user)

    def decide(self, entry, verdict):
        path = f'/role-work/{entry.pk}'
        detail = self.checked(self.api(path), '/role-work/{assignment_id}')
        body = {'verdict':verdict,'note':'Reviewed exact synthetic native decision','expected':detail['revision'],
                'case_expected':detail['case_revision'],'token':detail['review']['token']}
        return self.checked(self.api(path+'/decision',body), '/role-work/{assignment_id}/decision', 'post')

    def assert_scoped_review_revocation(self, admin, row, decision_id):
        member = row.membership
        self.assertFalse(Grant.objects.filter(case_id=row.case_id, user_id=member.user_id, active=True).exists())

        def current(work_id):
            with connection.cursor() as cursor:
                cursor.execute('SELECT psl_staff_factory_review_current(%s, %s, %s, %s, %s)',
                               [row.case_id, member.user_id, row.factory_kind, decision_id, work_id])
                return cursor.fetchone()[0]

        self.assertTrue(current(row.work_id))
        self.assertFalse(current(-1))
        teams.revoke(admin, row.case_id, member.pk, 'Synthetic reviewer left after the completed decision')
        self.assertFalse(current(row.work_id))

    def add_nomination(self, actor, case, evidence, member, role):
        ref = register_reference(actor,case.pk,f'factory-review-scope:{member.pk}','schema:psl/role-assignment/v1',
                                 {'role':role,'user_id':member.user_id},evidence.pk)
        previous = active_component('D05.role_principal_assignments',case)
        return activate(actor,case,'D05.role_principal_assignments',[*previous.envelope['value'],ref.ref],evidence)

    def ask_assignment(self, member, agent='tola'):
        from apps.agents import assistant
        from apps.agents.assistant_presentation import open_conversation

        chat = open_conversation(member.user, agent, None, uuid4(), 'department')

        def ask(question, key=None):
            turn = assistant.reserve(member.user, chat.pk, key or uuid4(), question)
            self.assertEqual(turn.status, 'answered', question)
            self.assertEqual(turn.operation['tool'], 'briefing')
            return turn
        return ask

    def test_chat_pages_open_assignments_by_person_and_rechecks_old_team_cards(self):
        from apps.agents import chat_briefing

        member, peer = self.admitted(), self.admitted()
        lead = StaffMembership.objects.get(team=self.team, mode='lead', active=True)
        rows = [self.assign(member, f'Inspect draft number {n}') for n in range(4)]
        self.assign(peer, 'Check another handoff')
        ask = self.ask_assignment(member)
        first = ask('Show my assignments')
        self.assertIn('Inspect draft number 3', first.answer)
        self.assertNotIn('Inspect draft number 0', first.answer)
        self.assertNotIn('Check another handoff', first.answer)
        self.assertIn('Next assignments', first.operation['result']['suggestions'])
        more = ask('Next assignments')
        self.assertIn('Inspect draft number 0', more.answer)
        self.assertIn('Previous assignments', more.operation['result']['suggestions'])
        previous = ask('Previous assignments')
        self.assertIn('Inspect draft number 3', previous.answer)
        self.assertNotIn('Check another handoff', ask('Show team assignments').answer)
        team = self.ask_assignment(lead)('Show my team assignments')
        self.assertIn('Check another handoff', team.answer)
        self.assertIn('Inspect draft number 3', team.answer)
        page = ask("What's assigned to me?")
        self.assertTrue(chat_briefing.current(page.conversation, page.operation['state']))
        role_work.transfer(self.admin, self.case.pk, rows[-1].pk, peer.pk, 'Reassigned project review', rev(self.case))
        self.assertFalse(chat_briefing.current(page.conversation, page.operation['state']))
        self.assertIn('changed', ask('Next assignments').answer)
        self.assertNotIn('Inspect draft number 3', ask('List my open assignments').answer)

    def test_assignment_chat_requires_a_current_exact_preview_and_only_the_owner_can_act(self):
        member, peer = self.admitted(), self.admitted()
        lead = StaffMembership.objects.get(team=self.team, mode='lead', active=True)
        task = self.assign(member, 'Check the release notes')
        ask = self.ask_assignment(member)
        opened = f'Open assignment #{task.pk}'
        start = f'Start assignment #{task.pk}'
        confirm = f'Confirm start for assignment #{task.pk}'
        self.assertIn(opened, ask('What do I have left to do?').operation['result']['suggestions'])
        self.assertNotIn('Check the release notes', self.ask_assignment(peer)(opened).answer)
        oversight = self.ask_assignment(lead)(opened)
        self.assertIn('Check the release notes', oversight.answer)
        self.assertNotIn(start, oversight.operation['result']['suggestions'])
        self.assertNotIn('Check the release notes', self.ask_assignment(peer)(confirm).answer)
        self.assertIn('Review required', ask(confirm).operation['result']['title'])
        self.assertIn(start, ask(opened).operation['result']['suggestions'])
        self.assertIn('Note', ask(start).answer)
        self.assertIn(confirm, ask('Note: Read the approved release notes').operation['result']['suggestions'])
        self.assertIn('Nothing changed', ask('Cancel').answer)
        self.assertIn('Review required', ask(confirm).operation['result']['title'])
        self.assertEqual(role_work.entry_for(member.user, task.pk).action.current.status, 'open')
        ask(opened)
        ask(start)
        proposal = ask('Note I checked the approved release notes')
        command = chat_operations.review_command(proposal)
        key = uuid4()
        recorded = ask(command, key)
        self.assertEqual(recorded.operation['result']['status'], 'Recorded')
        self.assertEqual(ask(command, key).pk, recorded.pk)
        self.assertEqual(role_work.entry_for(member.user, task.pk).action.current.status, 'in_progress')
        ask(opened)
        ask(f'Complete assignment #{task.pk}')
        proposal = ask('Note Release notes verified against the signed source')
        role_work.transfer(self.admin, self.case.pk, task.pk, peer.pk, 'Changed reviewer', rev(self.case))
        denied = ask(chat_operations.review_command(proposal))
        self.assertNotIn('Recorded', denied.answer)
        task.action.refresh_from_db()
        self.assertNotEqual(task.action.current.status, 'completed')

    def test_chidi_action_note_stays_private_and_cannot_be_swapped_between_assignments(self):
        finance = self.admitted('finance-lead', 'lead', teams.create_team(self.admin, self.case.pk, 'finance-lead', 'Accounts'))
        first = self.assign(finance, 'Check customer references')
        second = self.assign(finance, 'Verify register access')
        ask = self.ask_assignment(finance, 'chidi')
        ask(f'Open assignment {first.pk}')
        ask(f'Complete assignment {first.pk}')
        note = 'Reconciled with QuickBooks and the November report'
        preview = ask('My note is ' + note)
        self.assertIn(note, preview.answer)
        command = chat_operations.review_command(preview)
        with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            ask(command.replace(f'#{first.pk}', f'#{second.pk}'))
        self.assertEqual(role_work.entry_for(finance.user, second.pk).action.current.status, 'open')
        ask(f'Open assignment {first.pk}')
        ask(f'Complete assignment {first.pk}')
        proposal = ask('Note ' + note)
        recorded = ask(chat_operations.review_command(proposal))
        self.assertEqual(recorded.operation['result']['status'], 'Recorded', recorded.answer)
        self.assertEqual(role_work.entry_for(finance.user, first.pk).action.current.status, 'completed')
        now = ask('Show my assignments')
        self.assertIn('Verify register access', now.answer)
        self.assertNotIn('Check customer references', now.answer)
        self.assertIn('Completed', {row['state'] for row in role_work.dashboard(finance.user, 1)['actions']})

    def test_01_pmo_member_peer_lead_transfer_and_native_action(self):
        first, second = self.admitted(), self.admitted()
        lead = StaffMembership.objects.get(team=self.team, mode='lead', active=True)
        finance = teams.create_team(self.admin, self.case.pk, 'finance-lead', 'Accounts')
        outsider = self.admitted('finance-lead', 'lead', finance)
        one, two = self.assign(first, 'Review planning milestones'), self.assign(second, 'Prepare risk follow-up')
        hidden = self.assign(outsider, 'Other team work')
        path = f'/role-work/{one.pk}'
        self.client.force_login(first.user)
        own = self.checked(self.api('/role-dashboard'), '/role-dashboard')
        self.assertEqual([row['id'] for row in own['actions']], [one.pk])
        item = self.checked(self.api(path), '/role-work/{assignment_id}')
        self.assertTrue(item['mine'])
        self.assertIn('start', item['operations'])
        self.assertEqual(self.api(f'/role-work/{two.pk}').status_code, 404)
        self.assertEqual(self.api(f'/projects/{self.other.pk}').status_code, 404)
        self.assertEqual(self.api(f'/projects/{self.case.pk}').status_code, 200)
        with self.assertRaises(PermissionDenied):
            require(first.user, self.case, 'action.work')
        with self.assertRaises(ValidationError):
            intake.change_access(self.admin, self.case.pk, first.user_id, 'case.read', True, 'Would widen workspace access')
        with self.assertRaises(DatabaseError), transaction.atomic():
            Grant.objects.create(user=first.user, case=self.case, action='case.read')
        self.checked(self.update(one, 'start'), '/role-work/{assignment_id}/actions', 'post')

        self.client.force_login(lead.user)
        dashboard = self.checked(self.api('/role-dashboard'), '/role-dashboard')
        self.assertTrue(dashboard['has_teams'])
        self.assertEqual({row['id'] for row in dashboard['actions']}, {one.pk,two.pk})
        self.assertCountEqual([item['title'] for item in dashboard['actions']],
                              [one.action.current.description, two.action.current.description])
        self.assertNotIn(hidden.action.current.description, str(dashboard))
        next_page = self.checked(self.api('/role-dashboard?page=2'), '/role-dashboard')
        self.assertEqual(next_page['page'], 2)
        self.assertEqual(next_page['actions'], [])
        supervised = self.checked(self.api(path), '/role-work/{assignment_id}')
        self.assertFalse(supervised['mine'])
        self.assertEqual(supervised['operations'], [])
        self.assertEqual(self.update(one, 'complete').status_code, 403)
        self.assertEqual(self.api(f'/role-work/{hidden.pk}').status_code, 404)
        role_work.transfer(self.admin, self.case.pk, one.pk, second.pk, 'Reviewed handover to peer', rev(self.case))
        self.client.force_login(first.user)
        self.assertEqual(self.api(path).status_code, 404)
        self.client.force_login(second.user)
        self.assertEqual(self.update(one, 'complete').json()['state'], 'completed')
        one.action.refresh_from_db()
        self.assertEqual(one.action.current.owner_id, second.user_id)
        self.assertEqual(one.action.current.status, 'completed')
        teams.revoke(self.admin, self.case.pk, lead.pk, 'End synthetic team oversight')
        self.client.force_login(lead.user)
        self.assertEqual(self.api(f'/role-work/{one.pk}').status_code, 404)
        self.assertEqual(connection.vendor, 'postgresql')

    def test_02_real_pmo_approval_preserves_source_and_current_authority(self):
        reviewer, unassigned = self.admitted(mode='lead'), self.admitted()
        owner = add_evidence(self.admin, self.case.pk, 'policy_decision', 'Synthetic approval configuration', 'synthetic:role-work')
        source = add_evidence(self.admin, self.case.pk, 'completion', 'Synthetic report source', 'synthetic:role-work')
        ref = register_reference(self.admin, self.case.pk, 'team-approval-nomination', 'schema:psl/role-assignment/v1',
                                 {'role':'PMO Lead', 'user_id':reviewer.user_id}, owner.pk)
        cfg = activate(self.admin, self.case, 'D05.role_principal_assignments', [ref.ref], owner)
        template = controlled.register_template(self.admin, self.case.pk, 'Synthetic status report', DEFINITION, owner.pk, rev(self.case))
        from tests.document_helpers import artifact

        artifact(self.admin, self.case, 'D11.template_storage_retention_rules', 'schema:psl/document-storage/v1',
                 {'template_ids':[template.pk], 'repository':'internal-versioned','retention_days':30}, owner)
        version = drafted(self.admin, self.case, template, source)
        task = controlled.request_review(self.admin, self.case.pk, version.pk, rev(self.case))
        entry = role_work.assign_review(self.admin, self.case.pk, reviewer.pk, task.pk, rev(self.case))
        held = role_work.assign_review(self.admin, self.case.pk, unassigned.pk, task.pk, rev(self.case))
        self.client.force_login(unassigned.user)
        self.assertEqual(self.api('/role-dashboard').json()['decisions'], [])
        self.assertIsNone(self.api(f'/role-work/{held.pk}').json()['review'])
        self.assertEqual(self.api(f'/role-work/{entry.pk}').status_code, 404)

        self.client.force_login(reviewer.user)
        [decision] = self.checked(self.api('/role-dashboard'), '/role-dashboard')['decisions']
        self.assertEqual(decision['id'], entry.pk)
        self.assertEqual(decision['url'], '/my-work')
        self.assertTrue(decision['mine'])
        view = self.checked(self.api(f'/role-work/{entry.pk}'), '/role-work/{assignment_id}')
        self.assertEqual(view['review']['verdicts'], ['approve'])
        self.assertNotIn('PRIVATE TRACE', str(view))
        body = {'expected':view['revision'], 'case_expected':view['case_revision'], 'token':view['review']['token'],
                'verdict':'approve', 'note':'Independent review of the exact synthetic report'}
        url = f'/role-work/{entry.pk}/decision'
        self.assertEqual(self.api(url, {**body,'token':'0'*64}).status_code, 409)
        result = self.checked(self.api(url, body), '/role-work/{assignment_id}/decision', 'post')
        task.refresh_from_db()
        self.assertEqual(task.status, 'completed')
        self.assertEqual(StaffReviewUse.objects.get(review_id=result['review_id']).assignment_id, entry.pk)
        self.assertEqual(controlled.validate_review(self.case, version).pk, result['review_id'])
        self.assertEqual(self.api(url, body).status_code, 409)
        transition(self.admin, cfg.pk, 'revoked')
        with self.assertRaises((ValidationError, PermissionDenied)):
            controlled.validate_review(self.case, version)

    def test_03_all_six_roles_open_my_work_after_reviewed_invites(self):
        for role in teams.FOCUS:
            with self.subTest(role=role):
                standalone = role in ('ceo','cto')
                team = None if standalone else teams.create_team(self.admin, self.case.pk, role, f'Sample {role} team')
                mode = 'standalone' if standalone else 'member'
                row, token = self.invitation(role, mode, team)
                invite = Client()
                self.join(invite, token, role, mode, team)
                member = StaffMembership.objects.select_related('user').get(invitation=row)
                self.assertEqual(member.role, role)
                self.assign(member, f'Own sample {role} assignment')
                self.sign_in(invite, row.username)
                value = self.checked(self.api('/role-dashboard', client=invite), '/role-dashboard')
                self.assertEqual(value['positions'][0]['role'], role)
                self.assertEqual([item['title'] for item in value['actions']], [f'Own sample {role} assignment'])
                self.assertEqual(value['decisions'], [])
                self.assertFalse(Grant.objects.filter(user=member.user, case=self.case, active=True).exists())
                self.assertEqual(value['positions'][0]['name'], teams.scope_label(role, mode))
                self.assertIsNone(value['positions'][0]['manage_url'])
                # Administration members have only the assigned task. Other roles can see the
                # project, but a role alone cannot grant administrator privileges.
                team_list = self.api(f'/setup/{self.case.pk}/teams', client=invite)
                self.assertEqual(team_list.status_code, 404 if role == 'admin' else 403)
                with self.assertRaises(ValidationError):
                    staff.accept(token, PASSWORD)

    def test_04_admin_invitation_pins_role_and_current_delegation(self):
        self.client.force_login(self.admin)
        url, pins = self.invitation_options()
        self.assertEqual(pins['authority_id'], self.delegation.pk)
        self.assertIsNone(pins['membership_id'])
        posts = {**pins, 'username': 'synthetic-invited-lead', 'name': 'Synthetic lead',
                 'email': 'synthetic-invited-lead@example.test', 'role': 'pmo-lead', 'mode': 'lead',
                 'team_id': self.team.pk, 'preceding_id': None}
        pending = self.checked(self.api(url, posts), '/setup/{case_id}/invitations', 'post', status=201)
        self.assertEqual(pending['invitation']['role'], 'pmo-lead')
        self.assertTrue(pending['join_url'].startswith('/staff/join#'))
        token = pending['join_url'].split('#')[1]
        self.assertEqual(staff.pending(token).role_scope['team_id'], self.team.pk)
        intake.provision(self.root, self.admin, self.case.tenant, self.delegation_value, self.expiry,
                         True, 'Superseded synthetic invitation authority')
        with self.assertRaises(ValidationError):
            staff.accept(token, PASSWORD)
        stale = self.api(url, {**posts, 'revision': rev(self.case), 'username': 'synthetic-stale-invite'})
        self.assertEqual(stale.status_code, 409)
        self.assertFalse(StaffInvitation.objects.filter(username='synthetic-stale-invite').exists())

    def test_05_bad_scope_and_cross_project_assignment_are_rejected(self):
        other = teams.create_team(self.admin, self.other.pk, 'pmo-lead', 'Outside team')
        lead = self.admitted(mode='lead')
        for args in [('ceo','lead',self.team),('hr','standalone',None),('pmo-lead','member',other),('hr','member',self.team)]:
            with self.subTest(args=args), self.assertRaises((PermissionDenied,ValidationError)):
                role,mode,team = args
                staff.invite_person(lead.user if mode=='member' else self.admin,self.case.pk,'invalid-role',
                    'Invalid role','invalid@example.test',rev(self.case),role=role,mode=mode,team_id=team.pk if team else None)
        member = self.admitted()
        with self.assertRaises(StaffMembership.DoesNotExist):
            role_work.assign_action(self.admin, self.other.pk, member.pk, reference='FOREIGN', description='A foreign project',
                                    reason='Rejected scope change', expected=rev(self.other))
        self.assertFalse(StaffAssignment.objects.filter(membership=member).exists())

    def test_06_finance_native_schedule_decision_and_current_output(self):
        from apps.finance import schedules
        from apps.policy.schedule_validators import AUTH
        from tests.schedule_helpers import fixture, inventory, policy

        f = fixture(username='scoped-schedule-preparer')
        actor, case, proof = f['actor'], f['case'], f['e']['policy_decision']
        member = self.admission_in(actor,case,'finance-lead',role_native_decisions.SCHEDULE_ACTIONS)
        nomination = register_reference(actor,case.pk,'scoped-finance-reviewer','schema:psl/role-assignment/v1',
                                        {'role':'Finance','user_id':member.user_id},proof.pk)
        old = active_component('D05.role_principal_assignments',case)
        activate(actor,case,'D05.role_principal_assignments',[*old.envelope['value'],nomination.ref],proof)
        cfg = policy(f,AUTH,{'independent_reviewer':True,'assignments':[{'user_id':member.user_id,'role':'Finance','purposes':['inventory']}]})
        work = inventory(f, reference='scoped-inventory')
        assignment = role_native_decisions.assign(actor,case.pk,member.pk,'schedule',work.pk,rev(case))
        self.client.force_login(member.user)
        self.assertEqual([item['id'] for item in self.api('/role-dashboard').json()['decisions']],[assignment.pk])
        result = self.decide(assignment,'approve')
        self.assertEqual(schedules.approved(work).pk,result['review_id'])
        self.assertEqual(self.api('/role-dashboard').json()['decisions'],[])
        self.assertFalse(Grant.objects.filter(user=member.user,case=case).exists())
        transition(actor,cfg.pk,'revoked')
        with self.assertRaises((PermissionDenied,ValidationError)):
            schedules.approved(work)

    def test_07_hr_native_correction_uses_exact_export_metadata(self):
        from apps.finance import hrfinance
        from apps.policy.hrfinance_validators import AUTHORITY, DISCLOSURE
        from tests.hrfinance_helpers import capture, fixture, policy

        f = fixture(configure=False)
        hr, case, finance, evidence = f['hr'], f['case'], f['finance'], f['e']
        member = self.admission_in(hr,case,'hr',role_native_decisions.HR_ACTIONS)
        nomination = register_reference(hr,case.pk,'scoped-hr-reviewer','schema:psl/role-assignment/v1',
                                        {'role':'HR','user_id':member.user_id},evidence['owner'].pk)
        old = active_component('D05.role_principal_assignments',case)
        activate(hr,case,'D05.role_principal_assignments',[*old.envelope['value'],nomination.ref],evidence['owner'])
        f['config']['authority']['assignments'][1]['user_id'] = member.user_id
        policy(hr,case,AUTHORITY,f['config']['authority'],evidence['owner'])
        policy(hr,case,DISCLOSURE,f['config']['disclosure'],evidence['owner'])
        f['contract'] = hrfinance.contract(finance,case.pk,f['need'].pk,'scope-setup',evidence['hr_contract_source'].pk,rev(case))
        hrfinance.decide(hr,case.pk,f['contract'].pk,'approve','scope-approval',evidence['hr_disclosure_decision'].pk,rev(case))
        snapshot = capture(f)
        correction = hrfinance.correction(finance,case.pk,snapshot.pk,'scope-correction',evidence['hr_correction_request'].pk,rev(case))
        successor = capture(f,key='scope-successor',source_version='scope-v2')
        with self.assertRaises(Http404):
            role_native_decisions.assign(hr,case.pk,member.pk,'hr',correction.pk,rev(case),snapshot.pk)
        assignment = role_native_decisions.assign(hr,case.pk,member.pk,'hr',correction.pk,rev(case),successor.pk)
        self.client.force_login(member.user)
        value = self.checked(self.api(f'/role-work/{assignment.pk}'), '/role-work/{assignment_id}')
        self.assertNotIn('employee_id', str(value))
        decision = self.decide(assignment,'approve')
        response = hrfinance.correction_disposition(correction).get(pk=decision['review_id'])
        self.assertEqual(response.snapshot_id, successor.pk)
        self.assertTrue(response.payload['new_finance_receipt_required'])
        self.assertFalse(response.payload['source_write'])
        self.assertEqual(self.api('/role-dashboard').json()['decisions'],[])
        with self.assertRaises(PermissionDenied):
            hrfinance.read_snapshot(member.user, successor)

    def test_08_reviewed_move_carries_actions_and_limits_reads_to_assigned_projects(self):
        from apps.pmo.meetings import create_action

        person = get_user_model().objects.create_user('existing-synthetic-pmo')
        accesses = ('case.read','action.own','action.work','report.read')
        for action in accesses:
            intake.change_access(self.admin,self.case.pk,person.pk,action,True,'Synthetic original project access')
        intake.change_access(self.admin,self.other.pk,person.pk,'case.read',True,'Independent project access')
        proof = add_evidence(self.admin,self.case.pk,'project_note','Synthetic action ownership proof','synthetic:role-move')
        item = create_action(self.admin,self.case.pk,'CURRENT-PMO-ACTION','Carry my PMO work',person.pk,None,
                             proof.pk,'Original action commitment',rev(self.case))
        query = {'role':'pmo-lead','mode':'member','team_id':self.team.pk}
        url = f'/setup/{self.case.pk}/people/{person.pk}/team-scope'
        self.client.force_login(self.admin)
        preview = self.checked(self.api(url+'?role=pmo-lead&mode=member&team_id='+str(self.team.pk)),
                               '/setup/{case_id}/people/{person_id}/team-scope')
        self.assertCountEqual(preview['removed'],accesses)
        [carried] = preview['carried_actions']
        self.assertEqual((carried['id'], carried['title']), (item.pk, 'Carry my PMO work'))
        self.assertEqual(preview['django_url'], f'/setup/staff/{person.pk}')
        pin = {'fingerprint':preview['fingerprint'],'operation':str(uuid4()),'reason':'Reviewed synthetic team transition','confirmed':True}
        intake.change_access(self.admin,self.case.pk,person.pk,'report.read',True,'Changed the current access record')
        self.assertEqual(self.api(url,{**query,**pin}).status_code,409)
        preview = self.api(url+'?role=pmo-lead&mode=member&team_id='+str(self.team.pk)).json()
        body = {**query,**pin,'fingerprint':preview['fingerprint']}
        moved = self.checked(self.api(url,body),'/setup/{case_id}/people/{person_id}/team-scope','post')
        self.assertEqual(self.api(url,body).json(),moved)
        self.assertEqual(self.api(url,{**body,'reason':'Different request'}).status_code,409)
        assignment = StaffAssignment.objects.get(membership_id=moved['membership_id'],action=item)
        self.assertFalse(Grant.objects.filter(case=self.case,user=person,active=True).exists())
        self.assertEqual(item.current.owner_id,person.pk)
        with self.assertRaises(PermissionDenied):
            require(person,self.other,'case.read')
        self.client.force_login(person)
        self.assertEqual(self.api(f'/projects/{self.case.pk}').status_code,200)
        self.assertEqual(self.api(f'/projects/{self.other.pk}').status_code,404)
        self.assertEqual(self.update(assignment,'complete').json()['state'],'completed')

    def test_09_move_holds_while_an_existing_decision_is_claimed(self):
        from apps.workflows.models import HumanTask

        person = get_user_model().objects.create_user('existing-synthetic-reviewer')
        intake.change_access(self.admin,self.case.pk,person.pk,'case.read',True,'Original reviewer access')
        HumanTask.objects.create(case=self.case,kind='factory_review',factory_key='synthetic-move-held-decision',
                                 created_by=self.admin,claimed_by=person)
        query = (self.admin,self.case,person.pk,'pmo-lead','member',self.team.pk)
        preview = scope_moves.prepare(*query)
        self.assertIn('Release this person’s open decision claims first.',preview['holds'])
        with self.assertRaises(ValidationError):
            scope_moves.apply(self.admin,self.case.pk,*query[2:],preview['fingerprint'],uuid4(),'Reviewed scope move')
        require(person,self.case,'case.read')
        self.assertFalse(StaffMembership.objects.filter(user=person).exists())

    def test_10_scoped_invoice_decision_reaches_native_review_without_issuing(self):
        from apps.finance import invoices
        from apps.finance.models import InvoiceIssue, InvoiceJob
        from apps.workflows import factory
        from tests.factory_helpers import fixture
        from tests.obligation_helpers import factory_identified

        f = fixture(username='scope-invoice-preparer')
        a,case,work = f['actor'],f['case'],f['work']
        member = self.admission_in(a,case,'finance-lead',role_factory_decisions.permissions(work,'invoice'))
        self.add_nomination(a,case,f['evidence']['policy_decision'],member,'Finance')
        factory.run_until_wait(work.pk)
        work = factory_identified(f)
        self.client.force_login(a)
        native = self.checked(self.api('/role-dashboard'),'/role-dashboard')
        self.assertTrue(any(item['work_id']==work.pk for item in native['workspace_decisions']))
        result = self.checked(self.api(f'/setup/{case.pk}/team-decisions',{'membership_id':member.pk,
            'work_id':work.pk,'kind':'invoice','expected':rev(case)}),'/setup/{case_id}/team-decisions','post')
        row = StaffAssignment.objects.get(pk=result['assignment_id'],work=work)
        current = factory.manage(a,work.pk,work.revision,'resume')
        factory.run_until_wait(current.pk)
        self.client.force_login(member.user)
        self.assertEqual(self.api(f'/work/{work.pk}').status_code,200)
        from apps.agents import assistant
        from apps.agents.assistant_presentation import open_conversation
        chat = open_conversation(member.user, 'chidi', case, uuid4())
        facts, _ = assistant.tool_context(chat, question=work.invoice.reference)
        invoice = next(item for item in facts if item.get('record', {}).get('field') == 'invoice')
        self.assertIn(f'{work.invoice.currency} {work.invoice.amount}', invoice['fact'])
        self.assertIn('Paid: unknown', invoice['fact'])
        self.assertEqual(invoice['url'], f'/finance/invoices/{case.pk}/{work.invoice_id}')
        record = self.checked(self.api(f'/projects/{case.pk}/billing-invoices/{work.invoice_id}'),
                              '/projects/{case_id}/billing-invoices/{invoice_id}')
        self.assertEqual(record['reference'], work.invoice.reference)
        self.assertIsNone(record['issue_id'])
        self.assertIsNone(record['issued_at'])
        result = self.decide(row,'approve')
        self.assertEqual(invoices.reviewed(work.invoice).pk,result['review_id'])
        self.assertFalse(InvoiceJob.objects.filter(invoice=work.invoice).exists())
        self.assertFalse(InvoiceIssue.objects.filter(invoice=work.invoice).exists())
        self.assertFalse(Grant.objects.filter(user_id=member.user_id,case=case,active=True).exists())
        teams.revoke(a,case.pk,member.pk,'Synthetic reviewer left the role')
        with self.assertRaises((ValidationError,PermissionDenied)):
            invoices.reviewed(work.invoice)

    def test_11_scoped_planning_approval_reaches_current_native_gate(self):
        from django.db import connection

        from apps.pmo import delivery
        from tests.test_factory_delivery import setup

        f = setup()
        for kind in delivery.PLANNING:
            f.source(kind,{'requires_ui':False,'client_signoff_required':False} if kind=='ui_applicability' else {})
        member = self.admission_in(f.actor,f.case,'pmo-lead',role_factory_decisions.permissions(f.work,'planning'))
        self.add_nomination(f.actor,f.case,f.e['policy_decision'],member,'PMO Lead')
        row = role_factory_decisions.assign(f.actor,f.case.pk,member.pk,f.work.pk,'planning',f.d.pk,f.e['plan'].pk,rev(f.case))
        self.client.force_login(member.user)
        result = self.decide(row,'approve')
        self.assertEqual(delivery.approved_plan(f.d).pk,result['review_id'])
        with connection.cursor() as cursor:
            cursor.execute('SELECT psl_progress_plan(%s)',[result['review_id']])
            self.assertTrue(cursor.fetchone()[0])
        self.assertFalse(Grant.objects.filter(user_id=member.user_id,case=f.case,active=True).exists())
        teams.revoke(f.actor,f.case.pk,member.pk,'Synthetic Planning reviewer left')
        with self.assertRaises(PermissionDenied):
            delivery.approved_plan(f.d)
        with connection.cursor() as cursor:
            cursor.execute('SELECT psl_progress_plan(%s)',[result['review_id']])
            self.assertFalse(cursor.fetchone()[0])

    def test_12_scoped_accounting_subject_review_uses_native_routing(self):
        from django.db import connection

        from apps.finance import analysis
        from apps.workflows import factory
        from apps.workflows.models import HumanTask
        from tests.factory_accounting_helpers import configured
        from tests.finance_analysis_helpers import fixture, METRICS

        a,case,proof,_,_,source,template,_ = fixture(username='scoped-accounting-preparer',recipient_username='scoped-accounting-recipient')
        work = configured(a,case,proof,source,template,METRICS)['work']
        member = self.admission_in(a,case,'finance-lead',role_factory_decisions.permissions(work,'accounting'))
        self.add_nomination(a,case,proof['policy_decision'],member,'Finance')
        factory.run_until_wait(work.pk)
        task = HumanTask.objects.filter(case=case,kind='factory_accounting_review',status='open').order_by('pk').first()
        self.assertIsNotNone(task)
        packet = task.context['packet']
        row = role_factory_decisions.assign(a,case.pk,member.pk,work.pk,'accounting',task.pk,None,rev(case))
        work.refresh_from_db()
        factory.manage(a,work.pk,work.revision,'resume')
        factory.run_until_wait(work.pk)
        self.client.force_login(member.user)
        result = self.decide(row,'approve')
        approved = analysis.current_review(case,packet['purpose'],**{packet['subject']+'_id':packet['target']})
        self.assertEqual(approved['id'],result['review_id'])
        self.assertTrue(approved['valid'])
        with connection.cursor() as cursor:
            cursor.execute('SELECT psl_schedules_finance_review_current(%s)',[result['review_id']])
            self.assertTrue(cursor.fetchone()[0])

    def test_13_scoped_head_closure_decision_allows_native_finalisation(self):
        from apps.pmo.models import DeliveryRecord
        from apps.workflows import factory, factory_closure
        from tests.signature_helpers import reaffirm_for
        from tests.test_delivery import DeliveryFixture
        from tests.test_factory_closure import setup

        f = DeliveryFixture()
        f.setup_delivery()
        member = self.admission_in(f.actor,f.case,'pmo-lead',{'case.read','delivery.read','factory.read','delivery.closure_decide'})
        self.add_nomination(f.actor,f.case,f.e['policy_decision'],member,'Head of PMO')
        reaffirm_for(f.actor,f.case)
        f.closure_selected = f.closing()
        f = setup(base=f)
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        version = factory_closure.document(f.work)
        row = role_factory_decisions.assign(f.actor,f.case.pk,member.pk,f.work.pk,'closure',version.pk,f.e['requirements'].pk,rev(f.case))
        self.client.force_login(member.user)
        result = self.decide(row,'approve')
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').exists())
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        self.assertEqual(factory_closure.verify(f.work)['decision'],result['review_id'])
        self.assert_scoped_review_revocation(f.actor, row, result['review_id'])

    def test_14_scoped_go_live_document_review_keeps_signoff_separate(self):
        from apps.documents.controlled import validate_review
        from apps.documents.models import PublicationReceipt
        from apps.pmo.models import DeliveryRecord
        from apps.workflows import factory, factory_go_live
        from tests.signature_helpers import reaffirm_for
        from tests.test_delivery import DeliveryFixture
        from tests.test_factory_go_live import setup

        f = DeliveryFixture()
        f.setup_delivery()
        member = self.admission_in(f.actor,f.case,'pmo-lead',{'case.read','delivery.read','factory.read',
                                                            'document.read','document.review_controlled'})
        self.add_nomination(f.actor,f.case,f.e['policy_decision'],member,'PMO Lead')
        reaffirm_for(f.actor,f.case)
        f.release()
        f = setup(base=f)
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        version = factory_go_live.document(f.work)
        row = role_factory_decisions.assign(f.actor,f.case.pk,member.pk,f.work.pk,'document',version.pk,None,rev(f.case))
        self.client.force_login(member.user)
        result = self.decide(row,'approve')
        self.assertEqual(validate_review(f.case,version).pk,result['review_id'])
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        receipt = PublicationReceipt.objects.get(publication__version=version)
        self.assertEqual(receipt.publication.review_id,result['review_id'])
        self.assertEqual(receipt.publication.actor_id,f.publisher.pk)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='go_live').exists())

    def test_15_scoped_client_escalation_requires_a_separate_communication_review(self):
        from apps.documents.models import Publication
        from apps.pmo import escalations
        from apps.workflows import factory_escalation
        from tests.test_factory_escalation import FactoryEscalationTests

        f = FactoryEscalationTests()
        f.setUp()
        member = self.admission_in(f.a,f.c,'pmo-lead',{'case.read','issue.read','factory.read','issue.escalation_decide'})
        self.add_nomination(f.a,f.c,f.owner,member,'Head of PMO')
        work = f.start()
        f.advance()
        row = role_factory_decisions.assign(f.a,f.c.pk,member.pk,work.pk,'escalation',f.r.pk,None,rev(f.c))
        self.client.force_login(member.user)
        packet = self.api(f'/role-work/{row.pk}').json()['review']
        self.assertEqual(packet['role'], 'Head of PMO')
        facts = {part['heading']: part['text'] for part in packet['sections']}
        self.assertEqual(facts['Reason'], f.r.note)
        self.assertIn('sends nothing', facts['Decision scope'])
        result = self.decide(row,'approve')
        self.assertEqual(escalations.approved_request(f.c,f.r).pk,result['review_id'])
        f.advance()
        self.assertIsNotNone(factory_escalation.document(f.w),f.w.finding)
        self.assertFalse(Publication.objects.filter(factory_work=f.w).exists())
        f.review()
        self.assertEqual(f.finish()['decision'],result['review_id'])
        self.assert_scoped_review_revocation(f.a, row, result['review_id'])

    def test_16_my_work_links_only_current_specialist_desks_in_that_workspace(self):
        reviewer = get_user_model().objects.create_user(username='synthetic-specialist-desk-reviewer')
        Grant.objects.bulk_create([
            Grant(user=reviewer,case=self.case,action=action)
            for action in ('case.read','payment.read','finance.read','delivery.read','payment.exception.decide','rfp.read')
        ] + [
            Grant(user=reviewer,case=self.other,action=action)
            for action in ('case.read','rfp.review','finance.forecast.review')
        ])
        self.client.force_login(reviewer)
        url = f'/projects/{self.case.pk}/money'
        response = self.checked(self.api('/role-dashboard'),'/role-dashboard')
        self.assertEqual([desk['url'] for desk in response['approval_desks']],[url])
        [desk] = response['approval_desks']
        self.assertEqual(desk['api_url'], f'/api/v1/projects/{self.case.pk}/payment-controls')
        self.assertEqual(self.client.get(desk['api_url']).status_code, 200)
        self.assertEqual(self.api(f'/projects/{self.other.pk}/payment-controls').status_code, 403)
        Grant.objects.filter(user=reviewer,case=self.case,action='payment.exception.decide').update(active=False)
        self.assertEqual(self.checked(self.api('/role-dashboard'),'/role-dashboard')['approval_desks'],[])

    def test_17_scoped_weekly_report_review_uses_outward_projection_only(self):
        from apps.documents.models import PublicationReceipt
        from apps.workflows import factory_reporting
        from tests.test_factory_reporting import FactoryReportingTests

        f = FactoryReportingTests()
        f.setUp()
        member = self.admission_in(f.actor,f.case,'pmo-lead',{'case.read','report.read','factory.read',
                                                            'document.read','document.review_controlled'})
        self.add_nomination(f.actor,f.case,f.owner,member,'PMO Lead')
        work = f.start_work()
        f.advance()
        version = factory_reporting.document(f.work)
        self.assertIsNotNone(version,f.work.finding)
        row = role_factory_decisions.assign(f.actor,f.case.pk,member.pk,work.pk,'document',version.pk,None,rev(f.case))
        self.client.force_login(member.user)
        packet = self.checked(self.api(f'/role-work/{row.pk}'), '/role-work/{assignment_id}')
        self.assertIn(f.narrative['status'], str(packet['review']['sections']))
        self.assertNotIn('PRIVATE DIAGNOSIS', str(packet))
        self.assertEqual(packet['review']['sections'][-1]['heading'], 'Source checks for approval')
        self.assertIn('Read the report against the project records', packet['review']['sections'][-1]['text'])
        self.assertNotIn('source_check', packet['review'])
        wrong = self.api(f'/role-work/{row.pk}/decision', {
            'expected': packet['revision'], 'case_expected': packet['case_revision'],
            'token': '0' * 64, 'note': 'Review from a different source reading', 'verdict': 'approve'})
        self.assertIn(wrong.status_code, (409, 422))
        self.assertFalse(StaffReviewUse.objects.filter(assignment=row).exists())
        self.assertEqual(self.api(f'/work/{work.pk}').status_code,200)
        require(member.user,f.case,'meeting.read')
        with self.assertRaises(PermissionDenied):
            require(member.user,f.case,'finance.billing.prepare')
        ask = self.ask_assignment(member)
        preview = ask(f'Open assignment #{row.pk}')
        self.assertIn('Source checks for approval', preview.answer)
        self.assertNotIn('PRIVATE DIAGNOSIS', preview.answer)
        self.assertNotIn(packet['review']['token'], preview.answer)
        ask(f'Approve assignment #{row.pk}')
        confirm = f'Confirm approval for assignment #{row.pk}'
        checked = ask('Note I compared the client wording with this week’s project records')
        self.assertIn(confirm, checked.operation['result']['suggestions'])
        self.assertFalse(StaffReviewUse.objects.filter(assignment=row).exists())
        receipt_turn = ask(chat_operations.review_command(checked))
        self.assertEqual(receipt_turn.operation['result']['status'], 'Recorded', receipt_turn.answer)
        result = {'review_id': StaffReviewUse.objects.get(assignment=row).review_id}
        f.advance()
        receipt = PublicationReceipt.objects.get(publication__version=version)
        self.assertEqual(receipt.publication.review_id,result['review_id'])
        self.assertEqual(factory_reporting.verify(f.work)['receipt_ids'],[receipt.pk])
        self.assertTrue(f.case.audit.filter(action='report.weekly_checks_not_run', actor=member.user,
                                             data__review=result['review_id']).exists())
        self.assert_scoped_review_revocation(f.actor, row, result['review_id'])

    def test_18_pmo_finance_and_hr_leads_invite_only_their_team_members(self):
        for role, label in (('pmo-lead','PMO'),('finance-lead','Finance'),('hr','HR')):
            team = teams.create_team(self.admin,self.case.pk,role,label)
            lead = self.admitted(role,'lead',team)
            self.client.force_login(lead.user)
            dashboard = self.checked(self.api('/role-dashboard'), '/role-dashboard')
            self.assertEqual(dashboard['positions'][0]['invite_url'], '/setup/your-team')
            url, pins = self.invitation_options(team)
            self.assertEqual(pins['membership_id'], lead.pk)
            other_team = self.peer_team if role == 'pmo-lead' else self.team
            self.assertEqual(self.api(f'{url}?team_id={other_team.pk}').status_code, 404)
            self.assertEqual(self.api(url).status_code, 403)
            post = {**pins, 'username': f'synthetic-managed-{role}', 'name': label + ' Test Member',
                    'email': f'{role}-member@example.test', 'role': role, 'mode': 'member',
                    'team_id': team.pk, 'preceding_id': None}
            self.assertEqual(self.api(url, {**post, 'role': 'ceo'}).status_code, 403)
            self.assertFalse(StaffInvitation.objects.filter(username=post['username']).exists())
            with self.assertRaises(PermissionDenied):
                staff.invite_person(lead.user,self.case.pk,post['username'],post['name'],post['email'],rev(self.case),
                                    role='finance-lead' if role!='finance-lead' else 'hr',mode='member',team_id=team.pk)
            response = self.checked(self.api(url, post), '/setup/{case_id}/invitations', 'post', status=201)
            token = response['join_url'].split('#')[1]
            self.join(Client(), token, role, 'member', team)
            member = StaffMembership.objects.get(user__username=post['username'])
            self.assertEqual((member.role,member.mode,member.team_id),(role,'member',team.pk))
            self.assertEqual(member.invitation.inviting_membership_id,lead.pk)
            self.assertFalse(Grant.objects.filter(user=member.user,case=self.case).exists())
            self.client.force_login(member.user)
            self.assertEqual(self.api(f'{url}?team_id={team.pk}').status_code, 404)
            self.client.force_login(self.admin)
            roster = self.checked(self.api('/staff?q=' + post['username']), '/staff')
            self.assertIn(post['name'], [person['name'] for person in roster['people']])
            details = self.checked(self.api(f'/staff/{member.user_id}'), '/staff/{person_id}')
            self.assertIn(team.name, details['workspaces'][0]['access'])

    def test_api_team_invitation_renewal_admits_only_the_reviewed_role_and_team(self):
        lead = self.admitted(mode='lead')
        self.client.force_login(lead.user)
        path = f'/api/v1/setup/{self.case.pk}/invitations'
        opening = self.client.get(path, {'team_id': self.team.pk})
        self.assertEqual(opening.status_code, 200, opening.content)
        base = {key: opening.json()[key] for key in ('authority_id', 'membership_id', 'revision')}
        values = {**base, 'username': 'synthetic-api-invite', 'name': 'Synthetic API invite',
                  'email': 'test-member@example.invalid', 'role': lead.role, 'mode': 'member',
                  'team_id': self.team.pk, 'preceding_id': None}
        def invite(body):
            return self.client.post(path, body, content_type='application/json')

        self.assertEqual(invite({**values, 'role': 'finance-lead'}).status_code, 403)
        initial = invite(values)
        self.assertEqual(initial.status_code, 201, initial.content)
        older = initial.json()
        fresh = invite({**values, 'revision': rev(self.case), 'preceding_id': older['invitation']['id']})
        self.assertEqual(fresh.status_code, 201, fresh.content)
        recipient = Client()
        preview = '/api/v1/accounts/invitations/preview'
        first = older['join_url'].split('#')[1]
        latest = fresh.json()['join_url'].split('#')[1]
        self.assertEqual(recipient.post(preview, {'token': first}, content_type='application/json').status_code, 422)
        review = recipient.post(preview, {'token': latest}, content_type='application/json')
        self.assertEqual(review.status_code, 200, review.content)
        self.assertIn(self.team.name, review.json()['workspaces'][0]['access'])
        accepted = recipient.post('/api/v1/accounts/invitations/accept', {'token': latest, 'password': PASSWORD,
                                   'confirm': PASSWORD}, content_type='application/json')
        self.assertEqual(accepted.status_code, 201, accepted.content)
        admitted = StaffMembership.objects.get(user__username=values['username'])
        self.assertEqual((admitted.role, admitted.mode, admitted.team_id), (lead.role, 'member', self.team.pk))
        self.assertEqual(admitted.invitation.inviting_membership_id, lead.pk)

    def test_19_unscoped_links_and_revoked_lead_links_cannot_create_accounts(self):
        _,old_token = staff.invite(self.admin,self.case.pk,'earlier-pending','Earlier colleague',
                                    'legacy@example.test',['case.read'],rev(self.case))
        lead = self.admitted(mode='lead')
        pending,token = staff.invite_person(lead.user,self.case.pk,'pending-member','Pending colleague','pending@example.test',
                                           rev(self.case),role='pmo-lead',mode='member',team_id=self.team.pk)
        teams.revoke(self.admin,self.case.pk,lead.pk,'Synthetic lead handover')
        for code in (old_token, token):
            preview = self.api('/accounts/invitations/preview', {'token': code})
            self.assertEqual(preview.status_code, 422)
            self.assertEqual(preview.json()['code'], 'invitation_unavailable')
            response = self.api('/accounts/invitations/accept', {
                'token': code, 'password': PASSWORD, 'confirm': PASSWORD,
            })
            self.assertEqual(response.status_code, 422)
            self.assertNotIn('next_url', response.json())
        self.assertFalse(get_user_model().objects.filter(username__in=['earlier-pending','pending-member']).exists())
        with self.assertRaises(PermissionDenied):
            staff.invite_person(self.admin,self.case.pk,'blocked-admin','Blocked Admin','blocked@example.test',
                rev(self.case),role='pmo-lead',mode='member',team_id=self.team.pk)
        with self.assertRaises(DatabaseError), transaction.atomic():
            StaffInvitation.objects.create(case=self.case,username='unreviewed-role',name='Unreviewed role',
                email='unreviewed@example.test',actions=[],role_scope=teams.scope_pin(self.case,'pmo-lead','member',self.team.pk),
                number=1,token_hash=uuid4().hex*2,expires_at=timezone.now()+timedelta(minutes=15),
                actor=lead.user,authority=self.delegation,inviting_membership=lead)
        next_lead = self.admitted(mode='lead')
        self.client.force_login(next_lead.user)
        path, pins = self.invitation_options(self.team)
        self.assertEqual(pins['membership_id'], next_lead.pk)
        response = self.checked(self.api(path, {
            **pins, 'username': pending.username, 'name': pending.name, 'email': pending.email,
            'role': next_lead.role, 'mode': 'member', 'team_id': self.team.pk, 'preceding_id': pending.pk,
        }), '/setup/{case_id}/invitations', 'post', status=201)
        self.assertEqual(response['invitation']['status'], 'pending')
        current = StaffInvitation.objects.get(case=self.case,username=pending.username,number=2)
        self.assertEqual(current.inviting_membership_id,next_lead.pk)
