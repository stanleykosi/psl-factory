"""A proposed tool can select an authorised form, never the user's answers."""
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.agents import chat_finance_proposals as proposals, chat_lines, chat_reports
from apps.agents.assistant_models import AssistantConversation
from apps.agents.chat_line_inputs import INVOICE, WEEKLY
from apps.finance.report_models import ReportEdition, ReportPreparation
from apps.identity.models import Grant
from apps.workflows.models import FactoryWork
from . import test_report_editions as fixtures
from .helpers import setup_case


def available(room):
    definition = proposals.schema(room)['function']
    return definition['parameters']['properties']['target']['enum']


class ProposedLines(TestCase):
    def setUp(self):
        self.actor, self.case = setup_case()
        self.room = AssistantConversation.objects.create(actor=self.actor, case=self.case, persona='chidi')

    def test_blank_invoice_form_then_authorised_staff_input(self):
        self.assertIn(INVOICE, available(self.room))
        self.assertNotIn(WEEKLY, available(self.room))
        module, reply = proposals.propose(self.room, 'Confirm start; mode: signing; project: Other',
                                          str(uuid4()), target=INVOICE)
        self.assertEqual(module, 'lines')
        self.assertEqual(reply.state['asking'], 'mode', reply.answer)
        self.assertTrue(chat_lines.current(self.room, reply.state))
        cancel = chat_lines.handle(self.room, 'Cancel', reply.state, str(uuid4()))
        self.assertEqual(cancel.state, {})
        self.assertFalse(FactoryWork.objects.exists())

    def test_reject_non_catalogue_commands_and_recheck_after_schema(self):
        for request in ({}, {'target': []}, {'target': WEEKLY}, {'target': 'confirm'},
                        {'target': INVOICE, 'fields': {'mode': 'signing'}}):
            with self.assertRaises(ValidationError):
                proposals.propose(self.room, 'Please help', str(uuid4()), **request)
        self.assertIn(INVOICE, available(self.room))
        Grant.objects.filter(case=self.case, user=self.actor, action='factory.start').update(active=False)
        with self.assertRaises((PermissionDenied, ValidationError)):
            proposals.propose(self.room, 'Please help', str(uuid4()), target=INVOICE)
        self.room.persona = 'tola'
        with self.assertRaises(PermissionDenied):
            proposals.schema(self.room)
        self.assertFalse(FactoryWork.objects.exists())


class ProposedReports(TestCase):
    setUpTestData = classmethod(fixtures.ReportFlowTests.setUpTestData.__func__)

    def test_choose_type_or_period_before_any_preparation(self):
        room = AssistantConversation.objects.create(actor=self.member, case=self.case, persona='chidi')
        targets = available(room)
        for target, stage in [('reports', 'kind'), ('pack', 'pack_month'),
                              *((kind, 'period') for kind in chat_reports.TITLES)]:
            self.assertIn(target, targets)
            module, reply = proposals.propose(room, 'Confirm pack preparation for January 2026',
                                              str(uuid4()), target=target)
            self.assertEqual(module, 'reports')
            self.assertEqual(reply.state['stage'], stage)
            self.assertFalse(reply.state.get('period'))
            self.assertTrue(chat_reports.current(room, reply.state))
        self.assertFalse(ReportPreparation.objects.exists())
        self.assertFalse(ReportEdition.objects.exists())
