"""Real Finance chat -> worker -> authenticated history. Only the external providers are fixtures."""
from datetime import date
import json
import os
from unittest.mock import patch

from django.test import TestCase

from apps.agents import chat_books, chat_dialogue
from apps.agents.assistant_models import AssistantTurn
from apps.workflows.models import FactoryWork
from . import test_chat_operations as ops


def call(name, **args):
    return {'role': 'assistant', 'content': None, 'tool_calls': [
        {'id': name, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]}


def answer(text):
    return {'role': 'assistant', 'content': text}


@patch.dict(os.environ, {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': 'mock/flash',
                         'OPENROUTER_API_KEY': 'fixture', 'PSL_FINANCE_REASONING': '1'})
@patch.object(chat_books, '_day', return_value=date(2026, 12, 15))
class DialogueChatTests(TestCase):
    sample = ops.OperationTests.sample
    setUpTestData = classmethod(sample.setUpTestData.__func__)
    supply, post, bills, generate, url = sample.supply, sample.post, sample.bills, sample.generate, sample.url
    def setUp(self):
        ops.OperationTests.setUp(self)
        self.chat.scope = 'department'
        self.chat.save(update_fields=['scope'])

    connected = ops.OperationTests.connected
    ask = ops.OperationTests.ask
    complete = ops.OperationTests.complete

    def test_finance_catalogue_reaches_all_guides_in_saved_conversation(self, _today):
        from uuid import uuid4
        from apps.agents import assistant, chat_operations
        before = FactoryWork.objects.count()
        for i in range(1, 46):
            pid = f'F{i:02d}'
            with self.subTest(process=pid):
                turn = assistant.reserve(self.lead, self.chat.pk, uuid4(), 'Explain ' + pid)
                self.assertEqual(turn.status, 'answered')
                self.assertEqual(turn.operation['state']['pid'], pid)
                self.assertTrue(chat_operations.verified(turn))
                self.assertTrue(turn.answer.strip())
        self.assertEqual(FactoryWork.objects.count(), before)

    def test_finance_source_shortcuts_use_live_readers_or_private_forms(self, _today):
        from uuid import uuid4
        from apps.agents import assistant, chat_operations
        before = FactoryWork.objects.count()
        self.connected()
        seen = set()
        for tool, ids in {
            'lines': (1, 3, 7, 9, 12, 13, 22, 23, 29, 30, 32, 39),
            'books': (2,), 'reports': (5, 6, 8, 14, 15), 'briefing': (34,),
            'budget': (11,), 'usage': (28,),
            'finance_index': (16, 17, 18, 21, 31, 40, 41, 43, 44, 45),
            'adjustments': (4,), 'performance': (10, 24, 25, 26),
            'allocations': (19, 20), 'restatements': (27,), 'progress': (33,),
            'hr_disclosures': (35,), 'scenarios': (36, 37, 38, 42),
        }.items():
            for i in ids:
                with self.subTest(process=i):
                    seen.add(i)
                    turn = assistant.reserve(self.lead, self.chat.pk, uuid4(), f'Start F{i:02d}')
                    if turn.status == 'queued':
                        self.assertTrue(assistant.answer_claim(assistant.claim_turn(turn.pk), 'mock/flash'))
                        turn.refresh_from_db()
                    self.assertEqual(turn.status, 'answered')
                    self.assertEqual(turn.operation['tool'], tool)
                    if i in (12, 13) and turn.operation['state'].get('asking') == 'project':
                        kind = 'inventory' if i == 13 else 'income'
                        self.assertEqual(turn.operation['state']['raw']['kind'], kind)
                        self.assertIn(kind, turn.operation['result']['title'])
                    self.assertTrue(chat_operations.verified(turn), turn.answer)
        self.assertEqual(seen, set(range(1, 46)))
        self.assertEqual(FactoryWork.objects.count(), before)

    def test_discovery_uses_the_launcher_and_switching_topics_drops_the_report(self, _today):
        from apps.agents import chat_lines
        from apps.core.factory_api.intake import report_choices
        entries = chat_lines.finance_starts(self.chat, chat_lines.choices(self.chat))
        self.assertEqual(entries[:4], report_choices(self.lead))
        self.assertEqual(len(entries), 6)
        menu = self.ask('What can I start?')
        for row in entries:
            self.assertIn(row['title'], menu['answer'])
        self.assertNotRegex(menu['answer'], r'F[0-9]{2}')
        from apps.agents import chat_reports
        question = 'Switch to the invoices. Did the client pay for signing? Check what we can bill next.'
        state = dict(stage='draft', kind='forecast', period='2026-12')
        self.assertFalse(chat_reports.matches(self.chat, question, state))
        self.assertTrue(chat_dialogue.freeform(self.chat, 'lines', 'reports', state, question))

    def test_comparing_measures_does_not_invent_a_previous_month(self, _today):
        self.connected()
        with patch('adapters.openrouter.chat_step', return_value=answer('Check both balances.')) as model:
            self.complete(self.ask('Can we pay all our suppliers with what we have? Compare QuickBooks cash '
                                   'and payables at November 30, 2026, then tell me what you cannot conclude.'))
        model.assert_called_once()
        self.assertFalse(chat_dialogue.freeform(
            self.chat, 'books', '', {}, 'Compare cash basis payables against the previous month.'))

    def test_model_can_offer_but_not_fill_a_private_intake(self, _today):
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('prepare_work', target='new_forecast')]):
            result = self.complete(self.ask('Help me map tomorrow’s cash needs from a new scenario.'))
        self.assertEqual(AssistantTurn.objects.get(pk=result['id']).operation['tool'], 'scenarios')

    def test_invented_references_months_and_extra_arguments_rejected(self, _today):
        s = chat_dialogue.Session(self.chat, 'key', 'Look at work #215 in 2026-11')
        for kwargs in [dict(number=15, month='2026-11'), dict(number=215, month='2026-12'),
                       dict(number=215, month='2026-11', confirm=True)]:
            with self.assertRaises((ValueError, TypeError)):
                s.open_record('forecast_actuals', **kwargs)

    def test_spoken_procedure_can_be_investigated_by_model(self, _today):
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('workflow'), call('workflow', process='F13'), answer('Check the schedule inventory.')]) as model:
            result = self.complete(self.ask('What do we need for the loan schedule?'))
        self.assertEqual(result['answer'], 'Check the schedule inventory.')
        self.assertIn('F45', str(model.call_args.args[1]))
        self.assertIn('Have these ready', str(model.call_args.args[1]))

    def test_model_selects_and_chains_sources_and_calculations(self, _today):
        self.connected()
        before = FactoryWork.objects.count()
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('books', view='summary', start='2026-11-01', end='2026-11-30',
                     compare_start='2026-10-01', compare_end='2026-10-31'),
                call('calculate', formula='45.95/2'), call('work'), call('reports', month='2026-11'),
                answer('Our November example. Half is 22.975.')]) as model:
            result = self.complete(self.ask('Imagine the business as a garden. What deserves watering?'))
        self.assertEqual(model.call_count, 5)
        data = str(model.call_args.args[1])
        for fact in ['22.975', 'Receivables', '2026-11-30', 'workspaces', 'report']:
            self.assertIn(fact, data)
        self.assertNotIn('Cash plan.xlsx', data)
        self.assertIn('Half is 22.975', result['answer'])
        self.assertTrue(result['result']['comparison']['rows'])
        self.assertEqual(self.client.get('/api/v1/assistant/turns/' + result['id'] + '/download').status_code, 200)
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('recall', term='prior-1'), answer('Here’s the simpler version.')]) as model:
            reply = self.complete(self.ask('Explain that to someone who has never seen a spreadsheet.'))
        self.assertIn('simpler version', reply['answer'])
        self.assertIn('Half is 22.975', str(model.call_args.args[1]))
        self.assertEqual(FactoryWork.objects.count(), before)
        row = AssistantTurn.objects.get(pk=reply['id'])
        with patch.object(chat_books, 'evidence_current', return_value=False):
            self.assertFalse(chat_dialogue.current(row.conversation, row.operation['state']))

    def test_forecast_followup_uses_prior_books_cutoff_instead_of_retrieval_date(self, _today):
        self.connected()
        self.complete(self.ask('Check report inputs for December 2026 cash forecast'))
        with patch('adapters.openrouter.chat_step', return_value=answer('These are book balances.')) as model:
            self.complete(self.ask('What would you need from me before you could trust that number?'))
        context = json.loads(model.call_args.args[1][1]['content'])
        self.assertEqual(context['current_focus']['period'], '2026-12')
        self.assertNotIn('as_of', context['history'][-1])
        checklist = context['history'][-1]['readiness']
        self.assertEqual(dict(checklist['inputs']), {
            'Available opening cash': 'missing', 'Expected receipts and spending': 'missing'})
        self.assertEqual(set(checklist), {'inputs', 'dependency', 'unresolved_checks'})
        self.assertEqual(model.call_count, 1)
        figures = context['history'][-1]['displayed_figures']
        self.assertEqual(context['current_focus']['headline'], figures[0])
        for figure in figures:
            self.assertEqual(figure['book_period_start'], '2026-11-01')
            self.assertEqual(figure['book_period_end'], '2026-11-30')

    def test_private_preview_switches_to_customer_balances_and_accepts_draft(self, _today):
        self.connected()
        self.complete(self.ask('Prepare November 2026 business-unit financials for the whole company'))
        units = self.complete(self.ask('Yes, go ahead.'))
        self.assertIn('Download incomplete draft', str(units))
        card = self.complete(self.ask('What were customers still owing us at the end of November? '
                                      'Can I see what we would need to reconcile it?'))
        self.assertIn('₦45.95', card['answer'])
        draft = self.complete(self.ask('Yes, please prepare that draft.'))
        self.assertIn('Download incomplete draft', str(draft))
        state = AssistantTurn.objects.get(pk=draft['id']).operation['state']
        self.assertEqual((state['kind'], state['period']), ('receivables', '2026-11'))

        with patch('adapters.openrouter.chat_step', return_value=answer('Private preview.')) as model:
            self.complete(self.ask('What would a reliable December close depend on?'))
        history = json.loads(model.call_args.args[1][1]['content'])['history']
        self.assertIn({'earlier_topic': 'private report preview', 'recall': 'prior-3'}, history)

        with patch('adapters.openrouter.chat_step', return_value=answer('First was unit performance.')) as model:
            self.complete(self.ask('Back to the first report we made in this chat. What was our November '
                                   'net income, and which inputs would you chase before relying on it?'))
        messages = model.call_args.args[1]
        self.assertEqual(json.loads(messages[1]['content'])['history'], [])
        self.assertNotIn('recall', [tool['function']['name'] for tool in model.call_args.args[2]])
        chosen = json.loads(messages[1]['content'])['requested_preview'][0]
        self.assertEqual((chosen['kind'], chosen['period']), ('units', '2026-11'))
        with patch('adapters.openrouter.chat_step', return_value=answer('November.')) as model:
            self.complete(self.ask('I mean the first private draft you gave me here. '
                                   'What did its QuickBooks profit and loss show?'))
        context = json.loads(model.call_args.args[1][1]['content'])
        self.assertEqual(context['requested_preview'][0]['kind'], 'units')
        self.assertNotIn('initial_reading', context)
        self.complete(self.ask('Prepare December 2026 cash forecast for the whole company'))
        self.complete(self.ask('Yes, please prepare that draft.'))
        with patch('adapters.openrouter.chat_step', return_value=answer('December.')) as model:
            self.complete(self.ask('What was the third private draft in this chat?'))
        context = json.loads(model.call_args.args[1][1]['content'])
        self.assertEqual(context['preview_number'], 3)
        self.assertEqual(context['requested_preview'][0]['kind'], 'forecast')

    def test_empty_approval_history_does_not_start_preparation(self, _today):
        self.connected()
        card = self.complete(self.ask('Show me the latest approved management accounts and the version '
                                      'before it. If neither exists, say so.'))
        self.assertIn('no matching approved versions', card['answer'])

    def test_month_close_uses_live_pack_in_one_request_without_starting_jobs(self, _today):
        self.connected()
        from apps.finance.report_models import ReportPreparation
        before = ReportPreparation.objects.count()
        for question in ('What is blocking the November 2026 close?',
                         'Chidi, what’s stopping us from closing November 2026, and what can you prepare for me right now?'):
            card = self.ask(question)
            self.assertEqual(card['status'], 'answered')
            state = AssistantTurn.objects.get(pk=card['id']).operation['state']
            self.assertEqual(state['stage'], 'pack')
            self.assertNotIn('billing', state)
            self.assertEqual([row['period'] for row in state['pack_rows']], ['2026-11'] * 3 + ['2026-12'])
            self.assertIn('Staff costs', card['answer'])
        self.assertEqual(ReportPreparation.objects.count(), before)
        self.transport.assert_not_called()
        self.assertIn('₦45.95', self.complete(self.ask('Prepare November 2026 receivables for the whole company'))['answer'])

    def test_close_pack_reads_all_four_periods_in_one_tool_call(self, _today):
        self.connected()
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('readiness', kind='close_pack', month='2026-12'), answer('Inputs checked.')]) as model:
            self.complete(self.ask('What would a reliable December close depend on?'))
        evidence = json.loads(model.call_args.args[1][-1]['content'])
        self.assertEqual({k: v['month'] for k, v in evidence.items()}, {
            'accounts': '2026-12', 'units': '2026-12', 'receivables': '2026-12', 'forecast': '2027-01'})

    def test_verified_report_figures_survive_a_hypothetical_and_a_calculation(self, _today):
        self.connected()
        card = self.complete(self.ask('Check report inputs for November 2026 receivables'))
        self.assertIn('₦45.95', card['answer'])
        before = self.transport.call_count
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('calculate', formula='45.95/2'), answer('Half would be 22.975.'),
                answer('This is a scenario only.')]) as model:
            result = self.complete(self.ask('What would half of that be? Show the working.'))
            context = json.loads(model.call_args_list[0].args[1][1]['content'])
            prior = context['history'][-1]
            self.assertEqual(context['current_focus']['headline']['value'], '₦45.95')
            self.assertEqual(prior['period'], '2026-11')
            self.assertEqual(prior['displayed_figures'][0]['value'], '₦45.95')
            self.assertNotIn('invoice schedule', str(prior))
            self.assertEqual(self.transport.call_count, before)
            self.assertIn('22.975', result['answer'])
            question = ('If we only collected half of November’s outstanding receivables and the rest slipped '
                        'a month, how much December cash would we miss? Keep it hypothetical.')
            self.assertEqual(self.complete(self.ask(question))['answer'], 'This is a scenario only.')
            follow = json.loads(model.call_args.args[1][1]['content'])
            self.assertEqual(follow['history'][-2]['displayed_figures'][0]['value'], '₦45.95')
            self.assertNotIn('current_focus', follow)
        row = AssistantTurn.objects.get(pk=result['id'])
        with patch.object(chat_books, 'evidence_current', return_value=False):
            self.assertFalse(chat_dialogue.current(row.conversation, row.operation['state']))

    def test_recurring_share_is_readable_without_changing_the_calculation(self, _today):
        from apps.agents.chat_calculator import calculate
        result = calculate(formula='(2000000 / 3871800) * 100')
        self.assertEqual(chat_dialogue._display_number(result), '≈ 51.65556072')
        self.assertGreater(len(result['result']), 20)

    def test_arbitrary_dialogue_can_change_subject_and_recover_from_a_bad_call(self, _today):
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('calculate', formula='1/0'), call('calculate', formula='(4+8)/3'),
                answer('Each table seats four.')]) as model:
            reply = self.complete(self.ask('Help me think through a seating puzzle for a party.'))
        self.assertIn('undefined calculation', str(model.call_args.args[1]))
        self.assertEqual(reply['result']['metrics'][0]['value'], '4')
        self.assertIn('Each table', reply['answer'])

    def test_native_evidence_survives_writing_outage(self, _today):
        self.connected()
        with patch('adapters.openrouter.chat_step', side_effect=TimeoutError) as model:
            row = self.complete(self.ask('Why did our profit change in November 2026?'))
        model.assert_called_once()
        self.assertIn('November 2026', row['answer'])
        self.assertTrue(row['result']['links'])

    def test_untrusted_proposal_cannot_set_decision_fields(self, _today):
        before = FactoryWork.objects.count()
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('prepare_work', target='accounts', approve=True), answer('Choose a report.')]):
            reply = self.complete(self.ask('Could you organise something suitable for our directors?'))
        self.assertEqual(reply['answer'], 'Choose a report.')
        self.assertEqual(FactoryWork.objects.count(), before)

    def test_topic_change_does_not_fetch_a_comparison_and_summary_is_reused(self, _today):
        self.connected()
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('books', view='summary', start='2026-11-01', end='2026-11-30'),
                call('books', view='CashFlow', start='2026-11-01', end='2026-11-30'),
                answer('November cash.'), answer('Moon cafe.')]) as model:
            self.complete(self.ask('Look into our finances for the board.'))
            self.assertIn('already_read', str(model.call_args.args[1]))
            before = self.transport.call_count
            result = self.complete(self.ask('Change gears. Invent a name for a cafe on the moon.'))
            self.assertEqual(self.transport.call_count, before)
            self.assertEqual(result['answer'], 'Moon cafe.')
            self.assertNotIn('initial_reading', model.call_args.args[1][1]['content'])

    def test_mixed_intents_and_long_memory(self, _today):
        self.connected()
        with patch('adapters.openrouter.chat_step', return_value=answer('Noted.')) as model:
            for q in ['The puzzle code is TOPAZ-713. Say OK only.'] + [f'Invent a story about tree {n}.' for n in range(10)]:
                self.complete(self.ask(q))
            self.complete(self.ask('What code was at the beginning?'))
            self.assertIn('TOPAZ-713', str(model.call_args.args[1]))
            for q in ('Compare QuickBooks profit, cash flow and what customers owe.',
                      'Write a short friendly reminder in French for a hypothetical late invoice, do not send anything.',
                      'I would like to put together the full set of four financial statements your office produces at month end. Open the form and ask for the reporting month.'):
                row = self.complete(self.ask(q))
                self.assertEqual(row['answer'], 'Noted.', q)

    def test_targeted_registers_only_fetch_the_requested_category(self, _today):
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('records', topic='', category='projects'),
                call('records', topic='latest', category='receipt'),
                answer('Check receipt evidence.')]) as model:
            row = self.complete(self.ask('What evidence did we retain for our files?'))
        self.assertIn('Check receipt evidence.', row['answer'])
        self.assertIn('Cash receipts', str(model.call_args.args[1]))
        self.assertNotIn('Department record counts', str(model.call_args.args[1]))
        result = AssistantTurn.objects.get(pk=row['id'])
        with patch.object(chat_dialogue, '_facts', return_value={}):
            self.assertFalse(chat_dialogue.current(result.conversation, result.operation['state']))

    def test_exact_statement_retry_reuses_text_only_with_identical_authorised_data(self, _today):
        self.connected()
        question = 'Why did our profit change in November 2026?'
        with patch('adapters.openrouter.chat_step', return_value=answer('Reading for November.')) as model:
            original = self.complete(self.ask(question))
            cached = self.ask(question)
            self.assertEqual(cached['status'], 'answered')
            self.assertEqual(cached['answer'], original['answer'])
            self.assertIn('Cached reading', cached['result']['status'])
            self.assertIn(cached['id'], cached['result']['links'][0]['url'])
            self.assertEqual(model.call_count, 1)
            older = self.complete(self.ask('Why did our profit change in October 2026?'))
            windows = AssistantTurn.objects.get(pk=older['id']).operation['state']['windows']
            self.assertEqual([a for a, b in windows], ['2026-10-01', '2026-09-01'])
            self.assertEqual(model.call_count, 2)

    def test_finance_rules_tool_reads_live_setup_and_routes_split_questions_to_dialogue(self, _today):
        from apps.policy.models import OrganisationRuleSet
        OrganisationRuleSet.objects.get_or_create(
            tenant=self.case.tenant, synthetic=self.case.synthetic,
            defaults={'home': self.case, 'actor': self.lead, 'applier': self.lead})
        self.assertTrue(chat_dialogue.freeform(
            self.chat, 'reports', '', {},
            'What are PSL’s current Business Unit split rules for Shared Services, OPEX, and Other Staff Cost, and how does the Salary % vs Headcount % switch work?'))
        self.assertTrue(chat_dialogue.freeform(
            self.chat, 'books', '', {},
            'Are Share Capital and Share Premium classified under Liabilities or Equity in our mapped accounts?'))
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('finance_rules', search='share capital'),
                answer('Share Capital is mapped under Equity.')]) as model:
            row = self.complete(self.ask('Are Share Capital and Share Premium classified under Equity in our Finance rules?'))
        self.assertIn('Share Capital is mapped under Equity.', row['answer'])
        self.assertIn('salary_weighted', str(model.call_args.args[1]))
        self.assertIn('headcount_weighted', str(model.call_args.args[1]))
        result = AssistantTurn.objects.get(pk=row['id'])
        self.assertIn('finance_rules', result.operation['state']['calls'])
        self.assertTrue(chat_dialogue.current(result.conversation, result.operation['state']))


