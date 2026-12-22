"""Synthetic service records through Finance's native validators, PostgreSQL and chat."""
import json
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase

from apps.agents import assistant, chat_lines, chat_operations, chat_report_uploads, chat_reports
from apps.agents import chat_service_activity as activity
from apps.agents.assistant_models import AssistantConversation
from apps.agents.chat_line_tools import normal
from apps.agents.upload_views import upload_file
from apps.core.models import Audit, Case
from apps.finance import generation, preparation, report_inputs, revenue
from apps.finance.report_books import Book
from apps.finance.report_layout import Layout
from apps.finance.report_models import ReportAction, ReportEdition, ReportInput, RevenueDecision, RevenueEntry

from . import test_finance_generation as fixtures
from .test_chat_lines import ask


class ActivityRoutingTests(SimpleTestCase):
    def test_only_explicit_service_commands(self):
        for words in ('Chidi, record a service activity', 'Show pending service activities',
                      'Review service activity ACCT-007', 'Return a service fee', 'Accept service fee',
                      'Please capture chargeable activity', 'Log delivery activity'):
            self.assertTrue(activity.command(words), words)
            self.assertTrue(activity.command(normal(words)), words)
        for words in ('Review this report', 'Do not accept service fee ACT', 'Show invoice activity',
                      'What is a service fee?', 'Capture a receipt', 'Confirm fee acceptance',
                      'Show QuickBooks fees', 'Upload sales; evidence: Accept service fee ACT'):
            self.assertFalse(activity.command(words), words)


