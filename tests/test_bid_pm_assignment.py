"""5 Dec 2026: the PMO Lead assigns a received bid to a member of the PMO team, who becomes its PM.

Real services and PostgreSQL. PSL's decisions: roles decide who does what; the PMO Lead assigns a received bid to a PM;
PMs are PMO staff; the PMO Lead may take a bid as PM themselves; the PM of a project is the person assigned to it. A new
bid names no PM in Who does what (D05) and its PMO members hold no project grants, so the drawer offers the
organisation's PMO staff and the assignment itself names the PM in D05 and stores their project grants.
"""
import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Audit, Evidence
from apps.core.services import add_evidence
from apps.identity.finance_projects import FINANCE_PROJECT_ACTIONS
from apps.identity import intake, staff, teams
from apps.identity.factory_access import project_cases
from apps.identity.models import Grant
from apps.identity.pm_projects import PM_PROJECT_ACTIONS
from apps.identity.services import require
from apps.identity.team_models import StaffMembership
from apps.pmo import rfp
from apps.pmo import rfp_assignment_queue as queue
from apps.pmo import rfp_intake_upload
from apps.pmo.models import RFPAssignment
from apps.policy import role_sync
from apps.policy.role_assignments import COMPONENT, eligibility
from apps.policy.services import decision_authority, reference_values, resolve
from tests.helpers import rev
from tests import test_presale_decisions as presale


def in_force(case):
    result = resolve(COMPONENT, case, at=timezone.now())
    assert result.status == 'ACTIVE', result
    return result.configuration, reference_values(result.configuration)


def keys(values):
    return {(v['role'], v['user_id']) for v in values}


