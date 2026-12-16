"""The release guide leads to existing work and never creates a background gate."""
from types import SimpleNamespace
from uuid import uuid4

from django.test import SimpleTestCase, TestCase, TransactionTestCase

from apps.agents import assistant, chat_processes as guide, chat_operations
from apps.agents.assistant_models import AssistantConversation
from apps.agents.assistant_presentation import open_conversation
from apps.workflows.models import FactoryWork, NativeStation
from tests import planning_helpers, test_assistant_open_conversation as base
from tests.native_station_helpers import KeepsHandoffs, start_station
from tests.process_role_helpers import role_accounts


class ProcessMapTests(SimpleTestCase):
    def test_finance_outputs_cover_all_sources_without_hidden_review_gates(self):
        from apps.workflows import native_stations
        from apps.workflows.process_triggers import TRIGGERS
        from apps.core.factory_api.intake import STARTS
        # A dependency map, not an assertion that starting a report runs every branch.
        paths = {
            'accounts': set(range(1, 14)) | {33},
            'units': set(range(14, 28)) | {3, 4, 9, 11, 35, 44},
            'receivables': {2, 30, 32},
            'forecast': set(range(36, 44)) | {32},
            'invoice': {28, 29, 30, 31, 33, 34, 45},
            'collections': {30, 32, 41},
        }
        catalogue = guide.catalogue('chidi')
        covered = {f'F{i:02d}' for path in paths.values() for i in path}
        self.assertEqual(covered, set(catalogue))
        direct = {pid for pid, (_, _, event) in catalogue.items() if event}
        self.assertEqual(direct, set(TRIGGERS).intersection(covered))
        self.assertTrue(direct <= native_stations.no_handoff_processes())
        for pid in covered - direct:
            self.assertIn(catalogue[pid][1], STARTS, pid)

    def test_each_process_is_in_one_role_and_the_current_source_scope(self):
        self.assertEqual(set(guide.catalogue('chidi')), {f'F{x:02d}' for x in range(1, 46)})
        self.assertEqual(set(guide.catalogue('tola')), {f'P{x:02d}' for x in range(1, 64)})
        self.assertEqual(guide.catalogue('zainab'), {})
        count = 0
        for name in ('tola', 'chidi'):
            chat = SimpleNamespace(persona=name)
            for pid, (title, line, native) in guide.catalogue(name).items():
                self.assertTrue(title)
                self.assertEqual(chat_operations._route(chat, 'Explain ' + pid, '', {}, []), 'processes')
                self.assertTrue(guide.matches(chat, 'Track ' + pid, {}))
                if native:
                    count += 1
                    self.assertTrue(guide.trigger_guide(pid)['screen'])
        self.assertEqual(count, 63)
        self.assertEqual(guide.line_request(SimpleNamespace(persona='chidi'), 'Start P50'), '')
        self.assertEqual(guide.line_request(SimpleNamespace(persona='chidi'), 'Start F01'), 'Record a ledger source')
        self.assertEqual(guide.line_request(SimpleNamespace(persona='tola'), 'Start P34'), 'Complete a milestone')
        self.assertFalse(guide.line_request(SimpleNamespace(persona='chidi'), 'do not start F01'))

    def test_no_synthetic_record_outside_a_supported_request(self):
        room = SimpleNamespace(persona='tola')
        for prompt in ['Show PMO processes', 'All 63 processes', 'Show department handoffs', 'P42']:
            self.assertTrue(guide.matches(room, prompt, {}), prompt)
        for prompt in ['Start an issue', 'Client case P54 is missing', 'Show work #712', 'Register an engagement']:
            self.assertFalse(guide.matches(room, prompt, {}), prompt)


class ConversationalGuideTests(TestCase):
    setUpTestData = classmethod(base.OpenConversationTests.setUpTestData.__func__)
    admitted = classmethod(base.OpenConversationTests.admitted.__func__)

    def test_process_list_selection_and_no_insert_from_trigger_guide(self):
        room = open_conversation(self.lead, 'tola', None, uuid4(), 'department')
        before = (FactoryWork.objects.count(), NativeStation.objects.count())
        def ask(prompt):
            msg = assistant.reserve(self.lead, room.pk, uuid4(), prompt)
            self.assertEqual(msg.status, 'answered', prompt)
            return msg
        first = ask('Show all processes')
        self.assertEqual(first.operation['result']['metrics'][0]['value'], '63')
        self.assertIn('P01', first.answer)
        self.assertIn('P09', ask('Next page').answer)
        guide_entry = ask('1')
        self.assertTrue(guide_entry.operation['result']['status'].startswith('P09'))
        self.assertIn('no separate review', ask('Track P17').answer)
        self.assertIn('Start P50', ask('Explain P50').operation['result']['suggestions'])
        operation = ask('Start P50')
        self.assertEqual(operation.operation['tool'], 'lines')
        self.assertEqual((FactoryWork.objects.count(), NativeStation.objects.count()), before)
        self.assertIn('in this department', ask('Explain F12').answer)


class RegisteredHandoff(KeepsHandoffs, TransactionTestCase):
    def test_existing_source_event_is_read_and_stale_scope_is_hidden(self):
        setup = planning_helpers.fixture()
        item = start_station(self, 'P17', setup['packet'])
        members = role_accounts(setup['c'])
        person = members['pmo_member']
        chat = AssistantConversation.objects.create(actor=person, case=setup['c'], persona='tola')
        overview = guide.handle(chat, 'Track P17', {}, str(uuid4()))
        self.assertIn(f'Handoff #{item.pk}', overview.answer)
        handoff = guide.handle(chat, 'Show handoff #' + str(item.pk), {}, str(uuid4()))
        self.assertTrue(guide.current(chat, handoff.state))
        self.assertIn('no verified receiving record', handoff.answer)
        outside = AssistantConversation.objects.create(actor=person, case=setup['c'], persona='chidi')
        self.assertFalse(guide.current(outside, handoff.state))
