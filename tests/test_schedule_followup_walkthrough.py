"""Exercise schedule approval, withdrawal and adjustment mapping through the current API."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.finance import analysis, schedules
from apps.finance.models import FinanceAdjustment, FinanceRun, ScheduleWork
from apps.workflows.models import FactoryWork
from tests import current_factory_checks as api, railway_schedule_followup_seed as seed
from tests.helpers import rev
from tests.railway_batch_walkthrough_seed import PREVIEW_PROJECT


ENVIRONMENT = {'RAILWAY_PROJECT_ID': PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
               'PSL_COMPOSED_WALKTHROUGH': '1'}


@patch.dict('os.environ', ENVIRONMENT)
class ScheduleFollowupWalkthroughTests(TestCase):
    def setUp(self):
        self.reviewer = get_user_model().objects.create_user('psl-agent-trial')
        self.client.force_login(self.reviewer)

    def test_export_stops_at_receiving_finance_review_and_maps_only_after_approval(self):
        sample = seed.prepare('receiving-adjustment')
        prior = seed.prepare('receiving-adjustment')
        self.assertTrue(prior['existing_work_preserved'])
        self.assertEqual(prior['adjustment'], sample['adjustment'])
        adjustment = FinanceAdjustment.objects.get(pk=sample['adjustment'])
        self.assertNotEqual(adjustment.actor_id, self.reviewer.pk)
        self.assertFalse(analysis.current_review(adjustment.source.case, 'adjustment', adjustment=adjustment)['valid'])

        case = adjustment.source.case
        path = f'projects/{case.pk}/accounting-adjustments/{adjustment.pk}'
        self.assertIsNone(api.read(self, path)['review_verdict'])

        def map_adjustment(status):
            return api.send(self, f"projects/{case.pk}/accounting-sources/{sample['finance_source']}/mappings",
                            {'case_revision': rev(case), 'adjustment_ids': [adjustment.pk]}, status=status)

        self.assertIn('current configured human review', map_adjustment(422)['message'])
        api.send(self, path, {'role': 'Finance', 'verdict': 'approve', 'evidence_id': sample['review_evidence'],
                 'case_revision': rev(case), 'note': 'Separately accepted the exact reporting adjustment.'}, status=201)
        self.assertEqual(api.read(self, path)['review_verdict'], 'approve')
        decision = adjustment.financereview_set.get()
        self.assertEqual(decision.actor_id, self.reviewer.pk)
        map_adjustment(201)
        result = FinanceRun.objects.get(case_id=sample['case'], kind='mapping', request__adjustment_ids=[adjustment.pk])
        self.assertFalse(result.result['ledger_posted'])

    def test_exact_approval_withdrawal_holds_report_and_restores_the_same_schedule(self):
        sample = seed.prepare('restore-approval')
        work = FactoryWork.objects.get(pk=sample['work'])
        schedule = ScheduleWork.objects.get(pk=sample['schedule'])
        self.assertNotEqual(schedule.actor_id, self.reviewer.pk)
        prior = schedules.approved(schedule)
        path = f'work/{work.pk}/finance-schedule'
        self.assertEqual(sample['report_path'], '/api/v1/' + path)
        before = api.read(self, path)
        self.assertIn('revoke', before['review_verdicts'])
        self.assertTrue(before['can_export'])

        def decide(verdict, note):
            api.review(self, work, 'schedule', target_id=schedule.pk, evidence_id=sample['review_evidence'],
                       verdict=verdict, note=note)

        decide('revoke', 'Synthetic withdrawal retained for separate restoration.')
        held = api.read(self, path)
        self.assertIn('approve', held['review_verdicts'])
        self.assertFalse(held['can_export'])
        self.assertNotEqual(held['stage'], 'complete')
        with self.assertRaisesMessage(ValidationError, 'Current exact human approval required'):
            schedules.approved(schedule)
        decide('approve', 'Restored the same selected original schedule.')
        current = schedules.approved(schedule)
        self.assertNotEqual(current.pk, prior.pk)
        self.assertEqual(list(schedule.reviews.order_by('pk').values_list('verdict', flat=True)),
                         ['approve', 'revoke', 'approve'])
        restored = api.read(self, path)
        self.assertEqual(restored['review_id'], current.pk)
        self.assertEqual(restored['stage'], 'complete')
        self.assertTrue(restored['can_export'])
