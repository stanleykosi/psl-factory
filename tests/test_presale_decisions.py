"""4 Dec 2026: Setup's pre-sale decisions, set once for the organisation and used on every project.

Real services and PostgreSQL. PSL's decisions: the PMO Lead assigns a received bid to a PM; the PM and the PMO Lead record
a bid's outcome; the PMO Lead may stand in as PM. The administrator drafts the roles with a signed decision, marks the
draft reviewed and puts it in force on the home workspace, then uses it for every project: a project created earlier gets
it, a new project starts with it. Who does what is entered explicitly here (its auto-fill is a separate change).
"""
import re
from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import add_evidence
from apps.identity import intake, staff, teams
from apps.identity.models import Grant
from apps.identity.services import require
from apps.pmo import rfp
from apps.pmo.models import RFPAssignment
from apps.policy import organisation_rules
from apps.policy.role_assignments import draft as draft_roles
from apps.policy.services import reference_values, resolve, transition
from tests.document_helpers import artifact
from tests.helpers import rev

BASE = '/api/v1'
PASSWORD = 'a-throwaway-test-passphrase-91'
MATRIX = 'D05.decision_action_matrix'
FINANCE = [{'purpose': 'source', 'role': 'Finance', 'actions': ['approve', 'return'], 'allow_preparer_review': False}]
RULES = [{'role': 'Engineering Lead', 'actions': ['return', 'reject']}]


def matrix(case):
    result = resolve(MATRIX, case)
    return result.status, reference_values(result.configuration)[0] if result.configuration else None


