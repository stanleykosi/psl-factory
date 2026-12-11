"""The Issues line runs end to end (8 Dec 2026): an issue logged the way Start work does, and one created by a workbook sync, each
walk every station of the real factory worker with real PostgreSQL records, the owner records the human decision, and the work reaches
its verified output. Only the Microsoft Graph HTTP read is replaced."""
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model

from apps.identity.models import Grant
from apps.core.management.commands.seed_demo import ACTIONS
from apps.pmo import issue_follow_up, issue_workbook_link as links, issues as native
from apps.pmo.models import Issue, IssueFollowUp, IssueState
from apps.workflows import factory, factory_issues as domain
from apps.core.services import add_evidence
from apps.workflows.models import FactoryAttempt, FactoryWork, HumanTask
from tests.helpers import rev
from tests.line_station_helpers import walk
from tests.test_issue_follow_up import BASE, CONNECTION, Base, LinkedWorkbookTests


class Line(Base):
    def setUp(self):
        super().setUp()
        self.owner = get_user_model().objects.create_user(username='engineer.one', password='test-only-password')
        Grant.objects.bulk_create([Grant(user=self.owner, case=self.case, action=action) for action in ACTIONS])
        self.stations = []

    def run_worker(self, work):
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        return work

    def station(self, work, label):
        current, rows, mine, _ = walk(self, self.owner, work)
        self.stations.append((label, current, dict(rows), work.status))
        return current, rows, mine

    def run_to_verified(self, issue):
        """Every station, each human decision made by the role that owns it. Returns the verified work."""
        follow = IssueFollowUp.objects.get(issue=issue)
        self.assertEqual(follow.state, 'investigating')
        work = FactoryWork.objects.get(pk=follow.work_id)
        # Station 1: the agent investigates the issue from its source records (nothing needed from anyone yet).
        self.station(work, 'start')
        work = self.run_worker(work)
        self.assertEqual(work.status, 'waiting', work.finding)
        investigation = FactoryAttempt.objects.get(activity__work=work, activity__kind='ACT04', phase='observed')
        self.assertEqual(investigation.result['investigation']['issue_id'], issue.pk)
        # Station 2: the owner's own decision. The task goes to the named owner, not to the PM who logged it.
        current, rows, mine = self.station(work, 'owner wait')
        self.assertEqual((current, rows['investigate']), ('owner', 'done'))
        self.assertTrue(mine['for_you'])
        task = domain.tasks(work).get(status='open')
        self.assertEqual(issue.current.owner_id, self.owner.pk)
        # The PM cannot answer in the owner's place.
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            domain.respond(self.actor, work.pk, work.revision, rev(self.case), task.pk, task.revision, 'acknowledge',
                           self.evidence['requirements'].pk, 'Not mine to answer', 'Nothing')
        for operation, note in (('acknowledge', 'I will investigate the cause'), ('progress', 'Cause found, fixing')):
            work.refresh_from_db()
            task = domain.tasks(work).get(status='open')
            domain.respond(self.owner, work.pk, work.revision, rev(self.case), task.pk, task.revision, operation,
                           self.evidence['requirements'].pk, note, 'Gather source-owner evidence')
            work = self.run_worker(work)
            if work.status == 'verified':
                break
            self.assertEqual(work.status, 'waiting', work.finding)
        # Station 3: verified output.
        self.assertEqual(work.status, 'verified', work.finding)
        current, rows, mine = self.station(work, 'verified')
        self.assertEqual((current, set(rows.values())), (None, {'done'}))
        proof = domain.verify(work, self.owner)
        self.assertFalse(proof['issue_resolution_verified'])  # following up is not closing: that stays with the issue's own QA and PM log
        self.assertTrue(HumanTask.objects.filter(kind='issue_followup', status='completed').exists())
        return work


class StartWorkIssueRunsEndToEnd(Line):
    def test_issue_logged_from_start_work_reaches_a_verified_follow_up(self):
        self.client.force_login(self.actor)
        response = self.client.post(f'{BASE}/projects/{self.case.pk}/issues', self.body(owner_id=self.owner.pk), content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content[:400])
        issue = Issue.objects.get(pk=response.json()['issue_id'])
        work = self.run_to_verified(issue)
        self.assertEqual(issue_follow_up.summary(Issue.objects.get(pk=issue.pk))['work_id'], work.pk)
        # The run, station by station.
        self.assertEqual([s[0] for s in self.stations], ['start', 'owner wait', 'verified'])
        self.assertEqual(self.stations[0][1], 'investigate')
        self.assertEqual(self.stations[1][1], 'owner')
        self.assertIsNone(self.stations[2][1])


