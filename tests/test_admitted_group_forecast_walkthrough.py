from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.documents.models import ControlledReview, Publication, PublicationReceipt
from apps.identity import staff
from apps.identity.models import Grant
from apps.policy.models import Configuration
from apps.policy.services import active_component, transition
from apps.workflows import factory, factory_forecast as flow
from apps.workflows.models import FactoryWork
from tests import railway_admitted_group_forecast_seed as seed, railway_admitted_schedule_seed as admission_seed
from tests import current_factory_checks as api
from tests.helpers import rev
from tests.railway_batch_walkthrough_seed import PREVIEW_PROJECT
from tests.test_staff_profiles import configured


@patch.dict('os.environ', {'RAILWAY_PROJECT_ID': PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
                         'PSL_COMPOSED_WALKTHROUGH': '1'})
@patch.object(admission_seed, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(admission_seed, 'ADMISSION_PROFILE', 'sample-reader')
class AdmittedGroupForecastWalkthroughTests(TestCase):
    def test_return_and_narrowed_disclosure_require_fresh_independent_approval(self):
        self.enterContext(patch.object(timezone, 'localdate', return_value=timezone.localdate()))
        data = configured()
        origin = data['scopes'][0]['case']
        reviewer = get_user_model().objects.create_user('psl-agent-trial')
        invitation, token = staff.invite(data['actor'], origin.pk, 'sample-group-preparer', 'Sample group preparer',
            'sample-group-preparer@example.invalid', ['case.read'], rev(origin), profile_key='sample-reader')
        maker = staff.accept(token, 'Synthetic!forecast.account.972')
        original_grants = set(Grant.objects.filter(user=maker).values_list('case_id', 'action', 'active'))
        sample = seed.prepare(invitation.pk, maker.pk)
        work = FactoryWork.objects.get(pk=sample['work'], actor=maker, case__synthetic=True)
        case = work.case
        self.assertEqual(seed.prepare(invitation.pk, maker.pk), dict(sample, preserved=True))
        self.assertEqual(set(Grant.objects.filter(user=maker).exclude(case=case).values_list('case_id', 'action', 'active')),
                         original_grants)
        old = flow.document(work)
        self.assertFalse(old.version.reviews.exists())
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())
        self.assertEqual(old.version.created_by_id, maker.pk)
        decision_path = f'work/{work.pk}/forecast'

        def history():
            result = api.read(self, f'work/{work.pk}/history', query={'kind': 'decision'})
            self.assertIsNone(result['next_before'])
            return result['items']

        returned_reason = 'Remove the expected date before this sample report is shared with the group.'
        approval_reason = 'The narrowed report and its exact recipient are approved.'

        def review(verdict, version_id, status=201):
            return api.send(self, decision_path, {
                'action': 'group_review', **api.versions(work), 'scenario_id': sample['selection']['scenario_id'],
                'version_id': version_id, 'role': 'Finance', 'verdict': verdict,
                'reason': returned_reason if verdict == 'return' else approval_reason,
            }, status=status)

        self.client.force_login(maker)
        review('approve', old.version_id, status=403)
        self.client.force_login(reviewer)
        self.assertEqual(api.read(self, decision_path)['version_id'], old.version_id)
        review('return', old.version_id)
        original = ControlledReview.objects.get(version=old.version)
        self.assertEqual(original.verdict, 'return')
        returned, = history()
        self.assertEqual((returned['entry_id'], returned['status'], returned['reason']),
                         (original.pk, 'return', returned_reason))
        observer = get_user_model().objects.create_user('sample-forecast-work-reader')
        Grant.objects.bulk_create([Grant(case=case, user=observer, action=action) for action in
                                   ('case.read', 'factory.read', 'finance.read', 'document.review_controlled')])
        self.client.force_login(observer)
        with CaptureQueriesContext(connection) as observed:
            self.assertEqual(history(), [])
        self.assertFalse(any('"documents_controlledreview"."note"' in query['sql'] for query in observed))

        self.client.force_login(maker)
        self.assertEqual(history()[0]['reason'], returned_reason)
        for holder, permission in ((reviewer, 'document.review_controlled'), (maker, 'finance.forecast.capture')):
            grant = Grant.objects.get(case=case, user=holder, action=permission)
            Grant.objects.filter(pk=grant.pk).update(active=False)
            try:
                with CaptureQueriesContext(connection) as observed:
                    self.assertEqual(history(), [])
                self.assertFalse(any('"documents_controlledreview"."note"' in query['sql'] for query in observed))
            finally:
                Grant.objects.filter(pk=grant.pk).update(active=True)
        disclosure = {**api.versions(work), 'run_id': sample['run'], 'base_configuration': sample['configuration'],
            'rows': ['receipt-1'], 'fields': ['kind', 'residual'], 'metadata': ['currency', 'basis', 'as_of'],
            'recipients': [sample['recipient']], 'reviewer_roles': ['Finance'], 'publisher_roles': ['Finance'],
            'allow_preparer_review': False, 'oracle': sample['corrected_oracle'], 'decision': sample['decision'],
            'effective_from': timezone.now().isoformat()}
        api.send(self, decision_path + '/disclosure', disclosure, status=201)
        successor = Configuration.objects.filter(case=case, component='D10.audience_projection_rules').latest('pk')
        self.assertEqual(active_component('D10.audience_projection_rules', case).pk, sample['configuration'])
        transition(reviewer, successor.pk, 'validated')
        transition(reviewer, successor.pk, 'active')
        work.refresh_from_db()
        flow.correct(maker, work.pk, work.revision, rev(case), sample['selection'], 'Prepare from the narrowed disclosure.')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        fresh = flow.document(work)
        self.assertNotEqual(fresh.version_id, old.version_id)
        self.assertEqual(fresh.snapshot['projection']['fields'], ['kind', 'residual'])
        self.assertFalse(fresh.version.reviews.exists())

        self.client.force_login(reviewer)
        previous, = history()
        self.assertEqual((previous['entry_id'], previous['station'], previous['reason']),
                         (original.pk, 'Earlier group forecast', returned_reason))
        review('approve', fresh.version_id)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        receipt = PublicationReceipt.objects.get(publication__factory_work=work)
        self.assertEqual((receipt.publication.version_id, receipt.recipient_id), (fresh.version_id, sample['recipient']))
        self.assertEqual(old.version.reviews.get().verdict, 'return')
        with CaptureQueriesContext(connection) as observed:
            current, prior = history()
        self.assertEqual((current['entry_id'], current['station'], current['status'], current['reason']),
                         (fresh.version.reviews.get().pk, 'Group forecast', 'approve', approval_reason))
        self.assertEqual(prior, previous)
        self.assertTrue(any('"documents_controlledreview"' in query['sql'] and 'LIMIT 12' in query['sql'] for query in observed))
