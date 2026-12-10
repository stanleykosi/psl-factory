"""10 Dec 2026 (L05): the PM's changes to Tola's plan are numbered revisions; each billing stage sits on one milestone and the plan matches the SOW;
confirming the plan makes the delivery and PMO milestones from it, each carrying its billing stage."""
from unittest import mock

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import SimpleTestCase, TestCase

from apps.core.models import Audit, Evidence
from apps.pmo import plan_split, planning, planning_costing, planning_revision as revision
from apps.pmo.models import PlanRevision, PlannedMilestone

STAGES = [{'name': 'Contract signed', 'percent': '30', 'trigger': 'SOW signed'}, {'name': 'Pilot live', 'percent': '40', 'trigger': 'Pilot live'},
          {'name': 'Full rollout', 'percent': '30', 'trigger': 'Go-live / Full rollout'}]
# Tola's plan: two phases, Pilot live carrying stage 1 and the last phase carrying go-live (stage 2)
TOLA = [{'origin': 0, 'phase': 'Design and setup', 'milestone': 'Designs approved', 'weeks': 2, 'stage': None, 'why': 'UI/UX holds 30 of the 100 team days.'},
        {'origin': 1, 'phase': 'Pilot', 'milestone': 'Pilot live', 'weeks': 4, 'stage': 1, 'why': 'A pilot.'},
        {'origin': 2, 'phase': 'Rollout', 'milestone': 'Full rollout', 'weeks': 1, 'stage': 2, 'why': 'The last phase.'}]


def phase(origin=0, name='Design and setup', milestone='Designs approved', weeks=2, stage=None, why='Because.'):
    return {'origin': origin, 'phase': name, 'milestone': milestone, 'weeks': weeks, 'stage': stage, 'why': why}


def placed(*rows):
    """A plan of three phases with the given billing stages (an index into STAGES, or None) on each."""
    return [dict(TOLA[i], stage=stage) for i, stage in enumerate(rows)]


class CleanTests(SimpleTestCase):
    def test_trims_words_and_keeps_order(self):
        rows = revision.clean([phase(1, '  Pilot  ', ' Pilot live ', stage=1, why=' Because. '), phase(None, 'Extra', 'Extra done', 1)], 2, STAGES)
        self.assertEqual(rows, [phase(1, 'Pilot', 'Pilot live', stage=1), phase(None, 'Extra', 'Extra done', 1)])

    def test_refuses_every_malformed_plan(self):
        bad = {
            'not a list': 'phases', 'none': None, 'empty': [], 'too many': [phase(None)] * 15,
            'row not an object': ['phase'], 'missing key': [{'origin': 0, 'phase': 'a', 'weeks': 1}],
            'missing stage': [{key: value for key, value in phase().items() if key != 'stage'}],
            'missing reason': [{key: value for key, value in phase().items() if key != 'why'}],
            'extra key': [{**phase(), 'note': 'x'}],
            'origin out of range': [phase(2)], 'origin negative': [phase(-1)], 'origin text': [phase('0')], 'origin bool': [phase(True)],
            'origin repeated': [phase(0), phase(0)],
            'stage out of range': [phase(stage=3)], 'stage negative': [phase(stage=-1)], 'stage text': [phase(stage='1')], 'stage bool': [phase(stage=True)],
            'stage float': [phase(stage=1.0)],
            'reason not text': [phase(why=3)], 'reason long': [phase(why='x' * 601)],
            'weeks zero': [phase(weeks=0)], 'weeks over': [phase(weeks=53)], 'weeks float': [phase(weeks=2.0)],
            'weeks text': [phase(weeks='2')], 'weeks bool': [phase(weeks=True)], 'weeks negative': [phase(weeks=-1)],
            'phase blank': [phase(name='')], 'phase spaces': [phase(name='   ')], 'phase number': [phase(name=3)],
            'milestone blank': [phase(milestone='')], 'milestone tab': [phase(milestone='\t\n')], 'phase long': [phase(name='x' * 161)],
            'milestone long': [phase(milestone='x' * 161)],
            'runs past a year': [phase(0, weeks=30), phase(1, 'b', 'b', 30)],
        }
        for label, value in bad.items():
            with self.subTest(label), self.assertRaises(ValidationError):
                revision.clean(value, 2, STAGES)

    def test_a_phase_saved_before_billing_stages_were_placed_reads_with_none(self):
        self.assertEqual(revision.readable([{'origin': 0, 'phase': 'a', 'milestone': 'b', 'weeks': 1}]), [phase(0, 'a', 'b', 1, None, '')])


