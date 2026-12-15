"""Tola reads the real issue registers, including issues without a follow-up work item."""
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.agents import assistant, chat_briefing, chat_issue_overview as overview, chat_operations
from apps.agents.assistant_models import AssistantConversation
from apps.core.services import add_evidence
from apps.identity import teams
from apps.identity.team_models import StaffMembership
from apps.pmo import issue_teams
from apps.pmo.issues import log_issue, update_issue
from apps.pmo.models import IssueState
from apps.policy.issue_team_validators import COMPONENT
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows.models import FactoryWork
from tests import test_project_issue_register as register
from tests.helpers import admit_department, rev, roles, setup_case


COUNT = 'How many unresolved issues do I have?'
OPEN = 'Show me open issues'


class IssueRouting(SimpleTestCase):
    def test_tola_register_questions_do_not_take_over_commands_or_finance(self):
        room = SimpleNamespace(persona='tola')
        for text in (COUNT, OPEN, 'Show open issues', 'Which issues are still open?'):
            self.assertEqual(chat_operations._route(room, text, '', {}, []), 'briefing', text)
            self.assertFalse(chat_briefing.matches(SimpleNamespace(persona='chidi'), text))
        for text in ('Log an issue', 'Open my issues', 'Show issue progress', 'Resolve issue',
                     'Set issue severity', 'Record issue closure', 'Show issue details for work #11'):
            self.assertEqual(chat_operations._route(room, text, 'briefing', {'mode': 'issues'}, []), 'lines', text)
        for text in ('next issues', 'next page', 'show more', 'previous issues'):
            self.assertTrue(overview.request(text, {'mode': 'issues'}))
            self.assertFalse(overview.request(text, {'mode': 'projects'}))


