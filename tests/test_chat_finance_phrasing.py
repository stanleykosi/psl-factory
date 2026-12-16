"""Spoken requests retain the access and decisions of typed Finance station commands."""
from types import SimpleNamespace

from django.test import SimpleTestCase, TestCase

from apps.agents import chat_accounting, chat_lines, chat_operations, chat_processes
from apps.finance.models import FinanceRun, LedgerCheck
from apps.identity.models import Grant
from apps.workflows.models import FactoryWork
from tests import finance_analysis_helpers
from tests.test_chat_accounting import ask as accounts
from tests.test_chat_lines import ask, conversation


class FinancePhrasing(SimpleTestCase):
    def test_staff_requests_reach_the_registered_tool(self):
        room = SimpleNamespace(persona='chidi')
        expected = {
            'accounting': [
                'Here’s the November trial balance.', 'Load the QuickBooks export.',
                'Is this trial balance complete?', 'Which accounts aren’t mapped?',
                'Line up the November trial balance with the accounts workbook.',
            ],
            'lines': [
                'Check ledger reference 2026-11-0457.', 'Review reference 2026-11-0457.',
                'What ledger references are waiting for me?', 'What’s waiting for me on the November accounts?',
                'Start the November asset schedule.', 'Check the asset register.', 'Show me the November asset schedule.',
                'Break down November income by client.', 'Which schedules are missing from the accounts workbook?',
                'Show unit totals.', 'Add payroll to the BU totals.', 'Review the November BU totals.',
                'Review the cash forecast.',
            ],
            'allocations': ['Share the other staff costs by headcount.', 'Prepare the shared-service allocation.'],
            'processes': [
                'Add the accrual and the prepayment.', 'Prepare the notes for November.',
                'Here are the November payroll files.', 'Combine the payroll inputs.', 'Match the payroll to HR.',
                'What’s waiting for me on payroll?',
                'Set up the cash in and out for 13 weeks.', 'Set the opening cash.', 'Match the actuals.',
                'Move the horizon to January.',
            ],
            'reports': [
                'Generate management accounts for November', 'Check cash forecast inputs',
                'Match QuickBooks to the template for November', 'Generate a business unit report',
            ],
            'books': ['Show the QuickBooks trial balance', 'Is this transaction in QuickBooks?', 'Show QuickBooks files'],
            'briefing': ['What do I have left to do?'],
        }
        for tool, questions in expected.items():
            for question in questions:
                with self.subTest(question=question):
                    self.assertEqual(chat_operations._route(room, question, '', {}, []), tool)
                    if tool == 'lines':
                        self.assertTrue(chat_lines.intent(room, question, {}))

    def test_direct_requests_require_the_right_persona_and_a_whole_command(self):
        chidi, tola = SimpleNamespace(persona='chidi'), SimpleNamespace(persona='tola')
        for text in ('Review the cash forecast', 'Check ledger reference TX-1', 'Show unit totals'):
            self.assertFalse(chat_lines.finance_request(tola, text, {}))
            self.assertFalse(chat_lines.finance_request(chidi, text, {'asking': 'note'}))
            self.assertFalse(chat_lines.finance_request(chidi, text, {'attachments': [3]}))
            self.assertFalse(chat_lines.finance_request(chidi, 'Do not ' + text, {}))
        self.assertFalse(chat_accounting.matches(tola, 'Load the QuickBooks export'))
        self.assertFalse(chat_accounting.export_request('Show me the QuickBooks export'))
        self.assertFalse(chat_processes.matches(tola, 'Start November payroll', {}))
        self.assertFalse(chat_processes.matches(chidi, 'Do not start November payroll', {}))
        self.assertEqual(chat_operations._route(chidi, 'Load the QuickBooks export', 'reports', {}, [1]), 'reports')
        self.assertEqual(chat_operations._route(chidi, 'What about last month?', 'reports',
                                                {'kind': 'accounts', 'stage': 'gaps'}, []), 'reports')

    def test_payroll_is_a_scoped_handoff_and_never_a_finance_start(self):
        room = SimpleNamespace(persona='chidi')
        reply = chat_processes.handle(room, 'Start November payroll.', {}, 'test')
        self.assertEqual(reply.state, {'mode': 'guide', 'pid': 'F16'})
        self.assertIn('HR owns', reply.answer)
        self.assertNotIn('Confirm start', reply.suggestions)