@patch.dict(os.environ, {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': 'mock/flash',
                         'OPENROUTER_API_KEY': 'fixture', 'PSL_PMO_REASONING': '1'})
class TolaDialogueTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from datetime import timedelta
        from uuid import uuid4
        from django.contrib.auth import get_user_model
        from django.utils import timezone
        from apps.identity import intake, staff, teams
        from apps.policy.models import OrganisationRuleSet
        from tests.helpers import rev
        users = get_user_model().objects
        cls.root = users.create_superuser('tola-dlg-root')
        cls.admin = users.create_user('tola-dlg-admin')
        access = ['case.read', 'action.manage', 'action.own', 'action.work', 'evidence.add', 'factory.read',
                  'report.read', 'issue.manage', 'rfp.intake', 'rfp.read', 'document.read']
        value = {'format': 'psl.tenant-access/v3', 'create_cases': True, 'manage_access': True, 'kinds': ['project'],
                 'allowed_actions': access, 'initial_actions': access, 'classification': 'synthetic',
                 'staff_lifecycle': {'invite_minutes': 30, 'allow_invite': True, 'allow_deactivation': True,
                                     'allow_profile_edit': True, 'allow_roster': True}}
        intake.provision(cls.root, cls.admin, 'psl-tola-dialogue', value, timezone.now() + timedelta(hours=2), True,
                         'Synthetic Tola dialogue authority')
        cls.home = intake.create_case(cls.admin, 'psl-tola-dialogue', 'tola-home', 'PSL organisation home', 'project')
        cls.case = intake.create_case(cls.admin, 'psl-tola-dialogue', 'ogun-farms', 'Ogun Fresh Farms', 'project')
        OrganisationRuleSet.objects.create(tenant=cls.home.tenant, synthetic=cls.home.synthetic, home=cls.home,
                                           applier=cls.admin, actor=cls.admin)
        cls.team = teams.create_team(cls.admin, cls.case.pk, 'pmo-lead', 'PMO team')
        username = 'tola-lead-' + uuid4().hex[:8]
        _, token = staff.invite_person(cls.admin, cls.case.pk, username, username, f'{username}@example.test',
                                       rev(cls.case), role='pmo-lead', mode='lead', team_id=cls.team.pk)
        cls.pmo_lead = staff.accept(token, 'Synthetic Tola Lead 42!')
        intake.provision(cls.root, cls.pmo_lead, 'psl-tola-dialogue', value, timezone.now() + timedelta(hours=2), True,
                         'Synthetic Tola lead fresh bid authority')

    def setUp(self):
        from apps.agents.assistant_presentation import open_conversation
        from uuid import uuid4
        self.chat = open_conversation(self.pmo_lead, 'tola', None, uuid4(), 'department')

    def test_final_register_check_bypasses_the_prompt_cache(self):
        from django.core.exceptions import PermissionDenied
        from uuid import uuid4

        session = chat_dialogue.Session(self.chat, str(uuid4()), 'List projects')
        self.chat._chat_read_cache = {}
        session.invoke('records', {'category': 'projects', 'topic': ''})
        stale = chat_dialogue.digest({'projects': ['An earlier project'], 'count': 1})
        session.guards[0]['value']['hash'] = stale
        self.chat._chat_read_cache[('dialogue-register', 'projects', '', None)] = stale
        with self.assertRaises(PermissionDenied):
            session.finish('An earlier project')

    def _ask(self, text):
        from uuid import uuid4
        from apps.agents import assistant
        turn = assistant.reserve(self.pmo_lead, self.chat.pk, uuid4(), text)
        if turn.status == 'queued':
            claimed = assistant.claim_turn(turn.pk)
            self.assertIsNotNone(claimed)
            assistant.answer_claim(claimed, os.environ['OPENROUTER_MODEL'])
            turn.refresh_from_db()
        return turn

    def test_tola_dialogue_tools_workflow_records_and_calculator(self):
        self.assertTrue(chat_dialogue.enabled(self.chat))
        names = {t['function']['name'] for t in chat_dialogue.tools(self.chat)}
        self.assertTrue({'calculate', 'workflow', 'work', 'records', 'recall', 'resume_work', 'prepare_work'} <= names)
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('workflow', process='P57'),
                call('workflow', process='P61'),
                call('calculate', expression='(18500000 - 11400000) / 18500000 * 100'),
                call('records', category='projects', topic=''),
                answer('Change Request (P57) goes through formal assessment; Emergency Fix (P61) is for urgent production incidents. Margin is 38.38%.')]) as model:
            turn = self._ask('What is the difference between a Change Request and an Emergency Fix, and what is the margin on 18.5M vs 11.4M?')
        self.assertEqual(turn.status, 'answered')
        self.assertIn('Change Request', turn.answer)
        self.assertIn('workflow', turn.operation['state']['calls'])
        self.assertIn('calculate', turn.operation['state']['calls'])
        self.assertIn('records', turn.operation['state']['calls'])
        self.assertIn('Ogun Fresh Farms', str(model.call_args.args[1]))
        self.assertTrue(chat_dialogue.current(self.chat, turn.operation['state']))

    def test_tola_mid_flow_switch_focus_upload_escape_and_recall(self):
        # 1. Start bid intake (enters upload_waiting state with Cancel chip)
        bid_turn = self._ask('Log a received bid for Zenith Bank')
        self.assertEqual(bid_turn.status, 'answered')
        self.assertEqual(bid_turn.operation['tool'], 'lines')
        self.assertTrue(bid_turn.operation['state'].get('upload_waiting'))
        self.assertIn('Cancel', bid_turn.operation['result']['suggestions'])
        # 2. Switch focus mid-flow cleanly drops the bid form and answers the new question
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('workflow', process='P09'),
                answer('Dropped the bid draft. Before starting planning, you need the engagement and scope inputs.')]):
            switched = self._ask('Actually wait — cancel that and switch focus to checking what we need before starting project planning')
        self.assertEqual(switched.status, 'answered')
        self.assertEqual(switched.operation['tool'], 'guidance')
        self.assertIn('planning', switched.answer.lower())
        # 3. Dropped forms are not conversational history.
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('recall', term='Zenith'),
                answer('Please repeat the bank name.')]) as model:
            recalled = self._ask('Earlier in this chat, which bank did I mention for the bid?')
        self.assertEqual(recalled.status, 'answered')
        self.assertNotIn('Zenith Bank', str(model.call_args.args[1]))

    def test_tola_prepare_work_resume_work_and_topic_clip(self):
        from apps.core.factory_api.agents import _topic_clip
        clipped = _topic_clip('What projects and active work items do I have right now, and what should I focus on first?')
        self.assertTrue(clipped.endswith('…'))
        self.assertNotIn('firs', clipped)
        # Tola can open a native PMO form via prepare_work
        with patch('adapters.openrouter.chat_step', side_effect=[call('prepare_work', target='pmo-issues/v1')]):
            opened = self._ask('Could you please help me register a new client defect we found today?')
        self.assertEqual(opened.status, 'answered')
        self.assertEqual(opened.operation['tool'], 'lines')
        # Tola can resume active work via resume_work
        with patch('adapters.openrouter.chat_step', side_effect=[call('resume_work')]):
            resumed = self._ask('Let us pick up where we left off on our active PMO work')
        self.assertEqual(resumed.status, 'answered')
        self.assertEqual(resumed.operation['tool'], 'lines')

    def test_live_progress_record_links_chips_and_cross_agent_handoff(self):
        from apps.agents import assistant, assistant_presentation, chat_operations
        from apps.identity import staff, teams
        from tests.helpers import rev
        # 1. Verify live tool progress, clickable project links, and smart next-step chips
        progress_seen = []
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('records', category='projects', topic=''),
                call('calculate', expression='100 + 250'),
                answer('Ogun Fresh Farms is active and total is 350.')]):
            from uuid import uuid4
            turn = assistant.reserve(self.pmo_lead, self.chat.pk, uuid4(), 'Check projects and calculate 100 + 250')
            claimed = assistant.claim_turn(turn.pk)
            _, reply = chat_dialogue.respond(claimed, on_progress=progress_seen.append)
        self.assertIn('Checking projects', progress_seen)
        self.assertIn('Calculating figures', progress_seen)
        self.assertIn('Writing reply', progress_seen)
        self.assertTrue(any(item['url'] == f'/projects/{self.case.pk}' for item in reply.links))
        self.assertTrue(len(reply.suggestions) >= 2)
        # Verify public_result uses live progress label while running
        claimed.stale = False
        claimed.operation = {**(claimed.operation or {}), 'progress': 'Checking projects'}
        live = chat_operations.public_result(claimed)
        self.assertEqual(live['title'], 'Checking projects')
        self.assertEqual(live['status'], 'Checking projects')
        claimed.status = 'answered'
        claimed.save(update_fields=['status'])

        # 2. Verify Pass to Chidi handoff end-to-end when the user has access to both Tola and Chidi
        from apps.core.models import Case
        both_cases = Case.objects.filter(pk__in=[self.home.pk, self.case.pk])
        with patch.object(assistant, 'open_cases', return_value=both_cases):
            self.assertIn('suggest_handoff', {t['function']['name'] for t in chat_dialogue.tools(self.chat)})
            with patch('adapters.openrouter.chat_step', side_effect=[
                    call('suggest_handoff', agent='chidi'),
                    answer('Invoices and QuickBooks balances live with Chidi in Finance. Use Pass to Chidi below.')]):
                handoff_turn = self._ask('Has Ogun Fresh Farms paid their first invoice in QuickBooks?')
            self.assertEqual(handoff_turn.status, 'answered')
            self.assertEqual(handoff_turn.next_work, 'assistant:chidi')
            presented = assistant_presentation.current_turns(
                self.pmo_lead, self.chat, [], [], False, turn_id=handoff_turn.pk)[0]
            self.assertEqual(getattr(presented, 'transfer_agent', None), 'chidi')
            self.assertEqual(getattr(presented, 'transfer_url', None), f'/api/v1/assistant/turns/{handoff_turn.pk}/transfer')
            transferred = assistant.transfer(self.pmo_lead, handoff_turn.pk, 'chidi')
            self.assertEqual(transferred.persona, 'chidi')
            self.assertEqual(transferred.scope, 'department')
            handoff_turn.refresh_from_db()
            self.assertEqual(handoff_turn.transferred_to_id, transferred.pk)

    def test_handoff_requires_origin_scope_at_discovery_display_transfer_and_replay(self):
        from django.core.exceptions import PermissionDenied
        from apps.agents import assistant, assistant_presentation
        from apps.core.models import Case
        outside = [Case.objects.create(tenant=tenant, synthetic=synthetic, kind='project', title='Other')
                   for tenant, synthetic in [('other', True), (self.case.tenant, False)]]
        native = assistant.open_cases
        targets = Case.objects.filter(pk__in=[row.pk for row in outside])
        def access(actor, persona):
            return targets if persona == 'chidi' else native(actor, persona)
        with patch.object(assistant, 'open_cases', side_effect=access):
            self.assertFalse(chat_dialogue._other_agent(self.chat))
            targets = targets | Case.objects.filter(pk=self.case.pk)
            with patch('adapters.openrouter.chat_step', side_effect=[
                    call('suggest_handoff', agent='chidi'), answer('Use Finance.')]):
                row = self._ask('Has Ogun Fresh Farms paid their first invoice in QuickBooks?')
            self.assertEqual(row.next_work, 'assistant:chidi')
            destination = assistant.transfer(self.pmo_lead, row.pk, 'chidi')
            self.assertEqual(destination.case_id, self.case.pk)
            targets = targets.exclude(pk=self.case.pk)
            with self.assertRaises(PermissionDenied):
                assistant.transfer(self.pmo_lead, row.pk, 'chidi')
            visible = assistant_presentation.current_turns(
                self.pmo_lead, self.chat, [], [], False, turn_id=row.pk)[0]
            self.assertFalse(getattr(visible, 'transfer_url', None))

    def test_private_line_answers_are_absent_from_history_and_recall(self):
        from uuid import uuid4
        from apps.agents import chat_operations
        from apps.agents.chat_types import Reply
        secret = 'private-meeting-reference-842'
        for disclosure in ('topic', 'private', None):
            row = self.chat.turns.create(question=secret, operation={'tool': 'lines', 'disclosure': disclosure})
            values = chat_operations._reply_data(row, Reply('Continue', state={'flow': 'start',
                'line': 'pmo-meetings/v1', 'asking': 'purpose'}), 'lines')
            self.chat.turns.filter(pk=row.pk).update(**values)
        session = chat_dialogue.Session(self.chat, str(uuid4()), 'Recall')
        for term in ('', 'prior-1', 'prior-2', 'prior-3', secret):
            self.assertNotIn(secret, str(session.history(term)))

    def test_revocation_during_generation_and_stop_after_source_change(self):
        from uuid import uuid4
        from apps.agents import assistant
        from apps.core.factory_api.agents import _ask
        from apps.core.models import Case
        def change(*args, **kwargs):
            Case.objects.filter(pk=self.case.pk).update(title='Changed during generation')
            return answer('Unverified private information')
        with patch('adapters.openrouter.chat_step') as step:
            responses = iter([call('records', category='projects', topic=''), None])
            step.side_effect = lambda *a, **kw: next(responses) or change()
            held = self._ask('List our active projects')
        self.assertEqual(held.status, 'held')
        self.assertFalse(held.answer)
        with patch('adapters.openrouter.chat_step', side_effect=[
                call('records', category='projects', topic=''), answer('Private project list')]):
            saved = self._ask('List our active projects again')
        self.assertEqual(saved.status, 'answered')
        Case.objects.filter(pk=self.case.pk).update(title='Changed after answer')
        data = _ask(self.chat, self.pmo_lead, {'idempotency_key': uuid4()}, '/stop')['message']
        self.assertEqual(data['status'], 'source_changed')
        self.assertIsNone(data['answer'])

    def test_incomplete_stream_never_enters_storage_or_recall(self):
        from io import BytesIO
        from uuid import uuid4
        from apps.agents import assistant, chat_operations
        from adapters import openrouter
        question = 'Give me an overview of our current projects'
        turn = assistant.reserve(self.pmo_lead, self.chat.pk, uuid4(), question)
        claimed = assistant.claim_turn(turn.pk)
        partial = 'unverified financial conclusion ' * 4
        event = json.dumps({'choices': [{'delta': {'content': partial}}]})
        with patch.object(openrouter, 'open_completion', return_value=BytesIO(('data: ' + event + '\n').encode())):
            assistant.answer_claim(claimed, 'mock/flash')
        turn.refresh_from_db()
        self.assertEqual(turn.status, 'held')
        self.assertFalse(turn.answer)
        self.assertNotIn(partial, str(turn.operation))
        self.assertFalse(chat_operations.verified(turn))
        self.assertFalse(chat_dialogue.Session(self.chat, str(uuid4()), 'Recall').history('unverified'))

    def test_streaming_deltas_stay_private_and_stop_is_idempotent(self):
        import io
        from uuid import uuid4
        from adapters import openrouter
        from apps.agents import assistant, chat_operations
        from apps.core.factory_api.agents import _turn_data

        # 1. Verify SSE streaming flushes progressive deltas cleanly
        sse = (
            b'data: {"id":"gen-1","model":"mock/flash","choices":[{"delta":{"content":"Gross margin is "}}]}\n\n'
            b'data: {"id":"gen-1","model":"mock/flash","choices":[{"delta":{"content":"NGN 7,100,000 (38.38%)."},"finish_reason":"stop"}]}\n\n'
            b'data: [DONE]\n\n'
        )
        deltas = []
        with patch.object(openrouter, 'open_completion', return_value=io.BytesIO(sse)):
            result = openrouter.chat_step('mock/flash', [{'role': 'user', 'content': 'hi'}], [], on_delta=deltas.append)
        self.assertEqual(result['content'], 'Gross margin is NGN 7,100,000 (38.38%).')
        self.assertTrue(len(deltas) >= 1)

        # A legacy worker may already have written provisional text.
        turn = assistant.reserve(self.pmo_lead, self.chat.pk, uuid4(), 'Check projects and summarize everything')
        claimed = assistant.claim_turn(turn.pk)
        claimed.answer = 'Working through your projects...'
        claimed.save(update_fields=['answer'])
        claimed.stale = False
        self.assertIsNone(_turn_data(claimed)['answer'])

        stop_key = uuid4()
        stopped = assistant.reserve(self.pmo_lead, self.chat.pk, stop_key, '/stop')
        self.assertEqual(stopped.pk, claimed.pk)
        self.assertEqual(stopped.status, 'answered')
        self.assertNotIn('Working through your projects...', stopped.answer)
        self.assertIn('Stopped before finishing', stopped.answer)
        self.assertFalse(chat_operations.verified(stopped))
        self.assertFalse(assistant.answer_claim(claimed, 'mock/flash'))
        self.assertFalse(chat_dialogue.Session(self.chat, str(uuid4()), 'Recall').history('prior-1'))
        # Composer is unlocked immediately for a follow-up turn
        next_turn = assistant.reserve(self.pmo_lead, self.chat.pk, uuid4(), 'Explain the project risks')
        self.assertEqual(assistant.reserve(self.pmo_lead, self.chat.pk, stop_key, '/stop').pk, stopped.pk)
        next_turn.refresh_from_db()
        self.assertEqual(next_turn.status, 'queued')
        self.assertNotEqual(next_turn.pk, stopped.pk)
        cancelled = assistant.reserve(self.pmo_lead, self.chat.pk, uuid4(), '/stop')
        self.assertEqual(cancelled.pk, next_turn.pk)
        self.assertIsNone(assistant.claim_turn(next_turn.pk))




