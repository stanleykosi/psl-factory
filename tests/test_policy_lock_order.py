"""Cross-connection probes of publication and membership propagation."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from types import SimpleNamespace

from django.db import connection, transaction
from django.test import TransactionTestCase

from apps.core.models import Audit, Case
from apps.identity import intake
from apps.pmo import costing
from apps.policy import role_sync
from tests import test_costing_setup as fixtures


class PolicyLockOrderTests(TransactionTestCase):
    # Reuse the real organisation, invitation, policy and pricing fixtures without
    # TestCase's wrapping transaction. The two connections must see commits.
    setUp = fixtures.CostingSetupTests.setUp
    person = fixtures.CostingSetupTests.person
    appoint = fixtures.CostingSetupTests.appoint
    send = fixtures.CostingSetupTests.send
    url = fixtures.CostingSetupTests.url
    save = fixtures.CostingSetupTests.save
    use = fixtures.CostingSetupTests.use
    version = fixtures.CostingSetupTests.version

    def test_priced_calculator_can_read_owner_while_publication_waits_for_project(self):
        first = self.version()
        project = intake.create_case(self.ada, 'acme', 'LOCK', 'Pricing', 'project')
        fixtures.price(self, project)
        second = self.save(fixtures.with_rate(fixtures.CARD, 'developer', '110000'), first)['id']
        waiting = Event()

        def watch(execute, sql, params, many, context):
            if 'FROM "core_case"' in sql and 'FOR UPDATE' in sql and any(str(p) == str(project.pk) for p in params):
                waiting.set()
            return execute(sql, params, many, context)

        def publish():
            try:
                with connection.execute_wrapper(watch):
                    return self.use(self.fin, second)
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                locked = Case.objects.select_for_update().get(pk=project.pk)
                result = pool.submit(publish)
                self.assertTrue(waiting.wait(60))
                # A priced project remains on its pinned version after publication.
                self.assertEqual(costing.configured(locked, self.ada)[1].pk, first)
            receipt = result.result(timeout=60)
        self.assertEqual(receipt['projects'], [{'case_id': str(project.pk), 'status': 'skipped', 'refusal': None}])
        self.assertIsNone(receipt['rollout_error'])

    def test_two_originating_transactions_defer_instead_of_inverting_locks(self):
        other = intake.create_case(self.ada, 'acme', 'SYNC', 'Second origin', 'project')
        both = Barrier(2, timeout=30)

        def notify(origin):
            try:
                with transaction.atomic():
                    Case.objects.select_for_update().get(pk=origin.pk)
                    both.wait()
                    role_sync.membership_saved(None, SimpleNamespace(case_id=origin.pk))
                    both.wait()
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(notify, (self.home, other)))
        pending = Audit.objects.filter(action='policy.staff_roles_sync_pending')
        self.assertEqual(pending.count(), 2)
        self.assertCountEqual(Audit.objects.filter(action='policy.staff_roles_retry_processed')
                              .values_list('data__request', flat=True), pending.values_list('pk', flat=True))
