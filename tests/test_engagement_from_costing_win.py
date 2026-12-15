"""A project won on the Costing line's Bid outcome station (a direct outcome, no submission) can start Engagement (Route A)."""
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.core.factory_api import intake
from apps.core.services import add_evidence
from apps.pmo import engagement, rfp
from apps.pmo.models import RFPDisposition
from apps.workflows import factory_engagement as workflow
from apps.workflows.models import FactoryWork

from . import test_rfp as upstream
from .helpers import rev, setup_case

BASE = '/api/v1'


def direct(a, c, e, result='won'):
    """What the Costing line's station records: an outcome on the bid itself, then its disposition."""
    kwargs = dict(evidence_id=e['rfp_outcome'].pk) if result == 'won' else dict(evidence_id=None)
    outcome = rfp.outcome(a, c.pk, None, result, timezone.now(), 'Client', kwargs['evidence_id'], 'Client decision on the bid', rev(c), outside=True)
    lessons = None
    if result == 'lost':
        from apps.core.services import add_evidence
        lessons = add_evidence(a, c.pk, 'rfp_lessons', 'Reason the bid was lost', 'synthetic:lost').pk
    return rfp.dispose(a, c.pk, outcome.pk, lessons, rev(c))


class EngagementFromCostingWinTests(TestCase):
    def setUp(self):
        self.a, self.c, self.e, self.t, _ = upstream.fixture('AMG-RFP-2026-015')
        self.client.force_login(self.a)

    def start(self, case=None, **intake_body):
        case = case or self.c
        body = {'line': 'engagement/v1', 'case_id': str(case.pk), 'case_revision': rev(case), 'idempotency_key': 'ENG-DIRECT-1',
                'background': False, 'intake': intake_body}
        return self.client.post(f'{BASE}/work', body, content_type='application/json')

    def test_a_win_recorded_on_the_station_starts_engagement_with_the_bids_reference_and_no_typed_reference(self):
        disposition = direct(self.a, self.c, self.e)
        self.assertIsNone(disposition.outcome.submission_id)
        options = self.client.get(f'{BASE}/projects/{self.c.pk}/engagement-intake').json()
        self.assertEqual(options['won_dispositions'], [disposition.pk])
        self.assertEqual([(b['id'], b['reference'], b['evidence_id']) for b in options['won_bids']],
                         [(disposition.pk, 'AMG-RFP-2026-015', self.e['rfp_outcome'].pk)])
        self.assertEqual(options['won_bids'][0]['decided_on'], timezone.localdate().isoformat())
        # Route A with no decision picked and no reference typed: the one win and the bid's reference are used.
        response = self.start(route='A', evidence_id=self.e['rfp_outcome'].pk)
        self.assertEqual(response.status_code, 200, response.content)
        work = FactoryWork.objects.get(pk=response.json()['work_id'])
        capture = engagement.latest(self.c, 'capture')
        self.assertEqual((capture.data['route'], capture.data['reference'], capture.data['rfp_disposition']), ('A', 'AMG-RFP-2026-015', disposition.pk))
        self.assertEqual(work.request['reference'], 'AMG-RFP-2026-015')
        # The work reaches its first station: it reads the project and keeps planning inputs unknown.
        from apps.workflows import factory
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(workflow.native(work, self.a)['route'], 'A')
        self.assertNotEqual(work.status, 'failed')

    def test_a_typed_reference_is_ignored_and_a_chosen_decision_is_accepted(self):
        disposition = direct(self.a, self.c, self.e)
        body = {'line': 'engagement/v1', 'case_id': str(self.c.pk), 'case_revision': rev(self.c), 'idempotency_key': 'ENG-DIRECT-2',
                'background': False, 'reference': 'something-else',
                'intake': {'route': 'A', 'evidence_id': self.e['rfp_outcome'].pk, 'rfp_disposition': disposition.pk}}
        response = self.client.post(f'{BASE}/work', body, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(engagement.latest(self.c, 'capture').data['reference'], 'AMG-RFP-2026-015')

    def test_the_rfp_submission_win_still_starts_engagement(self):
        response = upstream.response(self.a, self.c, self.e)
        upstream.approve(self.a, self.c, self.e, response)
        submission = upstream.submit(self.a, self.c, self.e, self.t, response)
        outcome = rfp.outcome(self.a, self.c.pk, submission.pk, 'won', timezone.now(), 'Client', self.e['rfp_outcome'].pk, 'Won', rev(self.c))
        disposition = rfp.dispose(self.a, self.c.pk, outcome.pk, None, rev(self.c))
        reply = self.start(route='A', evidence_id=self.e['rfp_outcome'].pk)
        self.assertEqual(reply.status_code, 200, reply.content)
        self.assertEqual(engagement.latest(self.c, 'capture').data['rfp_disposition'], disposition.pk)
        self.assertEqual(self.client.get(f'{BASE}/projects/{self.c.pk}/engagement-intake').json()['won_bids'][0]['id'], disposition.pk)

    def test_a_lost_or_undecided_bid_is_refused_with_a_plain_reason(self):
        reply = self.start(route='A', evidence_id=self.e['rfp_outcome'].pk)
        self.assertEqual((reply.status_code, reply.json()['message']), (422, 'This project has no won bid yet.'))
        direct(self.a, self.c, self.e, 'lost')
        self.assertEqual(self.client.get(f'{BASE}/projects/{self.c.pk}/engagement-intake').json()['won_bids'], [])
        reply = self.start(route='A', evidence_id=self.e['rfp_outcome'].pk)
        self.assertEqual((reply.status_code, reply.json()['message']), (422, 'This project has no won bid yet.'))
        self.assertFalse(engagement.Record.objects.filter(case=self.c).exists())

    def test_another_projects_win_is_refused(self):
        other_a, other_c, other_e, _, _ = upstream.fixture('OTHER-RFP-1', context=setup_case(username='other-human'))
        other = direct(other_a, other_c, other_e)
        reply = self.start(route='A', evidence_id=self.e['rfp_outcome'].pk, rfp_disposition=other.pk)
        self.assertEqual(reply.status_code, 422, reply.content)
        self.assertIn('no won bid', reply.json()['message'])
        with self.assertRaises(ValidationError):
            engagement.capture(self.a, self.c.pk, 'A', self.e['rfp_outcome'].pk, 'AMG-RFP-2026-015', 'forged', other.pk)
        self.assertFalse(RFPDisposition.objects.filter(rfp__case=self.c).exists())

    def test_derived_reference_is_the_bids_and_without_a_bid_the_projects_own(self):
        from apps.core.models import Case
        self.assertEqual(engagement.derived_reference(self.c), 'AMG-RFP-2026-015')
        plain = Case(title='Atlas Meridian Global Ltd (AMG)', tenant='t', kind='project')
        self.assertEqual(engagement.derived_reference(plain), 'Atlas-Meridian-Global-Ltd-AMG')


class EngagementEndToEndFromCostingWinTests(TestCase):
    """The line runs end to end for a project won directly on the Costing line: start as Start work does, every station of
    the worker, each human decision by its role, the verified output and the Planning handoff."""

    def test_start_work_to_verified_output_and_planning_handoff(self):
        import json
        from pathlib import Path
        from apps.core.services import add_evidence
        from apps.policy.engagement_validators import ASSIGN, REGISTER
        from apps.workflows import factory
        from apps.workflows.models import FactoryActivity
        from .test_engagement_intake import activate

        a, c, e, _, _ = upstream.fixture('AMG-RFP-2026-015')
        self.client.force_login(a)
        policy = e['policy_decision']
        run = json.loads(Path('fixtures/factory-engagement.json').read_text())
        run.pop('classification')
        activate(a, c, 'OPS.factory_engagement_execution', run, policy)
        direct(a, c, e)
        # Start work: Route A with nothing typed.
        started = self.client.post(f'{BASE}/work', {'line': 'engagement/v1', 'case_id': str(c.pk), 'case_revision': rev(c),
            'idempotency_key': 'E2E-1', 'background': False, 'intake': {'route': 'A', 'evidence_id': e['rfp_outcome'].pk}},
            content_type='application/json')
        self.assertEqual(started.status_code, 200, started.content)
        work = FactoryWork.objects.get(pk=started.json()['work_id'])
        detail = f'{BASE}/work/{work.pk}/engagement'
        stations = []

        def run_worker(label):
            factory.run_until_wait(work.pk)
            work.refresh_from_db()
            done = list(FactoryActivity.objects.filter(work=work).order_by('pk').values_list('kind', 'status'))
            stations.append((label, work.status, done))

        # Stations before the first human decision: read the project, investigate, keep planning inputs unknown.
        values = json.loads(Path('fixtures/engagement-intake.json').read_text())
        activate(a, c, ASSIGN, values['assignment'], policy)
        activate(a, c, REGISTER, values['registration'], policy)
        run_worker('intake, investigation and planning packet')
        self.assertNotIn(work.status, ('failed', 'cancelled'))

        def decide(action, **fields):
            work.refresh_from_db()
            reply = self.client.post(detail, {'action': action, 'expected_revision': work.revision, 'case_revision': rev(c), **fields},
                                     content_type='application/json')
            self.assertEqual(reply.status_code, 201, reply.content)
            return reply.json()['record_id']

        panel = self.client.get(detail).json()
        self.assertEqual(panel['capture']['route'], 'A')
        self.assertEqual(panel['capture']['reference'], 'AMG-RFP-2026-015')
        # The bid's sole current PM is already appointed. The handoff must
        # preserve that decision without asking the lead to repeat it.
        self.assertTrue(panel['assignment_automatic'])
        self.assertNotIn('assign', panel['actions'])
        self.assertEqual(panel['managers'], [])
        appointed = engagement.current_assignment(c)
        assignment = appointed.pk
        self.assertEqual((panel['assignment_id'], appointed.data['pm_id']), (assignment, a.pk))
        self.assertEqual(appointed.evidence_id, e['rfp_outcome'].pk)
        plan = add_evidence(a, c.pk, 'plan', 'Plan supplied by its owner', 'synthetic:plan')
        capture = self.client.get(detail).json()['capture']['id']
        details = decide('details', capture_id=capture, reference='AMG-RFP-2026-015', plan_id=plan.pk, evidence_id=e['rfp_outcome'].pk,
                         key='e2e-details', checked=True, planned_start=None, contact_id=None)
        registration = decide('register', role='PMO Lead', value='AMG-RFP-2026-015', plan_id=plan.pk, evidence_id=e['rfp_outcome'].pk,
                              key='e2e-register', details_id=details)
        run_worker('registration, verification and the Planning handoff')
        verified = self.client.get(detail).json()
        self.assertEqual((verified['assignment_id'], verified['registration_id']), (assignment, registration))
        self.assertIsNotNone(verified['planning_receipt_id'])
        self.assertIsNotNone(verified['planning_work_id'])
        self.assertEqual(workflow.verified_output(work)['registration'], registration)
        child = FactoryWork.objects.get(pk=verified['planning_work_id'])
        self.assertEqual((child.definition, child.case_id), ('planning/v1', c.pk))
        for label, status, done in stations:
            print('STATION', label, '->', status, done)


class EngagementLiveShapedTests(TestCase):
    """The live set-up: a real (non-synthetic) project, the PM named in D05 and working through the PM role, the PMO Lead
    confirming the PM through the lead role, the two Setup rules as PSL's design engineer decided (PMO Lead confirms the PM,
    the PM registers; no synthetic allowance), and no stored grants for the PMO Lead."""

    def run_live(self, second_pm):
        import json
        from datetime import timedelta
        from django.contrib.auth import get_user_model
        from apps.core.models import Case
        from apps.identity import teams
        from apps.identity.actions import ACTIONS
        from apps.identity.models import Grant
        from apps.identity.pm_projects import PM_PROJECT_ACTIONS
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.policy.services import transition
        from apps.workflows import factory
        from .test_lines_by_role import organisation, place
        from .test_pm_projects import name_roles

        a, c, e, _, _ = upstream.fixture('AMG-RFP-2026-015')
        direct(a, c, e)
        root, admin, home = organisation('test-tenant')
        team = teams.create_team(admin, home.pk, 'pmo-lead', 'Project management')
        users = get_user_model().objects
        pm, lead = users.create_user('chealsea-live'), users.create_user('kosisochukwu-live')
        # The PM holds the project's stored grants (as on live); the PMO Lead holds none and works through the role.
        Grant.objects.bulk_create([Grant(case=c, user=pm, action=x) for x in ACTIONS if x in PM_PROJECT_ACTIONS])
        Grant.objects.get_or_create(case=c, user=lead, action='case.read')
        place(admin, home, pm, 'pmo-lead', 'member', team)
        place(admin, home, lead, 'pmo-lead', 'lead', team)
        Case.objects.filter(pk__in=[c.pk, home.pk]).update(synthetic=False)
        c.refresh_from_db()
        rows = [{'role': 'PM', 'user_id': pm.pk}, {'role': 'PMO Lead', 'user_id': lead.pk}]
        if second_pm:
            other = users.create_user('second-pm-live')
            Grant.objects.bulk_create([Grant(case=c, user=other, action=x) for x in ACTIONS if x in PM_PROJECT_ACTIONS])
            rows.append({'role': 'PM', 'user_id': other.pk})
        name_roles(a, c, rows)
        proof = add_evidence(a, c.pk, 'policy_decision', 'Design engineer decision 8 Dec 2026 (PSL to confirm)', 'psl:decision')

        def activate_rule(component, value):
            row = draft_operator_policy(a, c.pk, component, value, proof.pk, timezone.now() - timedelta(seconds=1))
            transition(a, row.pk, 'validated')
            transition(a, row.pk, 'active')

        activate_rule('OPS.factory_engagement_execution', {
            'definition': 'engagement/v1', 'max_steps': 40, 'max_tokens': 20000, 'tokens_per_call': 100, 'max_children': 100,
            'max_depth': 1, 'lease_seconds': 120, 'max_age_seconds': 86400, 'required_evidence_kinds': ['agent_private_engagement_intake'],
            'information_resolver_id': None, 'executor_id': None, 'review_role': None, 'provider': 'governed_factory_v1', 'enabled': True})
        activate_rule('OPS.factory_coordinator', {'mode': 'internal_permitted_step_v1', 'contract_id': None, 'planner_id': pm.pk,
                                                   'data_scope': 'eligible_actions_and_opaque_citations_v1', 'max_output_chars': 2048})
        activate_rule('D11.engagement_assignment', {'assignment_roles': ['PMO Lead'], 'allow_synthetic': False})
        activate_rule('D11.project_identifiers', {
            'registration_roles': ['PM'], 'namespace': 'psl:project-id', 'format': 'ascii_token', 'max_length': 120,
            'case_sensitive': False, 'allow_synthetic': False, 'required_details': {'planned_start': True, 'client_contact': True}})

        pm_client, lead_client = self.client_class(), self.client_class()
        pm_client.force_login(pm)
        lead_client.force_login(lead)
        stations = []

        def worker(label, work):
            factory.run_until_wait(work.pk)
            work.refresh_from_db()
            stations.append((label, work.status))

        # 1. Start work as the PM: Route A with nothing typed.
        started = pm_client.post(f'{BASE}/work', {'line': 'engagement/v1', 'case_id': str(c.pk), 'case_revision': rev(c),
            'idempotency_key': 'LIVE-1', 'background': False, 'intake': {'route': 'A', 'evidence_id': e['rfp_outcome'].pk}},
            content_type='application/json')
        self.assertEqual(started.status_code, 200, started.content)
        work = FactoryWork.objects.get(pk=started.json()['work_id'])
        detail = f'{BASE}/work/{work.pk}/engagement'
        worker('start, intake, investigation, planning packet', work)

        def decide(client, action, **fields):
            work.refresh_from_db()
            reply = client.post(detail, {'action': action, 'expected_revision': work.revision, 'case_revision': rev(c), **fields},
                                content_type='application/json')
            self.assertEqual(reply.status_code, 201, reply.content)
            return reply.json()['record_id']

        panel = pm_client.get(detail).json()
        self.assertEqual(panel['registration_needs'], {'planned_start': True, 'brief': True, 'client_contact': True})
        if second_pm:
            # Two PMs are named: nothing is chosen for them. The PMO Lead sees one step, "assign the PM"; the PM does not.
            self.assertIsNone(panel['assignment_id'])
            self.assertNotIn('assign', panel['actions'])
            lead_panel = lead_client.get(detail).json()
            self.assertEqual((lead_panel['actions'], lead_panel['assignment_roles']), (['assign'], ['PMO Lead']))
            self.assertIn(pm.pk, [m['id'] for m in lead_panel['managers']])
            assignment = decide(lead_client, 'assign', pm_id=pm.pk, role='PMO Lead', evidence_id=e['rfp_outcome'].pk, key='live-assign')
            worker('the PMO Lead assigned the PM', work)
        else:
            # One PM is named: the factory recorded that appointment itself. There is no PMO Lead step.
            self.assertIsNotNone(panel['assignment_id'])
            assignment = panel['assignment_id']
            self.assertEqual(engagement.latest(c, 'assignment').data['automatic'], True)
            stations.append(('the PM appointment was recorded automatically', work.status))
        # The PM records the contact (proof: the award letter), then registers with the details in one command.
        contact = pm_client.post(f'{BASE}/clients/{c.pk}/contacts', {'purpose': 'project', 'customer': '', 'client_name': 'Atlas Meridian Global Ltd',
            'name': 'A. Client', 'email': 'client@example.test', 'role': 'Sponsor', 'evidence_id': e['rfp_outcome'].pk,
            'expected_revision': rev(c)}, content_type='application/json')
        self.assertIn(contact.status_code, (200, 201), contact.content)
        panel = pm_client.get(detail).json()
        self.assertEqual((panel['actions'], panel['registration_roles']), (['details', 'register'], ['PM']))
        self.assertIsNotNone(panel['project_contact_id'])
        source = panel['request_source_id']
        registration = decide(pm_client, 'register', role='PM', value='AMG-RFP-2026-015', plan_id=source, evidence_id=e['rfp_outcome'].pk,
                              key='live-register', details_id=None,
                              details={'capture_id': panel['capture']['id'], 'reference': 'AMG-RFP-2026-015', 'plan_id': source,
                                       'evidence_id': e['rfp_outcome'].pk, 'checked': True, 'planned_start': '2027-01-11',
                                       'contact_id': panel['project_contact_id'], 'brief': 'Atlas Meridian engagement from the won bid'})
        worker('registration, verification, Planning handoff', work)
        self.assertEqual(work.status, 'verified')
        final = pm_client.get(detail).json()
        self.assertEqual((final['assignment_id'], final['registration_id']), (assignment, registration))
        self.assertEqual(workflow.verified_output(work)['registration'], registration)
        child = FactoryWork.objects.get(pk=final['planning_work_id'])
        self.assertEqual((child.definition, child.case_id), ('planning/v1', c.pk))
        return stations

    def test_one_named_pm_is_assigned_automatically_then_the_pm_registers_in_one_form(self):
        stations = self.run_live(False)
        self.assertEqual([row[0] for row in stations][:1], ['start, intake, investigation, planning packet'])
        self.assertEqual(stations[-1][1], 'verified')

    def test_two_named_pms_leave_the_choice_to_the_pmo_lead_then_the_same_path(self):
        stations = self.run_live(True)
        self.assertEqual([row[1] for row in stations], ['waiting', 'waiting', 'verified'])
        self.assertEqual(stations[-1][1], 'verified')

    def test_a_missing_engagement_rule_is_refused_in_business_words(self):
        from apps.core.factory_api.http import validation_parts
        from apps.policy.services import PolicyHold, resolve
        from apps.policy.engagement_validators import ASSIGN
        a, c, e, _, _ = upstream.fixture('AMG-RFP-2026-016')
        try:
            engagement.authority(a, c, ASSIGN, 'PMO Lead', 'assignment')
        except PolicyHold as hold:
            status, code, message = validation_parts(hold)
        self.assertEqual((status, code), (422, 'setup_required'))
        self.assertEqual(message, 'Setup is missing who confirms the project manager for a new engagement. Ask the PMO Lead to set it in Setup.')


class CompanyWideEngagementRulesTests(TestCase):
    """8 Dec 2026 (D-236): who confirms the PM and who registers is one company-wide rule, copied into projects."""

    def organisation(self):
        from apps.core.models import Case
        from apps.policy import organisation_rules
        from .test_lines_by_role import organisation
        root, admin, home = organisation('company-rules')
        Case.objects.filter(pk=home.pk).update(synthetic=False)
        home.refresh_from_db()
        # The organisation access above is synthetic; an operational organisation is one with a rule set that is not.
        organisation_rules.register(admin, home, admin)
        return root, admin, home

    def test_the_two_rules_are_put_in_force_once_and_reach_projects_that_lack_them(self):
        from apps.core.models import Case
        from apps.identity import intake
        from apps.policy import engagement_roles
        from apps.policy.engagement_validators import ASSIGN, REGISTER
        from apps.policy.services import active_component, reference_values, resolve
        _, admin, home = self.organisation()
        self.assertEqual(engagement_roles.plan('company-rules'), [(ASSIGN, 'set'), (REGISTER, 'set')])
        self.assertEqual(engagement_roles.put_in_force('company-rules'), [ASSIGN, REGISTER])
        self.assertEqual(engagement_roles.put_in_force('company-rules'), [])
        old = intake.create_case(admin, 'company-rules', 'OLD-PROJECT', 'Project made before the rules', 'project')
        Case.objects.filter(pk=old.pk).update(synthetic=False)
        old.refresh_from_db()
        self.assertEqual(resolve(ASSIGN, old).status, 'MISSING')
        # An engagement starting on that project gives it the company-wide rules.
        self.assertEqual(sorted(engagement_roles.ensure(old)), [ASSIGN, REGISTER])
        old.refresh_from_db()
        self.assertEqual(reference_values(active_component(ASSIGN, old))[0]['assignment_roles'], ['PMO Lead'])
        register = reference_values(active_component(REGISTER, old))[0]
        self.assertEqual(register['registration_roles'], ['PM'])
        self.assertEqual(register['required_details'], {'planned_start': True, 'client_contact': True})
        self.assertFalse(register['allow_synthetic'])
        # Running it again changes nothing, and a project's own rule is never replaced.
        self.assertEqual(engagement_roles.ensure(old), [])

    def test_a_project_with_no_organisation_keeps_the_plain_setup_refusal(self):
        from apps.policy import engagement_roles
        a, c, e, _, _ = upstream.fixture('AMG-RFP-2026-017')
        self.assertEqual(engagement_roles.ensure(c), [])
