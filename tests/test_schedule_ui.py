from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from adapters.schedules import LocalScheduleReportAdapter
from apps.core.factory_api.schedule_work import summary
from apps.identity.models import Grant
from .schedule_helpers import accepted_equity, detail, fixture, inventory, review, row


class ScheduleProjectionTests(TestCase):
    def setUp(self):
        self.f = fixture()
        self.reports = LocalScheduleReportAdapter()

    def test_projection_separates_parent_children_and_supplement(self):
        f = self.f
        work = detail(f, [row(f, 'a', '-600'), row(f, 'b', '-400'), row(f, 'supplement', '20', 'additive')])
        decision = review(f, work)
        report = self.reports.read(f['reviewer'], work)
        self.assertEqual(report['review_id'], decision.pk)
        self.assertEqual(report['result']['child_total'], '-1000')
        output = summary(report['result'])
        self.assertEqual(output['additive_total'], '20')
        self.assertEqual(output['adjusted_total'], '-980')

    def test_exact_reviewed_income_report(self):
        work = detail(self.f)
        review(self.f, work)
        report = self.reports.read(self.f['reviewer'], work)
        self.assertEqual(report['sha256'], work.sha256)
        self.assertEqual(summary(report['result'])['adjusted_total'], '-1000')
        self.assertFalse(report['ledger_posted'])

    def test_inventory_shows_partial_review_and_excluded_items(self):
        work = inventory(self.f, accepted_equity(self.f))
        review(self.f, work)
        report = self.reports.read(self.f['reviewer'], work)
        result = report['result']
        rows = {item['key']: item for item in summary(result)['included_schedules']}
        self.assertTrue(rows['equity']['included'])
        self.assertEqual(result['schedules'][0]['acceptance_level'], 'definition')
        self.assertFalse(rows['intercompany']['included'])
        self.assertTrue(rows['intercompany']['gaps'])
        self.assertEqual(result['monthly_performance'], 'undecided')
        self.assertFalse(report['native_workbook_verified'])

    def test_revoked_review_and_report_grant_cannot_read_current_report(self):
        f = self.f
        work = detail(f)
        review(f, work)
        review(f, work, 'revoke')
        with self.assertRaises(ValidationError):
            self.reports.read(f['reviewer'], work)
        restored = review(f, work)
        self.assertEqual(self.reports.read(f['reviewer'], work)['review_id'], restored.pk)
        Grant.objects.filter(case=f['case'], user=f['reviewer'], action='schedules.report').update(active=False)
        with self.assertRaises(PermissionDenied):
            self.reports.read(f['reviewer'], work)
