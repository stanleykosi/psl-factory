"""Conversational questions use the authorised sources immediately, independent of the writing provider."""
from datetime import date
import os
from unittest.mock import patch
from uuid import uuid4

from django.test import SimpleTestCase, TestCase

from apps.agents import assistant, chat_books, chat_briefing, chat_operations
from apps.agents.assistant_models import AssistantConversation
from apps.core import workbench
from apps.core.models import Case
from apps.finance.report_models import ReportAction, ReportPreparation
from apps.identity import teams
from apps.identity.team_models import StaffMembership
from apps.workflows.models import FactoryWork
from .helpers import setup_case, admit_department
from . import test_chat_operations as fixture


class OrdinaryQuestions(SimpleTestCase):
    def test_accounting_questions_never_replace_a_forecast_or_an_issue(self):
        for q, expected in [
            ('what is the status of our cash?', 'CashFlow'),
            ('how much cash do we have right now?', 'CashFlow'),
            ('how much money do we have left in the bank?', 'CashFlow'),
            ('where did the money go?', 'CashFlow'),
            ('are we profitable?', 'ProfitAndLoss'),
            ("what's our bottom line?", 'ProfitAndLoss'),
            ('how is the business doing?', 'summary'),
            ('how are we doing so far this year?', 'summary'),
            ('what do we owe suppliers?', 'AgedPayableDetail'),
            ('are we owed any money?', 'AgedReceivableDetail'),
            ('how are collections going?', 'AgedReceivableDetail'),
            ('put together a cash forecast', ''),
            ('how are we doing on my projects?', ''),
            ('how much money did we make?', ''),
            ('how can i improve collections?', ''),
            ('what is the status of our cash forecast?', ''),
        ]:
            with self.subTest(question=q):
                self.assertEqual(chat_books.questions.direct(chat_books.text(q), {}), expected)

    def test_no_false_facts_from_missing_data(self):
        self.assertIn('missing', chat_books.questions.answer(
            'are we profitable', 'ProfitAndLoss', 'July 2026', {}, chat_books._money))
        self.assertIn('a loss of ₦3.50', chat_books.questions.answer(
            'are we profitable', 'ProfitAndLoss', 'July 2026',
            {'Net income': {'amount': '-3.5', 'currency': 'NGN'}}, chat_books._money))
        self.assertIn('zero net income', chat_books.questions.answer(
            'are we profitable', 'ProfitAndLoss', 'July 2026',
            {'Net income': {'amount': '0', 'currency': 'NGN'}}, chat_books._money))
        self.assertIn('can’t confirm', chat_books.questions.answer(
            'how much cash do we have', 'CashFlow', 'July 2026', {}, chat_books._money))
        self.assertEqual(chat_books._ageing_evidence({'AgedReceivableDetail':None}), [])
        self.assertEqual(chat_books._ageing_evidence({'AgedReceivableDetail':{
            'columns': [['Date','Date'],['Customer','String']],
            'rows': [{'total':False, 'cells':['2026-11-30','Name is not a type']}]}}), [])

    def test_morning_questions_select_the_right_queue(self):
        for q, mode in [
            ('How far? Any updates for me today?', 'work'),
            ('What is on my desk this morning?', 'work'),
            ('Who needs a follow up?', 'waiting'),
            ('Who are we waiting on?', 'waiting'),
            ('What should my team focus on next?', 'work'),
            ('What is holding us up?', 'exceptions'),
            ('Which projects are blocked?', 'exceptions'),
            ('What needs my approval?', 'decisions'),
            ('How much cash do we have?', ''),
            ('List every PMO line and what you can do with it', ''),
        ]:
            self.assertEqual(chat_briefing._intent(q, {}), mode, q)


