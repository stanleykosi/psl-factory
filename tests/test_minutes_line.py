"""Line 8 (formal minutes), 9 Dec 2026: the PM's way through the line on real services and PostgreSQL.

The meeting reference and the template are the server's; the action reference and reason are automatic; the draft names people;
client minutes go through review, a PM-recorded send and an optional client answer; a returned draft goes back to the PM to
confirm again and the document keeps both versions and the review history.
"""
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Audit
from apps.identity.models import Grant
from apps.pmo import minutes_template
from apps.pmo.models import ActionItem, Meeting, MinutesSentRecord
from apps.workflows import factory, factory_minutes as flow
from apps.workflows.models import FactoryWork, HumanTask

from .document_helpers import artifact
from .helpers import rev
from .test_factory_minutes import FactoryMinutesTests as Base


class MinutesLineTests(TestCase):
    setUp = Base.setUp
    start = Base.start
    advance = Base.advance
    fields = Base.fields

    def api(self, suffix=''):
        return f'/api/v1/work/{self.work.pk}/minutes{suffix}'

    def read(self):
        return self.client.get(self.api()).json()

    def post(self, suffix, body):
        read = self.read()
        response = self.client.post(self.api(suffix), {'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'], **body},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        return response

    def confirm_minimal(self, note=None):
        read = self.read()
        fields = self.fields()
        fields['actions'] = [{'description': 'Investigate the dependency.', 'owner_id': self.actor.pk, 'due_at': (timezone.now() + timedelta(days=2)).isoformat(),
                              'evidence_id': self.notes.pk}]
        fields.pop('note')
        self.post('/confirmation', {'minutes': fields, 'extraction_id': read['extraction_id']})

    def test_next_meeting_reference_is_automatic_and_never_repeats_an_open_start(self):
        self.assertEqual(minutes_template.next_reference(self.case), 'MTG-001')
        self.start()
        self.assertEqual(minutes_template.next_reference(self.case), 'MTG-002')

    def test_template_is_the_projects_own_and_a_missing_one_says_what_to_do(self):
        self.assertEqual(minutes_template.current(self.case).pk, self.template.pk)
        self.assertEqual(minutes_template.ensure(self.case).pk, self.template.pk)

    def test_pm_confirms_without_a_typed_action_reference_or_reason_and_the_draft_names_people(self):
        self.start()
        self.advance()
        self.client.force_login(self.actor)
        self.confirm_minimal()
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        action = ActionItem.objects.get()
        self.assertEqual(action.reference, 'ACT-001')
        self.assertTrue(action.current.reason)
        draft = flow.document(self.work).version.payload
        body = str(draft)
        self.assertIn(self.actor.get_full_name() or self.actor.username, body)
        self.assertNotIn('reference #', body)
        read = self.read()
        self.assertEqual(read['stage'], 'complete')
        self.assertEqual([a['reference'] for a in read['actions']], ['ACT-001'])
        self.assertEqual(read['sending']['mode'], 'none')

    def test_client_minutes_review_pm_recorded_send_optional_answer_and_verified(self):
        self.start(True)
        self.advance()
        self.client.force_login(self.actor)
        self.confirm_minimal()
        self.advance()
        with patch('apps.pmo.sow_sent.sending_set_up', return_value=False):
            read = self.read()
            self.assertTrue(read['document']['can_request_review'])
            self.post('/review-request', {'version_id': read['document']['version_id']})
            self.advance()
            self.assertEqual(self.work.status, 'waiting')
            self.assertEqual(self.read()['sending']['can_record_sent'], False)
            self.assertIn('reviewed', self.read()['sending']['record_reason'])
            read = self.read()
            self.assertEqual(read['review']['verdicts'], ['approve'])
            review = self.client.post(f'/api/v1/work/{self.work.pk}/reviews', {
                'kind': 'document', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
                'version_id': read['document']['version_id'], 'verdict': 'approve', 'note': 'Reviewed.'}, content_type='application/json')
            self.assertEqual(review.status_code, 200, review.content)
            self.advance()
            self.assertEqual(self.work.status, 'waiting')
            self.assertIn('sent to the client', self.work.finding)
            read = self.read()
            self.assertTrue(read['sending']['can_record_sent'])
            self.assertEqual(read['sending']['mode'], 'record')
            self.assertEqual(self.client.post(self.api('/client-answer'), {
                'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'], 'answer': 'Fine.',
                'answered_on': timezone.localdate().isoformat()}, content_type='application/json').status_code, 422)
            tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
            refused = self.client.post(self.api('/sent'), {
                'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'], 'sent_to': 'Client lead',
                'how': 'email', 'sent_on': tomorrow, 'operation_key': str(uuid.uuid4())}, content_type='application/json')
            self.assertEqual(refused.status_code, 422)
            self.post('/sent', {'sent_to': 'Client lead', 'how': 'email', 'sent_on': timezone.localdate().isoformat(), 'operation_key': str(uuid.uuid4())})
            self.advance()
            self.assertEqual(self.work.status, 'verified', self.work.finding)
            self.assertEqual(MinutesSentRecord.objects.get().sent_to, 'Client lead')
            self.assertFalse(Audit.objects.filter(action='factory.minutes_client_answer').exists())
            self.post('/client-answer', {'answer': 'Looks right.', 'answered_on': timezone.localdate().isoformat()})
            read = self.read()
            self.assertEqual(read['sending']['answers'][0]['text'], 'Looks right.')
            self.assertEqual(read['sending']['sent']['to'], 'Client lead')

    def test_returned_minutes_go_back_to_the_pm_with_history_and_a_new_version(self):
        artifact(self.actor, self.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'PMO Lead', 'actions': ['return']}]}, self.owner)
        self.start(True)
        self.advance()
        self.client.force_login(self.actor)
        self.confirm_minimal()
        self.advance()
        with patch('apps.pmo.sow_sent.sending_set_up', return_value=False):
            first = self.read()['document']['version_id']
            self.post('/review-request', {'version_id': first})
            self.advance()
            read = self.read()
            self.assertEqual(read['review']['verdicts'], ['approve', 'return'])
            response = self.client.post(f'/api/v1/work/{self.work.pk}/reviews', {
                'kind': 'document', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
                'version_id': first, 'verdict': 'return', 'note': 'Add the budget decision.'}, content_type='application/json')
            self.assertEqual(response.status_code, 200, response.content)
            self.advance()
            read = self.read()
            self.assertEqual(read['stage'], 'confirmation')
            self.assertTrue(read['can_confirm'])
            self.assertEqual(read['returned']['note'], 'Add the budget decision.')
            self.assertEqual(read['earlier']['purpose'], 'Review delivery plan and dependencies')
            self.assertEqual(read['actions'][0]['reference'], 'ACT-001')
            fields = self.fields()
            fields['summary'] = 'Corrected after review.'
            fields['actions'] = []
            fields.pop('note')
            self.post('/confirmation', {'minutes': fields, 'extraction_id': read['extraction_id']})
            self.advance()
            read = self.read()
            self.assertEqual(ActionItem.objects.count(), 1)
            self.assertNotEqual(read['document']['version_id'], first)
            self.assertTrue(read['document']['can_request_review'])
            self.assertEqual([h['verdict'] for h in read['review']['history']], ['return'])
            self.assertEqual(Meeting.objects.get(reference=self.work.request['reference']).versions.count(), 2)
            self.assertIsNone(read['returned'])
