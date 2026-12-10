"""10 Dec 2026 (L05): the PM's changes to Tola's plan are numbered revisions; Costing's estimate stays the baseline."""
from unittest import mock

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import SimpleTestCase, TestCase

from apps.core.models import Audit, Evidence
from apps.pmo import planning, planning_costing, planning_revision as revision
from apps.pmo.models import PlanRevision

from .helpers import setup_case

COSTING = [{'name': 'Designs approved', 'start_week': 1, 'end_week': 2}, {'name': 'Pilot live', 'start_week': 3, 'end_week': 6}]


def phase(origin=0, name='Design and setup', milestone='Designs approved', weeks=2):
    return {'origin': origin, 'phase': name, 'milestone': milestone, 'weeks': weeks}


class CleanTests(SimpleTestCase):
    def test_trims_words_and_keeps_order(self):
        rows = revision.clean([phase(1, '  Pilot  ', ' Pilot live '), phase(None, 'Extra', 'Extra done', 1)], 2)
        self.assertEqual(rows, [phase(1, 'Pilot', 'Pilot live'), phase(None, 'Extra', 'Extra done', 1)])

    def test_refuses_every_malformed_plan(self):
        bad = {
            'not a list': 'phases', 'none': None, 'empty': [], 'too many': [phase(None)] * 15,
            'row not an object': ['phase'], 'missing key': [{'origin': 0, 'phase': 'a', 'weeks': 1}],
            'extra key': [{**phase(), 'note': 'x'}],
            'origin out of range': [phase(2)], 'origin negative': [phase(-1)], 'origin text': [phase('0')], 'origin bool': [phase(True)],
            'origin repeated': [phase(0), phase(0)],
            'weeks zero': [phase(weeks=0)], 'weeks over': [phase(weeks=53)], 'weeks float': [phase(weeks=2.0)],
            'weeks text': [phase(weeks='2')], 'weeks bool': [phase(weeks=True)], 'weeks negative': [phase(weeks=-1)],
            'phase blank': [phase(name='')], 'phase spaces': [phase(name='   ')], 'phase number': [phase(name=3)],
            'milestone blank': [phase(milestone='')], 'milestone tab': [phase(milestone='\t\n')], 'phase long': [phase(name='x' * 161)],
            'milestone long': [phase(milestone='x' * 161)],
            'runs past a year': [phase(0, weeks=30), phase(1, 'b', 'b', 30)],
        }
        for label, value in bad.items():
            with self.subTest(label), self.assertRaises(ValidationError):
                revision.clean(value, 2)


class SaveTests(TestCase):
    def setUp(self):
        self.actor, self.case = setup_case()
        self.packet = Evidence.objects.create(case=self.case, kind='planning_packet', version=1, body='{}', source='test:packet', sha256='0' * 64, created_by=self.actor)
        self.confirmed = None
        self.allowed = True
        patches = [
            mock.patch.object(planning, 'locked', lambda actor, case_id, purpose: self.case),
            mock.patch.object(planning, 'packet', lambda case, packet_id: (self.packet, {'payload': {'costing_backed': True}})),
            mock.patch.object(planning_costing, 'may_confirm', lambda actor, case: self.allowed),
            mock.patch.object(planning_costing, 'confirmation', lambda case, packet: self.confirmed),
            mock.patch.object(revision, 'costing_milestones', lambda case: COSTING),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def save(self, phases, expected=None):
        return revision.save(self.actor, self.case.pk, self.packet.pk, self.case.revision if expected is None else expected, phases)

    def test_tolas_own_plan_is_costings_milestones(self):
        self.assertEqual(revision.baseline(self.case), [phase(0, 'Designs approved', 'Designs approved', 2), phase(1, 'Pilot live', 'Pilot live', 4)])

    def test_each_save_is_a_new_numbered_revision_with_who_and_when_and_earlier_ones_stay(self):
        before = self.case.revision
        first = self.save([phase(0, 'Design', 'Designs approved', 3), phase(1, 'Pilot live', 'Pilot live', 4)])
        second = self.save([phase(0, 'Design', 'Designs approved', 3), phase(None, 'Training', 'Staff trained', 1), phase(1, 'Pilot live', 'Pilot live', 4)])
        self.assertEqual((first.number, second.number), (1, 2))
        self.assertEqual((second.actor, second.packet), (self.actor, self.packet))
        self.assertIsNotNone(second.created_at)
        self.assertEqual(list(PlanRevision.objects.order_by('number').values_list('number', flat=True)), [1, 2])
        self.assertEqual(revision.latest(self.case, self.packet).number, 2)
        self.assertEqual(self.case.revision, before + 2)
        self.assertEqual(Audit.objects.filter(case=self.case, action=revision.ACTION).count(), 2)

    def test_saving_what_is_already_on_record_adds_nothing(self):
        self.save(revision.baseline(self.case))
        self.assertEqual(PlanRevision.objects.count(), 0)
        row = self.save([phase(0, 'Design', 'Designs approved', 3), phase(1, 'Pilot live', 'Pilot live', 4)])
        again = self.save([phase(0, 'Design', 'Designs approved', 3), phase(1, 'Pilot live', 'Pilot live', 4)])
        self.assertEqual(again.pk, row.pk)
        self.assertEqual(PlanRevision.objects.count(), 1)

    def test_only_who_may_confirm_the_plan_may_change_it(self):
        self.allowed = False
        with self.assertRaises(PermissionDenied):
            self.save([phase(0, 'Design', 'Designs approved', 3)])
        self.assertEqual(PlanRevision.objects.count(), 0)

    def test_a_confirmed_plan_is_not_changed_here(self):
        self.confirmed = object()
        with self.assertRaises(ValidationError):
            self.save([phase(0, 'Design', 'Designs approved', 3)])
        self.assertEqual(PlanRevision.objects.count(), 0)

    def test_a_stale_page_is_refused_and_a_bad_plan_writes_nothing(self):
        with self.assertRaises(ValidationError):
            self.save([phase(0, 'Design', 'Designs approved', 3)], expected=self.case.revision - 1)
        with self.assertRaises(ValidationError):
            self.save([phase(5, 'Design', 'Designs approved', 3)])
        self.assertEqual(PlanRevision.objects.count(), 0)

    def test_history_is_append_only(self):
        row = self.save([phase(0, 'Design', 'Designs approved', 3)])
        row.weeks = 1
        with self.assertRaises(ValueError):
            row.save()
        with self.assertRaises(ValueError):
            row.delete()
