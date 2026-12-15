"""Private, keyset-paged chat history. All projects, people and receipts here are synthetic."""
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.test import Client, TestCase
from django.utils import timezone
from jsonschema import Draft202012Validator, FormatChecker

from apps.agents import assistant
from apps.agents.assistant_models import AssistantConversation, AssistantTurn
from apps.agents.assistant_presentation import open_conversation
from apps.core.factory_api.urls import contract
from apps.identity.models import Grant
from apps.identity.team_models import StaffMembership
from apps.workflows.models import FactoryWork
from tests.helpers import admit_department, rev, setup_case


CHATS = '/api/v1/assistant/conversations'
DETAIL = CHATS + '/{conversation_id}'
ORGANIZE = DETAIL + '/organize'


class HistoryAPI:
    def sign_in(self, actor):
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(actor)
        self.csrf = self.client.get('/api/v1/session').json()['csrf_token']

    def read(self, url, **params):
        response = self.client.get(url, params)
        self.assertEqual(response.status_code, 200, response.content[:500])
        self.assertIn('no-store', response['Cache-Control'])
        return response.json()

    def post(self, url, body, status=200):
        response = self.client.post(url, body, content_type='application/json', HTTP_X_CSRFTOKEN=self.csrf)
        self.assertEqual(response.status_code, status, response.content[:500])
        return response.json()

    def organize(self, room, action, status=200, **fields):
        return self.post(f'{CHATS}/{room.pk}/organize', {'action': action, **fields}, status)

    def thread(self, room, **params):
        return self.read(f'{CHATS}/{room.pk}', compact='1', **params)

    def fill_turns(self, room, count):
        # Existing inert messages share one timestamp to force use of the UUID tiebreaker.
        turns = [AssistantTurn(conversation=room, question=f'History entry {i}', status='held')
                 for i in range(count)]
        AssistantTurn.objects.bulk_create(turns)
        ids = sorted(str(turn.pk) for turn in turns)
        room.turns.filter(pk__in=ids).update(created_at=timezone.now())
        return ids


