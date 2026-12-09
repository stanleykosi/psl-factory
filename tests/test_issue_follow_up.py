"""Log an issue = record + follow-up; workbook rows (upload and linked) reach the register and the Issues line (8 Dec 2026)."""
import json
import os
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from adapters import pmo_issue_workbook as template
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.pmo import issue_follow_up, issue_workbook_link as links, issues as native
from apps.pmo.models import Issue, IssueFollowUp, IssueState, IssueWorkbookLink
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows.models import FactoryProgress, FactoryWork
from tests.helpers import project_evidence, rev, roles, setup_case
from tests.test_issue_workbook_template import build_sample_tracker_xlsx

BASE = '/api/v1'
HEADER = list(template.TEMPLATE_COLUMNS)
CONNECTION = {'PSL_WORKBOOK_CONNECTIONS': json.dumps({'test-tenant': {'auth_env': 'PSL_PMO_FEED_AUTH_TEST', 'synthetic': True}}),
              'PSL_PMO_FEED_AUTH_TEST': 'Bearer test-token'}


class Base(TestCase):
    def setUp(self):
        self.actor, self.case = setup_case()
        self.evidence = project_evidence(self.actor, self.case)
        roles(self.actor, self.case, self.evidence['policy_decision'])
        value = json.loads(Path('fixtures/factory-issues.json').read_text())
        value.pop('classification')
        config = draft_operator_policy(self.actor, self.case.pk, 'OPS.factory_issue_execution', value, self.evidence['policy_decision'].pk, timezone.now())
        transition(self.actor, config.pk, 'validated')
        transition(self.actor, config.pk, 'active')

    def log(self, reference='ISS-1', title='Search is slow'):
        return native.log_issue(self.actor, self.case.pk, reference, title, 'Bug', self.actor.pk, 'Find the cause',
                                self.evidence['requirements'].pk, 'Seen', rev(self.case))

    def body(self, **changes):
        return {'case_revision': rev(self.case), 'title': 'Login fails', 'kind': 'Bug', 'owner_id': self.actor.pk, 'next_action': 'Look',
                'evidence_id': self.evidence['requirements'].pk, 'note': 'Seen', 'severity': None, 'external_links': [], **changes}


class LogAnIssueTests(Base):
    def test_logging_records_the_issue_and_starts_the_follow_up_with_progress(self):
        self.client.force_login(self.actor)
        response = self.client.post(f'{BASE}/projects/{self.case.pk}/issues', self.body(), content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content[:400])
        data = response.json()
        self.assertEqual(data['follow_up']['state'], 'investigating')
        issue = Issue.objects.get(pk=data['issue_id'])
        self.assertEqual(data['reference'], issue.reference)
        work = FactoryWork.objects.get(pk=data['follow_up']['work_id'])
        self.assertEqual(work.definition, 'pmo-issues/v1')
        self.assertTrue(FactoryProgress.objects.filter(work=work).exists())

    def test_a_person_who_may_record_but_not_start_gets_the_issue_and_the_reason(self):
        Grant.objects.filter(case=self.case, user=self.actor, action='factory.start').delete()
        self.client.force_login(self.actor)
        response = self.client.post(f'{BASE}/projects/{self.case.pk}/issues', self.body(), content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content[:400])
        follow = response.json()['follow_up']
        self.assertEqual(follow['state'], 'held')
        self.assertIn('Not started', follow['label'])
        self.assertTrue(Issue.objects.filter(pk=response.json()['issue_id']).exists())
        self.assertFalse(FactoryWork.objects.filter(definition='pmo-issues/v1').exists())

    def test_the_register_row_says_where_the_follow_up_stands(self):
        self.client.force_login(self.actor)
        self.client.post(f'{BASE}/projects/{self.case.pk}/issues', self.body(), content_type='application/json')
        listed = self.client.get(f'{BASE}/projects/{self.case.pk}/issues').json()['issues']
        self.assertEqual(listed[0]['follow_up']['label'], 'Investigating')


class WorkbookUploadTests(Base):
    def setUp(self):
        super().setUp()
        self.stored = {}
        self.enterContext(patch('adapters.case_uploads.put', side_effect=self.stored.__setitem__))
        self.enterContext(patch('adapters.case_uploads.read', side_effect=lambda u: self.stored[u.key]))

    def upload(self, data):
        self.client.force_login(self.actor)
        response = self.client.post(f'{BASE}/projects/{self.case.pk}/issues/import', {
            'case_revision': rev(self.case), 'owner_id': self.actor.pk, 'file': SimpleUploadedFile('tracker.xlsx', data)})
        self.assertEqual(response.status_code, 201, response.content[:400])
        return response.json()

    def test_new_rows_start_follow_ups_once_and_closed_rows_are_recorded_not_chased(self):
        first = self.upload(build_sample_tracker_xlsx())
        self.assertEqual(first['created'], 3)
        follow = IssueFollowUp.objects.filter(issue__case=self.case)
        self.assertEqual(follow.count(), 3)
        closed = [f for f in follow if f.issue.current.status in ('Resolved', 'Closed')]
        self.assertTrue(all(f.state == 'not_followed' and f.work_id is None for f in closed))
        started = FactoryWork.objects.filter(definition='pmo-issues/v1').count()
        self.assertEqual(started, 3 - len(closed))
        self.assertGreater(started, 0)
        self.assertEqual(FactoryProgress.objects.count(), started)
        self.upload(build_sample_tracker_xlsx())
        self.assertEqual(FactoryWork.objects.filter(definition='pmo-issues/v1').count(), started)

    def test_a_changed_row_adds_a_state_with_history_and_starts_no_second_follow_up(self):
        self.upload(build_sample_tracker_xlsx())
        works = FactoryWork.objects.filter(definition='pmo-issues/v1').count()
        states = IssueState.objects.filter(issue__case=self.case).count()
        changed = self.upload(build_sample_tracker_xlsx(row2_title='App timeout on transfer (updated)'))
        self.assertEqual(changed['updated'], 1)
        self.assertEqual(IssueState.objects.filter(issue__case=self.case).count(), states + 1)
        self.assertEqual(FactoryWork.objects.filter(definition='pmo-issues/v1').count(), works)


