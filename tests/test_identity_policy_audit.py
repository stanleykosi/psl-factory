"""PostgreSQL regressions for project appointments and accountable policy evidence."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.core.services import add_evidence
from apps.identity import intake, teams
from apps.identity.finance_projects import finance_cases
from apps.identity.models import Grant
from apps.identity.pm_projects import managed_cases
from apps.identity.services import require
from apps.policy import role_assignments, scopes
from apps.policy.clock_drafts import draft_clock_policy
from apps.policy.models import Configuration
from apps.policy.services import register_reference, role_policy, save_draft, transition, validate_envelope
from tests.helpers import activate, envelope, rev, setup_case
from tests.test_lines_by_role import organisation, place
from tests.test_pm_projects import name_roles
from tests.test_policy_scopes import source_version


class AssignmentAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        _, cls.admin, cls.home = organisation('assignment-access')
        cls.project = intake.create_case(cls.admin, cls.home.tenant, 'ASSIGNED', 'Assigned project', 'project')
        cls.pm = get_user_model().objects.create_user('assigned-pm')
        cls.finance = get_user_model().objects.create_user('assigned-finance')
        for user, department, mode, action in (
                (cls.pm, 'pmo-lead', 'member', 'issue.manage'),
                (cls.finance, 'finance-lead', 'lead', 'finance.invoice.issue')):
            team = teams.create_team(cls.admin, cls.home.pk, department, department)
            place(cls.admin, cls.home, user, department, mode, team)
            Grant.objects.get_or_create(case=cls.project, user=user, action=action)
        cls.proof = add_evidence(cls.admin, cls.project.pk, 'policy_decision', 'Project roles', 'synthetic:test')

    def test_role_only_lead_can_prepare_escalations_and_read_costing_and_scopes(self):
        from apps.pmo.issues import log_issue
        lead = get_user_model().objects.create_user('assignment-lead')
        from apps.identity.team_models import StaffMembership
        team = StaffMembership.objects.get(user=self.pm, active=True).team
        place(self.admin, self.home, lead, 'pmo-lead', 'lead', team)
        self.assertFalse(Grant.objects.filter(case=self.project, user=lead, active=True).exists())
        name_roles(self.admin, self.project, [{'role': 'PM', 'user_id': self.admin.pk}])
        proof = add_evidence(self.admin, self.project.pk, 'requirements', 'Delivery dependency', 'synthetic:test')
        state = log_issue(self.admin, self.project.pk, 'S1-ESC', 'Blocking dependency', 'Delivery', self.admin.pk,
                          'Investigate dependency', proof.pk, 'Source-bound issue', rev(self.project), 'High')
        self.client.force_login(lead)
        base = f'/api/v1/projects/{self.project.pk}'
        register = base + '/escalation-register'
        options = self.client.get(register).json()
        self.assertTrue(options['can_request'])
        response = self.client.post(register, {'action': 'classify', 'revision': options['revision'],
            'issue_id': state.issue_id, 'state_id': state.pk, 'classification': 'client_dependent',
            'timeline_impact': True, 'trigger_at': None, 'evidence_id': proof.pk, 'note': 'Needs client action'},
            content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.client.get(base + '/costing').status_code, 200)
        scopes = self.client.get(f'/api/v1/setup/{self.project.pk}/policy-scopes').json()
        self.assertFalse(scopes['can_configure'] or scopes['can_activate'])
        self.assertFalse(self.client.get(base + '/meetings').json()['can_record'])

    def check_access(self, allowed):
        for actor, projects, action, role in (
                (self.pm, managed_cases, 'issue.manage', 'PM'),
                (self.finance, finance_cases, 'finance.invoice.issue', 'Finance')):
            with self.subTest(role=role):
                self.assertEqual(self.project.pk in projects(actor), allowed)
                if allowed:
                    require(actor, self.project, action)
                    role_policy(actor, self.project, role)
                else:
                    with self.assertRaises(PermissionDenied):
                        require(actor, self.project, action)
                    with self.assertRaises((PermissionDenied, ValidationError)):
                        role_policy(actor, self.project, role)

    def test_integral_json_ids_have_one_representation_in_registration_and_resolution(self):
        for invalid in (True, False, 0, -1, 1.2, '1', None, 2**31):
            with self.subTest(value=invalid), self.assertRaises(ValidationError):
                register_reference(self.admin, self.project.pk, 'bad', role_assignments.V1,
                                   {'role': 'PM', 'user_id': invalid}, self.proof.pk)
        record = register_reference(self.admin, self.project.pk, 'pm-id', role_assignments.V1,
                                    {'role': 'PM', 'user_id': float(self.pm.pk)}, self.proof.pk)
        self.assertIs(type(record.content['user_id']), int)
        # Simulate a pinned historical artifact without rewriting its content or digest.
        import hashlib
        import json
        from apps.policy.models import RegisteredReference
        data = {'role': 'PM', 'user_id': float(self.pm.pk)}
        digest = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        old = RegisteredReference.objects.create(case=self.project, ref='old', schema_ref=role_assignments.V1,
                                                content=data, sha256=digest, evidence=self.proof)
        activate(self.admin, self.project, role_assignments.COMPONENT, [old.ref], self.proof)
        self.assertIn(self.project.pk, managed_cases(self.pm))
        role_policy(self.pm, self.project, 'PM')

    def test_appointment_population_includes_later_authorised_people_without_per_person_queries(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from apps.core.factory_api.policy_reviews import workspace_people

        with CaptureQueriesContext(connection) as queries:
            list(workspace_people(self.project))
        users = get_user_model().objects.bulk_create([get_user_model()(username=f'candidate-{n:04}') for n in range(510)])
        Grant.objects.bulk_create([Grant(case=self.project, user=user, action='case.read') for user in users])
        with self.assertNumQueries(len(queries)):
            readers = list(workspace_people(self.project))
        self.assertIn(users[-1], readers)
        self.assertNotIn(self.pm, readers)

    def test_project_discovery_batches_all_local_assignments(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        rows = [{'role': 'PM', 'user_id': self.pm.pk}, {'role': 'Finance', 'user_id': self.finance.pk}]
        name_roles(self.admin, self.project, rows)
        with CaptureQueriesContext(connection) as one:
            self.assertEqual(managed_cases(self.pm), [self.project.pk])
        other = intake.create_case(self.admin, self.home.tenant, 'SECOND', 'Second project', 'project')
        name_roles(self.admin, other, rows)
        with self.assertNumQueries(len(one)):
            self.assertCountEqual(managed_cases(self.pm), [self.project.pk, other.pk])

    def test_discovery_and_commands_recheck_explicit_windows(self):
        now = timezone.now()
        for end, expected in ((now + timedelta(days=1), True), (now - timedelta(seconds=1), False)):
            rows = []
            for user, role in ((self.pm, 'PM'), (self.finance, 'Finance')):
                window = {'roles': [role, 'CEO'], 'valid_from': (now - timedelta(days=1)).isoformat(),
                          'valid_until': end.isoformat()}
                rows.extend({'role': name, 'user_id': user.pk, 'eligibility': window} for name in window['roles'])
            name_roles(self.admin, self.project, rows)
            self.check_access(expected)

    def test_exact_version_and_user_id_survive_username_change_and_reassignment(self):
        refs, pinned = [], []
        for user, role in ((self.pm, 'PM'), (self.finance, 'Finance')):
            for nominee in (self.admin, user):
                row = register_reference(self.admin, self.project.pk, 'assignment:' + role, role_assignments.V1,
                                         {'role': role, 'user_id': nominee.pk}, self.proof.pk)
            refs.append(row.ref)
            pinned.append({'artifact_ref': row.ref, 'artifact_version': row.version,
                           'schema_ref': row.schema_ref, 'sha256': row.sha256})
        activate(self.admin, self.project, role_assignments.COMPONENT, refs, self.proof)
        self.check_access(False)
        activate(self.admin, self.project, role_assignments.COMPONENT, pinned, self.proof)
        get_user_model().objects.filter(pk=self.pm.pk).update(username='renamed-pm')
        get_user_model().objects.create_user('assigned-pm')
        self.check_access(True)
        activate(self.admin, self.project, role_assignments.COMPONENT, refs, self.proof)
        self.check_access(False)

    def test_scoped_origin_revocation_closes_stored_grants_with_same_actor_objects(self):
        proof = add_evidence(self.admin, self.home.pk, 'policy_decision', 'Shared roles', 'synthetic:test')
        rows = [{'role': 'PM', 'user_id': self.pm.pk}, {'role': 'Finance', 'user_id': self.finance.pk}]
        draft = role_assignments.draft(self.admin, self.home.pk, rows, proof.pk, timezone.now())
        source = source_version(self.admin, self.home, proof, env=draft.envelope)
        local = scopes.apply(self.admin, source.pk, self.project.pk, self.proof.pk, [])
        transition(self.admin, local.pk, 'validated')
        transition(self.admin, local.pk, 'active')
        self.check_access(True)
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as reads:
            self.assertEqual(managed_cases(self.pm), [self.project.pk])
        other = intake.create_case(self.admin, self.home.tenant, 'MORE', 'Shared origin', 'project')
        evidence = add_evidence(self.admin, other.pk, 'policy_decision', 'Adopt shared roles', 'synthetic:test')
        adopted = scopes.apply(self.admin, source.pk, other.pk, evidence.pk, [])
        transition(self.admin, adopted.pk, 'validated')
        transition(self.admin, adopted.pk, 'active')
        with self.assertNumQueries(len(reads)):
            self.assertCountEqual(managed_cases(self.pm), [self.project.pk, other.pk])
        scopes.transition(self.admin, source.pk, 'revoked')
        self.check_access(False)


class DecisionEvidenceTests(TestCase):
    def setUp(self):
        self.actor, self.case = setup_case()
        self.decision = add_evidence(self.actor, self.case.pk, 'policy_decision', 'Timezone', 'synthetic:test')
        self.support = add_evidence(self.actor, self.case.pk, 'document', 'Supporting memo', 'synthetic:test')
        self.component = 'D04.iana_timezone'
        self.envelope = envelope(self.case, self.component, 'UTC', self.decision)
        self.envelope['evidence_refs'] = [f'evidence:{self.support.pk}']

    def test_generic_and_typed_paths_refuse_wrong_category_case_and_authority(self):
        other, foreign = setup_case(username='foreign')
        wrong_case = add_evidence(other, foreign.pk, 'policy_decision', 'Other workspace', 'synthetic:test')
        Grant.objects.create(user=other, case=self.case, action='evidence.add')
        unauthorized = add_evidence(other, self.case.pk, 'policy_decision', 'No authority', 'synthetic:test')
        self.client.force_login(self.actor)
        url = f'/api/v1/setup/{self.case.pk}/policy-configurations'
        for evidence in (self.support, wrong_case, unauthorized):
            with self.subTest(evidence=evidence.pk):
                value = dict(self.envelope, human_decision_ref=f'evidence:{evidence.pk}')
                with self.assertRaises(ValidationError):
                    validate_envelope(self.case, value)
                with self.assertRaises(ValidationError):
                    draft_clock_policy(self.actor, self.case.pk, self.component, 'UTC', evidence.pk, timezone.now())
                response = self.client.post(url, {'envelope': value, 'case_revision': rev(self.case)},
                                            content_type='application/json')
                self.assertEqual(response.status_code, 422, response.content)
        self.assertFalse(Configuration.objects.filter(case=self.case).exists())

    def test_support_is_distinct_and_authority_is_rechecked_at_activation(self):
        draft = save_draft(self.actor, self.case.pk, self.envelope)
        transition(self.actor, draft.pk, 'validated')
        reviewer = get_user_model().objects.create_user('reviewer')
        Grant.objects.create(user=reviewer, case=self.case, action='policy.activate')
        Grant.objects.filter(user=self.actor, case=self.case,
                             action__in=['policy.configure', 'policy.activate']).update(active=False)
        with self.assertRaises(ValidationError):
            transition(reviewer, draft.pk, 'active')
        self.assertEqual(draft.states.latest('pk').state, 'validated')

    def test_reference_must_be_exact_even_when_the_suffix_is_a_valid_id(self):
        self.envelope['human_decision_ref'] = f'evidence:other:{self.decision.pk}'
        with self.assertRaises(ValidationError):
            validate_envelope(self.case, self.envelope)
