"""A readiness question links existing work. Only explicit commands may change the release."""
from types import SimpleNamespace
from uuid import uuid4

from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils.dateparse import parse_datetime

from apps.agents import chat_lines
from apps.agents.assistant_models import AssistantTurn
from apps.agents.chat_line_inputs import LEADERSHIP, RELEASE, WEEKLY
from apps.core.models import Case
from apps.identity.models import Grant
from apps.pmo import delivery
from apps.pmo.models import DeliveryRecord
from apps.workflows import factory
from apps.workflows.models import FactoryWork
from tests.helpers import admit_department
from tests.test_factory_delivery import release_sources, setup


ASK = 'Are we ready to go live?'
REPORT = 'I need to produce a report'
FULL = 'Show release checks'
CHATS = '/api/v1/assistant/conversations'


class IndependentMenus(SimpleTestCase):
    def test_only_independent_menu_questions_drop_old_work_state(self):
        tola = SimpleNamespace(persona='tola')
        prior = {'flow': 'action', 'line': RELEASE, 'work_id': 12, 'action': 'preview'}
        for prompt in (REPORT, 'What work can you start?', 'Start a new project'):
            self.assertTrue(chat_lines.independent_menu(tola, prompt, prior))
        for prompt in ('Confirm approval', 'Yes', '2', 'Check progress', FULL, 'Show planning exit', ASK):
            self.assertFalse(chat_lines.independent_menu(tola, prompt, prior))
        for form in ({'asking': 'note'}, {'asking': 'confirm'}, {'attachments': [12]}):
            self.assertFalse(chat_lines.independent_menu(tola, REPORT, prior | form))
        self.assertFalse(chat_lines.independent_menu(SimpleNamespace(persona='chidi'), REPORT, prior))


