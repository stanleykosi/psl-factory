"""Finance team decisions and month-end evidence through the same controls used on the board."""
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.agents import assistant, chat_finance_desk as desk, chat_lines as lines
from apps.agents.chat_line_tools import normal
from apps.finance import invoices, schedules
from apps.finance.models import InvoiceIssue, ReceivableSnapshot
from apps.identity.models import Grant
from apps.identity.team_models import StaffAssignment, StaffMembership
from apps.policy.schedule_validators import AUTH
from apps.workflows import factory
from tests import factory_helpers, schedule_helpers, settlement_helpers
from tests import test_finance_team_reviews as native
from tests.helpers import admit_department
from tests.obligation_helpers import factory_identified
from tests.test_chat_lines import ask, conversation


class Routing(SimpleTestCase):
    def test_finance_only_and_explicit(self):
        for op, phrase in desk.PROMPTS.items():
            with self.subTest(op=op):
                self.assertEqual(desk.command(normal(phrase)), op)
                self.assertEqual(lines.intent(SimpleNamespace(persona='chidi'), phrase, {}), 'billing')
                self.assertNotEqual(lines.intent(SimpleNamespace(persona='tola'), phrase, {}), 'billing')
        for phrase in ('Review my invoices', 'Approve invoice', 'Record payment', 'Assign a bid',
                       'Read QuickBooks month-end', 'Prepare a month-end report', 'Close this project'):
            self.assertFalse(desk.command(normal(phrase)), phrase)


