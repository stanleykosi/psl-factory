"""The adopted sample preparer and independent trial reviewer exercise the native asset route."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase

from apps.core.models import Case
from apps.finance import ppe
from apps.identity import staff
from apps.identity.models import Grant
from apps.workflows import factory, factory_ppe as flow
from apps.workflows.models import FactoryWork
from tests import railway_admitted_ppe_seed as seed, railway_admitted_schedule_seed as admission_seed
from tests.helpers import rev
from tests.railway_batch_walkthrough_seed import PREVIEW_PROJECT
from tests.test_ppe_opening_proof import pdf_file
from tests.test_staff_profiles import configured


ENVIRONMENT = {'RAILWAY_PROJECT_ID': PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
               'PSL_COMPOSED_WALKTHROUGH': '1'}


@patch.dict('os.environ', ENVIRONMENT)
@patch.object(admission_seed, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(admission_seed, 'ADMISSION_PROFILE', 'sample-reader')
class AdmittedPPEWalkthroughTests(TestCase):
    def test_admitted_preparer_preserves_their_identity_and_cannot_review_exact_asset_successor(self):
        data = configured()
        origin = data['scopes'][0]['case']
        reviewer = get_user_model().objects.create_user('psl-agent-trial')
        invitation, token = staff.invite(data['actor'], origin.pk, 'sample-invited-asset-preparer', 'Sample asset preparer',
                                         'sample-asset-preparer@example.invalid', ['case.read'], rev(origin),
                                         profile_key='sample-reader')
        maker = staff.accept(token, 'Synthetic!asset.account.972')
        before = set(Grant.objects.filter(user=maker).values_list('case_id', 'action', 'active'))
        sample = seed.prepare(invitation.pk, maker.pk)
        self.assertEqual(seed.prepare(invitation.pk, maker.pk), sample)
        case = Case.objects.get(pk=sample['case'], tenant=seed.TENANT, synthetic=True)
        self.assertFalse(FactoryWork.objects.filter(case=case).exists())
        self.assertEqual(set(Grant.objects.filter(user=maker).exclude(case=case).values_list('case_id', 'action', 'active')),
                         before)
        mapping_grant = Grant.objects.filter(user=maker, case=case, action='finance.calculate')
        self.assertEqual(mapping_grant.filter(active=True).count(), 1)
        mapping_grant.update(active=False)
        with self.assertRaises(PermissionDenied):
            ppe.prepare(maker, case.pk, sample['reference'], sample['register'], None, sample['mapping'], rev(case))
        mapping_grant.update(active=True)

        self.client.force_login(maker)
        started = self.client.post(sample['start_path'], {
            'line': flow.DEFINITION, 'case_id': str(case.pk), 'case_revision': rev(case),
            'idempotency_key': 'sample-admitted-assets-start', 'background': True,
            'intake': {'register_id': sample['register'], 'prior_id': None, 'ledger_id': sample['mapping']},
        }, content_type='application/json')
        self.assertEqual(started.status_code, 200, started.content)
        work = FactoryWork.objects.get(pk=started.json()['work_id'], case=case, actor=maker, definition=flow.DEFINITION)
        decision = f'/api/v1/work/{work.pk}/reviews'
        detail = f'/api/v1/work/{work.pk}/assets'
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        original = flow.schedule(work)
        self.assertEqual(seed.prepare(invitation.pk, maker.pk)['existing_work'], work.pk)
        self.assertIsNotNone(original, work.finding)
        self.assertEqual(original.actor_id, maker.pk)
        self.assertEqual(self.client.get(detail).json()['review_options'], [])

        self.client.force_login(reviewer)
        self.assertIn('return', next(row for row in self.client.get(detail).json()['review_options']
                                     if row['purpose'] == 'schedule')['verdicts'])
        response = self.client.post(decision, {'kind': 'asset', 'target_id': original.pk, 'purpose': 'schedule',
                                              'expected_revision': work.revision, 'case_revision': rev(case),
                                              'evidence_id': sample['review_evidence'], 'verdict': 'return',
                                              'note': 'Attach the exact original opening proof.'}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(self.client.get(detail).json()['opening_return'])
        self.client.force_login(maker)
        pin = self.client.get(detail).json()['opening_return']
        self.assertEqual(pin['target_id'], original.pk)
        work.refresh_from_db()
        with patch('adapters.case_uploads.put') as storage:
            response = self.client.post(detail + '/opening-proof', {'target_id': original.pk,
                                                   'review_id': pin['review_id'], 'expected_revision': work.revision,
                                                   'case_revision': rev(case), 'reason': 'Supplied opening proof.',
                                                   'file': pdf_file()[1]})
        self.assertEqual(response.status_code, 201, response.content)
        storage.assert_called_once()
        work.refresh_from_db()
        successor, _ = flow.source(work, maker)
        self.assertEqual(successor.actor_id, maker.pk)
        self.assertFalse(successor.reviews.exists())
        self.assertEqual(self.client.get(detail).json()['review_options'], [])
        self.client.force_login(reviewer)
        self.assertIn('register', [row['purpose'] for row in self.client.get(detail).json()['review_options']])