class ReleasePreview(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.f = setup()
        factory.run_until_wait(cls.f.work.pk)
        cls.f.work.refresh_from_db()
        cls.lead, _ = admit_department(cls.f.actor, cls.f.case, 'pmo-lead')

    def setUp(self):
        self.assertEqual(self.f.work.status, 'waiting', self.f.work.finding)
        self.client.force_login(self.lead)
        self.open_chat()

    def open_chat(self, case=None):
        body = {'agent': 'tola', 'idempotency_key': str(uuid4())}
        if case:
            body['case_id'] = str(case.pk)
        response = self.client.post(CHATS, body, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content[:240])
        self.route = f"{CHATS}/{response.json()['conversation_id']}"

    def ask(self, text):
        response = self.client.post(self.route + '/messages', {
            'text': text, 'idempotency_key': str(uuid4())}, content_type='application/json')
        self.assertEqual(response.status_code, 202, response.content[:240])
        data = response.json()['message']
        self.assertEqual(data['status'], 'answered', data)
        operation = AssistantTurn.objects.get(pk=data['id']).operation
        self.assertEqual(operation['tool'], 'lines')
        return data, operation['state']

    def read(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.content[:240])
        return response.json()

    def fingerprint(self):
        return (
            list(FactoryWork.objects.order_by('pk').values_list('pk', 'definition', 'status', 'revision', 'source_head_id')),
            list(DeliveryRecord.objects.order_by('pk').values_list('pk', 'kind')),
        )

    def check_preview(self, card, state, reader):
        self.assertEqual(card['result']['status'], 'Release checks', card['answer'])
        self.assertEqual(card['started_work_id'], self.f.work.pk)
        self.assertEqual([link['url'] for link in card['result']['links']], [f'/work/{self.f.work.pk}'])
        self.assertEqual((state['line'], state['action']), (RELEASE, 'preview'))
        self.assertEqual([r[0] for r in state['reads']], [reader])
        self.assertNotIn('confirmation', state)

    def test_first_hold_is_a_smaller_read_of_existing_work_and_full_checks_stay_available(self):
        before = self.fingerprint()
        with CaptureQueriesContext(connection) as light:
            card, state = self.ask(ASK)
        self.check_preview(card, state, 'delivery.planning_exit')
        self.assertIn('Design, test and UAT evidence', card['answer'])
        self.assertIn(FULL, card['result']['suggestions'])
        actual = self.read(f"/api/v1/work/{card['started_work_id']}")
        self.assertEqual((actual['line'], actual['case_id']), (RELEASE, str(self.f.case.pk)))
        self.assertLess(parse_datetime(actual['started_at']), parse_datetime(card['at']))
        with CaptureQueriesContext(connection) as complete:
            full, selected = self.ask(FULL)
        self.check_preview(full, selected, 'delivery.release_register')
        self.assertIn('Exact GLPI request', full['answer'])
        self.assertLess(len(light), len(complete), (len(light), len(complete)))
        with CaptureQueriesContext(connection) as menu_reads:
            menu, choices = self.ask(REPORT)
        self.assertFalse(any(DeliveryRecord._meta.db_table in q['sql'] for q in menu_reads))
        self.assertIsNone(menu['started_work_id'])
        self.assertEqual([r[0] for r in choices['offered']], [WEEKLY, LEADERSHIP])
        self.assertIn('weekly client report', menu['answer'])
        self.assertIn('leadership report', menu['answer'])
        self.assertNotIn('work_id', choices)
        self.assertEqual(self.fingerprint(), before)

    def test_stale_planning_access_redacts_previous_answer_but_a_new_report_menu_still_opens(self):
        card, state = self.ask(ASK)
        self.check_preview(card, state, 'delivery.planning_exit')
        Grant.objects.filter(case=self.f.case, user=self.f.actor, action='factory.start').update(active=False)
        history = self.read(self.route + '?compact=1')['messages'][0]
        self.assertEqual(history['status'], 'source_changed')
        self.assertIsNone(history['answer'])
        self.assertIsNone(history['result'])
        self.assertIsNone(history['started_work_id'])
        menu, choices = self.ask(REPORT)
        self.assertEqual(choices.get('topic'), 'report', menu)
        self.assertEqual([r[0] for r in choices['offered']], [WEEKLY, LEADERSHIP])
        self.assertIsNone(menu['started_work_id'])

    def test_verified_sources_require_a_separate_planning_decision(self):
        for kind in delivery.PLANNING:
            flags = {'requires_ui': False, 'client_signoff_required': False} if kind == 'ui_applicability' else {}
            self.f.source(kind, flags)
        before = self.fingerprint()
        card, state = self.ask(ASK)
        self.check_preview(card, state, 'delivery.planning_exit')
        self.assertIn('Planning exit', card['answer'])
        self.assertIn('Show planning exit', card['result']['suggestions'])
        self.assertEqual(self.fingerprint(), before)

    def test_complete_planning_uses_full_register_without_preparing_or_dispatching_a_release(self):
        release_sources(self.f)
        before = self.fingerprint()
        card, state = self.ask(ASK)
        self.check_preview(card, state, 'delivery.release_register')
        self.assertIn('Exact GLPI request and external decisions · current', card['answer'])
        self.assertEqual(self.fingerprint(), before)
        self.assertFalse(self.f.d.records.filter(kind__in=['release_ready', 'release_outcome', 'go_live']).exists())

    def test_project_without_checks_cannot_fall_back_to_another_project_or_start_a_release(self):
        other = Case.objects.create(tenant=self.f.case.tenant, title='Separate project', synthetic=True, kind='project')
        self.open_chat(other)
        before = self.fingerprint()
        card, state = self.ask(ASK)
        self.assertIsNone(card['started_work_id'])
        self.assertNotIn(self.f.case.title, card['answer'])
        self.assertNotIn('confirmation', state)
        self.assertIn('Check release readiness', card['result']['suggestions'])
        self.assertEqual(self.fingerprint(), before)
