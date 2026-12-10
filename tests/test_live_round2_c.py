"""Live round 2 (10 Dec 2026), group C: the weekly report's snapshot check and the minutes' review request and plain words."""
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.documents.pmo_sections import complete_native_client_sections
from apps.pmo.weekly_client_sources import brief
from apps.workflows import factory_minutes as flow
from apps.workflows.factory_reporting import manifest_current

from .test_minutes_line import MinutesLineTests as Line


class WeeklySnapshotCheckTests(SimpleTestCase):
    taken = '2026-12-08T10:00:00+00:00'
    old = {'meetings': [[1, 10]], 'actions': [[1, 5]], 'milestones': [3], 'issues': [[1, 7]], 'changes': []}

    def later(self, rows_before_snapshot):
        """The version table answers whether any of the moved versions already existed when the snapshot was taken."""
        manager = MagicMock()
        manager.filter.return_value.exists.return_value = rows_before_snapshot
        model = MagicMock(objects=manager)
        return patch('importlib.import_module', return_value=MagicMock(ActionState=model, IssueState=model, ChangeVersion=model))

    def test_the_same_records_are_current(self):
        self.assertTrue(manifest_current(self.old, dict(self.old), self.taken))

    def test_an_issue_changed_after_the_snapshot_does_not_block_the_review(self):
        new = dict(self.old, issues=[[1, 8]], actions=[[1, 5], [2, 9]])
        with self.later(False):
            self.assertTrue(manifest_current(self.old, new, self.taken))

    def test_a_record_changed_before_the_snapshot_still_does(self):
        new = dict(self.old, issues=[[1, 8]])
        with self.later(True):
            self.assertFalse(manifest_current(self.old, new, self.taken))

    def test_a_meeting_or_milestone_in_the_week_must_be_as_drafted(self):
        for new in (dict(self.old, meetings=[[1, 11]]), dict(self.old, milestones=[3, 4]), dict(self.old, meetings=[])):
            with self.later(False):
                self.assertFalse(manifest_current(self.old, new, self.taken))

    def test_a_record_that_was_used_and_is_gone_does_not_pass(self):
        with self.later(False):
            self.assertFalse(manifest_current(self.old, dict(self.old, issues=[]), self.taken))


class WeeklyScopeTests(SimpleTestCase):
    def test_a_long_scope_is_cut_to_one_or_two_sentences(self):
        text = ' '.join(f'Sentence number {n} describes a deliverable in some detail.' for n in range(40))
        out = brief(text)
        self.assertLessEqual(len(out), 300)
        self.assertTrue(out.startswith('Sentence number 0'))
        self.assertLessEqual(out.count('.'), 2)

    def test_a_short_scope_is_kept(self):
        self.assertEqual(brief('A driver app.\n  Two screens.'), 'A driver app. Two screens.')


class MinutesWordsTests(SimpleTestCase):
    def test_a_topic_the_meeting_did_not_cover_says_so_plainly(self):
        out = complete_native_client_sections({}, 'client', [1], 'Not discussed in this meeting.')
        self.assertEqual(out['timeline']['text'], 'Not discussed in this meeting.')
        self.assertNotIn('coverage gap', str(out))

    def test_the_pmo_lead_wait_is_plain(self):
        from django.core.exceptions import ValidationError
        self.assertEqual(flow.finding(ValidationError('A PMO Lead approval of this exact outward projection is required')),
                         'The PMO Lead has not approved these minutes yet.')


class MinutesReviewRequestTests(TestCase):
    setUp = Line.setUp
    start = Line.start
    advance = Line.advance
    fields = Line.fields
    api = Line.api
    read = Line.read
    confirm_minimal = Line.confirm_minimal
    post = Line.post

    def test_a_page_read_just_before_the_factory_moved_the_versions_is_not_refused(self):
        self.start(True)
        self.advance()
        self.client.force_login(self.actor)
        self.confirm_minimal()
        self.advance()
        with patch('apps.pmo.sow_sent.sending_set_up', return_value=False):
            read = self.read()
            self.assertTrue(read['document']['can_request_review'])
            text = ' '.join(part['text'] for part in read['document']['preview'])
            self.assertIn('Not discussed in this meeting.', text)
            self.assertNotIn('coverage gap', text)
            response = self.client.post(self.api('/review-request'), {
                'expected_revision': read['expected_revision'] - 1, 'case_revision': read['case_revision'] - 1,
                'version_id': read['document']['version_id']}, content_type='application/json')
            self.assertEqual(response.status_code, 200, response.content)
            # a draft that is not the current one is still refused
            again = self.client.post(self.api('/review-request'), {
                'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
                'version_id': read['document']['version_id'] + 999}, content_type='application/json')
            self.assertEqual(again.status_code, 422)
