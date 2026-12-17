"""The department Finance Lead's invoice card uses current, read-only facts."""
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.agents import assistant, chat_briefing, chat_line_invoice_state as view, chat_lines as lines
from apps.agents.assistant_models import AssistantConversation
from apps.agents.chat_line_tools import Unavailable, invoke
from apps.core.factory_api import work_tracking
from apps.core.read_observation import read_observation
from apps.finance import invoice_sends, payment_records
from apps.identity import teams
from apps.identity.team_models import StaffMembership
from tests import test_finance_lead_invoice_permissions as roles, test_psl_invoice_rules as rules
from tests.test_chat_lines import ask


@override_settings(**rules.EMAIL)
class InvoiceSummary(roles.FinanceLeadInvoiceLine, TransactionTestCase):
    @read_observation
    def assert_briefing(self, room, row, *, outstanding):
        self.assertEqual(row.status, 'verified')
        cases = chat_briefing._scope(room)
        items = []
        self.assertEqual(chat_briefing._lines(room, cases, items), (False, 0))
        self.assertEqual(items, [])
        allowed = {str(pk) for pk in cases.values_list('pk', flat=True)}
        chat_briefing._finance(room, cases, allowed, items)
        invoices = [item for item in items if item['kind'] == 'invoice']
        if outstanding:
            self.assertEqual(len(invoices), 1)
            self.assertIn(row.invoice.invoiceissue.number.number, invoices[0]['text'])
            self.assertNotIn(row.invoice.reference, invoices[0]['text'])
        else:
            self.assertEqual(invoices, [])

    def test_paid_department_card_matches_the_full_stations_with_fewer_queries_and_no_writes(self):
        data, coverage, lead = self.production()
        case = data['case']
        row = self.drafted(self.start(lead, data, coverage, None, 'INV-STATUS'))
        issue = self.approve(lead, row)
        room = AssistantConversation.objects.create(actor=lead, case=assistant.open_anchor(lead, 'chidi'),
                                                    persona='chidi', scope='department')
        initial = ask(room, 'Review my invoices')
        self.assertEqual(initial.state.get('invoice_target'), [row.invoice_id, issue.pk], initial.answer)
        self.assertIn('Record invoice payment', initial.suggestions)
        from uuid import uuid4
        from django.core.exceptions import PermissionDenied
        from apps.agents import chat_dialogue
        session = chat_dialogue.Session(room, uuid4(), 'What can we bill them for next?')
        args = dict(category='invoice', topic='current_project')
        with self.assertRaises(PermissionDenied):
            session.invoke('records', args)
        session.invoice_case = initial.state['case_id']
        facts = session.invoke('records', args)
        self.assertIn('coverage', facts)
        self.assertEqual(facts['total_in_scope'], 0)
        project = AssistantConversation.objects.create(actor=lead, case=case, persona='chidi', scope='project')
        scoped = chat_dialogue.Session(project, uuid4(), 'What can we bill them for next?')
        scoped.invoice_case = initial.state['case_id']
        self.assertEqual(scoped.invoke('records', args)['total_in_scope'], 1)
        self.assertIn('ready_to_bill', facts)
        self.assertTrue(chat_dialogue.current(room, dict(evidence=session.guards)))
        for name in (row.invoice.reference, issue.number.number):
            chosen = ask(room, f'Review my invoices; project: {name}')
            self.assertEqual(chosen.work_id, row.pk, chosen.answer)
            self.assertIn(issue.number.number, chosen.answer)
        self.assert_briefing(room, row, outstanding=True)
        today = timezone.localdate()
        invoice_sends.record_sent(lead, case.pk, issue.pk, 'by_hand', 'Client finance office', today)
        payment_records.record(lead, case.pk, issue.pk, '2000000.00', today, 'Bank transfer', 'INV-STATUS-1')
        self.assert_briefing(room, row, outstanding=True)
        payment_records.record(lead, case.pk, issue.pk, '4237000.00', today, 'Bank transfer', 'INV-STATUS-2')
        self.assert_briefing(room, row, outstanding=False)

        # Fresh users, same work, and the original native reads for comparison.
        room.actor = roles.fresh(lead)
        with CaptureQueriesContext(connection) as review:
            result = ask(room, 'Review my invoices')
        self.assertEqual(result.status, 'Paid', result.answer)
        self.assertIn('Client finance office', result.answer)
        self.assertNotIn('Record invoice payment', result.suggestions)
        self.assertEqual(result.metrics[-1]['value'], 'NGN 0.00')
        with CaptureQueriesContext(connection) as replay:
            self.assertTrue(lines.current(room, result.state))
        with CaptureQueriesContext(connection) as history:
            timeline = ask(room, 'Show invoice history', result)
        with CaptureQueriesContext(connection) as handoff:
            self.assertEqual(view.resolve(room, result.state), (str(case.pk), issue.pk))
            with self.assertRaises(Unavailable):
                view.resolve(room, dict(result.state, invoice_target=[row.invoice_id, None]))
        room.actor = roles.fresh(lead)
        with CaptureQueriesContext(connection) as full:
            tracking = invoke(room.actor, work_tracking.tracking, row.pk)
            self.assertFalse(tracking['uncertain_effects'])
            panel = view.read(room, row)
            expected = view.card(room, row, panel)
        self.assertEqual(result, expected)
        self.assertEqual(timeline, view.card(room, row, panel, history=True))
        self.assertIn('NGN 4,237,000.00 allocated', timeline.answer)
        for query in [*review, *replay, *history, *handoff]:
            self.assertNotRegex(query['sql'], r'(?i)^\s*(?:INSERT|UPDATE|DELETE|MERGE)\b')
        self.assertLess(len(review) * 2, len(full))
        self.assertLess(len(replay), len(review))
        self.assertLess(len(history) * 2, len(full))
        self.assertLess(len(handoff), len(full))

        teams.revoke(self.setup, self.home.pk, StaffMembership.objects.get(user=lead, active=True).pk,
                     'Finance role revoked for the test')
        room.actor = roles.fresh(lead)
        self.assertFalse(lines.current(room, result.state))
        denied = ask(room, 'Review my invoices')
        self.assertNotIn(issue.number.number, denied.answer)
        self.assertFalse(denied.metrics)