@patch.dict(os.environ, {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': 'mock/flash'})
class DirectAccounting(TestCase):
    support = fixture.OperationTests
    sample = support.sample
    setUpTestData = classmethod(support.setUpTestData.__func__)
    setUp, post = support.setUp, support.post
    ask, complete, connected = support.ask, support.complete, support.connected

    def test_latest_transaction_dates_never_masquerade_as_sync_status(self):
        self.connected()
        answer = self.complete(self.ask('How up to date is QuickBooks?'))
        self.assertIn('Journal entries · 2026-11-17', answer['answer'])
        self.assertIn('Deposits · No rows returned', answer['answer'])
        self.assertIn('bank feed', answer['answer'])
        self.assertEqual(answer['result']['metrics'][0]['value'], '1')
        self.assertEqual(self.transport.call_count, 6)
        repeat = self.ask('How up to date is QuickBooks?')
        self.assertEqual(repeat['status'], 'answered')
        self.assertEqual(self.transport.call_count, 6)
        book = fixture.Book(self.client.get(repeat['result']['links'][0]['url']).content)
        self.assertEqual(book.label('QuickBooks', 'B6'), '2026-11-17')
        self.assertIsNone(book.value('QuickBooks', 'B7'))

    def test_cash_and_net_income_retain_dates_and_a_genuine_zero(self):
        self.connected()
        with patch('adapters.openrouter.answer') as model:
            cash = self.complete(self.ask('How much cash do we have in November 2026?'))
            self.assertIn('closing cash of ₦0.00 for November 2026', cash['answer'])
            self.assertIn('restrictions', cash['answer'])
            self.assertEqual(cash['result']['kind'], 'books')
            bottom = self.complete(self.ask('Were we profitable?'))
            self.assertIn('a profit of ₦147.17 for November 2026', bottom['answer'])
            self.assertEqual(bottom['result']['kind'], 'books')
            model.assert_not_called()

    @patch('apps.agents.chat_report_intents.today_local', return_value=date(2026, 12, 15))
    def test_readiness_keeps_month_and_requires_a_template_before_drafting(self, _):
        self.connected()
        turn = self.complete(self.ask('Is everything I need for last month’s report in QuickBooks?'))
        self.assertEqual(turn['result']['kind'], 'reports')
        self.assertIn('Which report would you like for November 2026?', turn['answer'])
        inputs = self.complete(self.ask('Management accounts'))
        self.assertEqual(inputs['result']['status'], 'Inputs needed')
        self.assertIn('November 2026', inputs['answer'])
        self.assertIn('QuickBooks', inputs['answer'])
        self.assertFalse(ReportAction.objects.exists())
        self.assertFalse(ReportPreparation.objects.exists())


@patch.dict(os.environ, {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': ''})
class ProjectOverview(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner, cls.home = setup_case()
        cls.lead, cls.member = admit_department(cls.owner, cls.home, 'pmo-lead', member=True)
        cls.peers = [Case.objects.create(tenant=cls.home.tenant, kind='project', synthetic=True,
                                        title=f'Training project {i}') for i in range(7)]
        Case.objects.create(tenant='another-company', title='Other company', kind='project', synthetic=True)
        Case.objects.create(tenant=cls.home.tenant, title='Outside classification', kind='project', synthetic=False)

    def room(self, user, scope='department'):
        return AssistantConversation.objects.create(case=self.home, actor=user, persona='tola', scope=scope)

    def ask(self, conversation, q):
        turn = assistant.reserve(conversation.actor, conversation.pk, uuid4(), q)
        self.assertEqual(turn.status, 'answered')
        self.assertEqual(turn.operation['tool'], 'briefing')
        self.assertFalse(turn.started_work_id)
        return turn

    def test_visible_projects_match_project_directory_and_page_in_both_directions(self):
        room = self.room(self.lead)
        first = self.ask(room, 'What projects am I working on?')
        self.assertEqual(first.operation['result']['title'], 'Project overview')
        self.assertEqual(first.operation['result']['metrics'][0]['value'], '8')
        second = self.ask(room, 'Next projects')
        self.assertIn('7–8 of 8', second.answer)
        self.assertEqual(self.ask(room, 'Previous projects').answer, first.answer)
        self.assertEqual(self.ask(room, 'What else?').answer, second.answer)
        self.assertIn('end of the projects', self.ask(room, 'Next items').answer)
        listed = [l['url'] for turn in [first, second] for l in turn.operation['result']['links']]
        expected = workbench.discover(self.lead, kind='project', tenant=self.home.tenant)['project_rows']
        self.assertEqual(listed, ['/projects/' + str(r['case'].pk) for r in expected])
        self.assertEqual(len(set(listed)), 8)
        self.assertNotIn('Other company', first.answer)
        self.assertNotIn('Outside classification', first.answer)
        self.assertFalse(FactoryWork.objects.exists())
        self.assertTrue(chat_operations.verified(first))
        Case.objects.create(tenant=self.home.tenant, kind='project', synthetic=True, title='New project')
        self.assertFalse(chat_operations.verified(first))

    def test_read_grants_are_rechecked_after_the_project_list(self):
        from apps.core.read_observation import is_observing
        from apps.identity import teams
        from apps.identity.team_models import StaffMembership

        first = self.ask(self.room(self.lead), 'Show me our projects')
        self.assertFalse(is_observing())
        self.assertTrue(chat_operations.verified(first))
        membership = StaffMembership.objects.get(case=self.home, user=self.lead, active=True)
        teams.revoke(self.owner, self.home.pk, membership.pk, 'Project access removed')
        self.assertFalse(chat_operations.verified(first))
        self.assertFalse(is_observing())

    def test_project_and_member_scope_cannot_expand_to_the_whole_department(self):
        for user, scope in [(self.lead, 'project'), (self.member, 'department')]:
            answer = self.ask(self.room(user, scope), 'Show me our projects')
            self.assertEqual(answer.operation['result']['metrics'][0]['value'], '1')
            self.assertEqual(answer.operation['result']['links'][0]['url'], '/projects/' + str(self.home.pk))
        role = StaffMembership.objects.get(case=self.home, user=self.member, active=True)
        teams.revoke(self.owner, self.home.pk, role.pk, 'Synthetic member rotated out')
        self.assertFalse(chat_operations.verified(answer))
