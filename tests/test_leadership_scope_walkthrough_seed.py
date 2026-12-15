"""The native browser setup reaches an unapproved scoped monthly report."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from apps.core.models import Audit, Case
from apps.documents.models import Publication
from apps.identity.models import Grant
from apps.workflows import factory_leadership as flow, factory_progress
from apps.workflows.models import FactoryProgress, FactoryWork, HumanTask
from tests import railway_leadership_scope_seed as seed
from tests.helpers import rev


@patch.dict('os.environ', {'RAILWAY_PROJECT_ID': seed.PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
                           seed.GUARD: '1', 'PGDATABASE': 'synthetic-preview'})
class LeadershipScopeWalkthroughSeedTests(TestCase):
    def test_existing_trial_starts_only_the_two_project_sample_and_stops_before_review(self):
        self.assertEqual(connection.vendor, 'postgresql')
        operator = get_user_model().objects.create_user('psl-agent-trial')
        other = Case.objects.create(title='Preserved earlier leadership workspace', tenant='older-test', synthetic=True,
                                    kind='project')
        Grant.objects.create(case=other, user=operator, action='case.read')
        other_revision = rev(other)
        with patch.dict('os.environ', {seed.GUARD: '0'}):
            with self.assertRaisesMessage(RuntimeError, 'leadership sample guard'):
                seed.prepare()
        self.assertFalse(Case.objects.filter(tenant=seed.TENANT).exists())

        sample = seed.prepare()
        self.assertEqual(seed.prepare(), sample | {'preserved': True})
        self.assertEqual(rev(other), other_revision)
        self.assertEqual(set(Grant.objects.filter(case=other, user=operator).values_list('action', flat=True)), {'case.read'})
        self.assertFalse(Audit.objects.filter(case=other).exists())
        self.assertIsNone(sample['existing_work'])
        home = Case.objects.get(pk=sample['home'])
        self.assertFalse(FactoryWork.objects.filter(case=home).exists())

        self.client.force_login(operator)
        intake = f'/api/v1/projects/{home.pk}/leadership-report-intake'
        page = self.client.get(intake, {'kind': seed.KIND})
        self.assertTrue(page.json()['all_projects_available'])
        self.assertEqual(page.json()['templates'], [])
        Grant.objects.create(case=home, user=operator, action='document.read')
        available = self.client.get(intake, {'kind': seed.KIND}).json()['templates']
        self.assertEqual([(row['id'], row['name']) for row in available], [(sample['template'], seed.TEMPLATE)])
        selection = {'kind': seed.KIND, 'audience': 'internal', 'start_at': sample['start'], 'end_at': sample['end'],
                     'template_id': sample['template'], 'scope': {'domains': sample['areas']}}
        response = self.client.post(intake, {'action': 'start', 'case_revision': rev(home), 'background': True,
            'key': 'SAMPLE-LEADERSHIP-WALKTHROUGH', 'reference': sample['reference'], 'selection': selection,
            'sections': None}, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        work = FactoryWork.objects.get(pk=response.json()['work_id'], case=home, actor=operator, definition=flow.DEFINITION)
        target = f'/api/v1/work/{work.pk}/leadership-report'
        progress = FactoryProgress.objects.get(work=work, requested_by=operator)
        self.assertEqual(progress.status, 'queued')
        for _ in range(16):
            self.assertEqual(factory_progress.run_once(), progress.pk)
            progress.refresh_from_db()
            if progress.status == 'waiting':
                break
        self.assertEqual(progress.status, 'waiting')

        work.refresh_from_db()
        report = flow.document(work)
        self.assertIsNotNone(report, work.finding)
        self.assertEqual(report.audience, 'internal')
        self.assertNotEqual(report.created_by_id, operator.pk)
        task = HumanTask.objects.get(case=home, version=report, status='open')
        self.assertEqual(task.required_role, 'PMO Lead')
        self.assertFalse(report.reviews.exists())
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())
        manifest = flow.source(work, operator)['manifest']['project_scope']
        self.assertEqual(manifest['record_counts'], {'meetings': 2})
        self.assertEqual({row['case'] for row in manifest['projects']}, {sample['home'], sample['contributor']})
        visible = self.client.get(target).json()
        self.assertEqual(visible['coverage']['projects'], 2)
        details = flow.projection(operator, work, include_progress=True)
        self.assertIn(seed.SECOND_TITLE, [item['name'] for item in details['covered_projects']])
        self.assertNotIn('approve', visible['review_verdicts'])
        self.client.force_login(get_user_model().objects.get(pk=sample['reviewer']))
        self.assertIn('approve', self.client.get(target).json()['review_verdicts'])
        self.assertEqual(seed.prepare(), sample | {'preserved': True, 'existing_work': work.pk})
        self.assertFalse(report.reviews.exists())
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())