class PersonalHistoryTests(HistoryAPI, TestCase):
    @classmethod
    def setUpTestData(cls):
        admin, cls.case = setup_case(username='history-admin')
        cls.lead, cls.member = admit_department(admin, cls.case, 'pmo-lead', member=True)

    def setUp(self):
        self.sign_in(self.lead)

    def open_room(self, actor=None):
        return open_conversation(actor or self.lead, 'tola', None, uuid4(), 'department')

    def test_rename_pin_archive_and_restore_are_personal_and_preserve_activity(self):
        room = self.open_room()
        prompt = 'What can I start?'
        turn = assistant.reserve(self.lead, room.pk, uuid4(), prompt)
        self.assertEqual(turn.status, 'answered')
        room.refresh_from_db()
        original_time = room.updated_at
        snapshot = room.turns.values().get()
        first, = self.read(CHATS)['items']
        self.assertEqual(first['topic'], prompt)
        self.assertTrue(first['can_rename'])
        self.assertIsNone(first['custom_title'])
        self.assertFalse(first['pinned'] or first['archived'])

        name = 'A' * 88
        for _ in range(2):
            renamed = self.organize(room, 'rename', name=name)
            self.assertEqual((renamed['topic'], renamed['custom_title']), (name, name))
        self.assertEqual(self.thread(room)['topic'], name)
        self.assertTrue(self.organize(room, 'pin')['pinned'])
        for _ in range(2):
            archived = self.organize(room, 'archive')
            self.assertTrue(archived['archived'])
            self.assertFalse(archived['pinned'])
        self.assertEqual(self.read(CHATS)['items'], [])
        saved, = self.read(CHATS, archived='1')['items']
        self.assertEqual((saved['conversation_id'], saved['topic']), (str(room.pk), name))
        self.assertEqual(self.thread(room)['messages'][0]['id'], str(turn.pk))
        self.organize(room, 'pin', status=422)
        for _ in range(2):
            restored = self.organize(room, 'restore')
            self.assertFalse(restored['archived'] or restored['pinned'])
        self.assertEqual(self.read(CHATS, archived='1')['items'], [])
        self.assertIsNone(self.organize(room, 'rename', name='')['custom_title'])
        current, = self.read(CHATS)['items']
        self.assertEqual((current['topic'], current['updated_at']), (prompt, first['updated_at']))
        room.refresh_from_db()
        self.assertEqual(room.updated_at, original_time)
        self.assertEqual(room.turns.values().get(), snapshot)
        self.assertFalse(FactoryWork.objects.exists())

    def test_pin_order_tracks_first_pin_not_replayed_commands_or_last_message_time(self):
        older, newer = self.open_room(), self.open_room()
        self.organize(newer, 'pin')
        self.organize(older, 'pin')
        newer.refresh_from_db()
        pinned_at = newer.pinned_at
        self.assertIsNotNone(pinned_at)
        self.organize(newer, 'pin')
        newer.refresh_from_db()
        self.assertEqual(newer.pinned_at, pinned_at)
        self.assertEqual([r['conversation_id'] for r in self.read(CHATS)['items']], [str(older.pk), str(newer.pk)])
        for _ in range(2):
            self.assertFalse(self.organize(older, 'unpin')['pinned'])
        self.assertEqual([r['conversation_id'] for r in self.read(CHATS)['items']], [str(newer.pk), str(older.pk)])

    def test_personal_list_keyset_crosses_tied_pins_and_pages_archives_separately(self):
        now = timezone.now()
        def seed(count, age, **fields):
            rooms = [AssistantConversation(actor=self.lead, case=self.case, scope='department',
                                           persona='tola', **fields) for _ in range(count)]
            AssistantConversation.objects.bulk_create(rooms)
            ids = sorted((str(room.pk) for room in rooms), reverse=True)
            AssistantConversation.objects.filter(pk__in=ids).update(updated_at=now - timedelta(days=age))
            return ids

        pins = seed(12, 2, pinned_at=now) + seed(15, 3, pinned_at=now)
        regular = seed(25, 1)
        archives = seed(26, 4, archived_at=now)
        self.open_room(self.member)
        for expected, filters in [(pins + regular, {}), (archives, {'archived': '1'})]:
            for start in range(0, len(expected), 25):
                page = self.read(CHATS, **filters)
                batch = expected[start:start + 25]
                self.assertEqual([r['conversation_id'] for r in page['items']], batch)
                cursor = batch[-1] if start + 25 < len(expected) else None
                self.assertEqual(page['next_before'], cursor)
                if cursor:
                    filters['before'] = cursor
        # A moved record may no longer be used as a cursor for the other view.
        self.assertEqual(self.client.get(CHATS, {'before': archives[0]}).status_code, 404)
        self.assertEqual(self.client.get(CHATS, {'before': pins[0], 'archived': '1'}).status_code, 404)

    def test_organize_checks_csrf_action_shape_and_input_bounds(self):
        room = self.open_room()
        path = f'{CHATS}/{room.pk}/organize'
        self.assertEqual(self.client.get(path).status_code, 405)
        self.assertEqual(self.client.post(path, {'action': 'pin'}, content_type='application/json').status_code, 403)
        for data in ({'action': 'rename'}, {'action': 'rename', 'name': None},
                     {'action': 'rename', 'name': 'X' * 89}, {'action': 'rename', 'name': 'a\0b'},
                     {'action': 'archive', 'name': 'extra'}, {'action': 'delete'},
                     {'action': 'pin', 'actor': self.member.pk}):
            with self.subTest(data=data):
                self.post(path, data, status=422)
        room.refresh_from_db()
        self.assertIsNone(room.custom_title)
        self.assertIsNone(room.pinned_at)
        self.assertIsNone(room.archived_at)
        self.assertEqual(self.organize(room, 'rename', name='  Monthly\n  receipts ')['topic'], 'Monthly receipts')
        self.assertIsNone(self.organize(room, 'rename', name='  ')['custom_title'])

    def test_private_cursors_need_the_same_owner_thread_and_current_role(self):
        room, sibling, foreign = self.open_room(), self.open_room(), self.open_room(self.member)
        own_id, = self.fill_turns(room, 1)
        other_id, = self.fill_turns(sibling, 1)
        foreign_id, = self.fill_turns(foreign, 1)
        for cursor in (str(foreign.pk), str(uuid4())):
            self.assertEqual(self.client.get(CHATS, {'before': cursor}).status_code, 404)
        for cursor in (foreign_id, other_id, str(uuid4())):
            response = self.client.get(f'{CHATS}/{room.pk}', {'compact': '1', 'before': cursor})
            self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.get(f'{CHATS}/{foreign.pk}', {'before': foreign_id}).status_code, 404)
        self.assertEqual(self.thread(room, before=own_id)['messages'], [])
        self.assertEqual(self.client.get(CHATS, {'archived': 'invalid'}).status_code, 422)
        for path in (CHATS, f'{CHATS}/{room.pk}'):
            self.assertEqual(self.client.get(path, {'before': 'invalid'}).status_code, 422)
        self.organize(foreign, 'rename', status=404, name='Not mine')
        self.organize(foreign, 'archive', status=404)
        self.sign_in(self.member)
        self.organize(foreign, 'pin')
        StaffMembership.objects.filter(user=self.member).update(active=False)
        self.sign_in(self.member)
        self.assertEqual(self.read(CHATS)['items'], [])
        self.assertEqual(self.client.get(CHATS, {'before': foreign.pk}).status_code, 404)
        self.assertEqual(self.client.get(f'{CHATS}/{foreign.pk}', {'before': foreign_id}).status_code, 404)
        self.organize(foreign, 'archive', status=404)
        foreign.refresh_from_db()
        self.assertIsNotNone(foreign.pinned_at)
        self.assertIsNone(foreign.archived_at)
        self.assertIsNone(foreign.custom_title)

    def test_earlier_pages_are_ascending_exclusive_and_stable_across_new_messages(self):
        room = self.open_room()
        ids = self.fill_turns(room, 61)
        current = self.thread(room)
        self.assertEqual([item['id'] for item in current['messages']], ids[-30:])
        self.assertEqual(current['earlier_before'], ids[31])
        self.fill_turns(room, 1)
        older = self.thread(room, before=current['earlier_before'])
        self.assertEqual([item['id'] for item in older['messages']], ids[1:31])
        self.assertEqual(older['earlier_before'], ids[1])
        oldest = self.thread(room, before=older['earlier_before'])
        self.assertEqual([item['id'] for item in oldest['messages']], ids[:1])
        self.assertIsNone(oldest['earlier_before'])
        self.assertEqual(self.thread(room, before=ids[31])['messages'], older['messages'])

    def test_history_preserves_the_operation_but_does_not_repeat_its_controls(self):
        room = self.open_room()
        turn = assistant.reserve(self.lead, room.pk, uuid4(), 'What can I start?')
        live, = self.thread(room)['messages']
        self.assertTrue(live['result']['suggestions'])
        self.fill_turns(room, 30)
        cursor = self.thread(room)['earlier_before']
        before = room.turns.filter(pk=turn.pk).values().get()
        older = self.thread(room, before=cursor)
        prior, = older['messages']
        self.assertEqual((prior['id'], prior['answer']), (str(turn.pk), turn.answer))
        self.assertEqual(prior['result']['suggestions'], [])
        self.assertFalse(prior['result']['refresh'])
        self.assertNotIn('upload_case_id', prior['result'])
        self.assertEqual(older['question_options'], [])
        self.assertEqual(older['available_sources'], [])
        self.assertIsNone(older['earlier_before'])
        self.assertEqual(room.turns.filter(pk=turn.pk).values().get(), before)
        self.assertFalse(FactoryWork.objects.exists())

    def test_openapi_describes_history_cursors_and_authenticated_organization(self):
        room = self.open_room()
        paths = contract()['paths']
        for route, names in ((CHATS, {'archived', 'before'}), (DETAIL, {'before', 'compact'})):
            params = paths[route]['get']['parameters']
            self.assertTrue(names <= {p['name'] for p in params if p['in'] == 'query' and not p['required']})
        self.assertTrue(any(p['in'] == 'header' and p['name'] == 'X-CSRFToken' and p['required']
                            for p in paths[ORGANIZE]['post']['parameters']))
        for route, method, data in [(ORGANIZE, 'post', self.organize(room, 'pin')),
                                    (CHATS, 'get', self.read(CHATS)), (DETAIL, 'get', self.thread(room))]:
            schema = paths[route][method]['responses']['200']['content']['application/json']['schema']
            Draft202012Validator(schema, format_checker=FormatChecker()).validate(data)