class BidPmAssignmentTests(TestCase):
    # The organisation, its PMO Lead (Pat) and the pre-sale decisions, as the pre-sale decision tests set them up.
    # (Borrowed methods, not a subclass, so the pre-sale tests themselves do not run again here.)
    setUp_organisation = presale.PresaleDecisionsTests.setUp
    url = presale.PresaleDecisionsTests.url
    read = presale.PresaleDecisionsTests.read
    send = presale.PresaleDecisionsTests.send
    draft = presale.PresaleDecisionsTests.draft
    review = presale.PresaleDecisionsTests.review
    in_force_rules = presale.PresaleDecisionsTests.in_force

    def setUp(self):
        self.setUp_organisation()
        self.in_force_rules()
        users = get_user_model().objects
        # Camala joins the PMO Lead's team as a member, by the PMO Lead's invitation.
        lead = StaffMembership.objects.get(user=self.pat, active=True)
        self.home.refresh_from_db(fields=['revision'])
        _, token = staff.invite_person(self.pat, self.home.pk, 'camala@acme.example', 'Camala Chelsea',
                                       'camala@acme.example', self.home.revision, role='pmo-lead', mode='member',
                                       team_id=lead.team_id)
        staff.accept(token, presale.PASSWORD)
        self.camala = users.get(username='camala@acme.example')
        # Staff outside the PMO: the Finance Lead.
        finance = teams.create_team(self.ada, self.home.pk, 'finance-lead', 'Finance')
        self.home.refresh_from_db(fields=['revision'])
        _, token = staff.invite_person(self.ada, self.home.pk, 'fin@acme.example', 'Fin', 'fin@acme.example',
                                       self.home.revision, role='finance-lead', mode='lead', team_id=finance.pk)
        staff.accept(token, presale.PASSWORD)
        self.fin = users.get(username='fin@acme.example')
        # A brand-new received bid, logged by the PMO Lead: Who does what names no PM and nobody holds a project grant.
        self.project = intake.create_case(self.ada, 'acme', 'ACME-BVNDLE', 'Bvndle App', 'project')
        source = add_evidence(self.pat, self.project.pk, 'rfp_intake', 'Tender.', 'synthetic:bid')
        self.bid = rfp.intake(self.pat, self.project.pk, 'REF-555-34', source.pk,
                              timezone.now() - timedelta(minutes=1), 'unknown', None, None, 'Received by email.',
                              rev(self.project))

    def fresh(self, user):
        return get_user_model().objects.get(pk=user.pk)

    def screen(self):
        self.client.force_login(self.pat)
        response = self.client.get(f'{presale.BASE}/received-bids/{self.project.pk}/assignment')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def post(self, candidate, status=201):
        self.client.force_login(self.pat)
        response = self.client.post(f'{presale.BASE}/received-bids/{self.project.pk}/assignment', {
            'intake': self.bid.pk, 'revision': rev(self.project), 'candidate': candidate.pk, 'role': 'PMO Lead',
            'reason': 'Camala ran the last fintech bid.'},
            content_type='application/json')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def allowed(self, user, action):
        try:
            require(self.fresh(user), self.project, action)
        except PermissionDenied:
            return False
        return True

    def test_the_unassigned_list_names_the_bid(self):
        self.client.force_login(self.pat)
        response = self.client.get(f'{presale.BASE}/received-bids/assignments')
        self.assertEqual(response.status_code, 200, response.content)
        row = next(item for item in response.json()['items'] if item['case_id'] == str(self.project.pk))
        self.assertEqual((row['title'], row['reference']), ('Bvndle App', 'REF-555-34'))
        self.assertEqual(self.screen()['bid']['title'], 'Bvndle App')

    def test_the_pmo_lead_assigns_a_pmo_member_who_becomes_pm_and_can_prepare_the_bid(self):
        _, before = in_force(self.project)
        self.assertNotIn('PM', {v['role'] for v in before})
        self.assertFalse(self.allowed(self.camala, 'rfp.read'))
        screen = self.screen()
        self.assertEqual({row['id'] for row in screen['nominees']}, {self.pat.pk, self.camala.pk})
        self.assertIn({'id': self.camala.pk, 'label': 'Camala Chelsea', 'open_projects': 0}, screen['nominees'])

        self.post(self.camala)
        assigned = RFPAssignment.objects.get(intake=self.bid)
        self.assertEqual((assigned.actor_id, assigned.pm_id), (self.pat.pk, self.camala.pk))
        # Who does what names Camala PM and keeps the automatic rows from staff roles.
        config, values = in_force(self.project)
        self.assertEqual(keys(values), keys(before) | {('PM', self.camala.pk)})
        self.assertTrue(eligibility(self.project, values, self.camala.pk)['eligible_role_bundle'])
        evidence = Evidence.objects.get(pk=int(config.envelope['human_decision_ref'].split(':')[1]))
        self.assertEqual(evidence.kind, 'policy_decision')
        self.assertIn('assigned this received bid to Camala Chelsea', evidence.body)
        self.assertEqual(json.loads(evidence.body.split('\n\n', 1)[1])['assigned_by'], self.pat.pk)
        named = Audit.objects.get(case=self.project, action=role_sync.PM_NAMED)
        self.assertEqual((named.actor_id, named.data['pm']), (self.pat.pk, self.camala.pk))
        # Her project grants are stored because of the assignment, and the PMO Lead's action is recorded.
        self.assertEqual(set(Grant.objects.filter(case=self.project, user=self.camala, active=True)
                             .values_list('action', flat=True)), set(PM_PROJECT_ACTIONS))
        given = Audit.objects.get(case=self.project, action='rfp.pm_access_given')
        self.assertEqual((given.actor_id, given.data['pm']), (self.pat.pk, self.camala.pk))
        # She opens and prepares the bid as its PM; actions outside PMO work stay closed.
        camala = self.fresh(self.camala)
        self.assertIn(self.project, project_cases(camala))
        for action in ('case.read', 'rfp.read', 'rfp.prepare', 'rfp.estimate.prepare', 'costing.read'):
            self.assertTrue(self.allowed(self.camala, action), action)
        for action in ('rfp.assign', 'finance.invoice.issue', 'policy.configure'):
            self.assertFalse(self.allowed(self.camala, action), action)
        decision_authority(camala, self.project, 'PM')
        # The received-bid screens open it for her (the same checks as the receipt read).
        self.assertEqual(rfp_intake_upload.bid_workspace(camala, self.project.pk), self.project)
        rfp_intake_upload.require_read(camala, self.project)
        # The bid has left the Unassigned list, and a later staff role sync keeps her PM row.
        self.client.force_login(self.pat)
        listed = self.client.get(f'{presale.BASE}/received-bids/assignments').json()['items']
        self.assertNotIn(str(self.project.pk), {item['case_id'] for item in listed})
        role_sync.sync(self.project)
        self.assertIn(('PM', self.camala.pk), keys(in_force(self.project)[1]))

    def another_bid(self, reference, name):
        project = intake.create_case(self.ada, 'acme', reference, name, 'project')
        source = add_evidence(self.pat, project.pk, 'rfp_intake', 'Tender.', 'synthetic:bid')
        bid = rfp.intake(self.pat, project.pk, reference, source.pk, timezone.now() - timedelta(minutes=1),
                         'unknown', None, None, 'Received by email.', rev(project))
        return project, bid

    def counts(self):
        return {row['id']: row['open_projects'] for row in self.screen()['nominees']}

    def test_each_candidate_shows_the_open_projects_they_are_pm_of(self):
        self.assertEqual(self.counts(), {self.pat.pk: 0, self.camala.pk: 0})
        self.post(self.camala)
        other, bid = self.another_bid('ACME-SECOND', 'Second Bid')
        self.assertEqual(queue.open_projects(other, [self.pat, self.camala]), {self.pat.pk: 0, self.camala.pk: 1})
        # A second received bid for Camala counts too, and the PMO Lead's own count is not hers.
        self.client.force_login(self.pat)
        response = self.client.post(f'{presale.BASE}/received-bids/{other.pk}/assignment', {
            'intake': bid.pk, 'revision': rev(other), 'candidate': self.camala.pk, 'role': 'PMO Lead',
            'reason': 'She is free.'}, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(queue.open_projects(other, [self.pat, self.camala]), {self.pat.pk: 0, self.camala.pk: 2})
        third, _ = self.another_bid('ACME-THIRD', 'Third Bid')
        self.client.force_login(self.pat)
        listed = self.client.get(f'{presale.BASE}/received-bids/{third.pk}/assignment').json()['nominees']
        self.assertEqual({row['id']: row['open_projects'] for row in listed}, {self.pat.pk: 0, self.camala.pk: 2})

    def test_a_bid_with_a_decided_outcome_or_a_person_who_cannot_be_read_is_not_counted_as_zero(self):
        self.post(self.camala)
        with patch.object(queue, 'managed_cases', side_effect=RuntimeError('unreadable')):
            self.assertEqual(queue.open_projects(self.project, [self.pat, self.camala]),
                             {self.pat.pk: None, self.camala.pk: None})
            self.client.force_login(self.pat)
            third, _ = self.another_bid('ACME-THIRD', 'Third Bid')
            listed = self.client.get(f'{presale.BASE}/received-bids/{third.pk}/assignment').json()['nominees']
        self.assertEqual({row['open_projects'] for row in listed}, {None})

    def test_no_count_is_returned_without_the_assigning_permission(self):
        self.client.force_login(self.camala)
        response = self.client.get(f'{presale.BASE}/received-bids/{self.project.pk}/assignment')
        self.assertIn(response.status_code, (403, 404))
        self.assertNotIn('open_projects', response.content.decode())
        self.client.force_login(self.fin)
        response = self.client.get(f'{presale.BASE}/received-bids/{self.project.pk}/assignment')
        self.assertIn(response.status_code, (403, 404))
        self.assertNotIn('open_projects', response.content.decode())

    def test_staff_outside_the_pmo_and_inactive_accounts_are_not_offered_and_are_refused(self):
        self.assertNotIn(self.fin.pk, {row['id'] for row in self.screen()['nominees']})
        self.post(self.fin, 422)
        with self.assertRaises((PermissionDenied, ValidationError)):
            queue.assign(self.pat, self.project.pk, self.bid.pk, self.fin, 'PMO Lead', 'Not PMO staff.', rev(self.project))
        get_user_model().objects.filter(pk=self.camala.pk).update(is_active=False)
        self.assertNotIn(self.camala.pk, {row['id'] for row in self.screen()['nominees']})
        self.post(self.camala, 422)
        with self.assertRaises(PermissionDenied):
            queue.assign(self.pat, self.project.pk, self.bid.pk, self.fresh(self.camala), 'PMO Lead',
                         'Inactive account.', rev(self.project))
        # Nothing was written: no PM in Who does what, no grants, no assignment. The Finance Lead named in Who does
        # what holds only the invoice line's actions on the project, by her role (#370, 14 Dec 2026); nothing else.
        self.assertNotIn('PM', {v['role'] for v in in_force(self.project)[1]})
        self.assertFalse(Grant.objects.filter(case=self.project, user__in=[self.fin, self.camala])
                         .exclude(user=self.fin, action__in=FINANCE_PROJECT_ACTIONS).exists())
        self.assertFalse(RFPAssignment.objects.filter(intake=self.bid).exists())

    def test_the_pmo_lead_takes_the_bid_as_pm_under_one_window_and_independence_is_unchanged(self):
        self.post(self.pat)
        self.assertEqual(RFPAssignment.objects.get(intake=self.bid).pm_id, self.pat.pk)
        _, values = in_force(self.project)
        rows = [v for v in values if v['user_id'] == self.pat.pk]
        self.assertEqual({v['role'] for v in rows}, {'PM', 'PMO Lead', 'Head of PMO'})
        self.assertTrue(all(v['eligibility']['roles'] == ['Head of PMO', 'PM', 'PMO Lead'] for v in rows))
        self.assertTrue(eligibility(self.project, values, self.pat.pk)['eligible_role_bundle'])
        decision_authority(self.pat, self.project, 'PM')
        # The bid's own decisions keep their roles: he records an outcome as PM or PMO Lead, never as Head of PMO.
        rfp.authority(self.pat, self.project, 'outcome', 'PM')
        with self.assertRaises(PermissionDenied):
            rfp.authority(self.pat, self.project, 'outcome', 'Head of PMO')
        # Nothing else changed: the other rows are as the staff roles gave them.
        self.assertEqual(keys(values) - {(v['role'], v['user_id']) for v in rows}, {('Finance', self.fin.pk)})
