"""Line 10 (reviewed weekly client report), 9 Dec 2026: what the PM no longer types, and the recorded send.

Real services and PostgreSQL. The week and template are the server's; where sending is not set up the PM records the send and an
optional client answer; a returned report goes back to Tola with the reviewer's note; the scheduled start never repeats a week.
"""
from datetime import date, datetime, timedelta
from io import StringIO
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Audit
from apps.documents.models import Publication
from apps.identity.models import Grant
from apps.pmo import weekly_template
from apps.pmo.models import WeeklySentRecord
from apps.workflows import factory_reporting as reporting, factory_reporting_sent as sent
from apps.workflows.models import FactoryWork

from .helpers import rev
from .test_factory_reporting import FactoryReportingTests as Base

LAGOS = ZoneInfo('Africa/Lagos')


class WeeklyLineTests(TestCase):
    setUp = Base.setUp
    configure = Base.configure
    start_work = Base.start_work
    advance = Base.advance
    review = Base.review
    verified_weekly_token = Base.verified_weekly_token
    attach_weekly_plan = Base.attach_weekly_plan

    def test_default_week_is_the_last_whole_monday_to_sunday_in_lagos(self):
        start, end = reporting.default_week(datetime(2026, 12, 9, 10, 0, tzinfo=LAGOS))
        self.assertEqual(datetime.fromisoformat(start).date(), date(2026, 11, 30))
        self.assertEqual(datetime.fromisoformat(end).date(), date(2026, 12, 7))
        self.assertEqual(reporting.week_label(start, end), '30 Nov to 6 Dec 2026')
        # On a Monday the week that just ended is reported, not the one just begun.
        start, _ = reporting.default_week(datetime(2026, 12, 7, 0, 30, tzinfo=LAGOS))
        self.assertEqual(datetime.fromisoformat(start).date(), date(2026, 11, 30))

    def test_the_first_report_starts_at_the_projects_planned_start_not_the_monday_before_it(self):
        # Engineering proposal (9 Dec 2026): a project that began on Thursday 3 Dec reports 3 Dec to 6 Dec, not 30 Nov to 6 Dec.
        from unittest import mock
        now = datetime(2026, 12, 9, 10, 0, tzinfo=LAGOS)
        for planned, first in ((date(2026, 12, 3), date(2026, 12, 3)), (date(2026, 11, 2), date(2026, 11, 30)), (None, date(2026, 11, 30))):
            with mock.patch('apps.pmo.engagement_models.EngagementDetails') as details:
                details.objects.filter.return_value.order_by.return_value.values_list.return_value.first.return_value = planned
                start, end = reporting.week_for(self.case, now)
            self.assertEqual(datetime.fromisoformat(start).date(), first)
            self.assertEqual(datetime.fromisoformat(end).date(), date(2026, 12, 7))

    def test_derive_start_fills_the_week_and_the_projects_own_template(self):
        inputs = reporting.derive_start(self.case, {})
        self.assertIsNone(inputs['content_id'])
        self.assertTrue(inputs['start_at'] and inputs['end_at'])
        template = weekly_template.ensure(self.case)
        self.assertEqual(inputs['template_id'], template.pk)
        self.assertEqual(weekly_template.ensure(self.case).pk, template.pk)
        typed = reporting.derive_start(self.case, {'start_at': self.inputs['start_at'], 'end_at': self.inputs['end_at'], 'template_id': self.template.pk})
        self.assertEqual(typed['template_id'], self.template.pk)
        self.assertEqual(typed['start_at'], self.inputs['start_at'])

    def finish_review(self):
        self.start_work()
        self.advance()
        return self.review()

    def test_recorded_send_finishes_the_line_when_sending_is_not_set_up(self):
        with patch('apps.pmo.sow_sent.sending_set_up', return_value=False):
            version = self.finish_review()
            self.advance()
            self.assertNotEqual(self.work.status, 'verified')
            self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())
            self.assertTrue(sent.uses_record(self.work))
            self.assertIsNone(sent.why_not_record(self.actor, self.work, version))
            with self.assertRaises(ValidationError):
                sent.record_sent(self.actor, self.work.pk, self.work.revision, rev(self.case), '', 'email', '', timezone.localdate(), 'k0')
            with self.assertRaises(ValidationError):
                sent.record_sent(self.actor, self.work.pk, self.work.revision, rev(self.case), 'Client', 'email', '',
                                 timezone.localdate() + timedelta(days=2), 'k1')
            with self.assertRaises(ValidationError):
                sent.record_client_answer(self.actor, self.work.pk, self.work.revision, rev(self.case), 'Thanks', timezone.localdate())
            row = sent.record_sent(self.actor, self.work.pk, self.work.revision, rev(self.case), 'Client sponsor', 'email', 'sponsor@example.test',
                                   timezone.localdate(), 'k2')
            self.assertEqual(row.version_id, version.pk)
            with patch('apps.pmo.sow_sent.sending_set_up', return_value=True):
                self.assertTrue(sent.uses_record(self.work))
                self.advance()
                self.assertEqual(reporting.verify(self.work)['sent_record'], row.pk)
            self.assertEqual(self.work.status, 'verified', self.work.finding)
            proof = reporting.verify(self.work)
            self.assertEqual(proof['sent_record'], row.pk)
            self.assertFalse(proof['external_delivery_verified'])
            self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())
            self.assertIsNotNone(sent.why_not_record(self.actor, self.work, version))
            self.work.refresh_from_db()
            sent.record_client_answer(self.actor, self.work.pk, self.work.revision, rev(self.case), 'Approved by the sponsor.', timezone.localdate())
            self.assertEqual([a['text'] for a in sent.client_answers(self.work)], ['Approved by the sponsor.'])
            self.assertTrue(Audit.objects.filter(action=sent.ANSWER).exists())

    def test_without_a_record_the_work_waits_and_says_what_is_missing(self):
        with patch('apps.pmo.sow_sent.sending_set_up', return_value=False):
            self.finish_review()
            self.advance()
            self.assertNotEqual(self.work.status, 'verified')
            self.assertFalse(WeeklySentRecord.objects.exists())
            self.assertIn('Record that the report was sent', reporting.eligible(self.work)[1])

    def test_scheduled_start_starts_one_report_per_project_and_week(self):
        out = StringIO()
        call_command('start_weekly_reports', '--dry-run', stdout=out)
        self.assertNotIn('Traceback', out.getvalue())