@patch.dict('os.environ', {'PSL_OPENROUTER_COORDINATION': '0'})
class ServiceActivityTests(TestCase):
    examples = fixtures.GenerationTests
    setUpTestData = classmethod(examples.setUpTestData.__func__)
    supply = examples.supply

    def setUp(self):
        self.examples.setUp(self)
        self.room = AssistantConversation.objects.create(actor=self.member, case=self.case, persona='chidi')
        self.head = AssistantConversation.objects.create(actor=self.lead, case=self.case, persona='chidi')

    def prompt(self, ref='ACT-001', rate='25.75', quantity='12.5', day='2026-01-03'):
        return (f'Record service activity; team: BaaS; service: Verification; date: {day}; customer: Example; '
                f'reference: {ref}; quantity: {quantity}; unit price: {rate}; evidence: Contract C-42 and volume register')

    def record(self, **fields):
        proposal = ask(self.room, self.prompt(**fields))
        self.assertIn('Confirm service activity', proposal.suggestions, proposal.answer)
        return ask(self.room, 'Confirm service activity', proposal)

    def send(self, words, room=None):
        room = room or self.head
        turn = assistant.reserve(room.actor, room.pk, uuid4(), words)
        self.assertEqual(turn.status, 'answered', words)
        self.assertTrue(chat_operations.verified(turn), turn.answer)
        json.dumps(turn.operation)
        return turn

    def test_edit_confirm_and_duplicate_capture_do_not_create_a_sale_or_approval(self):
        proposal = ask(self.room, self.prompt(), hint={'fields': {'quantity': '98', 'rate': '1'}})
        self.assertIn('₦321.88', proposal.answer)
        self.assertTrue(chat_lines.current(self.room, proposal.state))
        unconfirmed = ask(self.room, 'Yes', proposal)
        amended = ask(self.room, 'Change rate to 26.000001', unconfirmed)
        self.assertIn('₦325.00', amended.answer)
        self.assertNotEqual(amended.state['confirmation'], proposal.state['confirmation'])
        self.assertFalse(RevenueEntry.objects.exists())
        receipt = ask(self.room, 'Confirm service activity', amended)
        self.assertEqual(receipt.status, 'Awaiting Finance review', receipt.answer)
        self.assertFalse(chat_lines.current(self.room, amended.state))
        self.assertTrue(chat_lines.current(self.room, receipt.state))
        row = RevenueEntry.objects.get()
        self.assertEqual((row.actor, row.rate, row.quantity), (self.member, Decimal('26.000001'), Decimal('12.5')))
        self.assertEqual(row.evidence, 'Contract C-42 and volume register')
        self.assertEqual(ask(self.room, self.prompt(), receipt).status, 'Already recorded')
        self.assertEqual(RevenueEntry.objects.count(), 1)
        self.assertEqual(Audit.objects.filter(action='finance.activity_received').count(), 1)
        self.assertFalse(ReportInput.objects.exists())
        self.assertFalse(ReportEdition.objects.exists())
        self.assertFalse(RevenueDecision.objects.exists())

    def test_no_price_stays_unknown_and_can_only_be_returned_by_a_lead(self):
        saved = self.record(rate='unknown')
        self.assertEqual(saved.metrics[0]['value'], 'Unknown')
        self.assertIsNone(RevenueEntry.objects.get().rate)
        denied = ask(self.room, 'Accept service fee ACT-001 because I checked the volume')
        self.assertEqual(denied.status, 'Access required')
        denied = ask(self.head, 'Accept service fee ACT-001 because I checked the volume')
        self.assertNotIn('Confirm fee acceptance', denied.suggestions)
        self.assertIn(activity.RETURN, denied.suggestions)
        review = ask(self.head, 'Review service activity ACT-001')
        self.assertIn('Contract C-42', review.answer)
        question = ask(self.head, activity.RETURN, review)
        proposal = ask(self.head, 'Supply the signed pricing schedule', question)
        self.assertIn('Confirm fee return', proposal.suggestions)
        self.assertFalse(RevenueDecision.objects.exists())
        returned = ask(self.head, 'Confirm fee return', proposal)
        self.assertEqual(returned.status, 'Fee returned')
        self.assertTrue(chat_lines.current(self.head, returned.state))
        self.assertFalse(chat_lines.current(self.head, review.state))
        self.assertFalse(RevenueDecision.objects.get().accepted)
        self.assertEqual(RevenueDecision.objects.get().actor, self.lead)
        self.assertEqual(ask(self.head, 'Accept service fee ACT-001 because I found the rate').status, 'Returned')
        self.assertEqual(RevenueDecision.objects.count(), 1)

    def test_explicit_zero_is_a_known_price_and_competing_review_cannot_replace_a_decision(self):
        self.record(rate='0')
        choice = ask(self.head, 'Show pending service activities for January 2026')
        self.assertIn('ACT-001', choice.answer)
        opening = ask(self.head, 'Option 1', choice)
        self.assertIn(activity.REVIEW, opening.suggestions)
        proposal = ask(self.head, 'Accept service fee ACT-001 because The agreement waives this fee')
        self.assertIn('Confirm fee acceptance', proposal.suggestions, proposal.answer)
        self.assertIn('₦0.00', proposal.answer)
        self.assertFalse(chat_lines.current(self.room, proposal.state))
        self.assertFalse(RevenueDecision.objects.exists())
        revenue.decide(self.lead, self.case.pk, RevenueEntry.objects.get().pk,
                       dict(accept=False, reason='Check service terms'))
        self.assertFalse(chat_lines.current(self.head, proposal.state))
        self.assertFalse(chat_lines.current(self.head, choice.state))
        stale = ask(self.head, 'Confirm fee acceptance', proposal)
        self.assertNotEqual(stale.status, 'Fee accepted')
        self.assertFalse(RevenueDecision.objects.get().accepted)

    def test_invalid_fields_unknown_reference_cross_project_and_wrong_persona(self):
        for bad, field in [(dict(rate='-10'), 'rate'), (dict(rate='1.1234567'), 'rate'),
                           (dict(quantity='0'), 'quantity'), (dict(quantity='3.14159'), 'quantity'),
                           (dict(day='2099-01-01'), 'day'), (dict(day='2026-02-29'), 'day')]:
            with self.subTest(bad=bad):
                reply = ask(self.room, self.prompt(**bad))
                self.assertEqual(reply.state['asking'], field, reply.answer)
        self.assertFalse(RevenueEntry.objects.exists())
        self.record()
        wrong = ask(self.head, 'Review service activity ACT-00')
        self.assertEqual(wrong.status, 'No match')
        self.assertNotIn('Example', wrong.answer)
        other = Case.objects.create(title='Other project', tenant=self.case.tenant, kind='project', synthetic=True)
        outsider = AssistantConversation.objects.create(actor=self.lead, case=other, persona='chidi')
        self.assertEqual(ask(outsider, 'Show service activity ACT-001').status, 'No match')
        pmo = AssistantConversation.objects.create(actor=self.lead, case=self.case, persona='tola')
        self.assertFalse(chat_lines.matches(pmo, 'Accept service fee ACT-001'))
        self.assertFalse(RevenueDecision.objects.exists())

    def linked_sales(self):
        self.supply('costs', '2026-01-31,none')
        self.supply('pay', '2026-01-31,none')
        return self.supply('sales', '2026-01-03,S1,Example,baas,verification,BaaS,,,ACT-109')

    def test_report_round_trip_rechecks_pinned_activity_and_resumes_native_preparation(self):
        self.linked_sales()
        preparation.request_run(self.lead, self.case.pk, '2026-01', 'units')
        self.assertTrue(preparation.process())
        self.assertEqual(preparation.check(self.lead, self.case.pk, '2026-01', 'units')['state'], 'waiting')
        report = self.send('Check report inputs for January 2026 business-unit financials')
        self.assertEqual(report.operation['tool'], 'reports')
        self.assertIn(activity.CAPTURE, report.operation['result']['suggestions'])
        team = self.send(activity.CAPTURE)
        self.assertEqual(team.operation['tool'], 'lines')
        self.assertIn('ACT-109', team.answer)
        self.assertNotIn('books', team.operation['state'])
        self.assertEqual(team.operation['state']['case_id'], str(self.case.pk))
        self.send('BaaS')
        self.send('Verification')
        self.send('10')
        self.send('100')
        proposal = self.send('Approved customer rate card RC-7')
        self.assertIn('Confirm service activity', proposal.operation['result']['suggestions'], proposal.answer)
        self.assertEqual(proposal.operation['state']['values']['reference'], 'ACT-109')
        captured = self.send(chat_operations.review_command(proposal))
        self.assertEqual(captured.operation['result']['status'], 'Awaiting Finance review')
        self.assertEqual(RevenueEntry.objects.get().customer, 'Example')
        self.assertFalse(RevenueDecision.objects.exists())
        self.assertFalse(chat_operations.verified(report))
        self.assertTrue(preparation.process())
        self.assertEqual(preparation.check(self.lead, self.case.pk, '2026-01', 'units')['state'], 'waiting')
        pending = self.send(chat_reports.REFRESH)
        self.assertEqual(pending.operation['tool'], 'reports')
        self.assertIn(activity.REVIEW, pending.operation['result']['suggestions'])
        member = self.send('Check report inputs for January 2026 business-unit financials', self.room)
        self.assertNotIn(activity.REVIEW, member.operation['result']['suggestions'])
        self.assertIn(activity.SHOW, member.operation['result']['suggestions'])
        decision = self.send(activity.REVIEW)
        self.assertIn(activity.ACCEPT, decision.operation['result']['suggestions'])
        self.assertIn('₦1,000.00', decision.answer)
        self.send(activity.ACCEPT)
        confirm = self.send('Checked the rate card and delivery register')
        self.assertIn('Confirm fee acceptance', confirm.operation['result']['suggestions'])
        self.assertFalse(RevenueDecision.objects.exists())
        receipt = self.send(chat_operations.review_command(confirm))
        self.assertTrue(RevenueDecision.objects.get().accepted)
        self.assertEqual(receipt.operation['result']['status'], 'Fee accepted')
        self.assertFalse(chat_operations.verified(pending))
        ready = self.send(chat_reports.REFRESH)
        self.assertEqual(ready.operation['tool'], 'reports')
        self.assertEqual(ready.operation['state']['stage'], 'ready', ready.answer)
        self.assertEqual(ready.operation['state']['period'], '2026-01')
        self.assertEqual(ready.operation['state']['case_id'], str(self.case.pk))
        self.assertEqual(ReportInput.objects.filter(source='sales').count(), 1)
        self.assertTrue(preparation.process())
        row = ReportEdition.objects.get()
        self.assertEqual(row.kind, 'units')
        self.assertTrue(row.result['matched_activity'])
        self.assertFalse(ReportAction.objects.exists())
        self.assertEqual(Audit.objects.filter(action='finance.activity_reviewed').count(), 1)

    def test_replaced_sales_record_invalidates_the_open_capture_proposal(self):
        prior = self.linked_sales()
        report = self.send('Check January 2026 management accounts inputs')
        self.assertIn(activity.CAPTURE, report.operation['result']['suggestions'])
        proposed = self.send('Record service activity; unit: BaaS; service: Verification; '
                             'quantity: 10; rate: 100; evidence: Pricing register')
        self.assertIn('Confirm service activity', proposed.operation['result']['suggestions'])
        self.supply('sales', '2026-01-03,S1,Example,baas,verification,BaaS,,,ACT-111', prior=prior)
        self.assertFalse(chat_operations.verified(proposed))
        refusal = self.send(chat_operations.review_command(proposed))
        self.assertEqual(refusal.operation['result']['status'], 'Check again')
        self.assertFalse(RevenueEntry.objects.exists())

    def test_checked_fee_does_not_attest_sales_or_allow_inferred_unit_mapping(self):
        self.record(ref='REF-301')
        proposal = ask(self.head, 'Accept service fee REF-301 because I checked the service record')
        self.assertEqual(proposal.answer.count('REF-301'), 1)
        accepted = ask(self.head, 'Confirm fee acceptance', proposal)
        self.assertEqual(accepted.status, 'Fee accepted', accepted.answer)
        self.assertTrue(RevenueDecision.objects.get().accepted)
        self.assertIn('activity=1', accepted.links[0]['url'])
        run = generation.Run(self.case, '2026-01', 'accounts', self.lead).calculate()
        self.assertTrue(run.missing['sales'])
        self.assertEqual(activity.preflight(run, self.lead), ('', ''))
        self.supply('sales', '2026-01-03,S1,Example,baas,verification,SaaS,,,REF-301')
        run = generation.Run(self.case, '2026-01', 'accounts', self.lead).calculate()
        self.assertIn('classification_ref', ' '.join(run.missing['sales']))
        self.assertEqual(activity.preflight(run, self.lead), ('', ''))
        self.assertFalse(run.result['matched_activity'])
        self.assertFalse(ReportEdition.objects.exists())

    def _fee(self, ref, *, day='2026-01-03', rate='25', accepted=True, customer='Example'):
        row = revenue.capture(self.member, self.case.pk, dict(day=day, unit='BaaS', service='Verification',
                              reference=ref, customer=customer, quantity='8', rate=rate, evidence='Delivery register'))
        if accepted is not None:
            revenue.decide(self.lead, self.case.pk, row['id'], dict(accept=accepted, reason='Checked against contract'))

    def test_optional_checked_sales_input_keeps_only_reference_customer_and_date_until_finance_classifies(self):
        self._fee('00012', rate='0', customer='=1+1')
        self._fee('PENDING', accepted=None)
        self._fee('RETURNED', accepted=False)
        self._fee('LATER', day='2026-01-22')
        self._fee('OTHER-YEAR', day='2025-12-31')
        preflight = self.send('Check business-unit financials as of 15 January 2026')
        self.assertIn(chat_report_uploads.PREFILL, preflight.operation['result']['suggestions'])
        offer = self.send(chat_report_uploads.PREFILL)
        self.assertEqual(offer.operation['state']['sales_candidates'], 1)
        self.assertEqual(offer.operation['result']['status'], 'Incomplete sales input')
        self.assertNotIn('=1+1', json.dumps(offer.operation))
        name, raw = chat_operations.download(offer)
        self.assertEqual(name, 'sales-2026-01-incomplete.xlsx')
        original = SimpleUploadedFile(name, raw)
        self.assertEqual(list(Book(raw).paths), ['Incomplete sales input'])
        rows = report_inputs.read_rows('sales', original, raw)
        self.assertEqual(rows, [report_inputs.columns('sales'),
                                ['2026-01-03', '', '=1+1', '', '', '', '', '', '00012', '']])
        with self.assertRaises(ValidationError):
            report_inputs.parse('sales', '2026-01', original, raw)
        self.assertFalse(ReportInput.objects.exists())
        self.assertFalse(ReportEdition.objects.exists())
        self.assertTrue(Audit.objects.filter(action='finance.report_input_template_exported').exists())
        completed = Layout()
        completed.row('Incomplete sales input', 1, rows[0], True)
        rows[1][1] = 'SALE-A'
        rows[1][3:6] = ['baas', 'verification', 'BaaS']
        completed.row('Incomplete sales input', 2, rows[1])
        supplied = upload_file(self.lead, self.case, SimpleUploadedFile(name, completed.render()))
        attached = dict(offer.operation['state'], attachments=[supplied.pk])
        review = chat_reports.handle(self.head, 'Check this input', attached, str(uuid4()))
        self.assertEqual(review.state['stage'], 'coverage', review.answer)
        self.assertFalse(ReportInput.objects.exists())
        saved = chat_reports.handle(self.head, chat_report_uploads.ATTEST, review.state, str(uuid4()))
        self.assertEqual(saved.status, 'Inputs saved', saved.answer)
        sale = ReportInput.objects.get().records[0]
        self.assertEqual((sale['activity'], sale['rate'], sale['quantity']), ('00012', '', ''))
        self.assertFalse(chat_operations.verified(offer))
        with self.assertRaises(PermissionDenied):
            chat_reports.download(self.head, offer.operation['state'])
        repeated = chat_reports.handle(self.head, chat_report_uploads.PREFILL, saved.state, str(uuid4()))
        self.assertEqual(repeated.status, 'No draft created')
        self.assertFalse(repeated.links)

    def test_new_fee_invalidates_incomplete_sales_input_and_preserves_the_blank_template(self):
        self._fee('PRICED-001')
        self.send('Check January 2026 management accounts inputs')
        blank = self.send('Upload sales')
        name, raw = chat_operations.download(blank)
        self.assertEqual(name, 'sales-2026-01-input.xlsx')
        self.assertEqual(len(report_inputs.read_rows('sales', SimpleUploadedFile(name, raw), raw)), 1)
        offered = self.send(chat_report_uploads.PREFILL)
        self.assertTrue(chat_operations.verified(offered))
        self._fee('PRICED-002')
        self.assertFalse(chat_operations.verified(offered))
        with self.assertRaises(PermissionDenied):
            chat_reports.download(self.head, offered.operation['state'])
        self.assertFalse(ReportInput.objects.exists())
        self.assertFalse(ReportEdition.objects.exists())
