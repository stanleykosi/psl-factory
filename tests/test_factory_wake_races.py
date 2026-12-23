"""Exercise native progression while a source wake or pause reaches its final write."""
from datetime import timedelta

from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone

from apps.workflows import factory_progress
from apps.workflows.models import HumanTask
from tests.billing_helpers import evidence
from tests.factory_helpers import fixture


class FactoryWakeRaceTests(TransactionTestCase):
    def waiting(self):
        data = fixture(missing=True)
        work, actor = data['work'], data['actor']
        job = factory_progress.set_progress(actor, work.pk, work.revision, True)
        self.drain(job)
        self.assertEqual(job.status, 'waiting')
        job.available_at = timezone.now() - timedelta(seconds=1)
        job.save(update_fields=['available_at'])
        return work, actor, job

    def drain(self, job):
        for _ in range(20):
            self.assertEqual(factory_progress.run_once(), job.pk)
            job.refresh_from_db()
            if job.status != 'queued':
                return
        self.fail('The synthetic workflow exceeded its bounded progression steps.')

    def test_pause_committed_immediately_before_work_claim_stops_activity(self):
        from concurrent.futures import ThreadPoolExecutor
        data = fixture()
        work, actor = data['work'], data['actor']
        job = factory_progress.set_progress(actor, work.pk, work.revision, True)
        paused = False

        def pause():
            try:
                factory_progress.set_progress(actor, work.pk, work.revision, False)
            finally:
                connection.close()

        def before_claim(execute, sql, params, many, context):
            nonlocal paused
            if not paused and 'FROM "workflows_factorywork"' in sql and 'FOR UPDATE' in sql:
                paused = True
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pool.submit(pause).result(timeout=20)
            return execute(sql, params, many, context)

        with connection.execute_wrapper(before_claim):
            self.assertEqual(factory_progress.run_once(), job.pk)
        work.refresh_from_db()
        job.refresh_from_db()
        self.assertTrue(paused)
        self.assertEqual(job.status, 'paused')
        self.assertEqual((work.fence, work.budget_used, work.activities.count()), (0, 0, 0))

    def test_expired_background_token_cannot_acquire_factory_lease(self):
        from apps.workflows import factory
        data = fixture()
        work = data['work']
        factory_progress.set_progress(data['actor'], work.pk, work.revision, True)
        job = factory_progress.claim(work.pk)
        job.available_at = timezone.now() - timedelta(seconds=1)
        job.save(update_fields=['available_at'])
        self.assertIsNone(factory.claim(work.pk, progress=job))
        replacement = factory_progress.claim(work.pk)
        self.assertIsNone(factory.claim(work.pk, progress=job))
        self.assertIsNotNone(factory.claim(work.pk, progress=replacement))

    def test_generic_stop_settles_idle_wait_and_finishes_background_request(self):
        work, actor, job = self.waiting()
        work.refresh_from_db()
        self.client.force_login(actor)
        response = self.client.post(f'/api/v1/work/{work.pk}/control',
            {'expected_revision': work.revision, 'action': 'cancel'}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        work.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual((work.status, job.status), ('cancelled', 'finished'))
        self.assertFalse(HumanTask.objects.filter(case=work.case, status='open', factory_key__startswith=f'factory:{work.pk}:').exists())

    def test_expired_cancellation_observer_remains_claimable(self):
        from apps.workflows import factory
        from apps.workflows.models import FactoryProgress
        from unittest.mock import patch
        data = fixture()
        work, actor = data['work'], data['actor']
        factory.claim(work.pk)
        factory.manage(actor, work.pk, work.revision, 'cancel')
        work.refresh_from_db()
        work.lease_until = timezone.now() - timedelta(seconds=1)
        work.save(update_fields=['lease_until'])
        with patch.object(timezone, 'now', return_value=timezone.now()) as clock:
            def expire(execute, sql, params, many, context):
                if 'FROM "workflows_factorywork"' in sql and 'FOR UPDATE' in sql:
                    clock.return_value += factory_progress.LEASE
                return execute(sql, params, many, context)
            with connection.execute_wrapper(expire):
                factory_progress.run_once(work_id=work.pk)
            observer = FactoryProgress.objects.get(work=work)
            self.assertEqual(observer.status, 'queued')
            factory_progress.run_once(work_id=work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'cancelled')

    def test_stop_survives_worker_crash_and_settles_after_lease_expiry(self):
        from apps.workflows import factory
        data = fixture()
        work, actor = data['work'], data['actor']
        factory.claim(work.pk)
        factory.manage(actor, work.pk, work.revision, 'cancel')
        work.refresh_from_db()
        self.assertTrue(work.cancel_requested)
        self.assertNotEqual(work.status, 'cancelled')
        work.lease_until = timezone.now() - timedelta(seconds=1)
        work.save(update_fields=['lease_until'])
        self.assertIsNotNone(factory_progress.run_once(work_id=work.pk))
        work.refresh_from_db()
        self.assertEqual(work.status, 'cancelled')
        self.assertEqual(work.budget_used, 0)

    def test_source_wake_during_final_write_is_preserved_and_processed(self):
        work, actor, job = self.waiting()
        fired = False

        def incoming_source(execute, sql, params, many, context):
            nonlocal fired
            where = sql.partition('WHERE')[2]
            if not fired and sql.startswith('UPDATE "workflows_factoryprogress"') and '"token" =' in where:
                fired = True
                evidence(actor, work.case, 'factory_information', 'SAMPLE evidence received while the worker finishes.')
                factory_progress.wake_waiting(work.pk)
            return execute(sql, params, many, context)

        with connection.execute_wrapper(incoming_source):
            self.assertEqual(factory_progress.run_once(), job.pk)
        self.assertTrue(fired)
        job.refresh_from_db()
        self.assertEqual(job.status, 'queued')
        self.assertEqual(job.observation, '')
        self.drain(job)
        self.assertTrue(HumanTask.objects.filter(case=work.case, kind='factory_review', status='open').exists())

    def test_human_pause_during_final_write_keeps_the_request_paused(self):
        work, actor, job = self.waiting()
        fired = False

        def incoming_pause(execute, sql, params, many, context):
            nonlocal fired
            where = sql.partition('WHERE')[2]
            if not fired and sql.startswith('UPDATE "workflows_factoryprogress"') and '"token" =' in where:
                fired = True
                work.refresh_from_db()
                factory_progress.set_progress(actor, work.pk, work.revision, False)
            return execute(sql, params, many, context)

        with connection.execute_wrapper(incoming_pause):
            self.assertEqual(factory_progress.run_once(), job.pk)
        self.assertTrue(fired)
        job.refresh_from_db()
        self.assertEqual(job.status, 'paused')
        self.assertIsNone(factory_progress.run_once())