class IssueOverview(TestCase):
    log = register.ProjectIssueRegisterTests.log
    legacy = register.ProjectIssueRegisterTests.legacy

    @classmethod
    def setUpTestData(cls):
        cls.actor, cls.case = setup_case()
        cls.proof = add_evidence(cls.actor, cls.case.pk, 'completion', 'Issue evidence', 'synthetic:register')
        cls.policy = add_evidence(cls.actor, cls.case.pk, 'policy_decision', 'Sample roles', 'synthetic:register')
        roles(cls.actor, cls.case, cls.policy)
        cls.lead, cls.member = admit_department(cls.actor, cls.case, 'pmo-lead', member=True)
        cls.room = AssistantConversation.objects.create(actor=cls.lead, case=cls.case, persona='tola', scope='department')

    def ask(self, text, room=None):
        room = room or self.room
        row = assistant.reserve(room.actor, room.pk, uuid4(), text)
        self.assertEqual(row.status, 'answered', text)
        self.assertEqual(row.operation['tool'], 'briefing', text)
        self.assertIsNone(row.started_work_id)
        self.assertFalse(FactoryWork.objects.exists())
        return row

    def change(self, state, action, **fields):
        return update_issue(self.actor, self.case.pk, state.issue_id, state.pk, action, self.proof.pk,
                            'Owner update', rev(self.case), **fields)

    def test_empty_register_unknown_legacy_status_and_no_read_scope_are_distinct(self):
        empty = self.ask(COUNT)
        self.assertIn('0 unresolved issues', empty.answer)
        self.legacy('UNMAPPED', status='Unknown legacy value')
        partial = self.ask(COUNT)
        self.assertIn('excluded 1', partial.answer)
        self.assertNotIn('UNMAPPED', partial.answer)
        self.assertFalse(chat_operations.verified(empty))
        denied = overview.reply(self.room, chat_briefing._scope(self.room).none(), 'show open issues', {})
        self.assertIn('access', denied.answer)
        self.assertFalse(denied.metrics)
        self.assertFalse(denied.links)

    def test_current_states_are_distinct_from_owner_work_and_resolved_is_not_closed(self):
        self.log('OPEN-1', 'Awaiting classification')
        started = self.log('STARTED-1', 'Investigating')
        self.change(self.change(started, 'acknowledge'), 'start')
        fixed = self.log('FIXED-1', 'Fix recorded', 'High')
        proof = add_evidence(self.actor, self.case.pk, 'resolution', 'Applied fix', 'synthetic:register')
        self.change(self.change(fixed, 'acknowledge'), 'resolve', fix_id=proof.pk)
        self.legacy('CLOSED-1', status='Closed')
        before = IssueState.objects.count()
        result = self.ask(COUNT)
        self.assertIn('2 unresolved issues', result.answer)
        self.assertIn('OPEN-1', result.answer)
        self.assertIn('STARTED-1', result.answer)
        self.assertIn('Severity not set', result.answer)
        self.assertIn('No follow-up yet', result.answer)
        self.assertNotIn('FIXED-1', result.answer)
        self.assertNotIn('CLOSED-1', result.answer)
        metrics = result.operation['result']['metrics']
        self.assertEqual({m['label']: m['value'] for m in metrics}, {'Open': '1', 'In progress': '1', 'Resolved': '1'})
        opened = self.ask(OPEN)
        self.assertIn('1 open issue', opened.answer)
        self.assertNotIn('STARTED-1', opened.answer)
        self.assertEqual(IssueState.objects.count(), before)
        self.assertEqual(opened.operation['result']['links'][0]['url'], f'/projects/{self.case.pk}/registers')

    def test_projects_members_and_public_proofs_constrain_both_totals_and_page(self):
        self.log('OWN-1', 'Team register')
        other, project = setup_case(username='other-pm')
        proof = add_evidence(other, project.pk, 'completion', 'Other project', 'synthetic:register')
        log_issue(other, project.pk, 'OTHER-1', 'Different project', 'Bug', other.pk, 'Check', proof.pk, 'Seen', rev(project))
        private = add_evidence(self.actor, self.case.pk, 'approval_source', 'Private source', 'synthetic:private')
        for i, extra in enumerate(({'evidence': private}, {'fix': private}, {'root_cause': private},
                                   {'evidence': proof}, {'external_links': [{'evidence_id': proof.pk}]},
                                   {'external_links': [{'evidence_id': private.pk}]}, {'external_links': [False]})):
            self.legacy(f'HIDDEN-{i}', status='Open', **extra)
        with CaptureQueriesContext(connection) as queries:
            view = self.ask(COUNT)
        self.assertIn('2 unresolved issues', view.answer)
        self.assertIn('OTHER-1', view.answer)
        self.assertNotIn('HIDDEN-', view.answer)
        for sql in queries:
            self.assertNotIn('"pmo_issuestate"."note"', sql['sql'])
            self.assertNotIn('"core_evidence"."body"', sql['sql'])
        for person, scope in ((self.lead, 'project'), (self.member, 'department')):
            room = AssistantConversation.objects.create(actor=person, case=self.case, persona='tola', scope=scope)
            result = self.ask(OPEN, room)
            self.assertIn('1 open issue', result.answer)
            self.assertIn('OWN-1', result.answer)
            self.assertNotIn('OTHER-1', result.answer)
            self.assertNotIn(str(project.pk), str(result.operation))

    def test_pages_and_stale_history_recheck_the_displayed_state(self):
        for i in range(overview.PAGE + 1):
            state = self.log(f'PAGE-{i:02}', 'Issue for the register')
        first = self.ask(OPEN)
        self.assertIn('Next issues', first.operation['result']['suggestions'])
        self.assertNotIn('PAGE-00', first.answer)
        second = self.ask('Next issues')
        self.assertIn('PAGE-00', second.answer)
        self.assertNotIn('PAGE-01', second.answer)
        back = self.ask('Previous issues')
        self.assertEqual(back.answer, first.answer)
        self.change(state, 'acknowledge')
        self.assertFalse(chat_operations.verified(first))
        stale = self.ask('Next issues')
        self.assertNotIn('PAGE-', stale.answer)
        self.assertIn('changed', stale.answer)
        self.client.force_login(self.lead)
        response = self.client.get(f'/api/v1/assistant/turns/{first.pk}')
        self.assertEqual(response.status_code, 200, response.content[:250])
        self.assertEqual(response.json()['status'], 'source_changed')
        self.assertIsNone(response.json()['answer'])
        self.assertIsNone(response.json()['result'])

    def test_team_owner_matches_the_register_and_revoking_the_role_invalidates_the_card(self):
        state = self.log('EXTERNAL', 'Team-owned defect')
        settings = json.loads(Path('fixtures/issue-team-controls.json').read_text())['value']
        config = draft_operator_policy(self.actor, self.case.pk, COMPONENT, settings, self.policy.pk, timezone.now())
        transition(self.actor, config.pk, 'validated')
        transition(self.actor, config.pk, 'active')
        team = next(r for r in settings['teams'] if r['key'] == 'sample-engineering')
        issue_teams.assign(self.actor, self.case.pk, state.issue_id, state.pk, 'team', team['key'],
                           self.actor.pk, 'PM', self.proof.pk, 'Synthetic recorded team', rev(self.case))
        card = self.ask(OPEN)
        self.assertIn(team['label'], card.answer)
        self.assertTrue(chat_operations.verified(card))
        membership = StaffMembership.objects.get(case=self.case, user=self.lead, active=True)
        teams.revoke(self.actor, self.case.pk, membership.pk, 'End sample appointment')
        self.assertFalse(chat_operations.verified(card))