class MappingRequests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor, cls.case, cls.proofs, _, _, cls.source, _, _ = finance_analysis_helpers.fixture()
        cls.room = conversation(cls.actor, cls.case, 'chidi')

    def test_supply_the_file_without_claiming_completeness(self):
        offer = accounts(self.room, 'Here’s the October 2026 trial balance.')
        self.assertEqual(offer.upload_case_id, str(self.case.pk))
        self.assertEqual(offer.state['raw']['period'], '2026-10')
        self.assertNotIn('completeness', offer.state['raw'])
        gaps = accounts(self.room, 'Is this trial balance complete?')
        self.assertEqual(gaps.status, 'No matching submission')
        self.assertFalse(FactoryWork.objects.exists())

    def test_coverage_uses_the_signed_in_submitters_declaration(self):
        from tests.test_chat_accounting import FinanceIntake
        details = FinanceIntake.details(self).replace('completeness: complete', 'completeness: partial')
        proposal = accounts(self.room, 'Use an existing trial balance' + details + f"; extract: {self.proofs['financial_input'].pk}")
        held = accounts(self.room, 'Confirm trial balance', proposal)
        status = accounts(self.room, 'Is this trial balance complete?', held)
        self.assertIn('2026-10 · You marked the file as partial.', status.answer)
        self.assertEqual(status.state['receipt_id'], held.state['receipt_id'])

    def test_mapping_requires_the_right_month_then_confirmation_and_rechecks_reads(self):
        wrong = accounts(self.room, 'Line up the November 2026 trial balance with the accounts workbook.')
        self.assertEqual(wrong.status, 'On hold')
        self.assertNotIn('Confirm mapping', wrong.suggestions)
        proposal = accounts(self.room, 'Line up the October 2026 trial balance with the accounts workbook.')
        self.assertIn('Confirm mapping', proposal.suggestions, proposal.answer)
        self.assertFalse(FinanceRun.objects.exists())
        result = accounts(self.room, 'Confirm mapping', proposal)
        check = accounts(self.room, 'Which accounts aren’t mapped?', result)
        self.assertEqual(check.status, 'Mapping check', check.answer)
        self.assertIn('2026-10', check.answer)
        self.assertTrue(chat_accounting.current(self.room, check.state))
        amounts = accounts(self.room, 'Why does this line show 0?', check)
        self.assertIn('unknown amount', amounts.answer)
        self.assertEqual(FinanceRun.objects.count(), 1)
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.read').update(active=False)
        self.assertFalse(chat_accounting.current(self.room, check.state))


class LedgerReferenceRequests(TestCase):
    from tests.test_factory_ledger import FactoryLedgerTests as Fixture
    fixture_factory = staticmethod(Fixture.fixture_factory)
    setUp = Fixture.setUp
    start = Fixture.start
    advance = Fixture.advance

    def test_an_unmatched_external_reference_never_reuses_previous_work(self):
        self.start()
        self.advance()
        room = conversation(self.f['actor'], self.f['case'], 'chidi')
        ref = self.f['v']['source']['source_reference']
        opened = ask(room, f'Check ledger reference {ref}.')
        self.assertEqual(opened.work_id, self.work.pk, opened.answer)
        self.assertIn(ref, opened.answer)
        self.assertTrue(chat_lines.current(room, opened.state))
        for question in ('Review reference 2026-11-0457', f'Show ledger reference #{self.work.pk}'):
            refused = ask(room, question, opened)
            self.assertEqual(refused.status, 'On hold', refused.answer)
            self.assertNotIn(ref, refused.answer)
        self.assertFalse(LedgerCheck.objects.exists())
        Grant.objects.filter(case=self.f['case'], user=self.f['actor'], action='ledger.private.read').update(active=False)
        self.assertFalse(chat_lines.current(room, opened.state))


class PrivateUnitRequests(TestCase):
    from tests.test_factory_bu import FactoryBUTests as Fixture
    setUpTestData = classmethod(Fixture.setUpTestData.__func__)
    start = Fixture.start
    advance = Fixture.advance

    def test_unit_totals_request_never_lists_private_work(self):
        self.start('event', approved=False)
        self.advance()
        room = conversation(self.f['reviewer'], self.f['case'], 'chidi')
        picker = ask(room, 'Show unit totals.')
        self.assertEqual(picker.state.get('asking'), 'private_work', picker.answer)
        self.assertNotIn('option_works', picker.state)
        self.assertTrue(chat_lines.current(room, picker.state))
        packet = ask(room, f'work #{self.work.pk}', picker)
        self.assertEqual(packet.status, 'Finance review', packet.answer)
        self.assertEqual(packet.work_id, self.work.pk)
        self.assertFalse(self.source.reviews.exists())
        Grant.objects.filter(case=self.f['case'], user=self.f['reviewer'], action='bu.private.read').update(active=False)
        self.assertFalse(chat_lines.current(room, packet.state))
