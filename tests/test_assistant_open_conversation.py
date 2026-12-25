"""4 Dec 2026: an assistant conversation needs no project. It reads every project the person may ask about, asks which
project when a question means one and names none, and an answer that finished after a cached read is not shown as
"records changed"."""
import json
import os
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.utils import timezone
from jsonschema import Draft202012Validator, FormatChecker

from apps.agents import assistant
from apps.agents.assistant_presentation import open_conversation
from apps.agents.department_context import records
from apps.core.factory_api.urls import contract
from apps.core.services import add_evidence
from apps.identity import intake, staff, teams
from apps.identity.team_models import StaffMembership
from apps.policy.models import OrganisationRuleSet
from tests.helpers import rev


PASSWORD = 'Synthetic open conversation 42!'
MODEL = 'open-scope-test-model'


def reply(answer, citations=('S1',)):
    return {'answer': answer, 'citations': list(citations), 'next_work': ''}


class OpenConversationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.root = users.create_superuser('open-chat-root')
        cls.admin = users.create_user('open-chat-admin')
        access = ['case.read', 'action.manage', 'action.own', 'action.work', 'evidence.add', 'factory.read', 'report.read']
        value = {'format': 'psl.tenant-access/v3', 'create_cases': True, 'manage_access': True, 'kinds': ['project'],
                 'allowed_actions': access, 'initial_actions': access, 'classification': 'synthetic',
                 'staff_lifecycle': {'invite_minutes': 30, 'allow_invite': True, 'allow_deactivation': True,
                                     'allow_profile_edit': True, 'allow_roster': True}}
        intake.provision(cls.root, cls.admin, 'synthetic-open-chat', value, timezone.now() + timedelta(hours=2), True,
                         'Synthetic open conversation authority')
        cls.home = intake.create_case(cls.admin, 'synthetic-open-chat', 'open-home', 'PSL organisation home', 'project')
        cls.case = intake.create_case(cls.admin, 'synthetic-open-chat', 'open-anchoria', 'Anchoria', 'project')
        cls.other = intake.create_case(cls.admin, 'synthetic-open-chat', 'open-bvndle', 'Bvndle App', 'project')
        OrganisationRuleSet.objects.create(tenant=cls.home.tenant, synthetic=cls.home.synthetic, home=cls.home,
                                           applier=cls.admin, actor=cls.admin)
        cls.team = teams.create_team(cls.admin, cls.case.pk, 'pmo-lead', 'Planning team')
        cls.lead = cls.admitted('lead')
        cls.member = cls.admitted('member')

    @classmethod
    def admitted(cls, mode):
        username = 'open-chat-' + uuid4().hex[:10]
        actor = cls.admin if mode == 'lead' else cls.lead
        _, token = staff.invite_person(actor, cls.case.pk, username, username, f'{username}@example.test', rev(cls.case),
                                       role='pmo-lead', mode=mode, team_id=cls.team.pk)
        return staff.accept(token, PASSWORD)

    def start(self, user, **body):
        self.client.force_login(user)
        response = self.client.post('/api/v1/assistant/conversations', {'agent': 'tola', **body},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content[:500])
        schema = contract()['paths']['/api/v1/assistant/conversations']['post']['responses']['200']['content'][
            'application/json']['schema']
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(response.json())
        return response.json()

    def read(self, user, conversation_id):
        self.client.force_login(user)
        response = self.client.get(f'/api/v1/assistant/conversations/{conversation_id}')
        self.assertEqual(response.status_code, 200, response.content[:500])
        return response.json()

    def fact(self, sources, label):
        return next(item['fact'] for item in sources if item['label'] == label)

    def test_conversation_needs_no_project_and_reads_only_what_each_person_may_see(self):
        key = str(uuid4())
        lead_chat = self.start(self.lead, idempotency_key=key)
        self.assertEqual((lead_chat['scope'], lead_chat['title']), ('department', 'All your projects'))
        self.assertEqual(lead_chat['case_id'], str(self.home.pk))
        self.assertEqual(self.start(self.lead, idempotency_key=key)['conversation_id'], lead_chat['conversation_id'])
        member_chat = self.start(self.member, idempotency_key=str(uuid4()))
        # The member reads only their assigned project, so it is also where the conversation is kept.
        self.assertEqual(member_chat['case_id'], str(self.case.pk))

        lead = assistant.AssistantConversation.objects.get(pk=lead_chat['conversation_id'])
        member = assistant.AssistantConversation.objects.get(pk=member_chat['conversation_id'])
        lead_sources = records(lead)
        in_view = self.fact(lead_sources, 'Projects in this view')
        self.assertIn('Anchoria', in_view)
        self.assertIn('Bvndle App', in_view)
        self.assertNotIn('organisation home', in_view)
        self.assertIn('heads PMO', self.fact(lead_sources, 'Your role'))
        member_sources = records(member)
        self.assertIn('Anchoria', self.fact(member_sources, 'Projects in this view'))
        self.assertNotIn('Bvndle App', str(member_sources))
        role = self.fact(member_sources, 'Your role')
        self.assertNotIn('heads', role)
        self.assertIn('only the projects they are assigned to', role)

        # A record of a project the member cannot read never reaches the model, even when the question names it.
        add_evidence(self.admin, self.other.pk, 'requirements', 'Bvndle needs a payments review.', 'open scope test')
        with patch.dict(os.environ, {'OPENROUTER_MODEL': MODEL, 'PSL_PMO_REASONING': '0'}):
            turn = assistant.reserve(self.member, member.pk, uuid4(), 'What does Bvndle App require?')
            with patch('adapters.openrouter.answer', return_value=reply('Nothing on that project.')) as provider:
                assistant.answer_claim(assistant.claim_turn(turn.pk), MODEL)
        self.assertNotIn('payments review', str(provider.call_args))
        self.assertNotIn('Bvndle', str(provider.call_args.kwargs['projects']))

        # Someone with no staff role reads no projects this way, so cannot open one.
        outsider = get_user_model().objects.create_user('open-chat-outsider')
        with self.assertRaises(PermissionDenied):
            open_conversation(outsider, 'tola', None, uuid4(), 'department')
        self.client.force_login(outsider)
        response = self.client.post('/api/v1/assistant/conversations', {'agent': 'tola', 'idempotency_key': str(uuid4())},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 403)
        # A project conversation still needs its project.
        self.client.force_login(self.lead)
        response = self.client.post('/api/v1/assistant/conversations', {'agent': 'tola', 'idempotency_key': str(uuid4()),
                                    'scope': 'project'}, content_type='application/json')
        self.assertEqual(response.status_code, 422)
        project = self.start(self.lead, idempotency_key=str(uuid4()), case_id=str(self.other.pk))
        self.assertEqual((project['scope'], project['title']), ('project', 'Bvndle App'))

        # Losing the role closes the conversation.
        StaffMembership.objects.filter(user=self.member).update(active=False)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(f'/api/v1/assistant/conversations/{member.pk}').status_code, 404)

    @patch.dict(os.environ, {'OPENROUTER_MODEL': MODEL, 'OPENROUTER_API_KEY': 'test-only', 'PSL_PMO_REASONING': '0'})
    def test_open_question_about_one_unnamed_project_asks_which_project(self):
        chat = open_conversation(self.lead, 'tola', None, uuid4(), 'department')
        turn = assistant.reserve(self.lead, chat.pk, uuid4(), 'What is this project about?')
        question = 'Which project do you mean: Anchoria or Bvndle App?'
        with patch('adapters.openrouter.completion', return_value=reply(question)) as provider:
            assistant.answer_claim(assistant.claim_turn(turn.pk), MODEL)
        instructions, data = provider.call_args.args[1], json.loads(provider.call_args.args[2])
        self.assertIn('do not guess', instructions)
        self.assertIn('asking which project', instructions)
        self.assertEqual(data['projects_in_view'], ['Anchoria', 'Bvndle App'])
        self.assertEqual(data['sources'][0]['label'], 'Projects in this view')
        turn.refresh_from_db()
        self.assertEqual((turn.status, turn.answer), ('answered', question))

        # A project conversation keeps its project-only prompt.
        project = open_conversation(self.lead, 'tola', self.case, uuid4(), 'project')
        turn = assistant.reserve(self.lead, project.pk, uuid4(), 'What is this project about?')
        with patch('adapters.openrouter.completion', return_value=reply('Anchoria is a project.')) as provider:
            assistant.answer_claim(assistant.claim_turn(turn.pk), MODEL)
        self.assertNotIn('asking which project', provider.call_args.args[1])
        self.assertNotIn('projects_in_view', json.loads(provider.call_args.args[2]))

    @patch.dict(os.environ, {'OPENROUTER_MODEL': MODEL, 'PSL_PMO_REASONING': '0'})
    def test_answer_finished_after_a_cached_read_shows_as_answered(self):
        chat = open_conversation(self.lead, 'tola', None, uuid4(), 'department')
        question = 'What is this project about?'
        first = assistant.reserve(self.lead, chat.pk, uuid4(), question)
        with patch('adapters.openrouter.answer', return_value=reply('First answer.')):
            assistant.answer_claim(assistant.claim_turn(first.pk), MODEL)
        second = assistant.reserve(self.lead, chat.pk, uuid4(), question)
        claimed = assistant.claim_turn(second.pk)
        # The thread is read (and its context remembered) while the second answer runs...
        self.assertEqual(self.read(self.lead, chat.pk)['messages'][-1]['status'], 'running')
        # ...then a record changes before the worker reads its sources and answers.
        add_evidence(self.admin, self.other.pk, 'requirements', 'Bvndle needs a payments review.', 'cache test')
        with patch('adapters.openrouter.answer', return_value=reply('Second answer.')) as provider:
            assistant.answer_claim(claimed, MODEL)
        self.assertIn('payments review', str(provider.call_args))
        latest = self.read(self.lead, chat.pk)['messages'][-1]
        self.assertEqual((latest['status'], latest['answer']), ('answered', 'Second answer.'))

    def test_one_press_opens_and_asks_once_even_if_the_browser_loses_the_response(self):
        self.client.force_login(self.lead)
        thread, turn = str(uuid4()), str(uuid4())
        url = f'/api/v1/assistant/conversations/{thread}/messages'
        payload = dict(open_with='tola', text='What can I start?', idempotency_key=turn,
                       source_keys=[], image_upload_ids=[])

        def ask(**changes):
            return self.client.post(url, dict(payload, **changes), content_type='application/json')

        response = ask()
        self.assertEqual(response.status_code, 202, response.content[:480])
        result = response.json()
        schema = contract()['paths']['/api/v1/assistant/conversations/{conversation_id}/messages'][
            'post']['responses']['202']['content']['application/json']['schema']
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(result)
        opened = result['conversation']
        self.assertEqual((opened['agent'], opened['scope'], opened['conversation_id'], opened['case_id']),
                         ('tola', 'department', thread, str(self.home.pk)))
        self.assertEqual((result['message_id'], result['message']['id'], result['status']),
                         (turn, turn, 'answered'))
        self.assertEqual(result['message']['result']['kind'], 'lines')
        self.assertEqual(ask().json()['message']['answer'], result['message']['answer'])
        # No new "first" request can execute as a reply on the same open thread.
        replay = ask(text='Confirm', idempotency_key=str(uuid4()))
        self.assertEqual(replay.status_code, 409)
        self.assertEqual(replay.json()['code'], 'idempotency_conflict')
        self.assertIn(ask(text='Confirm').status_code, (409, 422))
        self.assertEqual(assistant.AssistantTurn.objects.filter(conversation_id=thread).count(), 1)
        self.client.force_login(self.member)
        denied = ask()
        self.assertIn(denied.status_code, (403, 404))
        self.assertNotIn('conversation', denied.json())
        self.assertNotIn('answer', denied.json())
        self.client.force_login(self.lead)
        next_turn = self.client.post(url, dict(text='Show all PMO processes', idempotency_key=str(uuid4())),
                                     content_type='application/json')
        self.assertEqual(next_turn.status_code, 202)
        self.assertNotIn('conversation', next_turn.json())
        self.assertEqual(ask().json()['message_id'], turn)
        self.assertEqual(assistant.AssistantTurn.objects.filter(conversation_id=thread).count(), 2)

    def test_refused_initial_message_rolls_back_the_opening_and_cannot_retarget_a_project(self):
        self.client.force_login(self.lead)
        thread = str(uuid4())
        payload = dict(open_with='tola', text='What can I start?', idempotency_key=str(uuid4()))
        url = f'/api/v1/assistant/conversations/{thread}/messages'
        same_key = self.client.post(url, {**payload, 'idempotency_key': thread},
                                    content_type='application/json')
        self.assertEqual(same_key.status_code, 422)
        self.assertFalse(assistant.AssistantConversation.objects.filter(pk=thread).exists())
        rejected = self.client.post(url, {**payload, 'file_upload_ids': [123456]},
                                    content_type='application/json')
        self.assertIn(rejected.status_code, (403, 404, 422))
        self.assertFalse(assistant.AssistantConversation.objects.filter(pk=thread).exists())
        project = self.start(self.lead, case_id=str(self.case.pk), idempotency_key=thread)
        self.assertEqual(project['scope'], 'project')
        retarget = self.client.post(url, payload, content_type='application/json')
        self.assertEqual(retarget.status_code, 409)
        self.assertFalse(assistant.AssistantTurn.objects.filter(conversation_id=thread).exists())
        self.assertEqual(assistant.AssistantConversation.objects.get(pk=thread).scope, 'project')
