"""PostgreSQL must skip a locked prefix before limiting the report queue."""
from concurrent.futures import ThreadPoolExecutor

from django.db import connection, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from apps.pmo.models import ReportSchedule
from apps.pmo.schedules import run_report_once
from tests.meeting_helpers import meetings_fixture


class ReportContentionTests(TransactionTestCase):
    def test_more_than_two_hundred_locked_rows_do_not_hide_the_next_occurrence(self):
        actor, case, _, _, _, template, _, _ = meetings_fixture()
        now = timezone.now()
        # Distinct schedule keys simulate obsolete purposes. The first claimable
        # occurrence must be processed and held for policy review.
        rows = ReportSchedule.objects.bulk_create([
            ReportSchedule(actor=actor, case=case, template=template, audience='client',
                           status='active', next_due_at=now, kind=f'legacy_{i}')
            for i in range(202)
        ])

        def poll():
            try:
                return run_report_once(at=now, detailed=True)
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=1) as pool, transaction.atomic():
            list(ReportSchedule.objects.select_for_update().filter(pk__lt=rows[-1].pk))
            self.assertEqual(pool.submit(poll).result(timeout=30), 'processed')
            self.assertEqual(pool.submit(poll).result(timeout=30), 'contended')
        rows[-1].refresh_from_db()
        self.assertEqual(rows[-1].status, 'held')
