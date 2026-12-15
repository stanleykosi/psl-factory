"""The synthetic preparation stops before making the browser's loss decisions."""

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Case
from apps.documents.models import Publication
from apps.identity.models import Grant
from apps.pmo import rfp_loss
from apps.pmo.models import ActionItem, RFPDisposition, RFPFollowupDispatch, RFPOutcome, RFPSubmission
from apps.policy.models import Configuration
from apps.policy.rfp_loss_validators import COMPONENT
from apps.policy.services import reference_values
from apps.workflows import factory_progress
from apps.workflows.models import FactoryProgress, FactoryWork
from tests import current_factory_checks as api
from tests.document_helpers import artifact
from apps.policy.rfp_loss_validators import SCHEMA
from tests.railway_commercial_loss_seed import DEBRIEF_REFERENCE, LESSON, RECORDER_ACTIONS, prepare


class CommercialLossWalkthroughSeedTests(TestCase):
    def test_pending_fixture_keeps_exact_sources_then_uses_only_native_human_actions(self):
        self.assertEqual(connection.vendor, 'postgresql')
        recorder = get_user_model().objects.create_user(username='sample-loss-browser-recorder')
        sample = prepare(recorder)
        case = Case.objects.get(pk=sample['case'])
        work = FactoryWork.objects.get(pk=sample['work'])
        submission = RFPSubmission.objects.get(pk=sample['submission'])
        pending = RFPOutcome.objects.get(submission=submission)
        self.assertEqual((pending.pk, pending.result, pending.actor_id), (sample['initial_pending'], 'pending', recorder.pk))
        self.assertEqual(submission.portal_receipt.pk, sample['receipt'])
        self.assertEqual(submission.response.actor_id, sample['maker'])
        self.assertEqual(set(Grant.objects.filter(case=case, user=recorder, active=True).values_list('action', flat=True)),
                         RECORDER_ACTIONS)
        self.assertFalse(Configuration.objects.filter(case=case, component=COMPONENT).exists())
        self.assertFalse(RFPDisposition.objects.filter(rfp__case=case).exists())
        debrief = rfp_loss.current_debriefs(recorder, case).get(pk=sample['debrief'])
        self.assertEqual((debrief.meeting.reference, debrief.evidence_id), (DEBRIEF_REFERENCE, sample['sources']['debrief']))
        self.assertEqual(FactoryProgress.objects.get(work=work).requested_by_id, sample['maker'])

        self.client.force_login(recorder)
        path = f'work/{work.pk}/bid-outcomes'
        pending_view = api.read(self, path, query={'submission_id': submission.pk})
        self.assertEqual(pending_view['loss_reasons'], [])
        self.assertIsNone(pending_view['handoff'])
        draft = {'reasons': [{'key': f'sample-{n}', 'label': label} for n, label in enumerate(sample['reason_names'])]}
        catalog = artifact(recorder, case, COMPONENT, SCHEMA, draft, case.evidence.get(pk=sample['sources']['catalog']))
        reason = reference_values(catalog)[0]['reasons'][0]
        choices = api.read(self, path, query={'submission_id': submission.pk})
        self.assertIn(reason, choices['loss_reasons'])
        self.assertEqual(catalog.pk, choices['loss_catalog_id'])
        api.send(self, f'work/{work.pk}/rfp-outcome', {
            **api.versions(work), 'submission_id': submission.pk, 'verdict': 'lost', 'role': 'Client',
            'observed_at': timezone.now().isoformat(), 'evidence_id': sample['sources']['loss'],
            'note': 'Recorded the exact fictional customer response.', 'loss_reason_key': reason['key'],
            'loss_catalog_id': catalog.pk, 'debrief_version_id': sample['debrief'],
        })
        for _ in range(6):
            if not factory_progress.run_once():
                break
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        archive = RFPDisposition.objects.get(rfp__case=case)
        self.assertEqual((archive.kind, archive.lessons_id), ('loss_archive', sample['sources']['lessons']))
        self.assertEqual(archive.outcome.debrief_version_id, sample['debrief'])
        result = api.read(self, path, query={'submission_id': submission.pk})
        self.assertEqual(result['handoff']['id'], archive.pk)
        self.assertIn(LESSON, archive.lessons.body)
        self.assertTrue(rfp_loss.debrief_proof(recorder, case, archive.outcome))
        self.assertTrue(prepare(recorder)['existing_work_preserved'])
        self.assertEqual(RFPOutcome.objects.filter(submission=submission).count(), 2)
        self.assertFalse(ActionItem.objects.filter(case=case).exists())
        self.assertFalse(RFPFollowupDispatch.objects.filter(outcome__submission=submission).exists())
        self.assertFalse(Publication.objects.filter(version__document__case=case).exists())
