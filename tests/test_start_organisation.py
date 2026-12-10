"""3 Dec 2026: an empty organisation is started by one command, and its first administrator then works on screens.

Real services and PostgreSQL. The test accepts the invitation with a throwaway password, as the person would.
"""
import re
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from apps.core.models import Case
from apps.identity import intake, staff, teams
from apps.core.services import add_evidence
from apps.identity.team_models import StaffMembership, StaffTeam
from apps.policy import organisation_rules, scopes
from apps.policy.models import ScopeApplication
from apps.policy.services import resolve, save_draft, transition
from tests.helpers import envelope


def run(*args):
    out = StringIO()
    call_command('start_organisation', *args, stdout=out)
    return out.getvalue()


class StartOrganisationTests(TestCase):
    def start(self):
        return run('--tenant', 'acme', '--admin-username', 'ada@acme.example', '--admin-name', 'Ada Admin',
                   '--admin-email', 'ada@acme.example')

    def test_start_accept_confirm_then_the_admin_invites_and_creates_teams(self):
        out = self.start()
        token = re.search(r'/staff/join#(\S+)', out).group(1)
        home = Case.objects.get(tenant='acme')
        self.assertEqual((home.title, home.kind, home.synthetic), ('ACME · organisation', 'project', False))
        self.assertTrue(StaffTeam.objects.filter(case=home, role='admin', name='Administration').exists())
        users = get_user_model().objects
        self.assertFalse(users.get(username='acme-root').is_active)
        self.assertFalse(users.get(username='acme-setup').has_usable_password())
        with self.assertRaises(CommandError):
            run('--tenant', 'acme', '--confirm-admin', 'ada@acme.example')   # not accepted yet
        staff.accept(token, 'a-throwaway-test-passphrase-91')
        ada = users.get(username='ada@acme.example')
        self.assertTrue(StaffMembership.objects.filter(user=ada, case=home, role='admin', mode='lead', active=True).exists())
        with self.assertRaises(PermissionDenied):
            teams.create_team(ada, home.pk, 'pmo-lead', 'Project management')   # not yet confirmed
        self.assertIn('now administers', run('--tenant', 'acme', '--confirm-admin', 'ada@acme.example'))
        self.assertFalse(users.get(username='acme-root').is_active)
        pmo = teams.create_team(ada, home.pk, 'pmo-lead', 'Project management')
        home.refresh_from_db(fields=['revision'])
        invitation, token = staff.invite_person(ada, home.pk, 'kemi@acme.example', 'Kemi Lead', 'kemi@acme.example',
                                            home.revision, role='pmo-lead', mode='lead', team_id=pmo.pk)
        self.assertEqual(invitation.role_scope['role'], 'pmo-lead')
        # 4 Dec 2026: the person the administrator invited can join (the admin works through their staff role).
        staff.accept(token, 'another-throwaway-test-passphrase-27')
        kemi = users.get(username='kemi@acme.example')
        self.assertTrue(StaffMembership.objects.filter(user=kemi, case=home, role='pmo-lead', mode='lead', team=pmo,
                                                       active=True).exists())
        self.assertTrue(intake.options(ada, 'create_cases'))

    def test_the_confirmed_admin_opens_the_setup_screens_through_their_role(self):
        # 4 Dec 2026: on the real PSL start the confirmed admin got "unavailable" on Teams and Invitations and was
        # refused on Who does what, because those screens looked for stored grants only.
        out = self.start()
        staff.accept(re.search(r'/staff/join#(\S+)', out).group(1), 'a-throwaway-test-passphrase-91')
        run('--tenant', 'acme', '--confirm-admin', 'ada@acme.example')
        home = Case.objects.get(tenant='acme')
        self.client.force_login(get_user_model().objects.get(username='ada@acme.example'))
        for path in ('teams', 'invitations', 'decision-appointments', 'rules'):
            response = self.client.get(f'/api/v1/setup/{home.pk}/{path}')
            self.assertEqual(response.status_code, 200, (path, response.content[:200]))
        self.assertTrue(self.client.get(f'/api/v1/setup/{home.pk}/decision-appointments').json()['can_draft'])
        outsider = get_user_model().objects.create_user('acme-outsider')
        self.client.force_login(outsider)
        for path in ('teams', 'invitations', 'decision-appointments'):
            self.assertIn(self.client.get(f'/api/v1/setup/{home.pk}/{path}').status_code, (403, 404), path)

    def test_an_organisation_with_workspaces_is_never_started_again(self):
        self.start()
        with self.assertRaises(CommandError):
            self.start()
        self.assertEqual(Case.objects.filter(tenant='acme').count(), 1)


