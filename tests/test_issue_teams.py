"""Real native issue states, external-party facts and current recorder authority."""
import json
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, connection, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.pmo import issue_teams
from apps.pmo.issue_team_models import IssueTeamAssignment, IssueTeamReply
from apps.policy.issue_team_validators import COMPONENT
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_issues, factory_issue_views, factory_progress
from apps.workflows.models import FactoryAttempt, HumanTask
from tests.helpers import roles, rev
from tests import test_factory_issues as issue_helpers


def configure(entry):
    roles(entry.a, entry.c, entry.e['policy_decision'])
    value = json.loads(Path('fixtures/issue-team-controls.json').read_text())['value']
    config = draft_operator_policy(entry.a, entry.c.pk, COMPONENT, value,
                                  entry.e['policy_decision'].pk, timezone.now())
    transition(entry.a, config.pk, 'validated')
    transition(entry.a, config.pk, 'active')
    return config, value


class IssueTeamTests(TestCase):
    def setUp(self):
        entry = issue_helpers.FactoryIssueTests()
        entry.setUp()
        self.a, self.c, self.e, self.work = entry.a, entry.c, entry.e, entry.work
        self.helper = entry
        self.issue = entry.state.issue
        self.config, self.value = configure(entry)

    def assign(self, **changes):
        self.issue.refresh_from_db()
        self.work.refresh_from_db()
        values = dict(actor=self.a, case_id=self.c.pk, issue_id=self.issue.pk,
            state_id=self.issue.current_id, mode='team', team_key='sample-engineering',
            recorder_id=self.a.pk, recorder_role='PM', evidence_id=self.e['requirements'].pk,
            reason='Synthetic owner decision', expected=rev(self.c),
            work_id=self.work.pk, source_id=self.work.source_head_id)
        values.update(changes)
        return issue_teams.assign(**values)

    def reply(self, assignment, **changes):
        self.issue.refresh_from_db()
        values = dict(actor=self.a, case_id=self.c.pk, issue_id=self.issue.pk,
            state_id=self.issue.current_id, assignment_id=assignment.pk, operation_key=uuid4(),
            operation='acknowledge', evidence_id=self.e['requirements'].pk,
            note='Engineering confirmed the source issue', next_action='Investigate sample cause',
            party='Sample engineer without an account', channel='email',
            responded_at=timezone.now()-timedelta(minutes=2), source_ref='synthetic:email:17', expected=rev(self.c))
        values.update(changes)
        return issue_teams.record_reply(**values)

    def test_external_owner_and_actual_recorder_survive_native_followup_to_verified_output(self):
        assignment = self.assign()
        self.assertTrue(factory_issues.sync_owner(self.work.pk))
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        task = factory_issues.tasks(self.work).get(status='open')
        result = factory_issues.respond(self.a, self.work.pk, self.work.revision, rev(self.c),
            task.pk, task.revision, 'acknowledge', self.e['requirements'].pk, 'Engineering acknowledges',
            'Investigate actual cause', team_reply={'assignment_id': assignment.pk,
            'operation_key': uuid4(), 'party': 'Sample Engineering responder', 'channel': 'email',
            'responded_at': timezone.now()-timedelta(minutes=3), 'source_ref': 'synthetic:team-email'})
        factory.run_until_wait(result.pk)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        proof = factory_issues.verify(self.work, self.a)
        self.assertFalse(proof['issue_resolution_verified'])
        self.issue.refresh_from_db()
        self.assertEqual(self.issue.current.status, 'Open')
        reply = IssueTeamReply.objects.get()
        self.assertEqual(reply.party, 'Sample Engineering responder')
        self.assertEqual(reply.actor_id, self.a.pk)
        self.assertEqual(reply.state.actor_id, self.a.pk)
        self.assertLess(reply.responded_at, reply.state.acknowledged_at)
        observed = FactoryAttempt.objects.filter(activity__work=self.work,
            activity__kind='ACT04', phase='observed').last()
        self.assertEqual(observed.result['investigation']['owner_context']['label'], 'SAMPLE Engineering')
        self.client.force_login(self.a)
        page = self.client.get(f'/api/v1/work/{self.work.pk}/issue-followup').json()
        self.assertEqual(page['team']['assignment_id'], assignment.pk)
        self.assertEqual(page['team']['label'], 'SAMPLE Engineering')
        self.assertEqual(issue_teams.validate_reply(reply, self.issue).party, 'Sample Engineering responder')
        self.assertEqual(reply.assignment.recorder_id, self.a.pk)

    def test_api_issue_owner_assignment_exact_response_and_verified_investigation(self):
        self.client.force_login(self.a)
        root = f'/api/v1/projects/{self.c.pk}/issues'
        listing = self.client.get(root)
        self.assertEqual(listing.status_code, 200, listing.content)
        current, = listing.json()['issues']
        self.assertEqual(current['id'], self.issue.pk)
        detail_path = f'{root}/{self.issue.pk}'
        command = {'case_revision': listing.json()['case_revision'], 'state_id': current['state_id'], 'mode': 'team',
                   'team_key': 'sample-engineering', 'recorder_id': self.a.pk, 'recorder_role': 'PM',
                   'evidence_id': self.e['requirements'].pk, 'reason': 'Synthetic scoped owner assignment.',
                   'work_id': self.work.pk, 'source_id': self.work.source_head_id}
        assigned = self.client.post(detail_path + '/assignment', command, content_type='application/json')
        self.assertEqual(assigned.status_code, 201, assigned.content)
        # 10 Dec 2026 (live round 2, finding 13): setting the owner moves the work on by itself, to the owner's acknowledgement.
        before = command['source_id']
        self.work.refresh_from_db()
        self.assertNotEqual(self.work.source_head_id, before)
        self.assertFalse(factory_issues.sync_owner(self.work.pk))
        factory.run_until_wait(self.work.pk)
        work_path = f'/api/v1/work/{self.work.pk}/issue-followup'
        response = self.client.get(work_path)
        self.assertEqual(response.status_code, 200, response.content)
        page = response.json()
        self.assertTrue(page['team']['can_record'])
        task = page['response_task']
        reply = {'assignment_id': assigned.json()['id'], 'operation_key': str(uuid4()), 'party': 'Synthetic responder',
                 'channel': 'email', 'responded_at': (timezone.now() - timedelta(minutes=1)).isoformat(),
                 'source_ref': 'synthetic:email:api-1'}
        updated = self.client.post(work_path, {'action': 'respond', 'expected_revision': page['expected_revision'],
            'case_revision': page['case_revision'], 'task_id': task['id'], 'task_revision': task['revision'],
            'operation': 'acknowledge', 'evidence_id': self.e['requirements'].pk, 'note': 'Actual sample response recorded.',
            'next_action': 'Investigate the underlying issue.', 'team_reply': reply}, content_type='application/json')
        self.assertEqual(updated.status_code, 200, updated.content)
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.assertFalse(factory_issues.verify(self.work, self.a)['issue_resolution_verified'])
        current = self.client.get(detail_path).json()
        self.assertEqual(current['issue']['status'], 'Open')
        team_reply = {**reply, 'operation_key': str(uuid4()), 'source_ref': 'synthetic:email:api-2',
                      'case_revision': current['case_revision'], 'state_id': current['issue']['state_id'],
                      'operation': 'start', 'evidence_id': self.e['requirements'].pk,
                      'note': 'The external team confirmed that its investigation started.',
                      'next_action': 'Review the investigation findings.', 'fix_id': None,
                      'root_cause_id': None, 'resolution_role': None}
        replied = self.client.post(detail_path + '/team-replies', team_reply, content_type='application/json')
        self.assertEqual(replied.status_code, 201, replied.content)
        repeated = self.client.post(detail_path + '/team-replies', team_reply, content_type='application/json')
        self.assertEqual(repeated.status_code, 201, repeated.content)
        self.assertEqual(replied.json(), repeated.json())
        persisted = IssueTeamReply.objects.get(operation_key=team_reply['operation_key'])
        self.assertEqual((persisted.state_id, persisted.evidence_id, persisted.actor_id),
                         (replied.json()['state_id'], self.e['requirements'].pk, self.a.pk))
        self.assertEqual(IssueTeamReply.objects.filter(assignment_id=assigned.json()['id']).count(), 2)

    def test_followup_read_serves_the_configured_teams_and_recorder_roles_only_to_the_person_who_may_assign(self):
        from django.contrib.auth import get_user_model
        from apps.identity.models import Grant
        self.client.force_login(self.a)
        work_path = f'/api/v1/work/{self.work.pk}/issue-followup'
        page = self.client.get(work_path)
        self.assertEqual(page.status_code, 200, page.content)
        choices = page.json()['assignment']
        self.assertEqual([team['key'] for team in choices['teams']], [team['key'] for team in self.value['teams']])
        self.assertEqual(choices['recorder_roles'], self.value['recorder_roles'])
        root = f'/api/v1/projects/{self.c.pk}/issues'
        register = self.client.get(root).json()
        assigned = self.client.post(f'{root}/{self.issue.pk}/assignment', {
            'case_revision': register['case_revision'], 'state_id': register['issues'][0]['state_id'], 'mode': 'team',
            'team_key': choices['teams'][0]['key'], 'recorder_id': self.a.pk, 'recorder_role': choices['recorder_roles'][0],
            'evidence_id': self.e['requirements'].pk, 'reason': 'Synthetic assignment from the served choices.',
            'work_id': self.work.pk, 'source_id': self.work.source_head_id}, content_type='application/json')
        self.assertEqual(assigned.status_code, 201, assigned.content)
        reader = get_user_model().objects.create_user(username='issue-reader-only')
        Grant.objects.bulk_create([Grant(case=self.c, user=reader, action=a) for a in
                                   ['case.read', 'factory.read', 'issue.read']])
        self.client.force_login(reader)
        seen = self.client.get(work_path)
        if seen.status_code == 200:
            self.assertIsNone(seen.json()['assignment'])
        transition(self.a, self.config.pk, 'revoked')
        self.client.force_login(self.a)
        self.assertIsNone(self.client.get(work_path).json()['assignment'])

    def test_missing_team_rules_hold_only_external_assignment_and_pending_owner_is_readable(self):
        transition(self.a, self.config.pk, 'revoked')
        with self.assertRaises(ValidationError):
            self.assign()
        assignment = self.assign(team_key='', recorder_role='')
        self.assertIsNone(assignment.policy_id)
        factory_issues.sync_owner(self.work.pk)
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'waiting')
        self.assertFalse(factory_issues.tasks(self.work).filter(status='open').exists())
        self.assertEqual(factory_issues.projection(self.a, self.work)['team']['status'], 'unassigned')

    def test_existing_internal_account_owner_does_not_depend_on_external_team_rules(self):
        transition(self.a, self.config.pk, 'revoked')
        assignment = self.assign(mode='internal', team_key='', recorder_role='')
        self.assertIsNone(assignment.policy_id)
        self.assertTrue(factory_issues.sync_owner(self.work.pk))
        factory.run_until_wait(self.work.pk)
        self.assertTrue(factory_issues.tasks(self.work).filter(status='open').exists())

    def test_work_read_names_the_project_and_its_pm_not_the_person_the_work_waits_on(self):
        from datetime import datetime, timezone as tz
        from apps.core.factory_api.planning import handoff_label
        self.client.force_login(self.a)
        project = self.client.get(f'/api/v1/work/{self.work.pk}').json()['project']
        self.assertEqual(project['title'], 'Project workspace')
        self.assertIn(project['pm'], (None, self.a.get_full_name() or self.a.get_username()))
        made = datetime(2026, 12, 9, tzinfo=tz.utc)
        self.assertEqual(handoff_label('planning-packet-188', made), 'Planning handoff, 9 Dec 2026')
        self.assertEqual(handoff_label('LENDORA-1', made), 'LENDORA-1')

    def test_internal_owner_needs_no_proof_upload_and_keeps_who_set_it_and_when(self):
        logged_with = self.issue.current.evidence_id
        assignment = self.assign(mode='internal', team_key='', recorder_role='', evidence_id=None)
        self.assertEqual(assignment.evidence_id, logged_with)
        self.assertEqual((assignment.actor_id, assignment.recorder_id, assignment.mode), (self.a.pk, self.a.pk, 'internal'))
        self.assertIsNotNone(assignment.created_at)
        self.issue.refresh_from_db()
        self.assertEqual(self.issue.current.owner_id, self.a.pk)
        self.assertEqual(self.issue.current.actor_id, self.a.pk)

    def test_an_external_team_still_needs_its_source_proof_and_a_bad_proof_is_refused(self):
        with self.assertRaisesMessage(ValidationError, 'needs its source proof'):
            self.assign(evidence_id=None)
        for bad in (0, -1, '5', True):
            with self.assertRaises(ValidationError):
                self.assign(mode='internal', team_key='', recorder_role='', evidence_id=bad)
        self.assertFalse(IssueTeamAssignment.objects.filter(issue=self.issue).exists())

    def test_the_owner_still_has_to_be_someone_the_issue_rules_allow_when_no_proof_is_sent(self):
        outsider = get_user_model().objects.create_user('outsider-owner', password='x')
        with self.assertRaises(ValidationError):
            self.assign(mode='internal', team_key='', recorder_role='', evidence_id=None, recorder_id=outsider.pk)
        self.assertFalse(IssueTeamAssignment.objects.filter(issue=self.issue).exists())

    def test_the_work_banner_says_no_owner_yet_until_an_owner_is_set(self):
        from apps.workflows.factory_issue_views import presentation
        before = presentation(self.a, self.work)
        self.assertIn('No owner yet', before['blocker'])
        self.assign(mode='internal', team_key='', recorder_role='', evidence_id=None)
        self.work.refresh_from_db()
        self.assertNotIn('No owner yet', presentation(self.a, self.work)['blocker'])

    def test_an_internal_owner_posts_acknowledge_and_progress_without_a_proof_and_a_non_owner_is_refused(self):
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        task = factory_issues.tasks(self.work).get(status='open')
        outsider = get_user_model().objects.create_user('sample-outsider-owner', password='x')
        with self.assertRaises((PermissionDenied, ValidationError)):
            factory_issues.respond(outsider, self.work.pk, self.work.revision, rev(self.c), task.pk,
                task.revision, 'acknowledge', None, 'Not the owner', 'Nothing')
        before = self.issue.current_id
        factory_issues.respond(self.a, self.work.pk, self.work.revision, rev(self.c), task.pk,
            task.revision, 'acknowledge', None, 'Owner has seen it', 'Investigate cause')
        self.issue.refresh_from_db()
        acknowledged = self.issue.current
        self.assertNotEqual(acknowledged.pk, before)
        self.assertEqual((acknowledged.actor_id, acknowledged.note), (self.a.pk, 'Owner has seen it'))
        self.assertIsNotNone(acknowledged.acknowledged_at)
        self.assertIsNotNone(acknowledged.evidence_id)
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        factory_issues.refresh(self.a, self.work.pk, self.work.revision, rev(self.c), 'Ask the owner for progress')
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        task = factory_issues.tasks(self.work).get(status='open')
        factory_issues.respond(self.a, self.work.pk, self.work.revision, rev(self.c), task.pk,
            task.revision, 'progress', None, 'Cause found', 'Ship the fix')
        self.issue.refresh_from_db()
        self.assertEqual((self.issue.current.status, self.issue.current.actor_id, self.issue.current.note),
                         ('In Progress', self.a.pk, 'Cause found'))
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'verified', self.work.finding)

    def test_an_external_team_update_without_its_proof_is_refused(self):
        assignment = self.assign()
        factory_issues.sync_owner(self.work.pk)
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        task = factory_issues.tasks(self.work).get(status='open')
        with self.assertRaises(ValidationError):
            factory_issues.respond(self.a, self.work.pk, self.work.revision, rev(self.c), task.pk, task.revision,
                'acknowledge', None, 'Engineering acknowledges', 'Investigate', team_reply={
                'assignment_id': assignment.pk, 'operation_key': uuid4(), 'party': 'Sample responder',
                'channel': 'email', 'responded_at': timezone.now()-timedelta(minutes=3), 'source_ref': 'synthetic:x'})

    def test_api_internal_assignment_without_a_proof_and_a_team_without_one_is_refused(self):
        self.client.force_login(self.a)
        root = f'/api/v1/projects/{self.c.pk}/issues'
        listing = self.client.get(root).json()
        command = {'case_revision': listing['case_revision'], 'state_id': listing['issues'][0]['state_id'], 'mode': 'internal',
                   'team_key': '', 'recorder_id': self.a.pk, 'recorder_role': '', 'reason': 'Owner set on the issue page.'}
        url = f'{root}/{self.issue.pk}/assignment'
        refused = self.client.post(url, {**command, 'mode': 'team', 'team_key': 'sample-engineering', 'recorder_role': 'PM'}, content_type='application/json')
        self.assertEqual(refused.status_code, 422, refused.content)
        assigned = self.client.post(url, command, content_type='application/json')
        self.assertEqual(assigned.status_code, 201, assigned.content)
        self.assertEqual(IssueTeamAssignment.objects.get(pk=assigned.json()['id']).actor_id, self.a.pk)

    def test_api_internal_assignment_accepts_an_empty_recorder_role_and_team_mode_still_checks_it(self):
        self.client.force_login(self.a)
        root = f'/api/v1/projects/{self.c.pk}/issues'
        listing = self.client.get(root).json()
        command = {'case_revision': listing['case_revision'], 'state_id': listing['issues'][0]['state_id'], 'mode': 'internal',
                   'team_key': '', 'recorder_id': self.a.pk, 'recorder_role': '',
                   'evidence_id': self.e['requirements'].pk, 'reason': 'Synthetic internal owner.'}
        url = f'{root}/{self.issue.pk}/assignment'
        bad = self.client.post(url, {**command, 'mode': 'team', 'team_key': 'sample-engineering', 'recorder_role': 'Nobody'}, content_type='application/json')
        self.assertEqual(bad.status_code, 422, bad.content)
        assigned = self.client.post(url, command, content_type='application/json')
        self.assertEqual(assigned.status_code, 201, assigned.content)
        self.assertEqual(IssueTeamAssignment.objects.get(pk=assigned.json()['id']).mode, 'internal')

    def test_exact_source_refresh_is_idempotent_and_preserves_budget_and_human_pause(self):
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        used = self.work.budget_used
        job = factory_progress.set_progress(self.a, self.work.pk, self.work.revision, True)
        factory_progress.set_progress(self.a, self.work.pk, self.work.revision, False)
        self.assign()
        self.assertTrue(factory_issues.sync_owner(self.work.pk))
        self.assertFalse(factory_issues.sync_owner(self.work.pk))
        job.refresh_from_db()
        self.work.refresh_from_db()
        self.assertEqual(job.status, 'paused')
        self.assertEqual(self.work.budget_used, used)
        self.assertEqual(HumanTask.objects.get().status, 'returned')

    def test_live_worker_defers_exact_assignment_until_ready(self):
        assignment = self.assign()
        self.work.lease_until = timezone.now()+timedelta(minutes=1)
        self.work.save(update_fields=['lease_until'])
        self.assertFalse(factory_issues.sync_owner(self.work.pk))
        self.work.refresh_from_db()
        self.assertEqual(self.work.source_head_id, assignment.requested_source_id)
        self.work.lease_until = None
        self.work.save(update_fields=['lease_until'])
        self.assertTrue(factory_issues.sync_owner(self.work.pk))

    def test_later_unreviewed_source_change_is_not_adopted_by_assignment_intent(self):
        self.assign()
        self.issue.refresh_from_db()
        from apps.pmo.issues import update_issue
        update_issue(self.a, self.c.pk, self.issue.pk, self.issue.current_id, 'manage',
                     self.e['requirements'].pk, 'Later source change', rev(self.c), next_action='Different facts')
        self.assertFalse(factory_issues.sync_owner(self.work.pk))

    def test_unknown_planner_effect_blocks_assignment_source_sync(self):
        from unittest.mock import patch
        from tests.readiness_helpers import endpoint
        from apps.agents import factory_coordinator
        # Existing role fixtures are already active. Exercise the actual durable
        # provider request and receipt workflow against the synthetic endpoint.
        with endpoint() as state, patch('tests.helpers.roles'):
            self.helper.configure_planner(state)
            state['lose_planning_response'] = True
            factory.run_once(self.work.pk)
            self.work.refresh_from_db()
            self.assertEqual(self.work.status, 'waiting_effect')
            assignment = self.assign()
            self.assertFalse(factory_issues.sync_owner(self.work.pk))
            self.work.refresh_from_db()
            self.assertEqual(self.work.source_head_id, assignment.requested_source_id)
            factory_coordinator.reconcile(self.a, self.work.pk, self.work.revision)
            self.assertTrue(factory_issues.sync_owner(self.work.pk))
            self.assertEqual(state['planning_calls'], 1)

    def test_current_role_grants_and_team_rule_version_are_required_for_recording(self):
        assignment = self.assign()
        Grant.objects.filter(user=self.a, case=self.c, action='issue.work').update(active=False)
        with self.assertRaises(PermissionDenied):
            self.reply(assignment)
        Grant.objects.filter(user=self.a, case=self.c, action='issue.work').update(active=True)
        value = deepcopy(self.value)
        value['teams'][0]['label'] = 'Changed team'
        newer = draft_operator_policy(self.a, self.c.pk, COMPONENT, value,
            self.e['policy_decision'].pk, timezone.now())
        transition(self.a, newer.pk, 'validated')
        transition(self.a, newer.pk, 'active')
        with self.assertRaises(ValidationError):
            self.reply(assignment)
        self.assertFalse(IssueTeamReply.objects.exists())

    def test_actual_recorder_cannot_be_replaced_by_a_different_case_reader(self):
        assignment = self.assign()
        other = get_user_model().objects.create_user('other-team-recorder')
        for action in ['case.read', 'issue.read', 'issue.work', 'issue.own', 'evidence.add', 'factory.read']:
            Grant.objects.create(user=other, case=self.c, action=action)
        with self.assertRaises(PermissionDenied):
            self.reply(assignment, actor=other)

    def test_distinct_configured_coordinator_records_without_agent_execution_authority(self):
        from tests.helpers import activate
        from apps.policy.services import register_reference
        from apps.policy.models import RegisteredReference
        coordinator = get_user_model().objects.create_user('sample-team-coordinator')
        for action in ['case.read', 'issue.read', 'issue.work', 'issue.own', 'evidence.add', 'factory.read']:
            Grant.objects.create(user=coordinator, case=self.c, action=action)
        register_reference(self.a, self.c.pk, 'sample-second-pm', 'schema:psl/role-assignment/v1',
            {'role': 'PM', 'user_id': coordinator.pk}, self.e['policy_decision'].pk)
        references = list(RegisteredReference.objects.filter(case=self.c,
            schema_ref='schema:psl/role-assignment/v1').values_list('ref', flat=True))
        activate(self.a, self.c, 'D05.role_principal_assignments', references, self.e['policy_decision'])
        assignment = self.assign(recorder_id=coordinator.pk)
        factory_issues.sync_owner(self.work.pk)
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        task = factory_issues.tasks(self.work).get(status='open')
        factory_issues.respond(coordinator, self.work.pk, self.work.revision, rev(self.c), task.pk,
            task.revision, 'acknowledge', self.e['requirements'].pk, 'Engineering response received',
            'Investigate sample issue', team_reply={'assignment_id': assignment.pk, 'operation_key': uuid4(),
            'party': 'External Engineering responder', 'channel': 'email',
            'responded_at': timezone.now()-timedelta(minutes=1), 'source_ref': 'synthetic:coordinator-email'})
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.assertEqual(IssueTeamReply.objects.get().actor_id, coordinator.pk)
        self.assertFalse(Grant.objects.filter(user=coordinator, case=self.c, action='factory.execute').exists())

    def test_closed_policy_contract_refuses_unknown_choices_duplicate_keys_and_clock_invention(self):
        for changes in [dict(channels=['unconfigured']), dict(recorder_roles=['Made up role']),
                        dict(clock_basis='assumed_send_time'), dict(extra_rule='invented'),
                        dict(teams=[self.value['teams'][0], self.value['teams'][0]])]:
            with self.subTest(changes=tuple(changes)):
                value = dict(self.value, **changes)
                with self.assertRaises(ValidationError):
                    proposed = draft_operator_policy(self.a, self.c.pk, COMPONENT, value,
                        self.e['policy_decision'].pk, timezone.now())
                    transition(self.a, proposed.pk, 'validated')

    def test_legacy_native_update_cannot_record_an_external_team_reply_without_source_facts(self):
        from apps.pmo.issues import update_issue
        self.assign()
        self.issue.refresh_from_db()
        with self.assertRaisesMessage(ValidationError, 'actual external team response'):
            update_issue(self.a, self.c.pk, self.issue.pk, self.issue.current_id, 'acknowledge',
                self.e['requirements'].pk, 'Legacy generic owner claim', rev(self.c), next_action='Investigate')
        self.assertFalse(IssueTeamReply.objects.exists())
        self.client.force_login(self.a)
        page = self.client.get(f'/api/v1/projects/{self.c.pk}/issues/{self.issue.pk}').json()
        self.assertEqual(page['team']['label'], 'SAMPLE Engineering')
        self.assertEqual(page['team']['mode'], 'team')
        self.assertIsNone(page['issue']['acknowledged_at'])
        self.assertEqual(page['issue']['id'], self.issue.pk)

    def test_reply_idempotency_preserves_exact_source_intent_and_stale_variants_are_refused(self):
        assignment = self.assign()
        self.issue.refresh_from_db()
        original = dict(state_id=self.issue.current_id, expected=rev(self.c), operation_key=uuid4(),
                        responded_at=timezone.now()-timedelta(minutes=1))
        reply = self.reply(assignment, **original)
        self.assertEqual(self.reply(assignment, **original).pk, reply.pk)
        with self.assertRaises(ValidationError):
            self.reply(assignment, **original, party='Changed source claim')
        self.assertEqual(IssueTeamReply.objects.count(), 1)

    def test_future_time_unknown_channel_resolution_and_private_proof_are_refused(self):
        assignment = self.assign()
        private = add_evidence(self.a, self.c.pk, 'agent_private_hr_contract', 'Private sample', 'synthetic:private')
        for changes in [dict(responded_at=timezone.now()+timedelta(days=1)), dict(channel='unconfigured'),
                        dict(operation='resolve'), dict(evidence_id=private.pk), dict(party=' '), dict(next_action='')]:
            with self.subTest(changes=tuple(changes)):
                with self.assertRaises(ValidationError):
                    self.reply(assignment, **changes)
        self.assertFalse(IssueTeamReply.objects.exists())

    def test_append_only_rows_and_cross_project_assignment_are_enforced_by_postgresql(self):
        assignment = self.assign()
        reply = self.reply(assignment)
        for model, pk in [(IssueTeamAssignment, assignment.pk), (IssueTeamReply, reply.pk)]:
            with self.assertRaises(DatabaseError), transaction.atomic():
                model.objects.filter(pk=pk).update(actor_id=self.a.pk)
            with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute('DELETE FROM '+model._meta.db_table+' WHERE id=%s', [pk])
        from tests.helpers import setup_case, project_evidence
        actor, case = setup_case(username='other-project')
        other_proof = project_evidence(actor, case)['requirements']
        self.issue.refresh_from_db()
        with self.assertRaises(DatabaseError), transaction.atomic():
            IssueTeamAssignment.objects.create(issue=self.issue, state=self.issue.current, number=2,
                mode='internal', recorder=self.a, evidence=other_proof, reason='Forged scope', actor=self.a)

    def test_owner_form_get_is_read_only_and_post_continues_exact_existing_work(self):
        self.client.force_login(self.a)
        url = f'/api/v1/projects/{self.c.pk}/issues/{self.issue.pk}'
        before = rev(self.c)
        page = self.client.get(f'/api/v1/work/{self.work.pk}/issue-followup').json()
        self.assertIn({'key': 'sample-engineering', 'label': 'SAMPLE Engineering'}, page['assignment']['teams'])
        self.assertEqual(rev(self.c), before)
        posted = self.client.post(url + '/assignment', {'mode': 'team', 'team_key': 'sample-engineering',
            'recorder_id': self.a.pk, 'recorder_role': 'PM', 'evidence_id': self.e['requirements'].pk,
            'reason': 'Synthetic reviewed external owner', 'state_id': page['issue']['state_id'],
            'case_revision': before, 'work_id': self.work.pk, 'source_id': page['source_id']},
            content_type='application/json')
        self.assertEqual(posted.status_code, 201, posted.content)
        self.assertEqual(IssueTeamAssignment.objects.count(), 1)
        self.work.refresh_from_db()
        self.assertNotEqual(self.work.source_head_id, IssueTeamAssignment.objects.get().requested_source_id)

    def test_team_rule_editor_preserves_existing_team_identity_and_creates_only_draft(self):
        prior, rules = issue_teams.rules(self.c)
        self.assertEqual(rules['teams'][0]['label'], 'SAMPLE Engineering')
        draft_operator_policy(self.a, self.c.pk, COMPONENT,
                              dict(rules, recorder_roles=['PM'], channels=['email']),
                              self.e['policy_decision'].pk, timezone.now())
        self.assertEqual(issue_teams.rules(self.c)[0].pk, prior.pk)
        from apps.policy.services import reference_values
        from apps.policy.models import Configuration
        latest = Configuration.objects.filter(case=self.c, component=COMPONENT).latest('pk')
        self.assertEqual(latest.states.order_by('-pk').first().state, 'draft')
        self.assertEqual(reference_values(latest)[0]['teams'][0]['key'], 'sample-engineering')

    def test_invalid_team_response_retains_current_task_and_rejects_future_time(self):
        assignment = self.assign()
        factory_issues.sync_owner(self.work.pk)
        factory.run_until_wait(self.work.pk)
        self.client.force_login(self.a)
        url = f'/api/v1/work/{self.work.pk}/issue-followup'
        page = self.client.get(url).json()
        task = page['response_task']
        self.assertIsNone(page['issue']['acknowledged_at'])
        self.assertTrue(page['team']['can_record'])
        reply = {'assignment_id': assignment.pk, 'operation_key': str(uuid4()), 'party': 'Sample engineer',
                 'channel': 'email', 'responded_at': (timezone.now()+timedelta(days=1)).isoformat(),
                 'source_ref': 'synthetic:invalid-time'}
        data = {'action': 'respond', 'operation': 'acknowledge', 'team_reply': reply,
                'expected_revision': page['expected_revision'], 'case_revision': page['case_revision'],
                'task_id': task['id'], 'task_revision': task['revision'], 'evidence_id': self.e['requirements'].pk,
                'note': 'Sample source update', 'next_action': 'Investigate sample cause'}
        refused = self.client.post(url, data, content_type='application/json')
        self.assertEqual(refused.status_code, 422, refused.content)
        self.assertEqual(self.client.get(url).json()['response_task'], task)
        self.assertFalse(IssueTeamReply.objects.exists())

    def test_malformed_owner_work_link_rejected_without_changing_owner(self):
        self.client.force_login(self.a)
        url = f'/api/v1/projects/{self.c.pk}/issues/{self.issue.pk}/assignment'
        state = self.client.get(f'/api/v1/work/{self.work.pk}/issue-followup').json()
        for value in ['abc', -1, 0, 999999999999999999999999]:
            body = {'work_id': value, 'source_id': state['source_id'], 'case_revision': state['case_revision'],
                    'state_id': state['issue']['state_id'], 'mode': 'team', 'team_key': 'sample-engineering',
                    'recorder_id': self.a.pk, 'recorder_role': 'PM', 'evidence_id': self.e['requirements'].pk,
                    'reason': 'Reject a malformed work link.'}
            self.assertEqual(self.client.post(url, body, content_type='application/json').status_code, 422)
        self.assertFalse(IssueTeamAssignment.objects.exists())

    def test_progress_command_enforces_its_batch_bound_through_native_steps(self):
        from io import StringIO
        from django.core.management import call_command, CommandError
        for limit in [0, -1, 129, True, 1.5]:
            with self.assertRaises(CommandError):
                call_command('work_factory_progress', limit=limit, stdout=StringIO())
        self.assign()
        factory_issues.sync_owner(self.work.pk)
        self.work.refresh_from_db()
        factory_progress.set_progress(self.a, self.work.pk, self.work.revision, True)
        output = StringIO()
        call_command('work_factory_progress', limit=2, stdout=output)
        self.assertIn('Background work steps checked: 2', output.getvalue())
        self.assertEqual(FactoryAttempt.objects.filter(activity__work=self.work,
            activity__kind__in=['ACT04', 'ACT05'], phase='observed').count(), 2)
        self.assertTrue(factory_issues.tasks(self.work).filter(status='open').exists())

    def complete_followup(self, assignment):
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        task = factory_issues.tasks(self.work).get(status='open')
        self.issue.refresh_from_db()
        operation = 'progress' if self.issue.current.acknowledged_at else 'acknowledge'
        factory_issues.respond(self.a, self.work.pk, self.work.revision, rev(self.c), task.pk,
            task.revision, operation, self.e['requirements'].pk, 'Sample actual team update',
            'Investigate the sample source', team_reply={'assignment_id': assignment.pk,
            'operation_key': uuid4(), 'party': 'Sample Engineering', 'channel': 'email',
            'responded_at': timezone.now()-timedelta(minutes=1), 'source_ref': 'synthetic:next-team-update'})
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        return task

    def test_readable_labels_preserve_the_canonical_investigation_and_prior_verification(self):
        assignment = self.assign()
        factory_issues.sync_owner(self.work.pk)
        self.complete_followup(assignment)
        self.assertIn('PM severity classification is not recorded', factory_issues.report(self.work, self.a)['gaps'])
        self.assertTrue(factory_issues.verify(self.work, self.a)['verified'])
        row = factory_issue_views.presentation(self.a, self.work)
        self.assertIn('Project manager severity assessment is not recorded', row['issues']['display_gaps'])
        self.assertNotIn('PM severity classification is not recorded', row['issues']['display_gaps'])
        self.assertTrue(row['can_request_update'])
        self.assertTrue(factory_issues.verify(self.work, self.a)['verified'])

    def test_another_update_preserves_allowance_history_and_rejects_old_response_forms(self):
        assignment = self.assign()
        factory_issues.sync_owner(self.work.pk)
        old_task = self.complete_followup(assignment)
        old_head, used, old_revision = self.work.source_head_id, self.work.budget_used, self.work.revision
        result = factory_issues.request_update(self.a, self.work.pk, old_revision, rev(self.c), True)
        self.assertEqual(result.budget_used, used)
        self.assertNotEqual(result.source_head_id, old_head)
        self.assertEqual(IssueTeamReply.objects.count(), 1)
        self.assertEqual(result.background_progress.status, 'queued')
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        current_task = factory_issues.tasks(self.work).get(status='open')
        self.assertNotEqual(current_task.pk, old_task.pk)
        with self.assertRaises(ValidationError):
            factory_issues.respond(self.a, self.work.pk, self.work.revision, rev(self.c), old_task.pk,
                old_task.revision, 'progress', self.e['requirements'].pk, 'Stale old form', 'Old source')
        self.client.force_login(self.a)
        page = self.client.get(f'/api/v1/work/{self.work.pk}/issue-followup').json()
        self.assertEqual(page['response_task']['id'], current_task.pk)
        self.assertIsNotNone(page['issue']['acknowledged_at'])
        self.assertTrue(page['team']['can_record'])
        self.complete_followup(assignment)
        self.assertEqual(IssueTeamReply.objects.count(), 2)
        self.assertEqual(factory_issues.tasks(self.work).filter(status='completed').count(), 2)
        self.assertGreater(self.work.budget_used, used)

    def test_new_update_requires_current_authority_and_preserves_pause_without_background_consent(self):
        assignment = self.assign()
        factory_issues.sync_owner(self.work.pk)
        self.work.refresh_from_db()
        job = factory_progress.set_progress(self.a, self.work.pk, self.work.revision, True)
        factory_progress.set_progress(self.a, self.work.pk, self.work.revision, False)
        self.complete_followup(assignment)
        old_head, old_revision = self.work.source_head_id, self.work.revision
        Grant.objects.filter(user=self.a, case=self.c, action='factory.execute').update(active=False)
        with self.assertRaises(PermissionDenied):
            factory_issues.request_update(self.a, self.work.pk, old_revision, rev(self.c), True)
        self.work.refresh_from_db()
        self.assertEqual(self.work.source_head_id, old_head)
        factory_issues.request_update(self.a, self.work.pk, old_revision, rev(self.c), False)
        job.refresh_from_db()
        self.assertEqual(job.status, 'paused')
        with self.assertRaises(ValidationError):
            factory_issues.request_update(self.a, self.work.pk, old_revision, rev(self.c), False)

    def test_issue_intake_uses_named_projects_and_one_project_control(self):
        self.client.force_login(self.a)
        response = self.client.get('/api/v1/lines/projects', {'line': 'pmo-issues/v1'})
        self.assertEqual(response.status_code, 200, response.content)
        project, = [item for item in response.json()['items'] if item['case_id'] == str(self.c.pk)]
        self.assertEqual(project['title'], 'Project workspace')
        self.assertTrue(project['sample'])
        self.assertEqual(project['workflow_intake_url'], f'/api/v1/projects/{self.c.pk}/issues')

    def test_another_manager_can_request_an_update_without_worker_execution_grant(self):
        assignment = self.assign()
        factory_issues.sync_owner(self.work.pk)
        self.complete_followup(assignment)
        other = get_user_model().objects.create_user('sample-followup-manager')
        for action in ['case.read','issue.read','factory.read','factory.manage','evidence.add']:
            Grant.objects.create(user=other, case=self.c, action=action)
        self.client.force_login(other)
        page = factory_issue_views.presentation(other, self.work)
        self.assertTrue(page['can_request_update'])
        self.assertFalse(page['can_background_update'])
        factory_issues.request_update(other, self.work.pk, self.work.revision, rev(self.c), False)
        self.work.refresh_from_db()
        self.assertEqual(self.work.source_head.created_by_id, other.pk)
        self.assertFalse(factory_issue_views.presentation(other, self.work)['can_advance'])
        Grant.objects.create(user=other, case=self.c, action='factory.execute')
        self.assertTrue(factory_issue_views.presentation(other, self.work)['can_advance'])

    def legacy_investigation(self, state, report):
        """Persist an earlier-format observation as migration compatibility input."""
        from apps.workflows.models import FactoryActivity
        from apps.workflows.factory_delivery import investigation_key
        previous = dict(state, native=report)
        activity = FactoryActivity.objects.create(work=self.work, kind='ACT04',
            key=investigation_key(self.work, previous), plan_revision=self.work.plan_revision, status='succeeded')
        return FactoryAttempt.objects.create(activity=activity, number=1, phase='observed',
            fence=self.work.fence, observation=previous,
            result={'head': self.work.source_head_id, 'investigation': report, 'issue_resolution_verified': False})

    def test_pre_team_observation_preserves_exact_source_and_check_pins(self):
        _, value = factory.profile(self.work)
        state = factory_issues.snapshot(self.work, value, reader=self.a)[0]
        previous = deepcopy(state['native'])
        previous.pop('owner_context')
        legacy = self.legacy_investigation(state, previous)
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as captured:
            self.assertEqual(factory_issues.investigation(self.work, state).pk, legacy.pk)
        self.assertLessEqual(len(captured), 2)
        changed = deepcopy(state)
        changed['checks']['response'] = 999999
        self.assertIsNone(factory_issues.investigation(self.work, changed))
        changed = deepcopy(state)
        changed['native']['state_id'] += 1
        self.assertIsNone(factory_issues.investigation(self.work, changed))

    def test_earlier_display_wording_keeps_exact_team_authority_and_refuses_changed_pins(self):
        self.assign()
        factory_issues.sync_owner(self.work.pk)
        self.work.refresh_from_db()
        _, value = factory.profile(self.work)
        state = factory_issues.snapshot(self.work, value, reader=self.a)[0]
        previous = deepcopy(state['native'])
        previous['gaps'] = ['Project manager severity assessment is not recorded' if gap ==
            'PM severity classification is not recorded' else gap for gap in previous['gaps']]
        legacy = self.legacy_investigation(state, previous)
        self.assertEqual(factory_issues.investigation(self.work, state).pk, legacy.pk)
        changed = deepcopy(state)
        changed['native']['owner_context']['policy_id'] += 1
        self.assertIsNone(factory_issues.investigation(self.work, changed))
        changed = deepcopy(state)
        changed['native']['references']['revision_id'] = 999999
        self.assertIsNone(factory_issues.investigation(self.work, changed))


class IssueTeamConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.entry = issue_helpers.FactoryIssueTests()
        self.entry.setUp()
        configure(self.entry)
        self.issue = self.entry.state.issue

    def assign(self):
        e = self.entry
        return issue_teams.assign(e.a, e.c.pk, self.issue.pk, e.state.pk, 'team',
            'sample-engineering', e.a.pk, 'PM', e.e['requirements'].pk, 'Concurrent sample assignment',
            e.c.revision, work_id=e.work.pk, source_id=e.work.source_head_id)

    def test_competing_assignments_record_only_one_current_owner_intent(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        self.assertEqual(connection.vendor, 'postgresql')
        rev(self.entry.c)
        barrier = Barrier(2)

        def attempt():
            try:
                barrier.wait(timeout=10)
                try:
                    return ('saved', self.assign().pk)
                except ValidationError:
                    return ('refused', None)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: attempt(), range(2)))
        self.assertEqual([row[0] for row in outcomes].count('saved'), 1, outcomes)
        self.assertEqual(IssueTeamAssignment.objects.count(), 1)
        self.assertTrue(factory_issues.sync_owner(self.entry.work.pk))

    def test_busy_work_row_refuses_without_waiting_on_its_case_lock(self):
        from threading import Event, Thread
        from apps.workflows.models import FactoryWork

        locked, release = Event(), Event()
        rev(self.entry.c)

        def own_work():
            try:
                with transaction.atomic():
                    FactoryWork.objects.select_for_update().get(pk=self.entry.work.pk)
                    locked.set()
                    release.wait(timeout=15)
            finally:
                connections.close_all()

        worker = Thread(target=own_work)
        worker.start()
        try:
            self.assertTrue(locked.wait(timeout=5))
            with self.assertRaisesMessage(ValidationError, 'busy or unavailable'):
                self.assign()
            self.assertFalse(IssueTeamAssignment.objects.exists())
        finally:
            release.set()
            worker.join(timeout=15)

    def test_competing_exact_external_replies_have_one_native_successor(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        rev(self.entry.c)
        assignment = self.assign()
        self.issue.refresh_from_db()
        expected = rev(self.entry.c)
        key, source_time, barrier = uuid4(), timezone.now()-timedelta(minutes=1), Barrier(2)

        def record():
            try:
                barrier.wait(timeout=10)
                return issue_teams.record_reply(self.entry.a, self.entry.c.pk, self.issue.pk,
                    self.issue.current_id, assignment.pk, key, 'acknowledge', self.entry.e['requirements'].pk,
                    'Synthetic concurrent team reply', 'Investigate cause', 'Sample Engineering', 'email',
                    source_time, 'synthetic:concurrent-email', expected).pk
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: record(), range(2)))
        self.assertEqual(outcomes[0], outcomes[1])
        self.assertEqual(IssueTeamReply.objects.count(), 1)
