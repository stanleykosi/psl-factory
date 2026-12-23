"""4 Dec 2026: Who does what (D05) is filled in from staff roles, so a lead's staff role decides what they approve.

Real services and PostgreSQL. An organisation is started; a PMO Lead and a Finance Lead are invited and accept. Nobody
drafts Who does what by hand: the platform keeps D05 in force with their roles on the home workspace and on every
project, keeps the project's PM and any exception rows, and removes a lead's rows when they leave.
"""
import json
from datetime import timedelta
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone

from apps.core.models import Audit, Evidence
from apps.identity import intake, staff, teams
from apps.identity.models import Grant
from apps.identity.team_models import StaffMembership
from apps.policy import role_sync
from apps.policy.models import OrganisationRuleSet
from apps.policy.role_assignments import COMPONENT, eligibility, instant
from apps.policy.services import reference_values, resolve, transition
from tests.helpers import rev
from tests.test_costing_setup import BASE, PASSWORD, CostingSetupThroughTeamRolesTests


def in_force(case):
    result = resolve(COMPONENT, case, at=timezone.now())
    assert result.status == 'ACTIVE', result
    return result.configuration, reference_values(result.configuration)


def keys(values):
    return {(v['role'], v['user_id']) for v in values}


class StaffRoleSyncTests(CostingSetupThroughTeamRolesTests):
    """The parent class's costing flow runs with no Who does what step: `appoint` does nothing here."""

    def appoint(self, assignments):
        return None

    def leads(self):
        return {('PMO Lead', self.pat.pk), ('Head of PMO', self.pat.pk), ('Finance', self.fin.pk)}

    def test_accepting_the_invitations_puts_the_leads_roles_in_force_on_the_home(self):
        config, values = in_force(self.home)
        self.assertEqual(keys(values), self.leads())
        applier = OrganisationRuleSet.objects.get(tenant='acme').applier
        self.assertEqual(config.created_by_id, applier.pk)
        # The PMO Lead holds two roles, so both rows carry one explicit window of a year from now.
        pat_rows = [v for v in values if v['user_id'] == self.pat.pk]
        window = pat_rows[0]['eligibility']
        self.assertEqual(window['roles'], ['Head of PMO', 'PMO Lead'])
        self.assertTrue(all(v['eligibility'] == window for v in pat_rows))
        days = (instant(window['valid_until']) - timezone.now()).days
        self.assertIn(days, (364, 365))
        self.assertTrue(eligibility(self.home, values, self.pat.pk)['eligible_role_bundle'])
        self.assertTrue(eligibility(self.home, values, self.fin.pk)['eligible_role_bundle'])
        # The recorded decision names the staff memberships and the invitations they came from.
        evidence = Evidence.objects.get(pk=int(config.envelope['human_decision_ref'].split(':')[1]))
        self.assertEqual((evidence.kind, evidence.source), ('policy_decision', 'staff-roles:acme'))
        detail = json.loads(evidence.body.split('\n\n', 1)[1])
        members = {m['user_id']: m for m in detail['memberships']}
        fin = StaffMembership.objects.get(user=self.fin, active=True)
        self.assertEqual(members[self.fin.pk]['membership_id'], fin.pk)
        self.assertEqual(members[self.fin.pk]['invitation_id'], fin.invitation_id)
        self.assertEqual(members[self.fin.pk]['decided_by'], self.ada.pk)
        self.assertEqual(members[self.pat.pk]['roles'], ['Head of PMO', 'PMO Lead'])

    def test_membership_trigger_does_not_reorder_project_locks(self):
        other = intake.create_case(self.ada, 'acme', 'ACME-P4', 'Another project', 'project')
        trigger = max(self.home.pk, other.pk)
        with patch.object(role_sync, 'sync_safely', wraps=role_sync.sync_safely) as sync:
            role_sync.membership_saved(None, SimpleNamespace(case_id=trigger))
        seen = [call.args[0].pk for call in sync.call_args_list]
        self.assertIn(trigger, seen)
        self.assertEqual(seen, sorted(seen))

    def test_database_failure_is_audited_after_rollback_without_exception_text(self):
        from django.db import OperationalError
        with patch.object(role_sync, 'sync', side_effect=OperationalError('private-database-detail')):
            role_sync.sync_safely(self.home)
        failure = Audit.objects.get(case=self.home, action=role_sync.FAILED)
        self.assertEqual(failure.data['failure_category'], 'database')
        self.assertEqual(failure.data['retry_status'], 'pending')
        self.assertNotIn('private-database-detail', str(failure.data))

    def test_pending_retry_records_only_successful_projects_including_noops(self):
        from django.db import OperationalError
        intake.create_case(self.ada, 'acme', 'ACME-RETRY', 'Retry project', 'project')
        processed = Audit.objects.filter(action='policy.staff_roles_retry_processed', data__request=123)
        with patch.object(role_sync, 'sync', side_effect=[None, OperationalError('unavailable')]):
            role_sync._retry_tenant(self.home, 123)
        self.assertFalse(processed.exists())
        role_sync._retry_tenant(self.home, 123)
        self.assertTrue(processed.exists())

    def test_a_sync_with_nothing_to_change_writes_nothing(self):
        config, _ = in_force(self.home)
        self.assertIsNone(role_sync.sync(self.home))
        self.assertEqual(in_force(self.home)[0].pk, config.pk)

    def test_a_new_project_starts_with_the_same_automatic_rows(self):
        project = intake.create_case(self.ada, 'acme', 'ACME-P2', 'Kora Logistics · fleet tracker', 'project')
        _, values = in_force(project)
        self.assertEqual(keys(values), self.leads())

    def test_a_lead_who_leaves_loses_their_rows_everywhere(self):
        project = intake.create_case(self.ada, 'acme', 'ACME-P3', 'Second project', 'project')
        member = StaffMembership.objects.get(user=self.fin, active=True)
        teams.revoke(self.ada, self.home.pk, member.pk, 'Left the finance team')
        for case in (self.home, project):
            _, values = in_force(case)
            self.assertEqual(keys(values), {('PMO Lead', self.pat.pk), ('Head of PMO', self.pat.pk)})

    def test_the_last_lead_leaving_revokes_the_list(self):
        for user in (self.fin, self.pat):
            teams.revoke(self.ada, self.home.pk, StaffMembership.objects.get(user=user, active=True).pk, 'Left')
        self.assertEqual(resolve(COMPONENT, self.home, at=timezone.now()).status, 'REVOKED')

    def exceptions(self, rows, status=201):
        """Who does what as the screen sends it: exceptions only."""
        proof = self.proof
        self.client.force_login(self.ada)
        head = self.client.get(f'{BASE}/setup/{self.home.pk}/decision-appointments').json()['latest_id']
        response = self.client.post(f'{BASE}/setup/{self.home.pk}/decision-appointments', {
            'case_revision': rev(self.home), 'latest_id': head, 'assignments': rows, 'evidence_id': proof.pk,
            'effective_from': timezone.now().isoformat()}, content_type='application/json')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def put_in_force(self, config_id):
        transition(self.ada, config_id, 'validated')
        transition(self.ada, config_id, 'active')

    def staff_person(self, username):
        user = get_user_model().objects.create_user(username, first_name=username.split('@')[0].title(),
                                                    password=PASSWORD)
        Grant.objects.create(case=self.home, user=user, action='case.read')
        return user

    def test_an_exception_and_the_projects_pm_are_kept_and_the_automatic_rows_stay(self):
        stand_in, pm = self.staff_person('sam@acme.example'), self.staff_person('pm@acme.example')
        saved = self.exceptions([{'role': 'Head of PMO', 'user_id': stand_in.pk}, {'role': 'PM', 'user_id': pm.pk}])
        self.put_in_force(saved['id'])
        _, values = in_force(self.home)
        expected = self.leads() | {('Head of PMO', stand_in.pk), ('PM', pm.pk)}
        self.assertEqual(keys(values), expected)
        read = self.client.get(f'{BASE}/setup/{self.home.pk}/decision-appointments').json()
        self.assertEqual({(r['role'], r['user_id'], r['staff_role']) for r in read['from_staff']},
                         {('PMO Lead', self.pat.pk, 'PMO Lead'), ('Head of PMO', self.pat.pk, 'PMO Lead'),
                          ('Finance', self.fin.pk, 'Finance Lead')})
        # A later staff change re-syncs: the HR lead is added and the exception and PM stay.
        hr = self.lead(teams.create_team(self.ada, self.home.pk, 'hr', 'People'), 'hr@acme.example', 'hr')
        _, values = in_force(self.home)
        self.assertEqual(keys(values), expected | {('HR', hr.pk)})
        # The PMO Lead leaving removes only her automatic rows.
        teams.revoke(self.ada, self.home.pk, StaffMembership.objects.get(user=self.pat, active=True).pk, 'Left')
        _, values = in_force(self.home)
        self.assertEqual(keys(values), {('Finance', self.fin.pk), ('HR', hr.pk), ('Head of PMO', stand_in.pk),
                                        ('PM', pm.pk)})

    def test_a_lead_named_pm_on_a_project_gets_one_window_over_all_three_roles(self):
        saved = self.exceptions([{'role': 'PM', 'user_id': self.pat.pk}])
        self.put_in_force(saved['id'])
        _, values = in_force(self.home)
        pat_rows = [v for v in values if v['user_id'] == self.pat.pk]
        self.assertEqual({v['role'] for v in pat_rows}, {'PM', 'PMO Lead', 'Head of PMO'})
        self.assertTrue(all(v['eligibility']['roles'] == ['Head of PMO', 'PM', 'PMO Lead'] for v in pat_rows))
        self.assertTrue(eligibility(self.home, values, self.pat.pk)['eligible_role_bundle'])

    def test_an_empty_exceptions_list_keeps_the_automatic_rows(self):
        stand_in = self.staff_person('sam@acme.example')
        self.put_in_force(self.exceptions([{'role': 'CEO', 'user_id': stand_in.pk}])['id'])
        self.put_in_force(self.exceptions([])['id'])
        self.assertEqual(keys(in_force(self.home)[1]), self.leads())

    def test_a_stale_window_is_renewed_and_the_backfill_command_reports(self):
        # Age the PMO Lead's window to 10 days left: the next sync writes a fresh year.
        _, values = in_force(self.home)
        soon = (timezone.now() + timedelta(days=10)).replace(microsecond=0).isoformat()
        aged = [dict(v, eligibility=dict(v['eligibility'], valid_until=soon)) if 'eligibility' in v else v
                for v in values]
        from apps.policy.role_assignments import draft
        applier = OrganisationRuleSet.objects.get(tenant='acme').applier
        evidence = Evidence.objects.filter(case=self.home, kind='policy_decision').order_by('-pk').first()
        config = draft(applier, self.home.pk, aged, evidence.pk, timezone.now())
        transition(applier, config.pk, 'validated')
        transition(applier, config.pk, 'active')
        out = StringIO()
        call_command('sync_staff_roles', '--tenant', 'acme', stdout=out)
        self.assertIn('1 updated, 0 not synced', out.getvalue())
        _, values = in_force(self.home)
        window = next(v['eligibility'] for v in values if v['user_id'] == self.pat.pk)
        self.assertGreater((instant(window['valid_until']) - timezone.now()).days, 300)
        out = StringIO()
        call_command('sync_staff_roles', '--tenant', 'acme', stdout=out)
        self.assertIn('0 updated, 0 not synced', out.getvalue())

    def test_each_sync_is_recorded(self):
        self.assertTrue(Audit.objects.filter(case=self.home, action=role_sync.SYNCED, data__changed=True).exists())
        self.assertFalse(Audit.objects.filter(case=self.home, action=role_sync.FAILED).exists())