class OrganisationRulesTests(TestCase):
    """The administrator sets a rule once on the home workspace; every project created afterwards starts with it."""

    def setUp(self):
        out = run('--tenant', 'acme', '--admin-username', 'ada@acme.example', '--admin-name', 'Ada Admin',
                  '--admin-email', 'ada@acme.example')
        staff.accept(re.search(r'/staff/join#(\S+)', out).group(1), 'a-throwaway-test-passphrase-91')
        run('--tenant', 'acme', '--confirm-admin', 'ada@acme.example')
        self.ada = get_user_model().objects.get(username='ada@acme.example')
        self.home = Case.objects.get(tenant='acme')

    def organisation_rule(self, zone):
        proof = add_evidence(self.ada, self.home.pk, 'policy_decision', 'PSL works in Lagos time.', 'synthetic:test')
        draft = save_draft(self.ada, self.home.pk, envelope(self.home, 'D04.iana_timezone', zone, proof))
        transition(self.ada, draft.pk, 'validated')
        source = scopes.create(self.ada, draft.pk, 'organization', 'acme', [])
        scopes.transition(self.ada, source.pk, 'validated')
        scopes.transition(self.ada, source.pk, 'active')
        return source

    def test_a_new_project_starts_with_the_organisation_rules_and_keeps_its_version(self):
        before = intake.create_case(self.ada, 'acme', 'ACME-BEFORE', 'Created before any rule', 'project')
        self.assertEqual(resolve('D04.iana_timezone', before).status, 'MISSING')
        first = self.organisation_rule('Africa/Lagos')
        project = intake.create_case(self.ada, 'acme', 'ACME-P1', 'Kora Logistics · fleet tracker', 'project')
        result = resolve('D04.iana_timezone', project)
        self.assertEqual((result.status, result.configuration.envelope['value']), ('ACTIVE', 'Africa/Lagos'))
        self.assertFalse(ScopeApplication.objects.filter(configuration=result.configuration).exists())
        self.assertEqual(organisation_rules.report(project), {'D04.iana_timezone': first.revision})
        self.assertEqual(resolve('D04.iana_timezone', before).status, 'MISSING')   # never applied backwards
        self.organisation_rule('UTC')
        later = intake.create_case(self.ada, 'acme', 'ACME-P2', 'Delta Foods · ordering app', 'project')
        self.assertEqual(resolve('D04.iana_timezone', later).configuration.envelope['value'], 'UTC')
        kept = resolve('D04.iana_timezone', project)   # a running project keeps the version it started with
        self.assertEqual((kept.status, kept.configuration.envelope['value']), ('ACTIVE', 'Africa/Lagos'))

    def test_the_admin_writes_rules_only_on_the_home_workspace(self):
        project = intake.create_case(self.ada, 'acme', 'ACME-P1', 'A project', 'project')
        proof = add_evidence(self.ada, self.home.pk, 'policy_decision', 'Proof.', 'synthetic:test')
        with self.assertRaises(PermissionDenied):
            save_draft(self.ada, project.pk, envelope(project, 'D04.iana_timezone', 'UTC', proof))

    def test_a_new_operational_project_starts_with_the_client_signature_rule(self):
        from apps.policy import client_signature
        from apps.policy.services import reference_values

        self.assertFalse(client_signature.in_force(self.home))
        project = intake.create_case(self.ada, 'acme', 'ACME-SIG', 'Lagoon Bank · portal', 'project')
        result = resolve(client_signature.COMPONENT, project)
        self.assertEqual(result.status, 'ACTIVE')
        rule = reference_values(result.configuration)[0]
        self.assertEqual(rule['methods'], client_signature.METHODS)
        self.assertEqual(rule['parties'][0]['party_ref'], client_signature.SIGNER_REF)
        self.assertEqual(client_signature.plan('acme'), [(project, 'kept')])
        self.assertFalse(client_signature.put_in_force_safely(project))
        # Synthetic organisations keep explicit test signature setup.
        syn_out = run('--tenant', 'acmesyn', '--admin-username', 'syn@acme.example', '--admin-name', 'Syn Admin',
                      '--admin-email', 'syn@acme.example', '--synthetic')
        staff.accept(re.search(r'/staff/join#(\S+)', syn_out).group(1), 'a-throwaway-test-passphrase-91')
        run('--tenant', 'acmesyn', '--confirm-admin', 'syn@acme.example', '--synthetic')
        syn_admin = get_user_model().objects.get(username='syn@acme.example')
        syn_project = intake.create_case(syn_admin, 'acmesyn', 'ACMESYN-P1', 'Synthetic project', 'project')
        self.assertFalse(client_signature.in_force(syn_project))