class LinkedWorkbookTests(Base):
    def grid(self, *rows):
        return {'values': [HEADER, *rows]}

    def row(self, ident, title, status='Open', engineer='', kind='Bug'):
        return [ident, '', title, f'{title} in detail', kind, status, engineer, '2026-12-01', '', '']

    def getter(self, *rows):
        def get(url, auth):
            assert auth == 'PSL_PMO_FEED_AUTH_TEST'
            return self.grid(*rows)
        return get

    def link(self):
        with patch.dict(os.environ, CONNECTION):
            return links.link(self.actor, self.case.pk, rev(self.case), drive='d1', item='i1', name='Support issues', sheets=['Issues'])

    def test_check_creates_issues_with_the_workbooks_own_ids_and_follow_ups_then_flags_a_removed_row(self):
        row = self.link()
        with patch.dict(os.environ, CONNECTION):
            self.assertTrue(links.check(row, get=self.getter(self.row('WB-1', 'First', engineer=self.actor.username), self.row('WB-2', 'Second', engineer='Nobody Known'), self.row('WB-3', 'Third', status='Closed'))))
            self.assertEqual(set(Issue.objects.filter(case=self.case).values_list('reference', flat=True)), {'WB-1', 'WB-2', 'WB-3'})
            self.assertEqual(IssueFollowUp.objects.get(issue__reference='WB-3').state, 'not_followed')
            # Someone who is not a PSL user: recorded, and the PM is asked to assign an owner; nothing is started for it.
            waiting = IssueFollowUp.objects.get(issue__reference='WB-2')
            self.assertEqual((waiting.state, waiting.work_id), ('waiting_owner', None))
            self.assertEqual(IssueFollowUp.objects.get(issue__reference='WB-1').state, 'investigating')
            works = FactoryWork.objects.filter(definition='pmo-issues/v1').count()
            # Same rows again start nothing; a row that left the workbook is flagged, never deleted.
            self.assertTrue(links.check(row, get=self.getter(self.row('WB-1', 'First', engineer=self.actor.username), self.row('WB-3', 'Third', status='Closed'))))
            self.assertEqual(FactoryWork.objects.filter(definition='pmo-issues/v1').count(), works)
            self.assertTrue(IssueFollowUp.objects.get(issue__reference='WB-2').removed_from_workbook)
            self.assertTrue(Issue.objects.filter(reference='WB-2').exists())
            self.assertIn('removed from the workbook', issue_follow_up.summary(Issue.objects.get(reference='WB-2'))['label'])

    def test_a_failed_read_leaves_the_register_as_it_was_and_says_so(self):
        row = self.link()

        def broken(url, auth):
            raise OSError('down')
        with patch.dict(os.environ, CONNECTION):
            self.assertFalse(links.check(row, get=broken))
        row.refresh_from_db()
        self.assertFalse(row.last_ok)
        self.assertEqual(Issue.objects.filter(case=self.case).count(), 0)

    def test_linking_needs_the_connection_and_the_role(self):
        with self.assertRaises(ValidationError):
            links.link(self.actor, self.case.pk, rev(self.case), drive='d1', item='i1')
        reader = get_user_model().objects.create_user('reader-only')
        Grant.objects.create(case=self.case, user=reader, action='issue.read')
        with patch.dict(os.environ, CONNECTION), self.assertRaises(PermissionDenied):
            links.link(reader, self.case.pk, rev(self.case), drive='d1', item='i1')
        self.assertFalse(IssueWorkbookLink.objects.exists())

    def test_the_workbook_endpoints_say_connection_missing_then_linked(self):
        self.client.force_login(self.actor)
        self.assertEqual(self.client.get(f'{BASE}/projects/{self.case.pk}/issues/workbook').json()['connection'], 'missing')
        with patch.dict(os.environ, CONNECTION):
            response = self.client.get(f'{BASE}/projects/{self.case.pk}/issues/workbook')
            self.assertEqual((response.json()['connection'], response.json()['link']), ('ready', None))
            self.link()
            self.assertEqual(self.client.get(f'{BASE}/projects/{self.case.pk}/issues/workbook').json()['link']['name'], 'Support issues')
