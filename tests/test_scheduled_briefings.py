"""Scheduled role-scoped executive, PMO, and Finance briefings + month-end nudge."""
from datetime import datetime, timezone as dt_tz
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

from apps.core import alerts, briefings
from apps.identity import staff, teams
from tests.helpers import admit_department, rev, setup_case


class ScheduledBriefingsTests(TestCase):
    def setUp(self):
        self.owner, case = setup_case(username='brief.owner')
        self.fin_lead, _ = admit_department(self.owner, case, 'finance-lead', member=True)

        def invite(username, role, mode, team=None, by=None):
            _, token = staff.invite_person(by or self.owner, case.pk, username, username, f'{username}@example.invalid', rev(case),
                                           role=role, mode=mode, team_id=team and team.pk)
            return staff.accept(token, 'synthetic-department-password')

        team = teams.create_team(self.owner, case.pk, 'pmo-lead', 'Briefing PMO')
        self.pmo_lead = invite('brief.pmo', 'pmo-lead', 'lead', team)
        self.pm_member = invite('brief.member', 'pmo-lead', 'member', team, by=self.pmo_lead)
        self.ceo = invite('brief.ceo', 'ceo', 'standalone')
        # The fixture company is a sample one, which real briefings leave out.
        flags = briefings._role_flags
        patcher = patch.object(briefings, '_role_flags', lambda actor, **_: flags(actor, include_synthetic=True))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_role_scoped_weekly_briefings_and_25th_month_end_nudge(self):
        mid_month = datetime(2026, 12, 14, 9, 0, tzinfo=dt_tz.utc)
        month_end = datetime(2026, 12, 26, 9, 0, tzinfo=dt_tz.utc)

        ceo_rows = briefings.scheduled_alerts(self.ceo, now=mid_month)
        self.assertEqual([r['label'] for r in ceo_rows], ['Your weekly company summary is ready'])
        self.assertEqual(ceo_rows[0]['url'], '/overview')

        pmo_rows = briefings.scheduled_alerts(self.pmo_lead, now=mid_month)
        self.assertEqual([r['label'] for r in pmo_rows], ['Your weekly project summary is ready'])
        self.assertEqual(pmo_rows[0]['url'], '/assistant?agent=tola')

        fin_mid = briefings.scheduled_alerts(self.fin_lead, now=mid_month)
        self.assertEqual([r['label'] for r in fin_mid],
                         ['Your weekly Finance summary is ready', 'Month end for November 2026 needs closing'])

        fin_end = briefings.scheduled_alerts(self.fin_lead, now=month_end)
        self.assertEqual([r['label'] for r in fin_end],
                         ['Your weekly Finance summary is ready', 'Month end for December 2026 needs closing'])
        nudge = fin_end[1]
        self.assertEqual((nudge['group'], nudge['url'], nudge['api_url']),
                         ('action', '/finance/month-end?period=2026-12', None))
        self.assertNotIn('/close', nudge['detail'])

        # Into the next month it is the same alert (so a read one stays read), until the next month's takes over on the 25th.
        for day in (datetime(2027, 1, 1, 9, 0, tzinfo=dt_tz.utc), datetime(2027, 1, 24, 9, 0, tzinfo=dt_tz.utc)):
            later = briefings.scheduled_alerts(self.fin_lead, now=day)[1]
            self.assertEqual((later['key'], later['url']), (nudge['key'], nudge['url']))

        # Regular team members do not receive leadership scheduled briefings.
        self.assertEqual(briefings.scheduled_alerts(self.pm_member, now=month_end), [])

        # Once the month is closed the reminder goes.
        with patch.object(briefings, '_month_closed', return_value=True):
            self.assertEqual([r['target_kind'] for r in briefings.scheduled_alerts(self.fin_lead, now=month_end)],
                             ['scheduled_briefing'])

    def test_notifications_inbox_surfaces_briefing_and_command_runs_cleanly(self):
        self.client.force_login(self.ceo)
        inbox = self.client.get('/api/v1/notifications').json()
        titles = [item['title'] for item in inbox['items']]
        self.assertIn('Your weekly company summary is ready', titles)
        alerts.save_preferences(self.ceo, 1, True, False)
        call_command('send_scheduled_briefings')
