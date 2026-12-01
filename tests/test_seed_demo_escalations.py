"""The demo's escalation line: the PMO Lead reads the register, and Lagoon has a placeholder profile and request (D-216)."""
import tempfile
from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase

from apps.core.models import Case
from apps.pmo.models import EscalationProfile, EscalationRequest

LAGOON, DELTA = 'Lagoon Health · patient app', 'Delta Foods · ordering app'


def register(username, title):
    client = Client()
    client.force_login(get_user_model().objects.get(username=username + '@psl-demo.test'))
    case = Case.objects.get(tenant='psl-demo', title=title)
    return client.get(f'/api/v1/projects/{case.pk}/escalation-register')


class SeedDemoEscalationsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with tempfile.TemporaryDirectory() as folder:
            call_command('seed_psl_demo', credentials_file=str(Path(folder) / 'people.txt'), stdout=StringIO())
        cls.lagoon = Case.objects.get(tenant='psl-demo', title=LAGOON)

    def test_the_pmo_lead_reads_the_register_and_roles_without_the_read_do_not(self):
        self.assertEqual(register('kemi.adebayo', LAGOON).status_code, 200)
        self.assertEqual(register('kemi.adebayo', DELTA).status_code, 200)
        self.assertNotEqual(register('ada.okafor', LAGOON).status_code, 200)
        self.assertNotEqual(register('ngozi.adeyemi', LAGOON).status_code, 200)

    def test_the_command_adds_a_profile_and_a_request_once(self):
        out = StringIO()
        call_command('seed_demo_escalations', stdout=out)
        profile = EscalationProfile.objects.get(state__issue__case=self.lagoon)
        self.assertEqual(profile.state.issue.reference, 'ISS-0233')
        self.assertIn('Placeholder', profile.note)
        # The seed's own escalation decision adds the client request on the same profile; this command adds the PMO one.
        request = EscalationRequest.objects.get(profile=profile, target='PMO')
        self.assertEqual(request.direction, 'escalate')
        call_command('seed_demo_escalations', stdout=StringIO())
        self.assertEqual(EscalationProfile.objects.filter(state__issue__case=self.lagoon).count(), 1)
        self.assertEqual(EscalationRequest.objects.filter(profile__state__issue__case=self.lagoon, target='PMO').count(), 1)
        for who in ('tunde.bello', 'kemi.adebayo'):
            body = register(who, LAGOON).json()
            self.assertEqual((len(body['issues']), len(body['profiles']), len(body['requests'])), (1, 1, 2))
        self.assertTrue(register('tunde.bello', LAGOON).json()['can_request'])
        self.assertFalse(register('kemi.adebayo', LAGOON).json()['can_request'])


    def test_a_moved_issue_gets_a_current_profile_on_the_next_run(self):
        from apps.pmo.escalations import current_profile
        from apps.pmo.issues import save_state
        call_command('seed_demo_escalations', stdout=StringIO())
        issue = EscalationProfile.objects.get(state__issue__case=self.lagoon).state.issue
        old = issue.current
        values = {k: getattr(old, k) for k in ['title', 'kind', 'severity', 'owner', 'next_action', 'status',
                                               'acknowledged_at', 'resolved_at', 'fix', 'root_cause',
                                               'external_links', 'evidence', 'note']}
        save_state(old.actor, self.lagoon, issue, values)
        call_command('seed_demo_escalations', stdout=StringIO())
        newest = EscalationProfile.objects.filter(state__issue=issue).order_by('-pk').first()
        self.assertEqual(EscalationProfile.objects.filter(state__issue=issue).count(), 2)
        self.assertEqual(current_profile(self.lagoon, newest.pk), newest)
        self.assertTrue(EscalationRequest.objects.filter(profile=newest, target='PMO').exists())

class RefusesOutsideTheDemoTests(TestCase):
    def test_it_refuses_a_workspace_that_is_not_the_synthetic_demo(self):
        Case.objects.create(tenant='other', title=LAGOON, kind='project', synthetic=False)
        with self.assertRaises(CommandError):
            call_command('seed_demo_escalations', stdout=StringIO())
        self.assertFalse(EscalationProfile.objects.exists())