class PresaleDecisionsTests(TestCase):
    def setUp(self):
        out = StringIO()
        call_command('start_organisation', '--tenant', 'acme', '--admin-username', 'ada@acme.example',
                     '--admin-name', 'Ada Admin', '--admin-email', 'ada@acme.example', stdout=out)
        staff.accept(re.search(r'/staff/join#(\S+)', out.getvalue()).group(1), PASSWORD)
        call_command('start_organisation', '--tenant', 'acme', '--confirm-admin', 'ada@acme.example', stdout=StringIO())
        users = get_user_model().objects
        self.ada = users.get(username='ada@acme.example')
        self.home = Case.objects.get(tenant='acme')
        self.home.refresh_from_db(fields=['revision'])
        team = teams.create_team(self.ada, self.home.pk, 'pmo-lead', 'PMO')
        self.home.refresh_from_db(fields=['revision'])
        _, token = staff.invite_person(self.ada, self.home.pk, 'pat@acme.example', 'Pat', 'pat@acme.example',
                                       self.home.revision, role='pmo-lead', mode='lead', team_id=team.pk)
        staff.accept(token, PASSWORD)
        self.pat = users.get(username='pat@acme.example')
        self.mo = users.create_user('mo@acme.example', first_name='Mo')
        self.hedy = users.create_user('hedy@acme.example', first_name='Hedy')
        self.proof = add_evidence(self.ada, self.home.pk, 'policy_decision', 'Signed decision.', 'synthetic:test')
        # The matrix already in force on the home has other sections (Finance reviews, return/reject rules).
        artifact(self.ada, self.home, MATRIX, 'schema:psl/decision-actions/v4', {'finance': FINANCE, 'rules': RULES},
                 self.proof)
        # A project created before the pre-sale decisions were set (as "Bvndle App" on the fresh PSL).
        self.earlier = intake.create_case(self.ada, 'acme', 'ACME-OLD', 'Bvndle App', 'project')
        # The organisation's set-up account records project rules on a project (an administrator's staff role does not).
        self.setup = organisation_rules.current_set('acme', False).applier

    def url(self, case=None):
        return f'{BASE}/setup/{(case or self.home).pk}/pre-sale-decisions'

    def read(self, user, case=None):
        self.client.force_login(user)
        response = self.client.get(self.url(case))
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def send(self, user, body, status=201):
        self.client.force_login(user)
        response = self.client.post(self.url(), {**body, 'revision': rev(self.home)}, content_type='application/json')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def draft(self, user=None, status=201, **roles):
        body = {'action': 'draft', 'assignment_roles': ['PMO Lead'], 'outcome_roles': ['PM', 'PMO Lead'],
                'evidence_id': self.proof.pk, **roles}
        return self.send(user or self.ada, body, status)

    def review(self, configuration_id, transition_name, user=None, status=201):
        """Mark reviewed / Put in force as the Setup version list sends it, for an admin whose access is a staff role."""
        row = next(item for item in self.read(user or self.ada)['versions'] if item['id'] == configuration_id)
        if status == 201:
            self.assertEqual(row['actions'], [transition_name])
        self.send(user or self.ada, {'action': 'review', 'configuration_id': configuration_id, 'state_id': row['state_id'],
                                     'transition': transition_name}, status)

    def in_force(self):
        draft_id = self.draft()['id']
        self.review(draft_id, 'validated')
        self.review(draft_id, 'active')
        return draft_id

    def rules_page(self, case):
        # The PMO Lead reads the pre-sale rules (an administrator holds no bid read and sees them as unavailable).
        self.client.force_login(self.pat)
        response = self.client.get(f'{BASE}/setup/{case.pk}/rules')
        self.assertEqual(response.status_code, 200, response.content)
        return {row['label']: row for row in response.json()['items']}

    def test_rollout_refusal_preserves_decision_and_surfaces_reason(self):
        from django.core.exceptions import ValidationError
        from unittest.mock import patch

        draft = self.draft()['id']
        self.review(draft, 'validated')
        version = next(item for item in self.read(self.ada)['versions'] if item['id'] == draft)
        with patch.object(organisation_rules, 'apply_to_existing_projects', side_effect=ValidationError('Home changed')):
            result = self.send(self.ada, {'action': 'review', 'configuration_id': draft,
                                         'state_id': version['state_id'], 'transition': 'active'})
        self.assertEqual(result['rollout_error'], 'Home changed')
        self.assertEqual(self.read(self.ada)['in_force']['id'], draft)

    def test_drafted_reviewed_put_in_force_and_used_for_every_project(self):
        start = self.read(self.ada)
        self.assertEqual((start['is_home'], start['publication'], start['can']), (True, 'not_used', {'draft': True, 'share': False}))
        self.assertEqual(start['suggested'], {'assignment_roles': ['PMO Lead'], 'outcome_roles': ['PM', 'PMO Lead']})
        self.assertEqual(start['in_force'], {'id': start['in_force']['id'], 'version': 1, 'assignment_roles': [],
                                             'outcome_roles': []})
        rules = self.rules_page(self.home)
        self.assertEqual(rules['Who may assign a bid to a project manager']['status'], 'MISSING')

        draft_id = self.draft()['id']
        self.assertEqual(matrix(self.home)[1].get('rfp'), None)        # a draft changes nothing yet
        self.review(draft_id, 'validated')
        self.review(draft_id, 'active')

        status, content = matrix(self.home)
        self.assertEqual(status, 'ACTIVE')
        self.assertEqual(content, {'finance': FINANCE, 'rules': RULES,  # the other sections survive unchanged
                                   'rfp': {'assignment_roles': ['PMO Lead'], 'outcome_roles': ['PM', 'PMO Lead']}})
        rules = self.rules_page(self.home)
        assign, outcome = rules['Who may assign a bid to a project manager'], rules['Who may record a bid outcome']
        self.assertEqual((assign['status'], assign['roles']), ('ACTIVE', ['PMO Lead']))
        self.assertEqual((outcome['status'], outcome['roles']), ('ACTIVE', ['PM', 'PMO Lead']))

        # Put in force on the home is all it takes (6 Dec 2026): no separate "Use for every project" step.
        read = self.read(self.ada)
        self.assertEqual(read['in_force']['id'], draft_id)
        self.assertEqual((read['publication'], read['can']['share']), ('current', False))
        read = self.read(self.ada)
        self.assertEqual((read['publication'], read['can']['share']), ('current', False))
        self.send(self.ada, {'action': 'share', 'configuration_id': draft_id}, 422)  # already used

        # The earlier project now has it; a new project starts with it; both keep the other sections.
        for project in (self.earlier, intake.create_case(self.ada, 'acme', 'ACME-P1', 'Kora fleet tracker', 'project')):
            status, content = matrix(project)
            self.assertEqual(status, 'ACTIVE')
            self.assertEqual(content['rfp'], {'assignment_roles': ['PMO Lead'], 'outcome_roles': ['PM', 'PMO Lead']})
            self.assertEqual((content['finance'], content['rules']), (FINANCE, RULES))
            row = self.rules_page(project)['Who may record a bid outcome']
            self.assertEqual((row['status'], row['roles']), ('ACTIVE', ['PM', 'PMO Lead']))

    def test_a_newer_version_reaches_existing_projects_and_their_own_choice_is_kept(self):
        first = self.in_force()
        own = intake.create_case(self.ada, 'acme', 'ACME-OWN', 'Own choice', 'project')
        self.assertEqual(matrix(self.earlier)[1]['rfp']['assignment_roles'], ['PMO Lead'])
        # Own choice: a project that drafted and put in force its own version before the organisation's newer one.
        self.assertEqual(matrix(own)[1]['rfp']['assignment_roles'], ['PMO Lead'])
        proof = add_evidence(self.setup, own.pk, 'policy_decision', 'Its own.', 'synthetic:test')
        artifact(self.setup, own, MATRIX, 'schema:psl/decision-actions/v4',
                 {'rfp': {'assignment_roles': ['PM'], 'outcome_roles': ['PM']}}, proof)
        second = self.draft(assignment_roles=['PM', 'PMO Lead'])['id']
        self.review(second, 'validated')
        self.review(second, 'active')
        self.assertNotEqual(first, second)
        self.assertEqual(self.read(self.ada)['publication'], 'current')
        self.assertEqual(matrix(self.earlier)[1]['rfp']['assignment_roles'], ['PM', 'PMO Lead'])  # replaced the earlier copy
        self.assertEqual(matrix(own)[1]['rfp']['assignment_roles'], ['PM'])                       # its own is kept
        new = intake.create_case(self.ada, 'acme', 'ACME-NEW', 'After both', 'project')
        self.assertEqual(matrix(new)[1]['rfp']['assignment_roles'], ['PM', 'PMO Lead'])

    def test_only_an_administrator_on_the_home_drafts_and_shares(self):
        self.client.force_login(self.pat)
        self.assertEqual(self.client.get(self.url()).status_code, 200)
        self.assertEqual(self.read(self.pat)['can'], {'draft': False, 'share': False})
        self.draft(self.pat, 403)
        self.draft(status=422, assignment_roles=[])                   # a role must be chosen
        self.draft(status=422, outcome_roles=['Nobody'])              # only the decision roles
        other = add_evidence(self.pat, self.earlier.pk, 'policy_decision', 'Other.', 'synthetic:test')
        self.draft(status=422, evidence_id=other.pk)                  # the proof must be on the home
        draft_id = self.draft()['id']
        self.send(self.ada, {'action': 'share', 'configuration_id': draft_id}, 422)   # not in force yet
        self.review(draft_id, 'validated')
        self.review(draft_id, 'active')
        self.send(self.pat, {'action': 'share', 'configuration_id': draft_id}, 403)
        self.send(self.pat, {'action': 'review', 'configuration_id': draft_id, 'state_id': 1, 'transition': 'revoked'}, 403)
        self.client.force_login(self.ada)
        response = self.client.post(self.url(self.earlier), {'action': 'draft', 'revision': rev(self.earlier),
                                                             'assignment_roles': ['PMO Lead'], 'outcome_roles': ['PM'],
                                                             'evidence_id': other.pk}, content_type='application/json')
        self.assertIn(response.status_code, (404, 422), response.content)   # only on the home

    def test_apply_command_gives_existing_projects_the_rule_and_keeps_their_own(self):
        draft_id = self.in_force()
        # A project that slipped in without the copy (as one created before the rule existed).
        missed = Case.objects.create(tenant='acme', title='Missed project', kind='project')
        before = matrix(self.earlier)[1]
        out = StringIO()
        call_command('apply_organisation_rules', '--tenant', 'acme', stdout=out)
        self.assertIn('Missed project: applied D05.decision_action_matrix', out.getvalue())
        self.assertNotIn('Bvndle App', out.getvalue())
        self.assertEqual(matrix(missed)[1]['rfp']['outcome_roles'], ['PM', 'PMO Lead'])
        self.assertEqual(matrix(self.earlier)[1], before)
        out = StringIO()
        call_command('apply_organisation_rules', '--tenant', 'acme', stdout=out)
        self.assertIn('nothing was changed', out.getvalue())
        self.assertEqual(organisation_rules.apply_to_existing_projects('acme', False), [])

    def test_pmo_lead_assigns_a_bid_to_themselves_and_pm_and_pmo_lead_record_outcomes(self):
        self.in_force()
        project = intake.create_case(self.ada, 'acme', 'ACME-BID', 'Received bid', 'project')
        Grant.objects.bulk_create([Grant(case=project, user=self.mo, action=action)
                                   for action in ('case.read', 'rfp.read', 'rfp.prepare', 'rfp.outcome')])
        proof = add_evidence(self.setup, project.pk, 'policy_decision', 'Who does what.', 'synthetic:test')
        now = timezone.now()
        window = {'roles': ['PM', 'PMO Lead'], 'valid_from': (now - timedelta(days=1)).isoformat(),
                  'valid_until': (now + timedelta(days=365)).isoformat()}
        roles = draft_roles(self.setup, project.pk, [
            {'role': 'PMO Lead', 'user_id': self.pat.pk, 'eligibility': window},
            {'role': 'PM', 'user_id': self.pat.pk, 'eligibility': window},
            {'role': 'PM', 'user_id': self.mo.pk},
            {'role': 'Head of PMO', 'user_id': self.hedy.pk},
        ], proof.pk, now - timedelta(seconds=1))
        transition(self.setup, roles.pk, 'validated')
        transition(self.setup, roles.pk, 'active')
        # The PMO Lead logs the received bid (D-212).
        source = add_evidence(self.pat, project.pk, 'rfp_intake', 'Tender.', 'synthetic:bid')
        bid = rfp.intake(self.pat, project.pk, 'ACME-BID-1', source.pk, now - timedelta(minutes=1), 'unknown', None, None,
                         'Received by email.', rev(project))

        url = f'{BASE}/received-bids/{project.pk}/assignment'
        self.client.force_login(self.pat)
        screen = self.client.get(url)
        self.assertEqual(screen.status_code, 200, screen.content)
        self.assertEqual(screen.json()['roles'], ['PMO Lead'])
        self.assertEqual({row['id'] for row in screen.json()['nominees']}, {self.pat.pk, self.mo.pk})
        self.client.force_login(self.mo)                              # a PM does not assign bids
        self.assertIn(self.client.get(url).status_code, (403, 404))
        self.client.force_login(self.pat)
        response = self.client.post(url, {'intake': bid.pk, 'revision': rev(project), 'candidate': self.pat.pk,
                                          'role': 'PMO Lead',
                                          'reason': 'The PMO Lead stands in as PM.'}, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        assigned = RFPAssignment.objects.get(intake=bid)
        self.assertEqual((assigned.actor_id, assigned.pm_id), (self.pat.pk, self.pat.pk))

        # Outcomes: the PM and the PMO Lead, each under their own role; nobody else.
        require(self.pat, project, 'rfp.outcome')
        rfp.authority(self.pat, project, 'outcome', 'PMO Lead')
        rfp.authority(self.mo, project, 'outcome', 'PM')
        for person, role in ((self.hedy, 'Head of PMO'), (self.mo, 'PMO Lead'), (self.pat, 'Head of PMO')):
            with self.assertRaises(PermissionDenied):
                rfp.authority(person, project, 'outcome', role)