class SaveTests(TestCase):
    def setUp(self):
        from .helpers import setup_case

        self.actor, self.case = setup_case()
        self.packet = Evidence.objects.create(case=self.case, kind='planning_packet', version=1, body='{}', source='test:packet', sha256='0' * 64, created_by=self.actor)
        self.confirmed = None
        self.allowed = True
        self.stages = STAGES
        patches = [
            mock.patch.object(planning, 'locked', lambda actor, case_id, purpose: self.case),
            mock.patch.object(planning, 'packet', lambda case, packet_id: (self.packet, {'payload': {'costing_backed': True}})),
            mock.patch.object(planning_costing, 'may_confirm', lambda actor, case: self.allowed),
            mock.patch.object(planning_costing, 'confirmation', lambda case, packet: self.confirmed),
            mock.patch.object(revision, 'rule_split', lambda case: [dict(p) for p in TOLA]),
            mock.patch.object(revision, 'costing_stages', lambda case: self.stages),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def save(self, phases, expected=None):
        return revision.save(self.actor, self.case.pk, self.packet.pk, self.case.revision if expected is None else expected, phases)

    def test_tolas_own_plan_is_her_split_by_role(self):
        self.assertEqual(revision.baseline(self.case, self.packet), TOLA)
        self.assertEqual(revision.baseline(self.case), TOLA)

    def test_a_model_draft_recorded_for_the_packet_is_tolas_plan(self):
        drafted = [phase(0, 'Build', 'Build done', 5, None, 'A model said so.'), phase(1, 'Pilot', 'Pilot live', 1, 1, 'x'), phase(2, 'Rollout', 'Full rollout', 1, 2, 'y')]
        with mock.patch('apps.agents.plan_writer.propose', return_value=drafted):
            revision.draft(self.actor, self.case, self.packet)
            revision.draft(self.actor, self.case, self.packet)    # once per packet
        self.assertEqual(Audit.objects.filter(case=self.case, action=revision.DRAFTED).count(), 1)
        self.assertEqual(revision.baseline(self.case, self.packet), drafted)
        self.assertEqual(revision.baseline(self.case, None), TOLA)    # another packet has none

    def test_with_no_model_nothing_is_recorded_and_the_rule_stands(self):
        with mock.patch('apps.agents.plan_writer.propose', return_value=None):
            revision.draft(self.actor, self.case, self.packet)
        self.assertEqual(Audit.objects.filter(case=self.case, action=revision.DRAFTED).count(), 0)
        self.assertEqual(revision.baseline(self.case, self.packet), TOLA)

    def test_each_save_is_a_new_numbered_revision_with_who_and_when_and_earlier_ones_stay(self):
        before = self.case.revision
        first = self.save([phase(0, 'Design', 'Designs approved', 3), phase(1, 'Pilot', 'Pilot live', 4, 1), phase(2, 'Rollout', 'Full rollout', 1, 2)])
        second = self.save([phase(0, 'Design', 'Designs approved', 3), phase(None, 'Training', 'Staff trained', 1), phase(1, 'Pilot', 'Pilot live', 4, 1), phase(2, 'Rollout', 'Full rollout', 1, 2)])
        self.assertEqual((first.number, second.number), (1, 2))
        self.assertEqual((second.actor, second.packet), (self.actor, self.packet))
        self.assertIsNotNone(second.created_at)
        self.assertEqual(list(PlanRevision.objects.order_by('number').values_list('number', flat=True)), [1, 2])
        self.assertEqual(revision.latest(self.case, self.packet).number, 2)
        self.assertEqual(self.case.revision, before + 2)
        self.assertEqual(Audit.objects.filter(case=self.case, action=revision.ACTION).count(), 2)

    def test_saving_what_is_already_on_record_adds_nothing(self):
        self.save(revision.baseline(self.case, self.packet))
        self.assertEqual(PlanRevision.objects.count(), 0)
        plan = [phase(0, 'Design', 'Designs approved', 3), phase(1, 'Pilot', 'Pilot live', 4, 1), phase(2, 'Rollout', 'Full rollout', 1, 2)]
        row = self.save(plan)
        again = self.save(plan)
        self.assertEqual(again.pk, row.pk)
        self.assertEqual(PlanRevision.objects.count(), 1)

    def test_only_who_may_confirm_the_plan_may_change_it(self):
        self.allowed = False
        with self.assertRaises(PermissionDenied):
            self.save(placed(None, 1, 2))
        self.assertEqual(PlanRevision.objects.count(), 0)

    def test_a_confirmed_plan_is_not_changed_here(self):
        self.confirmed = object()
        with self.assertRaises(ValidationError):
            self.save(placed(None, 1, 2))
        self.assertEqual(PlanRevision.objects.count(), 0)

    def test_a_stale_page_is_refused_and_a_bad_plan_writes_nothing(self):
        with self.assertRaises(ValidationError):
            self.save(placed(None, 1, 2), expected=self.case.revision - 1)
        with self.assertRaises(ValidationError):
            self.save([phase(5, 'Design', 'Designs approved', 3)])
        self.assertEqual(PlanRevision.objects.count(), 0)

    def test_a_billing_stage_can_move_to_another_milestone(self):
        row = self.save(placed(1, None, 2))    # Pilot live on the first milestone; the stage due at signing stays above phase 1
        self.assertEqual([p['stage'] for p in row.phases], [1, None, 2])

    def test_a_stage_left_unplaced_is_refused_and_writes_nothing(self):
        for label, plan in {'pilot unplaced': placed(None, None, 2), 'rollout unplaced': placed(None, 1, None), 'both unplaced': placed(None, None, None)}.items():
            with self.subTest(label), self.assertRaises(ValidationError) as caught:
                self.save(plan)
            self.assertIn('is not on any milestone', ' '.join(caught.exception.messages))
        self.assertEqual(PlanRevision.objects.count(), 0)

    def test_a_stage_on_two_milestones_is_refused_and_writes_nothing(self):
        with self.assertRaises(ValidationError) as caught:
            self.save(placed(1, 1, 2))
        self.assertIn('is on two milestones', ' '.join(caught.exception.messages))
        self.assertEqual(PlanRevision.objects.count(), 0)

    def test_the_stage_due_at_signing_cannot_be_placed_on_a_milestone(self):
        with self.assertRaises(ValidationError) as caught:
            self.save(placed(0, 1, 2))
        self.assertIn('due when the SOW is signed', ' '.join(caught.exception.messages))
        self.assertEqual(PlanRevision.objects.count(), 0)

    def test_stages_that_do_not_add_up_to_the_sow_are_refused(self):
        self.stages = [dict(s, percent='20') if s['name'] == 'Full rollout' else s for s in STAGES]
        with self.assertRaises(ValidationError) as caught:
            self.save(placed(None, 1, 2))
        self.assertIn('add up to 90%', ' '.join(caught.exception.messages))
        self.stages = []
        with self.assertRaises(ValidationError):
            self.save(placed(None, None, None))
        self.assertEqual(PlanRevision.objects.count(), 0)

    def test_an_unplaced_stage_is_refused_for_every_input_of_its_kind(self):
        for stage in (None, 3, -1, '1', True, 1.0, [1]):
            with self.subTest(repr(stage)), self.assertRaises(ValidationError):
                self.save([phase(0, 'Design', 'Designs approved', 2, stage), phase(1, 'Pilot', 'Pilot live', 4, None), phase(2, 'Rollout', 'Full rollout', 1, 2)])
        self.assertEqual(PlanRevision.objects.count(), 0)

    def test_history_is_append_only(self):
        row = self.save([phase(0, 'Design', 'Designs approved', 3), phase(1, 'Pilot', 'Pilot live', 4, 1), phase(2, 'Rollout', 'Full rollout', 1, 2)])
        row.weeks = 1
        with self.assertRaises(ValueError):
            row.save()
        with self.assertRaises(ValueError):
            row.delete()


class ConfirmHandoffTests(TestCase):
    """Confirming the plan: the plan must match the SOW, and its milestones are made for delivery and PMO from the PM's version."""

    def setUp(self):
        from .helpers import setup_case

        self.actor, self.case = setup_case()
        self.packet = Evidence.objects.create(case=self.case, kind='planning_packet', version=1, body='{}', source='test:packet', sha256='1' * 64, created_by=self.actor)
        self.confirmed = None
        patches = [
            mock.patch.object(planning, 'locked', lambda actor, case_id, purpose: self.case),
            mock.patch.object(planning, 'packet', lambda case, packet_id: (self.packet, {'payload': {'costing_backed': True}})),
            mock.patch.object(planning_costing, 'may_confirm', lambda actor, case: True),
            mock.patch.object(planning_costing, 'confirmation', lambda case, packet: self.confirmed),
            mock.patch.object(revision, 'rule_split', lambda case: [dict(p) for p in TOLA]),
            mock.patch.object(revision, 'costing_stages', lambda case: STAGES),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def confirm(self):
        return planning_costing.confirm(self.actor, self.case.pk, self.packet.pk, self.case.revision)

    def milestones(self):
        return list(PlannedMilestone.objects.filter(packet=self.packet).order_by('position'))

    def test_confirming_tolas_plan_makes_the_milestones_with_their_billing_stages(self):
        self.confirm()
        rows = self.milestones()
        self.assertEqual([(m.position, m.phase, m.name, m.weeks, m.start_week, m.end_week) for m in rows],
                         [(0, 'Design and setup', 'Designs approved', 2, 1, 2), (1, 'Pilot', 'Pilot live', 4, 3, 6), (2, 'Rollout', 'Full rollout', 1, 7, 7)])
        self.assertEqual([m.billing_stage for m in rows], [None, STAGES[1], STAGES[2]])
        self.assertEqual(revision.stage_of(self.case, 'Pilot live'), STAGES[1])
        self.assertIsNone(revision.stage_of(self.case, 'Designs approved'))
        self.assertIsNone(revision.stage_of(self.case, 'No such milestone'))

    def test_the_milestones_come_from_the_pms_confirmed_plan_not_tolas_or_costings(self):
        revision.save(self.actor, self.case.pk, self.packet.pk, self.case.revision,
                      [phase(0, 'Build', 'Build done', 5, 1), phase(None, 'Training', 'Staff trained', 2), phase(2, 'Go live', 'Live with depots', 1, 2)])
        self.confirm()
        rows = self.milestones()
        self.assertEqual([(m.name, m.weeks, m.start_week, m.end_week) for m in rows], [('Build done', 5, 1, 5), ('Staff trained', 2, 6, 7), ('Live with depots', 1, 8, 8)])
        self.assertEqual([m.billing_stage for m in rows], [STAGES[1], None, STAGES[2]])
        self.assertNotIn('Designs approved', [m.name for m in rows])

    def test_a_plan_that_does_not_match_the_sow_is_not_confirmed_and_makes_nothing(self):
        # Tola's own plan with the pilot stage taken off its milestone (a saved version that skipped the check, or a stage added to Costing since)
        row = PlanRevision.objects.create(case=self.case, packet=self.packet, number=1, phases=placed(None, None, 2), actor=self.actor)
        self.assertEqual(row.number, 1)
        with self.assertRaises(ValidationError) as caught:
            self.confirm()
        self.assertIn('“Pilot live” is not on any milestone', ' '.join(caught.exception.messages))
        self.assertEqual(self.milestones(), [])
        self.assertFalse(Audit.objects.filter(case=self.case, action=planning_costing.ACTION).exists())

    def test_confirming_twice_makes_the_milestones_once(self):
        self.confirm()
        revision.record_milestones(self.case, self.packet)
        self.assertEqual(len(self.milestones()), 3)

    def test_the_plan_stays_matched_to_the_sow_when_a_stage_is_added_to_costing_later(self):
        with mock.patch.object(revision, 'costing_stages', lambda case: STAGES + [{'name': 'Retention', 'percent': '0.5', 'trigger': 'After 6 months'}]):
            with self.assertRaises(ValidationError):
                revision.assert_matches(self.case, self.packet)
        revision.assert_matches(self.case, self.packet)

    def test_milestones_are_append_only(self):
        self.confirm()
        row = self.milestones()[0]
        row.name = 'Changed'
        with self.assertRaises(ValueError):
            row.save()
        with self.assertRaises(ValueError):
            row.delete()

    def test_the_plan_checks_run_on_the_pure_rule_too(self):
        self.assertEqual(plan_split.problems(placed(None, 1, 2), STAGES), [])