class PmoLeadLogsBidsTests(TestCase):
    """4 Dec 2026: a joined PMO Lead is allowed to log received bids, and logs one through the live API."""

    def test_only_a_joined_pmo_lead_is_allowed_and_they_log_a_bid(self):
        from datetime import timedelta
        from unittest.mock import patch
        from uuid import uuid4

        from django.utils import timezone

        from apps.pmo import rfp_fresh_intake
        from apps.pmo.models import RFPIntake
        from tests.test_rfp_intake_upload import pdf_file

        out = run('--tenant', 'acme', '--admin-username', 'ada@acme.example', '--admin-name', 'Ada Admin',
                  '--admin-email', 'ada@acme.example')
        staff.accept(re.search(r'/staff/join#(\S+)', out).group(1), 'a-throwaway-test-passphrase-91')
        run('--tenant', 'acme', '--confirm-admin', 'ada@acme.example')
        users = get_user_model().objects
        ada, home = users.get(username='ada@acme.example'), Case.objects.get(tenant='acme')
        pmo = teams.create_team(ada, home.pk, 'pmo-lead', 'PMO')
        home.refresh_from_db(fields=['revision'])
        _, token = staff.invite_person(ada, home.pk, 'kosi@acme.example', 'Kosi Lead', 'kosi@acme.example',
                                       home.revision, role='pmo-lead', mode='lead', team_id=pmo.pk)
        with self.assertRaises(CommandError):
            run('--tenant', 'acme', '--allow-bids', 'kosi@acme.example')   # not joined yet
        staff.accept(token, 'another-throwaway-test-passphrase-27')
        kosi = users.get(username='kosi@acme.example')
        self.assertFalse(rfp_fresh_intake.available(kosi).exists())
        with self.assertRaises(CommandError):
            run('--tenant', 'acme', '--allow-bids', 'ada@acme.example')    # the admin is not a PMO Lead
        self.assertIn('can now log received bids', run('--tenant', 'acme', '--allow-bids', 'kosi@acme.example'))
        self.assertFalse(users.get(username='acme-root').is_active)
        authority = rfp_fresh_intake.available(kosi).get()
        self.assertFalse(authority.value['manage_access'])

        self.client.force_login(kosi)
        self.assertEqual(self.client.get('/api/v1/received-bids/organisations').json()['items'],
                         [{'id': authority.pk, 'organisation': 'acme'}])
        received = (timezone.now() - timedelta(minutes=5)).replace(microsecond=0)
        with patch('adapters.case_uploads.put'):
            response = self.client.post('/api/v1/received-bids', {
                'authority': authority.pk, 'start_key': uuid4(), 'reference': 'ACME-RFP-001',
                'project_name': 'Port billing portal', 'received_at': received.isoformat(), 'deadline_status': 'unknown',
                'prospect_name': 'Sample Port Authority', 'submission_method': 'email',
                'submission_target': 'procurement@example.invalid', 'context_attested': 'true', 'document': pdf_file()})
        self.assertEqual(response.status_code, 200, response.content)
        bid = RFPIntake.objects.get(pk=response.json()['receipt_id']).rfp.case
        self.assertEqual((bid.tenant, bid.kind), ('acme', 'project'))