class FinanceReviewChat(TestCase):
    organisation = native.FinanceTeamReviewTests.organisation
    admit = native.FinanceTeamReviewTests.admit
    nominate = native.FinanceTeamReviewTests.nominate
    api = native.FinanceTeamReviewTests.api
    checked = native.FinanceTeamReviewTests.checked
    decide = native.FinanceTeamReviewTests.decide

    def assignment(self, case, prompt):
        room = conversation(self.ada.user, case, 'chidi')
        listing = ask(room, desk.PROMPTS['reviews'])
        self.assertIn(desk.PROMPTS['assign'], listing.suggestions)
        choices = ask(room, prompt, listing)
        self.assertEqual(choices.state.get('asking'), 'reference', choices.answer)
        members = ask(room, 'Option 1', choices)
        self.assertEqual(members.state.get('asking'), 'to', members.answer)
        self.assertNotIn(self.outsider.user.username, members.answer)
        self.assertIn(self.member.user.username, members.answer)
        unknown = ask(room, self.outsider.user.username, members)
        self.assertEqual(unknown.state.get('asking'), 'to', unknown.answer)
        proposal = ask(room, 'Option 1', members)
        self.assertIn('Confirm review assignment', proposal.suggestions)
        self.assertTrue(lines.current(room, proposal.state))
        self.assertEqual(ask(room, 'yes', proposal).state.get('asking'), 'confirm')
        self.assertFalse(StaffAssignment.objects.filter(case=case).exists())
        return room, proposal

    def test_assign_exact_schedule_and_only_named_member_decides(self):
        f = schedule_helpers.fixture(username='chat-review-schedule')
        self.organisation()
        self.nominate(f['actor'], f['case'], f['e']['policy_decision'], self.member.user)
        schedule_helpers.policy(f, AUTH, dict(independent_reviewer=True, assignments=[
            dict(user_id=self.member.user_id, role='Finance', purposes=['inventory'])]))
        work = schedule_helpers.inventory(f, reference='review-my-stock')
        room, proposal = self.assignment(f['case'], 'Assign a Finance review')
        self.assertIn(work.reference, proposal.answer)
        receipt = ask(room, 'Confirm review assignment', proposal)
        self.assertEqual(receipt.status, 'Review assigned', receipt.answer)
        self.assertTrue(lines.current(room, receipt.state))
        self.assertFalse(lines.current(room, proposal.state))
        ask(room, 'Confirm review assignment', proposal)
        row = StaffAssignment.objects.get(case=f['case'])
        self.assertEqual((row.membership, row.actor, row.schedule), (self.member, self.ada.user, work))
        self.assertFalse(work.reviews.exists())
        self.assertEqual(self.decide(row)['review_id'], schedules.approved(work).pk)

    def test_new_assignment_rechecks_membership_at_confirmation(self):
        f = schedule_helpers.fixture(username='chat-review-revocation')
        self.organisation()
        schedule_helpers.inventory(f, reference='stale-team')
        room, proposal = self.assignment(f['case'], 'Assign a schedule review')
        StaffMembership.objects.filter(pk=self.member.pk).update(active=False)
        self.assertFalse(lines.current(room, proposal.state))
        held = ask(room, 'Confirm review assignment', proposal)
        self.assertNotEqual(held.status, 'Review assigned')
        self.assertFalse(StaffAssignment.objects.filter(case=f['case']).exists())

    def test_assigned_invoice_is_not_issued_or_approved_by_the_lead(self):
        f = factory_helpers.fixture(username='chat-review-invoice')
        self.organisation()
        self.nominate(f['actor'], f['case'], f['evidence']['policy_decision'], self.member.user)
        factory.run_until_wait(f['work'].pk)
        work = factory_identified(f)
        room, proposal = self.assignment(f['case'], 'Assign the invoice review')
        receipt = ask(room, 'Confirm review assignment', proposal)
        self.assertEqual(receipt.status, 'Review assigned', receipt.answer)
        row = StaffAssignment.objects.get(case=f['case'])
        self.assertEqual((row.factory_kind, row.work, row.factory_subject), ('invoice', work, work.invoice_id))
        factory.run_until_wait(work.pk)
        self.assertEqual(self.decide(row)['review_id'], invoices.reviewed(work.invoice).pk)
        self.assertFalse(InvoiceIssue.objects.filter(invoice=work.invoice).exists())

    def test_fixed_asset_schedule_is_assigned_without_touching_its_register(self):
        from apps.core.management.commands._psl_demo_finance_reviewer import reconfirm
        from apps.finance import ppe
        from apps.finance.analysis_models import FinanceRun
        from apps.policy.ppe_validators import AUTH as PPE_AUTH
        from tests import ppe_helpers

        f = ppe_helpers.fixture(username='chat-review-assets')
        case = f['case']
        self.organisation()
        self.nominate(f['actor'], case, f['e']['policy_decision'], self.member.user)
        authority = dict(f['ppe']['authority'])
        authority['assignments'] = [*authority['assignments'],
                                    dict(user_id=self.member.user_id, role='Finance', purposes=['schedule'])]
        ppe_helpers.policy(f, PPE_AUTH, authority)
        reconfirm(lambda text: None, case)
        f['parent'] = FinanceRun.objects.filter(case=case, kind='mapping').order_by('-pk').first()
        schedule = ppe_helpers.prepare(f, reference='chat-review-assets')
        room, proposal = self.assignment(case, 'Assign a fixed asset schedule review')
        self.assertIn(schedule.reference, proposal.answer)
        receipt = ask(room, 'Confirm review assignment', proposal)
        self.assertEqual(receipt.status, 'Review assigned', receipt.answer)
        row = StaffAssignment.objects.get(case=case)
        self.assertEqual(row.schedule, schedule)
        self.assertNotEqual(row.schedule, f['register'])
        self.assertEqual(self.decide(row)['review_id'], ppe.approved(schedule, 'schedule').pk)

    def test_accounting_assignment_uses_the_exact_task_and_review_subject(self):
        from apps.finance import analysis
        from apps.workflows.models import HumanTask
        from tests.factory_accounting_helpers import configured
        from tests.finance_analysis_helpers import METRICS, fixture

        actor, case, proof, _, _, source, template, _ = fixture(
            username='chat-review-accounting', recipient_username='chat-review-accounts-recipient')
        work = configured(actor, case, proof, source, template, METRICS)['work']
        self.organisation()
        self.nominate(actor, case, proof['policy_decision'], self.member.user)
        factory.run_until_wait(work.pk)
        task = HumanTask.objects.filter(case=case, kind='factory_accounting_review', status='open').order_by('pk').first()
        packet = task.context['packet']
        room, proposal = self.assignment(case, 'Assign an accounting review')
        self.assertIn(f'#{task.pk}', proposal.answer)
        receipt = ask(room, 'Confirm review assignment', proposal)
        self.assertEqual(receipt.status, 'Review assigned', receipt.answer)
        row = StaffAssignment.objects.get(case=case)
        self.assertEqual((row.work, row.factory_kind, row.factory_subject), (work, 'accounting', packet['target']))
        factory.run_until_wait(work.pk)
        decision = self.decide(row)
        approval = analysis.current_review(case, packet['purpose'], **{packet['subject'] + '_id': packet['target']})
        self.assertEqual((approval['id'], approval['valid']), (decision['review_id'], True))


