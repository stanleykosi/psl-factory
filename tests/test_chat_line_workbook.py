"""Issue workbooks from a private .xlsx or an organisation connection. Only transport is simulated."""
import os
from unittest.mock import patch

from apps.agents import chat_lines
from apps.identity.models import Grant
from apps.pmo.models import Issue, IssueFollowUp, IssueWorkbookLink
from apps.workflows.models import FactoryWork
from tests import test_issue_follow_up as native
from tests.helpers import setup_case
from tests.test_chat_lines import ask, conversation
from tests.test_issue_workbook_template import build_sample_tracker_xlsx
from tests.upload_helpers import stored_upload


class Trackers(native.Base):
    def setUp(self):
        super().setUp()
        self.room = conversation(self.actor, self.case, 'tola')

    def test_scoped_excel_preview_and_followup_without_double_import(self):
        actor, case = setup_case(username='other-project')
        content = build_sample_tracker_xlsx(include_issue_id=True, include_project=True)
        foreign = stored_upload(self, case, actor, 'foreign.xlsx', content)
        upload = stored_upload(self, self.case, self.actor, 'project.xlsx', content)
        prompt = ask(self.room, 'Import issues from Excel; project reference: ClientA')
        self.assertEqual(prompt.upload_case_id, str(self.case.pk), prompt.answer)
        self.assertTrue(any(item['url'].endswith('/issues/template') for item in prompt.links))
        wrong = ask(self.room, 'here', prompt, files=[foreign.pk])
        self.assertEqual(wrong.status, 'Access required', wrong.answer)
        review = ask(self.room, 'Confirm issue import', prompt, files=[upload.pk])
        self.assertIn('3 matched', review.answer)
        self.assertIn('Confirm issue import', review.answer)
        self.assertTrue(chat_lines.current(self.room, review.state))
        self.assertTrue(chat_lines.needs_worker(self.room, 'Confirm issue import', review.state))
        self.assertFalse(Issue.objects.exists())
        no = ask(self.room, 'yes', review)
        self.assertFalse(Issue.objects.exists())
        with patch('adapters.case_uploads.put', side_effect={}.__setitem__):
            saved = ask(self.room, 'Confirm issue import', no)
        self.assertEqual(saved.status, 'Imported', saved.answer)
        self.assertEqual(Issue.objects.filter(case=self.case).count(), 3)
        self.assertFalse(Issue.objects.filter(reference='ISS-999').exists())
        self.assertTrue(FactoryWork.objects.filter(case=self.case, definition='pmo-issues/v1').exists())
        self.assertFalse(chat_lines.current(self.room, review.state))
        again = ask(self.room, 'Confirm issue import', review)
        self.assertIn('details changed', again.answer)
        self.assertEqual(Issue.objects.count(), 3)

    def test_private_import_loses_authority_after_preview(self):
        upload = stored_upload(self, self.case, self.actor, 'issues.xlsx', build_sample_tracker_xlsx())
        prompt = ask(self.room, 'Import issue workbook; project filter: skip')
        proposal = ask(self.room, 'uploaded', prompt, files=[upload.pk])
        self.assertIn('Confirm issue import', proposal.answer)
        Grant.objects.filter(case=self.case, user=self.actor, action='issue.manage').update(active=False)
        self.assertFalse(chat_lines.current(self.room, proposal.state))
        denied = ask(self.room, 'Confirm issue import', proposal)
        self.assertEqual(denied.status, 'Access required', denied.answer)
        self.assertFalse(Issue.objects.exists())

    def test_manual_issue_optional_engineers_and_external_record(self):
        review = ask(self.room, 'Log an issue; title: Blank view; kind: Bug; owner: human; '
                     'next step: Reproduce; evidence: requirements; note: Seen in QA; severity: low; '
                     'module: Reports; description: No rows visible; engineers: human; Jira: ENG-17; opened on: yesterday')
        self.assertIn('Confirm start', review.answer)
        saved = ask(self.room, 'Confirm start', review)
        self.assertTrue(saved.work_id, saved.answer)
        state = Issue.objects.get(case=self.case).current
        self.assertEqual((state.module, state.description, state.jira_ticket, state.assigned_engineer),
                         ('Reports', 'No rows visible', 'ENG-17', 'human'))
        self.assertTrue(state.date_opened)

    @patch.dict(os.environ, native.CONNECTION)
    def test_native_connection_read_and_confirmed_link_sync_and_failure(self):
        def provider(url, auth):
            self.assertEqual(auth, 'PSL_PMO_FEED_AUTH_TEST')
            if '/shares/' in url:
                return {'name': 'Support.xlsx', 'id': 'synthetic-item', 'parentReference': {'driveId': 'synthetic-drive'}}
            if url.endswith('/workbook/worksheets'):
                return {'value': [{'name': 'Issues'}]}
            return {'values': [native.HEADER, ['TRACK-1', '', 'Sample problem', 'Investigate', 'Bug',
                                               'Open', self.actor.username, '2026-12-01', '', '']]}

        with patch('adapters.pmo_trackers.read_json', side_effect=provider) as graph:
            read = ask(self.room, 'Show issue workbook')
            self.assertIn('Link issue workbook', read.suggestions, read.answer)
            prompt = ask(self.room, 'Link issue workbook', read)
            review = ask(self.room, 'https://sample.sharepoint.com/team/issues.xlsx', prompt)
            self.assertIn('Confirm workbook link', review.answer)
            self.assertNotIn('/team/issues.xlsx', review.answer)
            self.assertFalse(IssueWorkbookLink.objects.exists())
            self.assertFalse(graph.called)
            linked = ask(self.room, 'Confirm workbook link', review)
            self.assertIn('Sync issue workbook', linked.suggestions, linked.answer)
            self.assertEqual(graph.call_count, 1)
            review = ask(self.room, 'Sync issue workbook', linked)
            self.assertIn('Confirm workbook sync', review.answer)
            self.assertFalse(Issue.objects.exists())
            synced = ask(self.room, 'Confirm workbook sync', review)
            self.assertEqual(synced.status, 'Synced', synced.answer)
            self.assertIn('1 new', synced.answer)
            self.assertTrue(IssueFollowUp.objects.filter(issue__reference='TRACK-1', state='investigating').exists())
            graph.side_effect = OSError('external read failed')
            review = ask(self.room, 'Sync issue workbook', synced)
            failed = ask(self.room, 'Confirm workbook sync', review)
            self.assertEqual(failed.status, 'Check failed', failed.answer)
            self.assertEqual(Issue.objects.count(), 1)
