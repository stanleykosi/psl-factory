"""The PM sees the draft, revises it, then confirms the resulting delivery milestones."""
import json
import os
from pathlib import Path
from unittest.mock import patch

from django.test import TestCase

from apps.agents import chat_lines
from apps.pmo import engagement, engagement_won, planning_costing, planning_revision
from apps.policy.engagement_validators import ASSIGN
from apps.workflows import factory_planning
from tests import test_psl_sow
from tests.helpers import rev
from tests.test_chat_lines import ask, conversation
from tests.test_engagement_from_costing_win import direct
from tests.test_engagement_intake import activate


class PlanRevision(TestCase):
    @classmethod
    def setUpTestData(cls):
        fixture = test_psl_sow.PslLineTests()
        data = fixture.make(rfp=True)
        fixture.through_approvals(data)
        cls.actor, cls.case = actor, case = data['actor'], data['case']
        disposition = direct(actor, case, data['rfp_evidence'])
        award = data['rfp_evidence']['rfp_outcome']
        engagement.capture(actor, case.pk, 'A', award.pk, 'RFP-SOW-1', 'capture', disposition.pk)
        rule = json.loads(Path('fixtures/engagement-intake.json').read_text())['assignment']
        activate(actor, case, ASSIGN, rule, data['sources']['policy_decision'])
        engagement.assign(actor, case.pk, actor.pk, 'PMO Lead', award.pk, 'assign')
        with patch.dict(os.environ, OPENROUTER_MODEL=''):
            cls.packet = engagement_won.adopt(actor, case.pk)
        cls.work = factory_planning.start(actor, case.pk, 'chat-plan', cls.packet.pk, 'RFP-SOW-1', rev(case))
        cls.room = conversation(actor, case, 'tola')

    def review(self):
        answer = ask(self.room, f'Show project plan for work #{self.work.pk}')
        self.assertIn('Core build complete', answer.answer)
        self.assertIn('Upfront', answer.answer)
        self.assertIn('Edit project plan', answer.suggestions)
        self.assertNotIn('Confirm project plan', answer.suggestions)
        self.assertTrue(chat_lines.current(self.room, answer.state))
        return answer

    def stage(self):
        check = ask(self.room, 'Move a billing stage; billing stage: Upfront; phase: Design and setup', self.review())
        self.assertIn('Confirm plan revision', check.answer)
        self.assertIn('Core build complete', check.answer)
        self.assertFalse(planning_revision.latest(self.case, self.packet))
        return check

    def test_correct_and_save_the_preview_before_a_separate_milestone_confirmation(self):
        review = self.review()
        held = ask(self.room, 'Confirm project plan', review)
        self.assertEqual(held.status, 'On hold', held.answer)
        self.assertIn('Upfront', held.answer)
        question = ask(self.room, 'Change phase Core build to 4 weeks', review)
        self.assertIn('Upfront', question.answer)
        proposal = ask(self.room, 'Design and setup', question)
        self.assertIn('Confirm plan revision', proposal.answer)
        revised = ask(self.room, 'Change weeks to 5', proposal)
        self.assertIn('Duration in weeks · 5', revised.answer)
        self.assertIn('Go-live', revised.answer)
        no = ask(self.room, 'go ahead', revised)
        self.assertFalse(planning_revision.latest(self.case, self.packet))
        result = ask(self.room, 'Confirm plan revision', no)
        self.assertEqual(result.work_id, self.work.pk, result.answer)
        phases = planning_revision.latest(self.case, self.packet).phases
        self.assertEqual(next(row['weeks'] for row in phases if row['phase'] == 'Core build'), 5)
        self.assertFalse(planning_costing.confirmation(self.case, self.packet))
        self.assertFalse(planning_revision.milestones(self.case, self.packet))
        check = ask(self.room, 'Confirm project plan', result)
        self.assertIn('Confirm plan', check.answer)
        for row in phases:
            self.assertIn(row['milestone'], check.answer)
        self.assertIn('Upfront', check.answer)
        self.assertFalse(planning_revision.milestones(self.case, self.packet))
        saved = ask(self.room, 'Confirm plan', check)
        self.assertEqual(saved.work_id, self.work.pk, saved.answer)
        self.assertEqual([p.name for p in planning_revision.milestones(self.case, self.packet)],
                         [row['milestone'] for row in phases])
        self.assertEqual(planning_costing.confirmation(self.case, self.packet).actor, self.actor)
        self.assertEqual(ask(self.room, 'Edit project plan', saved).status, 'On hold')

    def test_changed_revision_demands_a_fresh_preview(self):
        check = self.stage()
        phases = planning_revision.standing(self.case, self.packet)
        next(row for row in phases if row['phase'] == 'Core build')['stage'] = 0
        result = planning_revision.save(self.actor, self.case.pk, self.packet.pk, rev(self.case), phases)
        self.assertFalse(chat_lines.current(self.room, check.state))
        stale = ask(self.room, 'Confirm plan revision', check)
        self.assertNotEqual(stale.status, 'Recorded')
        self.assertEqual(planning_revision.latest(self.case, self.packet), result)

    def test_add_move_and_remove_a_checkpoint_without_touching_costing(self):
        before = planning_revision.costing_stages(self.case)
        answer = ask(self.room, 'Confirm plan revision', self.stage())
        for number, request in enumerate((
                'Add a phase; phase name: Rehearsal; milestone: Dry run; weeks: 2; position: last',
                'Move phase; phase: Rehearsal; position: 1', 'Remove phase Rehearsal'), 2):
            proposal = ask(self.room, request, answer)
            self.assertIn('Confirm plan revision', proposal.answer)
            answer = ask(self.room, 'Confirm plan revision', proposal)
            self.assertEqual(answer.work_id, self.work.pk, answer.answer)
            change = planning_revision.latest(self.case, self.packet)
            self.assertEqual(change.number, number)
            if number == 3:
                self.assertEqual(change.phases[0]['milestone'], 'Dry run')
        self.assertFalse(any(p['milestone'] == 'Dry run' for p in change.phases))
        self.assertEqual(planning_revision.costing_stages(self.case), before)
