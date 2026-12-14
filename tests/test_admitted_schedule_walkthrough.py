"""An accepted identity starts its own synthetic Finance work with narrowly scoped access."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.core.models import Case
from apps.identity import staff
from apps.identity.models import Grant
from apps.workflows import factory, factory_schedules as schedules
from apps.workflows.models import FactoryWork
from tests import railway_admitted_schedule_seed as seed
from tests.helpers import rev
from tests.railway_batch_walkthrough_seed import PREVIEW_PROJECT
from tests.test_staff_profiles import configured


ENVIRONMENT = {'RAILWAY_PROJECT_ID': PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
               'PSL_COMPOSED_WALKTHROUGH': '1'}


@patch.dict('os.environ', ENVIRONMENT)
@patch.object(seed, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(seed, 'ADMISSION_PROFILE', 'sample-reader')
class AdmittedScheduleWalkthroughTests(TestCase):
    def test_exact_admitted_user_starts_new_case_and_keeps_invitation_and_original_scope(self):
        data = configured()
        origin = data['scopes'][0]['case']
        inviter = data['actor']
        reviewer = get_user_model().objects.create_user('psl-agent-trial')
        invitation, token = staff.invite(inviter, origin.pk, 'sample-invited-schedule-preparer', 'Sample schedule preparer',
                                         'sample-schedule-preparer@example.invalid', ['case.read'], rev(origin),
                                         profile_key='sample-reader')
        with self.assertRaisesMessage(RuntimeError, 'No exact matching accepted synthetic invitation'):
            seed.prepare(invitation.pk, 987654)
        self.assertFalse(Case.objects.filter(tenant=seed.TENANT).exists())
        maker = staff.accept(token, 'Synthetic!schedule.account.816')
        original_grants = list(Grant.objects.filter(user=maker).values_list('case_id', 'action', 'active'))
        original_password = maker.password

        sample = seed.prepare(invitation.pk, maker.pk)
        self.assertEqual(seed.prepare(invitation.pk, maker.pk), sample)
        case = Case.objects.get(pk=sample['case'], synthetic=True, tenant=seed.TENANT)
        self.assertIsNone(sample['existing_work'])
        self.assertFalse(FactoryWork.objects.filter(case=case).exists())
        maker.refresh_from_db()
        self.assertTrue(maker.password == original_password)
        self.assertEqual(list(Grant.objects.filter(user=maker).exclude(case=case).values_list('case_id', 'action', 'active')),
                         original_grants)
        self.assertEqual(set(Grant.objects.filter(user=maker, case=case, active=True).values_list('action', flat=True)),
                         set(seed.MAKER_ACTIONS))

        self.client.force_login(maker)
        started = self.client.post(sample['start_path'], {
            'line': schedules.DEFINITION, 'case_id': str(case.pk), 'case_revision': rev(case),
            'idempotency_key': 'sample-admitted-schedule-start', 'background': True,
            'intake': {'kind': 'income', 'parent_id': sample['mapping'], 'evidence_id': sample['source'], 'payload': None},
        }, content_type='application/json')
        self.assertEqual(started.status_code, 200, started.content)
        work = FactoryWork.objects.get(pk=started.json()['work_id'], case=case, actor=maker, definition=schedules.DEFINITION)
        decision = f'/api/v1/work/{work.pk}/reviews'
        detail = f'/api/v1/work/{work.pk}/finance-schedule'
        self.assertEqual(seed.prepare(invitation.pk, maker.pk)['existing_work'], work.pk)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        schedule = schedules.schedule(work)
        self.assertIsNotNone(schedule, work.finding)
        self.assertEqual(schedule.evidence_id, sample['source'])
        self.assertEqual(schedule.payload['rows'][-1]['key'], 'row-12')

        self.assertEqual(self.client.get(detail).json()['review_verdicts'], [])
        self.client.force_login(reviewer)
        self.assertIn('return', self.client.get(detail).json()['review_verdicts'])
        response = self.client.post(decision, {'kind': 'schedule', 'target_id': schedule.pk, 'expected_revision': work.revision,
                                               'case_revision': rev(case), 'evidence_id': sample['review_evidence'],
                                               'verdict': 'return', 'note': 'Review the row 12 relationship.'}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(self.client.get(detail).json()['returned'])
        self.client.force_login(maker)
        current = self.client.get(detail).json()
        self.assertIn('row-12', [row['key'] for row in current['returned']['rows']])
        response = self.client.post(detail, {'action': 'resubmit_row', 'schedule_id': schedule.pk,
            'return_id': current['returned']['review_id'], 'expected_revision': current['expected_revision'],
            'case_revision': rev(case), 'row_key': 'row-12', 'relationship': 'reclassification'},
            content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        successor = schedules.schedule(work)
        self.assertEqual(successor.payload['rows'][-1]['relationship'], 'reclassification')
        self.assertFalse(successor.reviews.exists())
        self.assertEqual(schedule.reviews.get().verdict, 'return')
