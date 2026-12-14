from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from apps.core.models import Audit, Case
from apps.documents.models import Publication, PublicationReceipt
from apps.identity.models import Grant
from apps.workflows import factory_leadership as flow
from apps.workflows.models import FactoryAttempt, FactoryProgress, FactoryWork, HumanTask
from tests import railway_leadership_live_drafting_seed as seed
from tests.helpers import rev


@patch.dict('os.environ', {'RAILWAY_PROJECT_ID': seed.scoped.PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
                           seed.GUARD: '1', 'PGDATABASE': 'synthetic-preview'})
class LeadershipLiveDraftingSeedTests(TestCase):
    def test_separate_trial_reviewer_can_return_new_specimen_after_live_drafting(self):
        self.assertEqual(connection.vendor, 'postgresql')
        trial = get_user_model().objects.create_user('psl-agent-trial')
        original = seed.prepare()
        independent = seed.prepare('trial_review')
        self.assertNotEqual(original['case'], independent['case'])
        work = FactoryWork.objects.get(pk=independent['work'])
        self.assertNotEqual(work.actor_id, trial.pk)
        self.client.force_login(trial)
        root = f'/api/v1/work/{work.pk}'
        decision = root + '/leadership-report'
        self.assertNotIn('return', self.client.get(decision).json()['review_verdicts'])

        def inspect_claim(seconds):
            self.assertEqual(seconds, 50)
            work.refresh_from_db()
            progress = flow.projection(trial, work, include_progress=True)['progress']
            self.assertEqual(progress['label'], 'Drafting the leadership report from the selected sources.')
            self.assertNotIn('return', self.client.get(decision).json()['review_verdicts'])

        with patch.object(seed, 'sleep', side_effect=inspect_claim) as live:
            result = seed.observe(work.pk, 'trial_review')
        live.assert_called_once_with(50)
        work.refresh_from_db()
        report = flow.document(work)
        self.assertEqual(report.pk, result['report'])
        self.assertNotEqual(report.created_by_id, trial.pk)
        self.assertIn('return', self.client.get(decision).json()['review_verdicts'])
        note = 'Confirm the fictional cross-project coverage before publishing.'
        response = self.client.post(root + '/reviews', {'kind': 'document', 'expected_revision': work.revision,
            'case_revision': rev(work.case), 'version_id': report.pk, 'verdict': 'return',
            'note': note}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(report.reviews.get().verdict, 'return')
        self.assertEqual(HumanTask.objects.get(pk=result['review']).status, 'returned')
        work.refresh_from_db()
        review_page = flow.projection(trial, work)
        self.assertTrue(review_page['show_return_rationale'])
        self.assertEqual(review_page['return_review'].note, note)
        self.assertNotIn('approve', self.client.get(decision).json()['review_verdicts'])
        reader = get_user_model().objects.create_user('leadership-return-status-reader')
        seed.scoped.grant(work.case, reader, (*seed.scoped.READ, 'factory.read'))
        seed.scoped.grant(Case.objects.get(pk=independent['contributor']), reader, seed.scoped.READ)
        self.client.force_login(reader)
        read_only = self.client.get(decision)
        status = flow.projection(reader, work)
        self.assertEqual(status['return_review'].verdict, 'return')
        self.assertFalse(status['show_return_rationale'])
        self.assertNotContains(read_only, note)
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())
        self.assertFalse(flow.document(FactoryWork.objects.get(pk=original['work'])))

    def test_reader_sees_exact_live_lease_then_native_draft_waits_for_separate_review(self):
        self.assertEqual(connection.vendor, 'postgresql')
        trial = get_user_model().objects.create_user('psl-agent-trial')
        previous = Case.objects.create(pk=seed.scoped.HOME_ID, tenant=seed.scoped.TENANT, title=seed.scoped.HOME_TITLE,
                                       kind='project', synthetic=True)
        original_revision = rev(previous)
        original_grant = Grant.objects.create(case=previous, user=trial, action='case.read')
        with patch.dict('os.environ', {seed.GUARD: '0'}):
            with self.assertRaisesMessage(RuntimeError, 'live leadership drafting fixture guard'):
                seed.prepare()
        self.assertFalse(Case.objects.filter(tenant=seed.TENANT).exists())
        sample = seed.prepare()
        self.assertEqual(seed.prepare(), sample | {'preserved': True})
        work = FactoryWork.objects.get(pk=sample['work'])
        case = work.case
        self.assertEqual((work.plan_revision, work.fence), (1, 1))
        self.assertFalse(flow.document(work))
        self.assertEqual(set(Grant.objects.filter(case=case, user=trial).values_list('action', flat=True)),
                         {'case.read', 'report.read', 'meeting.read', 'factory.read'})
        self.client.force_login(trial)
        label = 'Drafting the leadership report from the selected sources.'
        root = f'/api/v1/work/{work.pk}'
        detail = root + '/leadership-report'
        self.assertIsNone(flow.projection(trial, work, include_progress=True)['progress'])
        self.assertNotIn('background', self.client.get(root).json()['actions'])

        def inspect_claim(seconds):
            self.assertEqual(seconds, seed.WINDOW_SECONDS)
            work.refresh_from_db()
            claim = FactoryAttempt.objects.get(activity__work=work, activity__kind='ACT03',
                                               phase='started', fence=work.fence)
            self.assertFalse(claim.activity.attempts.filter(number=claim.number, phase='observed').exists())
            active = flow.projection(trial, work, include_progress=True)
            self.assertEqual(active['progress'], {'label': label, 'watching': True})
            self.assertEqual(len(active['covered_projects']), 2)
            self.assertNotIn('approve', active['review_verdicts'])
            self.assertNotContains(self.client.get(detail), label)
            self.assertIsNone(flow.document(work))
            self.assertFalse(Publication.objects.filter(factory_work=work).exists())

        with patch.object(seed, 'sleep', side_effect=inspect_claim) as live:
            result = seed.observe(work.pk)
        live.assert_called_once_with(seed.WINDOW_SECONDS)
        work.refresh_from_db()
        report = flow.document(work)
        self.assertEqual(result['report'], report.pk)
        self.assertEqual(report.audience, 'internal')
        self.assertEqual(report.created_by.username, seed.SPONSOR)
        task = HumanTask.objects.get(pk=result['review'], version=report, status='open', required_role='PMO Lead')
        self.assertIsNone(task.claimed_by)
        self.assertFalse(report.reviews.exists())
        self.assertIsNone(flow.projection(trial, work, include_progress=True)['progress'])
        self.assertNotIn('approve', self.client.get(detail).json()['review_verdicts'])
        reviewer = get_user_model().objects.get(username=seed.REVIEWER)
        self.client.force_login(reviewer)
        self.assertIn('approve', self.client.get(detail).json()['review_verdicts'])
        self.assertFalse(FactoryProgress.objects.filter(work=work).exists())
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())
        self.assertFalse(PublicationReceipt.objects.filter(publication__factory_work=work).exists())
        with self.assertRaisesMessage(RuntimeError, 'fresh specimen'):
            seed.observe(work.pk)
        self.assertEqual(Audit.objects.filter(case=case, action=seed.OBSERVATION).count(), 1)
        self.assertEqual(seed.prepare(), sample | {'preserved': True})
        self.assertEqual(rev(previous), original_revision)
        self.assertEqual(list(Grant.objects.filter(case=previous).values_list('pk', flat=True)), [original_grant.pk])
        self.assertFalse(Audit.objects.filter(case=previous).exists())