class HistoryAccessTests(HistoryAPI, TestCase):
    @patch.dict('os.environ', {'OPENROUTER_MODEL': 'history-fixture'})
    def test_former_hr_reader_cannot_see_a_private_title_or_page_from_a_hidden_turn(self):
        from apps.finance import payroll
        from tests.payroll_helpers import fixture, pipeline

        data = fixture()
        actor, case = data['manager'], data['case']
        *_, report = pipeline(data, 'history-receipt')
        payroll.receive_report(actor, case.pk, report.pk, rev(case))
        Grant.objects.create(case=case, user=actor, action='agent.extract')
        hr = Grant.objects.create(case=case, user=actor, action='hrfinance.read')
        self.sign_in(actor)
        room = open_conversation(actor, 'zainab', case, uuid4())
        name = 'Private HR review'
        self.assertEqual(self.organize(room, 'rename', name=name)['custom_title'], name)
        total = assistant.reserve(actor, room.pk, uuid4(), assistant.TOTALS_QUESTION)
        hidden = assistant.reserve(actor, room.pk, uuid4(), 'Private personnel question')
        self.assertEqual(hidden.status, 'queued')
        self.organize(room, 'archive')
        Grant.objects.filter(pk=hr.pk).update(active=False)

        item, = self.read(CHATS, archived='1')['items']
        self.assertEqual((item['topic'], item['last_status']), (assistant.TOTALS_QUESTION, 'answered'))
        thread = self.thread(room)
        self.assertEqual([message['id'] for message in thread['messages']], [str(total.pk)])
        self.assertIsNone(thread['earlier_before'])
        for result in (item, thread, self.organize(room, 'restore')):
            self.assertFalse(result['can_rename'])
            self.assertIsNone(result['custom_title'])
            self.assertNotIn(name, str(result))
            self.assertNotIn(hidden.question, str(result))
        self.organize(room, 'rename', status=403, name='Replacement')
        self.assertEqual(self.client.get(f'{CHATS}/{room.pk}', {'before': hidden.pk}).status_code, 404)
        room.refresh_from_db()
        self.assertEqual(room.custom_title, name)

    @patch.dict('os.environ', {'OPENROUTER_MODEL': 'history-fixture'})
    def test_older_transfer_and_draft_remain_readable_without_starting_or_reproposing_work(self):
        from adapters.commercial_intake import FIELDS as COMMERCIAL_SOURCES
        from apps.documents.contracts import digest
        from tests.factory_helpers import fixture

        data = fixture(username='history-project')
        actor, case = data['actor'], data['case']
        self.sign_in(actor)
        room = open_conversation(actor, 'tola', case, uuid4())
        requirements = next(source for source in assistant.tool_context(room)[0]
                            if source['label'] == 'Commercial requirements')

        def answer(question, next_work, focus=''):
            turn = assistant.reserve(actor, room.pk, uuid4(), question, focus)
            output = {'answer': question + ' Reviewed.', 'citations': ['S1'], 'next_work': next_work}
            with patch('adapters.openrouter.answer', return_value=output):
                assistant.answer_claim(assistant.claim_turn(turn.pk), 'history-fixture')
            return turn

        transfer = answer('Which milestone can Finance invoice?', 'assistant:chidi')
        draft = answer('Prepare commercial work', 'commercial/v1', digest(requirements))
        offered = {item['id']: item for item in self.thread(room)['messages']}
        self.assertEqual(offered[str(transfer.pk)]['transfer_agent'], 'chidi')
        self.assertTrue(offered[str(draft.pk)]['draft_url'])
        self.fill_turns(room, 30)
        active_work = set(FactoryWork.objects.values_list('pk', flat=True))
        earlier = self.thread(room, before=self.thread(room)['earlier_before'])
        self.assertEqual({item['id'] for item in earlier['messages']}, {str(transfer.pk), str(draft.pk)})
        for message in earlier['messages']:
            self.assertEqual(message['answer'], offered[message['id']]['answer'])
            self.assertIsNone(message['draft_url'])
            self.assertIsNone(message['transfer_url'])
            self.assertNotIn('transfer_agent', message)
        self.assertEqual(set(FactoryWork.objects.values_list('pk', flat=True)), active_work)
        self.assertFalse(AssistantConversation.objects.filter(persona='chidi').exists())
        self.assertFalse(draft.draft_versions.exists())

        # Start only a freshly requested draft. Organizing the chat must leave that work untouched.
        draft = answer('Prepare a fresh commercial request', 'commercial/v1', digest(requirements))
        base = f'/api/v1/assistant/turns/{draft.pk}'
        options = self.read(base + '/draft-options')
        fields = {**dict.fromkeys(COMMERCIAL_SOURCES), 'reference': 'Reviewed request',
                  'requirements': requirements['record']['pk'], 'predecessor': options['predecessor_id']}
        body = {'line': 'commercial/v1', 'case_revision': options['case_revision'], 'draft_version': None,
                'draft': fields}
        saved = self.post(base + '/draft', body)
        work_id = self.post(base + '/start', {**body, 'draft_version': saved['draft_version'],
                                               'background': True})['work_id']
        work = FactoryWork.objects.filter(pk=work_id).values().get()
        for action in ('pin', 'archive', 'restore'):
            self.organize(room, action)
        draft.refresh_from_db()
        self.assertEqual(draft.started_work_id, work_id)
        self.assertEqual(draft.started_draft.number, saved['draft_version'])
        self.assertEqual(FactoryWork.objects.filter(pk=work_id).values().get(), work)
        self.assertEqual(set(FactoryWork.objects.values_list('pk', flat=True)), active_work | {work_id})
        self.assertFalse(AssistantConversation.objects.filter(persona='chidi').exists())