class WorkbookIssueRunsEndToEnd(Line):
    def test_issue_created_by_a_workbook_sync_reaches_a_verified_follow_up(self):
        helper = LinkedWorkbookTests('test_check_creates_issues_with_the_workbooks_own_ids_and_follow_ups_then_flags_a_removed_row')
        row = self.row_for_link()
        with patch.dict(os.environ, CONNECTION):
            self.assertTrue(links.check(row, get=helper.getter(helper.row('WB-9', 'Export hangs', engineer=self.owner.username))))
        issue = Issue.objects.get(case=self.case, reference='WB-9')
        self.assertEqual(issue.current.owner_id, self.owner.pk)
        self.run_to_verified(issue)

    def row_for_link(self):
        with patch.dict(os.environ, CONNECTION):
            return links.link(self.actor, self.case.pk, rev(self.case), drive='d1', item='i1', name='Support issues', sheets=['Issues'])

    def test_a_row_whose_engineer_is_not_a_user_waits_for_the_pm_then_runs_when_an_owner_is_named(self):
        helper = LinkedWorkbookTests('test_check_creates_issues_with_the_workbooks_own_ids_and_follow_ups_then_flags_a_removed_row')
        row = self.row_for_link()
        with patch.dict(os.environ, CONNECTION):
            self.assertTrue(links.check(row, get=helper.getter(helper.row('WB-7', 'Billing export', engineer='Someone Outside'))))
        issue = Issue.objects.get(case=self.case, reference='WB-7')
        follow = IssueFollowUp.objects.get(issue=issue)
        self.assertEqual((follow.state, follow.work_id), ('waiting_owner', None))
        # The PM names the owner with the register's own manage action; that is what ends the wait.
        native.update_issue(self.actor, self.case.pk, issue.pk, issue.current_id, 'manage', self.evidence['requirements'].pk,
                            'Owner assigned', rev(self.case), owner_id=self.owner.pk)
        issue = Issue.objects.get(pk=issue.pk)
        self.assertEqual(IssueFollowUp.objects.get(issue=issue).state, 'investigating')
        self.run_to_verified(issue)


class OwnerReportsAfterAcknowledging(Line):
    """Finding 49 (11 Dec 2026): after the owner acknowledged, the line stayed on station 2 with no way to report progress or a fix."""

    def test_acknowledge_then_progress_then_fixed_reaches_close_and_the_pm_closes(self):
        from django.core.exceptions import ValidationError
        self.client.force_login(self.actor)
        response = self.client.post(f'{BASE}/projects/{self.case.pk}/issues', self.body(owner_id=self.owner.pk), content_type='application/json')
        issue = Issue.objects.get(pk=response.json()['issue_id'])
        work = FactoryWork.objects.get(pk=IssueFollowUp.objects.get(issue=issue).work_id)
        work = self.run_worker(work)
        task = domain.tasks(work).get(status='open')
        domain.respond(self.owner, work.pk, work.revision, rev(self.case), task.pk, task.revision, 'acknowledge',
                       self.evidence['requirements'].pk, 'Seen it', 'Look into the cause')
        work = self.run_worker(FactoryWork.objects.get(pk=work.pk))
        self.assertEqual(work.status, 'verified', work.finding)

        def detail(user):
            self.client.force_login(user)
            return self.client.get(f'/api/v1/work/{work.pk}/issue-followup').json()
        # The owner is offered a report again (no open task, a flag on the read); the PM is not offered to report for them.
        self.assertTrue(detail(self.owner)['can_report'])
        self.assertIsNone(detail(self.owner)['response_task'])
        self.assertFalse(detail(self.actor)['can_report'])
        self.assertEqual(self.station(work, 'acknowledged')[0], 'owner')
        # Progress: no task and no proof (the issue's own record is the source).
        domain.respond(self.owner, work.pk, work.revision, rev(self.case), None, None, 'progress', None, 'Cause found, fixing', 'Ship the fix')
        work = self.run_worker(FactoryWork.objects.get(pk=work.pk))
        self.assertEqual(work.status, 'verified', work.finding)
        self.assertEqual(Issue.objects.get(pk=issue.pk).current.status, 'In Progress')
        self.assertTrue(detail(self.owner)['can_report'])
        fix = add_evidence(self.owner, self.case.pk, 'resolution', 'The fix', 'synthetic:Engineering')
        # Nobody else may report for the owner; Fixed needs the PM's severity first.
        with self.assertRaises(ValidationError):
            domain.respond(self.actor, work.pk, work.revision, rev(self.case), None, None, 'progress', None, 'Not mine', 'Nothing')
        with self.assertRaises(ValidationError):
            domain.respond(self.owner, work.pk, work.revision, rev(self.case), None, None, 'resolve', fix.pk, 'Fixed', 'PM to confirm', fix_id=fix.pk)
        current = Issue.objects.get(pk=issue.pk).current
        native.update_issue(self.actor, self.case.pk, issue.pk, current.pk, 'manage', self.evidence['requirements'].pk, 'Severity set', rev(self.case), severity='High')
        work = self.run_worker(FactoryWork.objects.get(pk=work.pk))
        self.assertEqual(work.status, 'verified', work.finding)
        domain.respond(self.owner, work.pk, work.revision, rev(self.case), None, None, 'resolve', fix.pk, 'Fixed', 'PM to confirm', fix_id=fix.pk)
        resolved = Issue.objects.get(pk=issue.pk).current
        self.assertEqual((resolved.status, resolved.fix_id), ('Resolved', fix.pk))
        work = self.run_worker(FactoryWork.objects.get(pk=work.pk))
        self.assertEqual(self.station(work, 'fixed')[0], 'close')
        # The PM records the closure log on the resolved issue.
        native.close_issue_log(self.actor, self.case.pk, issue.pk, resolved.pk, 'PM', fix.pk, 'Checked the fix', rev(self.case))
        self.assertEqual(IssueState.objects.get(pk=resolved.pk).closure_entries.get().role, 'PM')
