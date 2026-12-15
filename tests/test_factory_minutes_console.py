"""P43 minutes console over the active API, native records and a synthetic extractor."""
from contextlib import contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.pmo.meetings import create_action, record_meeting
from apps.pmo.models import ActionItem, Meeting
from apps.workflows import factory_minutes as flow

from . import test_factory_minutes as support
from .helpers import rev


class FactoryMinutesConsoleTests(TestCase):
    start = support.FactoryMinutesTests.start
    advance = support.FactoryMinutesTests.advance
    fields = support.FactoryMinutesTests.fields
    confirm = support.FactoryMinutesTests.confirm
    rows = support.FactoryMinutesTests.rows
    read_api = support.FactoryMinutesTests.read_api
    post_api = support.FactoryMinutesTests.post_api

    def setUp(self):
        support.FactoryMinutesTests.setUp(self)
        self.client.force_login(self.actor)

    @property
    def api(self):
        return f'/api/v1/work/{self.work.pk}'

    def panel(self):
        return self.read_api(self.api + '/minutes')

    def options(self):
        return self.read_api(f'/api/v1/projects/{self.case.pk}/meetings/options')

    @contextmanager
    def no_business_writes(self):
        def snapshot():
            return {k: v for k, v in self.rows().items() if k != 'django_session'}

        before = snapshot()
        yield
        self.assertEqual(snapshot(), before)

    def new_payload(self, panel):
        fields = self.fields()
        fields.update(occurred_at='2026-11-06T09:30:00+01:00', purpose='Confirm delivery plan',
                      summary='People agreed to confirm the plan and investigate the dependency.',
                      note='I checked the actual speakers and commitments against the selected notes.')
        fields['actions'][0].update(reference='HTTP-ACTION', due_at='2026-11-09T17:00:00+01:00',
                                    reason='Actual human commitment supported by the selected notes.')
        return {'expected_revision': panel['expected_revision'], 'case_revision': panel['case_revision'],
                'extraction_id': panel['extraction_id'], 'minutes': fields}

    def submit(self, data, status=200):
        result = self.post_api(self.api + '/minutes/confirmation', data, status)
        if status == 200:
            self.work.refresh_from_db()
            self.assertEqual(result, {'work_id': self.work.pk, 'state': 'ready', 'revision': data['expected_revision'] + 1})
            self.assertEqual(self.work.revision, result['revision'])
        return result

    def test_suggestion_copies_exact_text_into_a_draft_and_never_records_it(self):
        self.start()
        self.advance()
        extraction = flow.extraction(self.work)
        with self.no_business_writes():
            panel = self.panel()
            self.assertEqual(panel['tola']['state'], 'ready')
            self.assertEqual(panel['extraction_id'], extraction.pk)
            self.assertEqual(panel['notes_evidence_id'], self.notes.pk)
            suggestion = panel['suggestions'][0]
            quote = extraction.result['proposals']['decisions'][0]['quote']
            self.assertIn(quote, self.notes.body)
            self.assertEqual((suggestion['kind'], suggestion['quote'], suggestion['proposed_title'], suggestion['evidence_id']),
                             ('decision', quote, quote, self.notes.pk))
            self.assertTrue(panel['can_confirm'])
            self.assertIsNone(panel['confirmed_meeting_version_id'])
            self.assertIsNone(panel['document'])
            self.assertFalse(panel['review']['can_review'])
            self.assertEqual(panel['review']['verdicts'], [])
            self.assertEqual(self.client.get(self.api + '/invoice-stations').status_code, 404)
        self.assertFalse(Meeting.objects.filter(reference='FORMAL-1').exists())
        self.assertIsNone(flow.confirmation(self.work))

    def test_normal_typed_confirmation_and_readable_minutes_no_write_gets(self):
        self.start()
        self.advance()
        with self.no_business_writes():
            panel = self.panel()
            self.assertEqual(panel['stage'], 'confirmation')
            self.assertIsNone(panel['meeting'])
            self.assertIsNone(panel['earlier'])
            self.assertEqual(panel['actions'], [])
            options = self.options()
            for group in ('participants', 'owners'):
                self.assertIn(self.actor.pk, [option['id'] for option in options[group]])
        data = self.new_payload(panel)
        self.submit(data)
        meeting = Meeting.objects.get(reference='FORMAL-1')
        item = ActionItem.objects.get(reference='HTTP-ACTION')
        self.assertEqual(meeting.current.participant_ids, [self.actor.pk])
        self.assertEqual(item.current.owner_id, self.actor.pk)
        self.assertEqual(timezone.localtime(meeting.current.occurred_at, ZoneInfo('Africa/Lagos')).hour, 9)
        self.assertEqual(timezone.localtime(item.current.due_at, ZoneInfo('Africa/Lagos')).hour, 17)
        self.assertEqual(meeting.current.decisions, data['minutes']['decisions'])
        self.assertEqual(item.current.evidence_id, self.notes.pk)
        receipt = flow.confirmation(self.work)
        self.assertEqual(receipt.actor_id, self.actor.pk)
        self.assertEqual(receipt.data['extraction'], panel['extraction_id'])
        self.assertEqual(receipt.data['head'], panel['source_head_id'])
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        with self.no_business_writes():
            result = self.panel()
            self.assertEqual(result['stage'], 'complete')
            self.assertFalse(result['can_confirm'])
            self.assertEqual(result['confirmed_meeting_version_id'], meeting.current_id)
            self.assertEqual(result['meeting']['purpose'], 'Confirm delivery plan')
            self.assertEqual(result['actions'][0]['id'], item.pk)
            self.assertEqual(result['actions'][0]['status'], 'open')
            version = flow.document(self.work).version
            self.assertEqual(result['document']['version_id'], version.pk)
            self.assertEqual(result['document']['preview'], [
                {'heading': section['heading'], 'text': section['text']} for section in version.payload['sections']
            ])
            self.assertIsNone(result['delivery'])

    def test_selected_suggestions_are_copied_together_without_confirmation(self):
        self.start()
        self.advance()
        with self.no_business_writes():
            panel = self.panel()
            suggestions = panel['suggestions']
            self.assertEqual([row['key'] for row in suggestions], ['decisions-0', 'commitments-0'])
            self.assertEqual([row['quote'] for row in suggestions], self.notes.body.splitlines())
            self.assertEqual([row['proposed_title'] for row in suggestions], self.notes.body.splitlines())
            self.assertIsNone(suggestions[1]['proposed_owner_id'])
            self.assertIsNone(suggestions[1]['proposed_due_on'])
            self.assertEqual(self.panel()['suggestions'], suggestions)
            # The client keeps the draft. Suggestion keys never authorize a write.
            data = self.new_payload(panel)
            for selected in (['decisions-0', 'commitments-0'], ['decisions-0'] * 2, ['decisions-99']):
                with self.subTest(selected=selected):
                    error = self.submit(data | {'selected_suggestions': selected}, 422)
                    self.assertEqual(error['code'], 'invalid_input')
            self.assertIsNone(flow.confirmation(self.work))
            self.assertFalse(ActionItem.objects.exists())

    def test_unknown_commitment_fields_are_explicit(self):
        self.start()
        panel = self.panel()
        self.assertIsNone(panel['extraction_id'])
        data = self.new_payload(panel)
        data['minutes']['actions'][0].update(owner_id=None, due_at=None)
        self.submit(data)
        state = ActionItem.objects.get().current
        self.assertIsNone(state.owner_id)
        self.assertIsNone(state.due_at)
        action = self.panel()['actions'][0]
        self.assertIsNone(action['owner'])
        self.assertIsNone(action['due_at'])

    def test_blank_optional_rows_record_no_invented_decisions_or_actions(self):
        self.start()
        data = self.new_payload(self.panel())
        data['minutes'].update(purpose='Informational meeting', summary='No decisions or commitments were made.',
                               decisions=[], actions=[], participant_ids=[], note='Human confirms there was no agreement to record.')
        self.submit(data)
        version = Meeting.objects.get(reference='FORMAL-1').current
        self.assertEqual(version.decisions, [])
        self.assertEqual(version.participant_ids, [])
        self.assertFalse(ActionItem.objects.exists())

    def test_add_rows_preserves_draft_and_has_no_business_writes(self):
        self.start()
        data = self.new_payload(self.panel())
        fields = data['minutes']
        # Adding and removing draft rows now happens in the client. Incomplete
        # submissions must leave even the valid rows available for correction.
        with self.no_business_writes():
            fields['decisions'].append(dict(fields['decisions'][0], text=''))
            self.assertEqual(self.submit(data, 422)['code'], 'invalid_input')
            fields['decisions'][1]['text'] = 'Second human decision'
            fields['actions'].append(dict(fields['actions'][0], reference='DRAFT', description=''))
            self.assertEqual(self.submit(data, 422)['code'], 'invalid_input')
            self.assertIsNone(self.panel()['meeting'])
        fields['decisions'].pop(0)
        fields['actions'].pop()
        self.submit(data)
        version = Meeting.objects.get(reference='FORMAL-1').current
        self.assertEqual(version.purpose, 'Confirm delivery plan')
        self.assertEqual(version.decisions, fields['decisions'])
        self.assertEqual(ActionItem.objects.get().reference, 'HTTP-ACTION')

    def test_forged_foreign_and_ungranted_selections_never_write(self):
        self.start()
        data = self.new_payload(self.panel())
        other = Case.objects.create(tenant='other-console', kind='project', title='Other synthetic project', synthetic=True)
        person = get_user_model().objects.create_user('other-console-owner')
        for action in ['action.own', 'meeting.participate']:
            Grant.objects.create(case=other, user=person, action=action)
        for action in ['meeting.record', 'action.manage', 'evidence.add']:
            Grant.objects.create(case=other, user=self.actor, action=action)
        notes = add_evidence(self.actor, other.pk, 'meeting_notes', 'Foreign note', 'synthetic:foreign')
        foreign_action = create_action(self.actor, other.pk, 'FOREIGN', 'Foreign commitment', person.pk, None,
                                       notes.pk, 'Actual foreign commitment', rev(other))
        change = add_evidence(self.actor, other.pk, 'change_request', 'Foreign change', 'synthetic:foreign')
        fields = data['minutes']
        decision, action = fields['decisions'][0], fields['actions'][0]
        variants = [
            {'participant_ids': [person.pk]}, {'participant_ids': ['not-an-id']},
            {'actions': [dict(action, owner_id=person.pk)]}, {'existing_action_ids': [foreign_action.pk]},
            {'decisions': [dict(decision, change_evidence_id=change.pk)]},
            {'actions': [dict(action, change_evidence_id=change.pk)]},
            {'decisions': [dict(decision, evidence_id=notes.pk)]}, {'actions': [dict(action, evidence_id=notes.pk)]},
        ]
        with self.no_business_writes():
            choices = self.options()
            for group in ('participants', 'owners'):
                self.assertNotIn(person.pk, [row['id'] for row in choices[group]])
            self.assertTrue({change.pk, notes.pk}.isdisjoint(row['id'] for row in choices['proofs']))
            actions = self.read_api(self.api + '/minutes/action-options')
            self.assertNotIn(foreign_action.pk, [row['id'] for row in actions['items']])
            for changes in variants:
                with self.subTest(changes=changes):
                    self.submit(data | {'minutes': fields | changes}, 422)
            for injection in ({'fields': '{}'}, {'source_head_id': notes.pk}, {'predecessor_id': self.previous.pk},
                              {'extraction_id': 999999}):
                with self.subTest(injection=injection):
                    self.submit(data | injection, 422)

        Grant.objects.filter(case=self.case, user=self.actor, action='action.own').update(active=False)
        with self.no_business_writes():
            self.assertNotIn(self.actor.pk, [row['id'] for row in self.options()['owners']])
            self.submit(data, 422)
        Grant.objects.filter(case=self.case, user=self.actor, action='meeting.record').update(active=False)
        with self.no_business_writes():
            self.assertFalse(self.panel()['can_confirm'])
            self.assertEqual(self.client.get(self.api + '/minutes/action-options').status_code, 403)
            self.assertEqual(self.submit(data, 403)['code'], 'forbidden')

    def test_malformed_dates_counts_and_stale_commands_do_not_write(self):
        self.start()
        data = self.new_payload(self.panel())
        fields = data['minutes']
        variants = [
            {'occurred_at': '2026-11-06T09:30:00'}, {'occurred_at': 'yesterday'},
            {'actions': [dict(fields['actions'][0], due_at='2026-11-06T17:00:00')]},
            {'time_zone': 'UTC'}, {'decisions': fields['decisions'] * 51}, {'actions': fields['actions'] * 51},
            {'actions': 'broken'}, {'decisions-49-text': 'Unsubmitted row'},
        ]
        with self.no_business_writes():
            for changes in variants:
                with self.subTest(changes=list(changes)):
                    self.submit(data | {'minutes': fields | changes}, 422)
            missing = {key: value for key, value in fields.items() if key != 'decisions'}
            self.assertEqual(self.submit(data | {'minutes': missing}, 422)['code'], 'invalid_input')
            self.submit(data | {'expected_revision': data['expected_revision'] + 1}, 422)
            stale = self.submit(data | {'case_revision': data['case_revision'] + 1}, 409)
            self.assertEqual(stale['code'], 'stale_version')

    def test_unchanged_correction_preserves_exact_instant_and_existing_action_state(self):
        self.start()
        fields = self.fields()
        fields['occurred_at'] = '2026-11-06T00:30:58.123456+02:00'
        self.confirm(fields=fields)
        self.advance()
        meeting = Meeting.objects.get(reference='FORMAL-1')
        original = meeting.current.occurred_at
        item = ActionItem.objects.get()
        state, budget = item.current_id, self.work.budget_used
        first = self.panel()
        selected = dict(self.data, meeting_version_id=meeting.current_id)
        self.post_api(self.api + '/corrections', {
            'line': flow.DEFINITION, 'expected_revision': first['expected_revision'], 'case_revision': first['case_revision'],
            'reason': 'Recheck actual attribution without changing commitments', 'source': {'data': selected},
        })
        panel = self.panel()
        self.assertTrue(panel['can_confirm'])
        self.assertNotEqual(panel['source_head_id'], first['source_head_id'])
        self.assertEqual(panel['predecessor_id'], meeting.current_id)
        earlier = panel['earlier']
        instant = datetime.fromisoformat(earlier['occurred_at'])
        self.assertEqual(instant, original)
        self.assertEqual(instant.microsecond, 123456)
        self.assertEqual(instant.astimezone(ZoneInfo('Africa/Lagos')).isoformat(), '2026-11-05T23:30:58.123456+01:00')
        options = self.read_api(self.api + '/minutes/action-options')
        self.assertEqual(options['linked_action_ids'], [item.pk])
        self.assertEqual([(row['reference'], row['current']['id']) for row in options['items']], [('ACTION-1', state)])
        data = self.new_payload(panel)
        data['minutes'] = {
            **earlier, 'decisions': [{'text': text, 'evidence_id': panel['notes_evidence_id'], 'change_evidence_id': None}
                                     for text in earlier['decisions']],
            'actions': [], 'existing_action_ids': options['linked_action_ids'],
            'note': 'Human rechecked source attribution. Original commitments remain unchanged.',
        }
        self.submit(data)
        meeting.refresh_from_db()
        item.refresh_from_db()
        self.assertNotEqual(meeting.current_id, panel['predecessor_id'])
        self.assertEqual(meeting.current.occurred_at, original)
        self.assertEqual(meeting.current.decisions, fields['decisions'])
        self.assertEqual(item.current_id, state)
        self.assertEqual(ActionItem.objects.count(), 1)
        self.assertEqual(self.work.budget_used, budget)
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)

    def test_selected_predecessor_is_not_replaced_by_newer_native_meeting(self):
        self.data['meeting_version_id'] = self.previous.pk
        self.work = flow.start(self.actor, self.case.pk, 'HTTP-EXISTING', 'STATUS-001', self.data, rev(self.case))
        panel = self.panel()
        self.assertEqual(panel['predecessor_id'], self.previous.pk)
        data = self.new_payload(panel)
        newer = record_meeting(self.actor, self.case.pk, 'STATUS-001', 'status', timezone.now(), 'Newer native purpose',
                               'Newer native summary', [], [], self.notes.pk, rev(self.case), self.previous.meeting_id)
        with self.no_business_writes():
            current = self.panel()
            self.assertEqual(current['predecessor_id'], self.previous.pk)
            self.assertEqual(current['source_head_id'], panel['source_head_id'])
            data['case_revision'] = current['case_revision']
            data['minutes']['note'] = 'This request still names the old selected predecessor.'
            self.assertEqual(self.submit(data, 409)['code'], 'meeting_version_stale')
        self.assertEqual(Meeting.objects.get(pk=newer.meeting_id).current_id, newer.pk)
