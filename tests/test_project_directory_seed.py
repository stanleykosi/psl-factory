import json
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.core.models import Audit, Case
from apps.core.project_list import _counts
from apps.identity.models import Grant
from apps.workflows.models import FactoryWork, HumanTask
from tests import railway_project_directory_seed as seed


class ProjectDirectoryWalkthroughSeedTests(TestCase):
    def projects(self, path, status):
        url = urlsplit(path)
        self.assertEqual(url.path, '/projects')
        self.assertEqual(parse_qs(url.query), {'q': [seed.SEARCH], 'status': [status]})
        response = self.client.get('/api/v1' + path)
        self.assertEqual(response.status_code, 200, response.content)
        value = response.json()
        self.assertNotIn('42.50', json.dumps(value['items']))
        self.assertIsNone(value['next_cursor'])
        self.assertEqual(value['totals'][status], len(value['items']))
        return {row['case_id']: row for row in value['items']}

    def journey(self, record):
        self.assertEqual(record['journey'], f"/projects/{record['case']}")
        response = self.client.get('/api/v1' + record['journey'])
        self.assertEqual(response.status_code, 200, response.content)
        value = response.json()
        self.assertEqual((value['case_id'], value['title']), (record['case'], record['title']))
        self.assertTrue(value['sample'])
        return value

    def test_trial_rows_use_exact_current_source_facts_with_independent_visibility(self):
        self.assertEqual(connection.vendor, 'postgresql')
        viewer = get_user_model().objects.create_user('psl-agent-trial')
        environment = {'RAILWAY_PROJECT_ID': seed.PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
                       'PGDATABASE': 'synthetic-preview', seed.GUARD: '1'}
        with patch.dict('os.environ', environment | {seed.GUARD: '0'}):
            with self.assertRaisesMessage(RuntimeError, 'project directory fixture guard'):
                seed.run()
        self.assertFalse(Case.objects.filter(pk__in=seed.CASE_IDS.values()).exists())
        output = StringIO()
        with patch.dict('os.environ', environment), redirect_stdout(output):
            seed.run()
        prefix, value = output.getvalue().strip().split('=', 1)
        sample = json.loads(value)
        self.assertEqual(prefix, seed.GUARD)
        self.assertNotEqual(sample['release']['manager'], viewer.pk)
        review = HumanTask.objects.get(pk=sample['review']['review'], version_id=sample['review']['report'])
        self.assertEqual((review.status, review.required_role), ('open', 'PMO Lead'))
        self.assertNotEqual(review.version.created_by_id, viewer.pk)

        self.client.force_login(viewer)
        with CaptureQueriesContext(connection) as queries:
            project_rows = self.projects(sample['path'], 'all')
        self.assertLessEqual(len(queries), 560)
        self.assertCountEqual(project_rows, [str(pk) for pk in seed.CASE_IDS.values()])
        for scenario, title in seed.TITLES.items():
            record = sample[scenario]
            row = project_rows[record['case']]
            self.assertTrue(row['sample'])
            self.assertEqual((row['title'], row['django_url']), (title, record['journey']))
        release_work = FactoryWork.objects.select_related('case', 'source_head').get(pk=sample['release']['work'])
        with CaptureQueriesContext(connection) as release_queries:
            self.assertEqual(_counts(viewer, [release_work], False), (0, 1))
        self.assertLessEqual(len(release_queries), 24)
        release = project_rows[sample['release']['case']]
        self.assertEqual((release['manager'], release['lifecycle'], release['phase']), (seed.MANAGER, 'Active', 'Release'))
        self.assertEqual(release['next_milestone'], {'name': seed.MILESTONE, 'due': sample['release']['due']})
        self.assertEqual((release['reviews'], release['exceptions']), (0, 1))
        pending = project_rows[sample['review']['case']]
        self.assertEqual((pending['reviews'], pending['exceptions']), (1, 0))
        unprovided = project_rows[sample['unprovided']['case']]
        self.assertIsNone(unprovided['manager'])
        self.assertIsNone(unprovided['next_milestone'])
        self.assertEqual((unprovided['reviews'], unprovided['exceptions']), (0, 0))
        journey = self.journey(sample['release'])
        self.assertEqual(journey['facts']['engagement']['manager'], seed.MANAGER)
        self.assertEqual(journey['facts']['finance']['next'], seed.MILESTONE)
        works = {item['id']: item for item in journey['items']}
        self.assertEqual(works[release_work.pk]['state'], 'Setup needed')
        active = self.projects(sample['active'], 'active')
        self.assertEqual(active[sample['release']['case']], release)

        # The report and its open task stay visible. Only the right to decide changes.
        # _counts without a case argument evaluates the native row without a cache lookup.
        decision = Grant.objects.filter(case_id=review.case_id, user=viewer, action='document.review_controlled')
        self.assertEqual(decision.filter(active=True).update(active=False), 1)
        after = self.projects(sample['path'], 'all')[pending['case_id']]
        weekly_work = FactoryWork.objects.select_related('case', 'source_head').get(pk=sample['review']['work'])
        fresh = _counts(viewer, [weekly_work], False)
        self.assertEqual(fresh, (0, 0))
        self.assertEqual((after['reviews'], after['exceptions']), fresh)
        self.assertEqual(after['revision'], pending['revision'])
        self.assertEqual(decision.update(active=True), 1)
        restored = self.projects(sample['path'], 'all')[pending['case_id']]
        self.assertEqual((restored['reviews'], restored['exceptions']), (1, 0))

        Grant.objects.filter(case_id=sample['release']['case'], user=viewer, action__in=('engagement.read', 'finance.read')).update(active=False)
        Grant.objects.filter(case_id=sample['review']['case'], user=viewer, action='report.read').update(active=False)
        records = self.projects(sample['path'], 'all')
        self.assertCountEqual(records, project_rows)
        self.assertNotIn(seed.MANAGER, str(records))
        self.assertNotIn(seed.MILESTONE, str(records))
        self.assertIsNone(records[sample['release']['case']]['manager'])
        self.assertIsNone(records[sample['release']['case']]['next_milestone'])
        limited = self.journey(sample['release'])
        self.assertIsNone(limited['facts']['engagement'])
        self.assertIsNone(limited['facts']['finance'])
        self.assertEqual(records[sample['review']['case']]['reviews'], 0)
        self.assertEqual(records[sample['review']['case']]['title'], sample['review']['title'])
        self.assertEqual(FactoryWork.objects.get(pk=sample['release']['work']).status, 'configuration_needed')
        review.refresh_from_db()
        self.assertEqual(review.status, 'open')
        self.assertEqual(Audit.objects.filter(case_id__in=seed.CASE_IDS.values(), action=seed.MARKER).count(), 3)
        rerun = seed.prepare(viewer)
        for scenario in seed.TITLES:
            self.assertEqual(rerun[scenario], sample[scenario] | {'preserved': True})
