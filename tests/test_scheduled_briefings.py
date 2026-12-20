"""Scheduled role-scoped executive, PMO, and Finance briefings + month-end nudge."""
from datetime import datetime, timezone as dt_tz

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from apps.core import alerts, briefings
from apps.core.models import Case
from apps.identity import staff


class ScheduledBriefingsTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_user(username='brief.admin', email='brief.admin@psl.com', password='x', is_superuser=True)
        self.op_case = Case.objects.create(tenant='psl', title='PSL · Organisation', kind='project', synthetic=False)
        from apps.identity.models import Grant
        for action in ('case.read', 'staff.manage', 'policy.read'):
            Grant.objects.create(case=self.op_case, user=self.admin, action=action)

        self.ceo = User.objects.create_user(username='brief.ceo', email='brief.ceo@psl.com', password='x')
        self.pmo_lead = User.objects.create_user(username='brief.pmo', email='brief.pmo@psl.com', password='x')
        self.fin_lead = User.objects.create_user(username='brief.fin', email='brief.fin@psl.com', password='x')
        self.pm_member = User.objects.create_user(username='brief.member', email='brief.member@psl.com', password='x')

        for user, role, mode in (
            (self.ceo, 'ceo', 'lead'),
            (self.pmo_lead, 'pmo-lead', 'lead'),
            (self.fin_lead, 'finance-lead', 'lead'),
            (self.pm_member, 'pmo-lead', 'member'),
        ):
            inv = staff.invite_person(self.admin, self.op_case.pk, user.email, role, mode=mode)
            staff.accept(user, inv.token)

    def test_role_scoped_weekly_briefings_and_25th_month_end_nudge(self):
        mid_month = datetime(2026, 12, 14, 9, 0, tzinfo=dt_tz.utc)
        month_end = datetime(2026, 12, 26, 9, 0, tzinfo=dt_tz.utc)

        ceo_rows = briefings.scheduled_alerts(self.ceo, now=mid_month)
        self.assertEqual([r['label'] for r in ceo_rows], ['Executive Weekly Pulse'])
        self.assertEqual(ceo_rows[0]['url'], '/overview')

        pmo_rows = briefings.scheduled_alerts(self.pmo_lead, now=mid_month)
        self.assertEqual([r['label'] for r in pmo_rows], ['PMO Weekly Risk Digest'])
        self.assertEqual(pmo_rows[0]['url'], '/assistant?agent=tola')

        fin_mid = briefings.scheduled_alerts(self.fin_lead, now=mid_month)
        self.assertEqual([r['label'] for r in fin_mid], ['Finance Weekly Pulse'])

        fin_end = briefings.scheduled_alerts(self.fin_lead, now=month_end)
        self.assertEqual([r['label'] for r in fin_end], ['Finance Weekly Pulse', 'Month-End Close Nudge'])
        self.assertEqual(fin_end[1]['group'], 'action')

        # Regular team members do not receive leadership scheduled briefings.
        self.assertEqual(briefings.scheduled_alerts(self.pm_member, now=month_end), [])

    def test_notifications_inbox_surfaces_briefing_and_command_runs_cleanly(self):
        self.client.force_login(self.ceo)
        inbox = self.client.get('/api/v1/notifications').json()
        titles = [item['title'] for item in inbox['items']]
        self.assertIn('Executive Weekly Pulse', titles)
        alerts.save_preferences(self.ceo, 1, True, False)
        call_command('send_scheduled_briefings')