class MonthEndChat(TestCase):
    def setUp(self):
        self.actor, self.case, *_ = settlement_helpers.fixture()
        self.room = conversation(self.actor, self.case, 'chidi')
        self.today = timezone.localdate()
        self.month = self.today.strftime('%Y-%m')

    def test_verified_receipts_only_and_unknown_coverage_are_explicit(self):
        opening = ask(self.room, 'Check month-end close')
        self.assertIn('unknown', opening.answer)
        self.assertEqual(opening.state['month'], self.month)
        self.assertTrue(lines.current(self.room, opening.state))
        at = timezone.now().isoformat()
        settlement_helpers.receipt(self.actor, self.case, amount='42.00', received_at=at)
        settlement_helpers.receipt(self.actor, self.case, amount='898.00', verify=False, ref='reported', received_at=at)
        self.assertFalse(lines.current(self.room, opening.state))
        update = ask(self.room, f'Check month-end close for {self.month}')
        self.assertIn('NGN 42.00', update.answer)
        self.assertIn('gross including tax', update.answer)
        self.assertNotIn('898.00', update.answer)
        self.assertFalse(ReceivableSnapshot.objects.exists())
        self.assertTrue(lines.current(self.room, update.state))
        previous = ask(self.room, 'Check month-end close for last month')
        self.assertNotIn('42.00', previous.answer)
        self.assertEqual(previous.state['month'], (self.today.replace(day=1) - timedelta(days=1)).strftime('%Y-%m'))
        self.assertNotIn(desk.PROMPTS['capture'], previous.suggestions)
        Grant.objects.filter(user=self.actor, case=self.case, action='finance.read').update(active=False)
        self.assertFalse(lines.current(self.room, update.state))

    def test_current_day_capture_requires_a_fresh_exact_confirmation(self):
        historical = ask(self.room, 'Capture receivables for last month')
        self.assertEqual(historical.state.get('asking'), 'period', historical.answer)
        proposal = ask(self.room, 'Today', historical)
        self.assertIn('Confirm receivables capture', proposal.suggestions)
        self.assertTrue(lines.current(self.room, proposal.state))
        self.assertEqual(ask(self.room, 'yes', proposal).state.get('asking'), 'confirm')
        self.assertFalse(ReceivableSnapshot.objects.exists())
        confirmed = ask(self.room, 'Confirm receivables capture', proposal)
        self.assertEqual(confirmed.status, 'Capture verified', confirmed.answer)
        self.assertFalse(lines.current(self.room, proposal.state))
        self.assertTrue(lines.current(self.room, confirmed.state))
        ask(self.room, 'Confirm receivables capture', proposal)
        snapshot = ReceivableSnapshot.objects.get(case=self.case)
        self.assertEqual(snapshot.as_of, self.today)
        self.assertIn(f'capture #{snapshot.pk}', confirmed.answer)

    def test_staff_close_reads_only_the_selected_project(self):
        lead, _ = admit_department(self.actor, self.case, 'finance-lead')
        room = conversation(lead, self.case, 'chidi')
        other = factory_helpers.fixture(username='chat-close-other-project')
        factory.run_until_wait(other['work'].pk)
        close = assistant.reserve(lead, room.pk, uuid4(), 'Check month-end close')
        self.assertEqual(close.operation['tool'], 'lines')
        self.assertEqual(close.operation['state'].get('case_id'), str(self.case.pk), close.answer)
        self.assertNotIn('Invoices and delivery', close.answer)
        self.assertNotIn(desk.PROMPTS['capture'], close.operation['result']['suggestions'])
        blocked = assistant.reserve(lead, room.pk, uuid4(), 'Capture today’s receivables')
        self.assertEqual(blocked.operation['result']['status'], 'On hold', blocked.answer)
        self.assertFalse(ReceivableSnapshot.objects.exists())
