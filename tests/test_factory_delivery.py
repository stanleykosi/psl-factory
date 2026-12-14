import json
from pathlib import Path
from django.test import TestCase
from django.utils import timezone
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection,transaction,DatabaseError
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.pmo import delivery
from apps.pmo.models import DeliveryRecord,DeliverySourceVerification
from apps.workflows import factory,factory_delivery
from apps.workflows.models import FactoryWork,HumanTask
from tests.test_delivery import DeliveryFixture
from tests.helpers import rev, worker_test_environment


def setup(configure=True):
    f=DeliveryFixture();f.setup_delivery()
    if configure:
        value=json.loads(Path('fixtures/factory-delivery.json').read_text());value.pop('classification')
        f.configured_limit = value['max_tokens']
        p=draft_operator_policy(f.actor,f.case.pk,'OPS.factory_delivery_execution',value,f.e['policy_decision'].pk,timezone.now())
        transition(f.actor,p.pk,'validated');transition(f.actor,p.pk,'active');f.execution_profile=p
    f.work=factory_delivery.start(f.actor,f.case.pk,'DELIVERY-1',f.d.pk,'Delivery factory example',rev(f.case))
    return f

def release_sources(f):
    f.plan();f.gates(delivery.UPSTREAM_GATES)
    delivery.record_release_request(f.actor,f.case.pk,f.d.pk,'SYNTHETIC-GLPI-1',f.e['requirements'].pk,'Recorded fixture deployment request reference',rev(f.case))
    f.gates(delivery.GLPI_GATES,'SYNTHETIC-GLPI-1')


def return_fixture():
    from apps.pmo.issues import log_issue
    from tests.document_helpers import artifact

    f = setup()
    for kind in delivery.PLANNING:
        f.source(kind, {'requires_ui': False, 'client_signoff_required': False} if kind == 'ui_applicability' else {})
    artifact(f.actor, f.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
             {'rules': [{'role': 'PMO Lead', 'actions': ['return', 'reject']}]}, f.e['policy_decision'])
    issue = log_issue(f.actor, f.case.pk, 'SYNTHETIC-RELEASE-BLOCKER', 'Sample login issue', 'Test defect',
                      f.actor.pk, 'Repair the login retry behavior', f.e['requirements'].pk,
                      'Synthetic issue evidence from the release review', rev(f.case), severity='Medium')
    return f, issue, f.evidence('resolution', 'Synthetic QA observation of the corrected login retry behavior')


class FactoryDeliveryTests(TestCase):
    def read_api(self, url, **params):
        response = self.client.get(url, params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def queue_for(self, f, queue):
        page = self.read_api('/api/v1/work', queue=queue, project=str(f.case.pk), line=f.work.definition)
        self.assertFalse(page['limited'], page['deferred'])
        return {row['id']: row for row in page['items']}

    def delivery_reader(self, f):
        from django.contrib.auth import get_user_model

        reader = get_user_model().objects.create_user(username='synthetic-delivery-reader')
        Grant.objects.bulk_create([Grant(case=f.case, user=reader, action=action)
                                   for action in ('case.read', 'delivery.read', 'factory.read')])
        return reader

    def test_current_pmo_lead_records_direct_approval_with_no_uploaded_proof(self):
        from datetime import timedelta

        from django.contrib.auth import get_user_model
        from apps.identity import intake, staff, teams
        from apps.policy.services import active_component, register_reference
        from tests.helpers import activate

        f = setup()
        for kind in delivery.PLANNING:
            payload = {'requires_ui': False, 'client_signoff_required': False} if kind == 'ui_applicability' else {}
            f.source(kind, payload)
        root = get_user_model().objects.create_superuser('direct-planning-test-root')
        actions = ['case.read']
        intake.provision(root, f.actor, f.case.tenant, {
            'format': 'psl.tenant-access/v3', 'create_cases': True, 'manage_access': True,
            'kinds': ['project'], 'allowed_actions': actions, 'initial_actions': actions,
            'classification': 'synthetic', 'staff_lifecycle': {'invite_minutes': 30, 'allow_invite': True,
                'allow_deactivation': True, 'allow_profile_edit': True, 'allow_roster': True},
        }, timezone.now() + timedelta(hours=1), True, 'Synthetic PMO membership')
        team = teams.create_team(f.actor, f.case.pk, 'pmo-lead', 'Sample PMO team')
        _, token = staff.invite_person(f.actor, f.case.pk, 'direct-planning-test-lead', 'Sample PMO Lead',
            'test-lead@example.invalid', rev(f.case), role='pmo-lead', mode='lead', team_id=team.pk)
        lead = staff.accept(token, 'test-only-planning-password-2026')
        component = 'D05.role_principal_assignments'
        previous = active_component(component, f.case)
        new_role = register_reference(f.actor, f.case.pk, 'role:direct-pmo-lead',
            'schema:psl/role-assignment/v1', {'role': 'PMO Lead', 'user_id': lead.pk}, f.e['policy_decision'].pk)
        refs = [ref for ref in previous.envelope['value'] if ref != 'role:3']
        activate(f.actor, f.case, component, [*refs, new_role.ref], f.e['policy_decision'])
        self.client.force_login(lead)
        url = f'/api/v1/work/{f.work.pk}/planning-exit'
        panel = self.client.get(url)
        self.assertEqual(panel.status_code, 200, panel.content)
        packet = panel.json()
        self.assertTrue(packet['can_approve_directly'], packet)
        submitted = self.client.post(url, {key: packet[key] for key in ('expected_revision', 'case_revision', 'packet')}
                                     | {'verdict': 'approve'}, content_type='application/json')
        self.assertEqual(submitted.status_code, 200, submitted.content)
        decision = DeliveryRecord.objects.get(pk=submitted.json()['record_id'])
        self.assertEqual(decision.actor, lead)
        self.assertTrue(decision.data['direct_pmo_approval'])
        self.assertEqual(delivery.approved_plan(f.d), decision)
        with connection.cursor() as cursor:
            cursor.execute('SELECT psl_progress_plan(%s)', [decision.pk])
            self.assertTrue(cursor.fetchone()[0])

    def test_planning_decision_binds_rendered_case_sources_authority_and_public_evidence(self):
        f=setup()
        for kind in delivery.PLANNING:f.source(kind,{'requires_ui':False,'client_signoff_required':False} if kind=='ui_applicability' else {})
        panel=factory_delivery.projection(f.actor,f.work);old_packet=panel['decision_packet'];old_case=rev(f.case);old_work=f.work.revision
        f.source('technical_design') # New source/verification, same evidence body and unchanged Work revision.
        f.work.refresh_from_db();self.assertEqual(f.work.revision,old_work)
        with self.assertRaisesMessage(ValidationError,'Stale revision; refresh before retrying'):
            factory_delivery.decide(f.actor,f.work.pk,old_work,'approve',f.e['plan'].pk,'Old project version',old_case,old_packet)
        with self.assertRaisesMessage(ValidationError,'STALE_VERSION'):
            factory_delivery.decide(f.actor,f.work.pk,old_work,'approve',f.e['plan'].pk,'Old source packet',rev(f.case),old_packet)
        private=add_evidence(f.actor,f.case.pk,'p14_inputs','SYNTHETIC-PRIVATE-DECISION-EVIDENCE','synthetic:unavailable-choice')
        packet=factory_delivery.projection(f.actor,f.work)['decision_packet']
        with self.assertRaisesMessage(ValidationError,'public delivery decision source'):
            factory_delivery.decide(f.actor,f.work.pk,old_work,'approve',private.pk,'Guessed private evidence ID',rev(f.case),packet)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='planning_decision').exists())
        factory_delivery.decide(f.actor,f.work.pk,old_work,'approve',f.e['plan'].pk,'Exact current public source packet',rev(f.case),packet)
        self.assertEqual(DeliveryRecord.objects.filter(dossier=f.d,kind='planning_decision').count(),1)

    def test_only_configured_decision_verdicts_appear_and_native_return_never_approves(self):
        from tests.document_helpers import artifact
        f=setup()
        for kind in delivery.PLANNING:f.source(kind,{'requires_ui':False,'client_signoff_required':False} if kind=='ui_applicability' else {})
        self.assertEqual(factory_delivery.projection(f.actor,f.work)['allowed_verdicts'],['approve'])
        artifact(f.actor,f.case,'D05.decision_action_matrix','schema:psl/decision-actions/v1',{'rules':[{'role':'PMO Lead','actions':['return','reject']}]},f.e['policy_decision'])
        panel=factory_delivery.projection(f.actor,f.work);self.assertEqual(panel['allowed_verdicts'],['approve','return','reject'])
        factory_delivery.decide(f.actor,f.work.pk,f.work.revision,'return',f.e['plan'].pk,'Source owner must correct the plan',rev(f.case),panel['decision_packet'])
        with self.assertRaises(ValidationError):delivery.approved_plan(f.d)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='release_ready').exists())
        f.source('technical_design')
        with self.assertRaisesMessage(ValidationError, 'Record and verify corrected Planning evidence'):
            delivery.decide_planning(f.actor,f.case.pk,f.d.pk,'approve',f.e['plan'].pk,'Unchanged content',rev(f.case))
        f.source('technical_design', evidence=f.evidence('requirements', 'Synthetic corrected retry design'))
        approval = delivery.decide_planning(f.actor,f.case.pk,f.d.pk,'approve',f.e['plan'].pk,'Corrected current source',rev(f.case))
        self.assertEqual(delivery.approved_plan(f.d), approval)

    def test_returned_release_needs_the_exact_linked_issue_fix_before_fresh_decision(self):
        from apps.pmo.issues import update_issue

        f, state, fix = return_fixture()
        self.client.force_login(f.actor)
        work = f'/api/v1/work/{f.work.pk}'
        api = work + '/planning-exit'
        panel = self.read_api(api)
        self.assertIn('return', panel['verdicts'])
        self.assertIn(state.issue_id, [row['id'] for row in panel['blockers']])
        self.assertIn(f.e['plan'].pk, [row['id'] for row in panel['proofs']])
        data = {key: panel[key] for key in ('expected_revision', 'case_revision', 'packet')}
        response = self.client.post(api, {**data, 'verdict': 'return', 'evidence_id': f.e['plan'].pk,
            'note': 'Review this exact issue fix first', 'issue_id': state.issue_id}, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        returned = delivery.latest(f.d, 'planning_decision')
        self.assertEqual(returned.pk, response.json()['record_id'])
        self.assertEqual(returned.evidence_id, f.e['plan'].pk)
        self.assertEqual(returned.actor, f.actor)
        held = self.read_api(api)
        self.assertEqual(held['latest_decision']['verdict'], 'return')
        self.assertEqual(held['latest_decision']['id'], returned.pk)
        self.assertNotIn('approve', held['verdicts'])
        self.assertEqual(returned.data['blocking_issue'], {'issue': state.issue_id, 'state': state.pk})
        self.assertEqual(self.read_api(work)['status_label'], 'Delivery returned')
        with self.assertRaisesMessage(ValidationError, 'Record the fix for the linked issue'):
            delivery.decide_planning(f.actor, f.case.pk, f.d.pk, 'approve', f.e['plan'].pk, 'Still open', rev(f.case))
        ack = update_issue(f.actor, f.case.pk, state.issue_id, state.pk, 'acknowledge', f.e['requirements'].pk,
                           'Owner confirmed the exact issue', rev(f.case))
        self.assertNotIn('approve', self.read_api(api)['verdicts'])
        resolved = update_issue(f.actor, f.case.pk, state.issue_id, ack.pk, 'resolve', f.e['requirements'].pk,
                                'Owner recorded the exact fix', rev(f.case), fix_id=fix.pk)
        current = self.read_api(api)
        self.assertIn('approve', current['verdicts'])
        self.assertNotEqual(current['packet'], panel['packet'])
        recorded = self.client.post(api, {**{key: current[key] for key in ('expected_revision', 'case_revision', 'packet')},
            'verdict': 'approve', 'evidence_id': f.e['plan'].pk, 'note': 'Reviewed current native fix'},
            content_type='application/json')
        self.assertEqual(recorded.status_code, 200, recorded.content)
        approval = DeliveryRecord.objects.get(pk=recorded.json()['record_id'])
        self.assertEqual(approval.parent_id, returned.pk)
        self.assertEqual(approval.data['issue_remedy'], {'issue': state.issue_id, 'state': resolved.pk, 'fix': fix.pk})
        self.assertEqual(delivery.approved_plan(f.d), approval)

    def test_delivery_reader_never_receives_private_source_bodies_or_agent_history(self):
        from apps.agents.models import AgentRun
        from apps.core.evidence_access import public_agent_runs
        f=setup();private=add_evidence(f.actor,f.case.pk,'p14_inputs','SYNTHETIC-PRIVATE-COST-OPERANDS','synthetic:private-delivery-reference')
        f.source('technical_design',evidence=private)
        factory.run_until_wait(f.work.pk)
        reader = self.delivery_reader(f)
        panel=factory_delivery.projection(reader,f.work)
        self.assertNotIn(private.pk,[e.pk for e in panel['public_sources']]);self.assertFalse(panel['can_decide'])
        self.client.force_login(reader)
        work = f'/api/v1/work/{f.work.pk}'
        detail = self.read_api(work)
        project = self.read_api(f'/api/v1/projects/{f.case.pk}')
        self.assertNotIn('runs', project)
        runs = AgentRun.objects.filter(case=f.case)
        self.assertTrue(runs.exists())
        self.assertFalse(public_agent_runs(runs).exists())
        tracking = self.read_api(detail['tracking_url'])
        self.assertIsNone(tracking['last_activity']['agent_process'])
        self.assertIsNone(tracking['last_activity']['evidence_id'])
        planning = self.read_api(work + '/planning-exit')
        self.assertEqual(planning['verdicts'], [])
        self.assertIsNone(planning['packet'])
        register = self.read_api(work + '/release-register')
        self.assertEqual(register['actions'], [])
        self.assertNotIn(private.pk, [proof['id'] for proof in register['proofs']])
        for payload in (detail, project, tracking, planning, register):
            self.assertNotIn(private.body, json.dumps(payload))
        denied = self.client.post(work + '/release-register', {'action': 'prepare_readiness',
            'expected_revision': register['expected_revision'], 'case_revision': register['case_revision']},
            content_type='application/json')
        self.assertEqual(denied.status_code, 403, denied.content)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d, kind='release_ready').exists())

    def test_changed_gate_requires_reviewed_reassessment_and_fresh_native_request(self):
        from apps.pmo.gates import record_gate,verify_gate
        f=setup();release_sources(f);factory.run_until_wait(f.work.pk);f.work.refresh_from_db()
        self.assertEqual(f.work.status,'verified',f.work.finding);spent=f.work.budget_used;old=factory_delivery.prepared(f.work)
        gate=record_gate(f.actor,f.case.pk,f.candidate.pk,'qa_exit','SYNTHETIC-QA-2',f.e['requirements'].pk,rev(f.case))
        verify_gate(f.actor,f.case.pk,gate.pk,rev(f.case))
        with self.assertRaises(ValidationError):factory_delivery.verify(f.work)
        self.client.force_login(f.actor)
        work = f'/api/v1/work/{f.work.pk}'
        # Lists retain a historical verification with a change note. The current
        # work detail must not present that old evidence as a usable result.
        verified = self.queue_for(f, 'verified')[f.work.pk]
        self.assertIn('Related records changed', verified['status_label'])
        self.assertNotIn(f.work.pk, self.queue_for(f, 'exceptions'))
        detail = self.read_api(work)
        self.assertEqual(detail['status_label'], 'Prior release evidence needs review')
        self.assertIsNone(detail['output_url'])
        self.assertIsNone(detail['verified_at'])
        self.assertFalse(self.read_api(detail['tracking_url'])['facts']['verified'])
        self.assertEqual(self.read_api(work + '/planning-exit')['verdicts'], [])

        # Reassessment is a native manager command, separate from Planning approval.
        reason = 'Review the actual successor source gate'
        revision = detail['revision']
        with self.assertRaises(PermissionDenied):
            factory_delivery.reassess(self.delivery_reader(f), f.work.pk, revision, reason)
        with self.assertRaisesMessage(ValidationError, 'Explain the reviewed reassessment'):
            factory_delivery.reassess(f.actor, f.work.pk, revision, '')
        reopened = factory_delivery.reassess(f.actor, f.work.pk, revision, reason)
        self.assertEqual(reopened.status, 'ready')
        self.assertEqual(reopened.revision, revision + 1)
        with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            factory_delivery.reassess(f.actor, f.work.pk, revision, reason)
        audit = f.case.audit.get(action='factory.reassessment', data__work=f.work.pk)
        self.assertEqual(audit.actor, f.actor)
        self.assertEqual(audit.data['reason'], reason)
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertEqual(f.work.status,'waiting',f.work.finding)
        self.assertEqual(DeliveryRecord.objects.filter(dossier=f.d,kind='release_ready').count(),1)
        delivery.record_release_request(f.actor,f.case.pk,f.d.pk,'SYNTHETIC-GLPI-2',f.e['requirements'].pk,'Actual fixture successor request after upstream change',rev(f.case))
        f.gates(delivery.GLPI_GATES,'SYNTHETIC-GLPI-2');factory.run_until_wait(f.work.pk);f.work.refresh_from_db()
        self.assertEqual(f.work.status,'verified',f.work.finding);self.assertNotEqual(factory_delivery.prepared(f.work).pk,old.pk)
        self.assertTrue(DeliveryRecord.objects.filter(pk=old.pk).exists());self.assertGreater(f.work.budget_used,spent);self.assertEqual(f.work.budget_limit,f.configured_limit)
        self.assertEqual(FactoryWork.objects.filter(case=f.case).count(),1)
        verified = self.queue_for(f, 'verified')[f.work.pk]
        self.assertNotIn('Related records changed', verified['status_label'])
        self.assertEqual(verified['queue_output_url'], work + '/release-register')
        self.assertTrue(self.read_api(detail['tracking_url'])['facts']['verified'])
        self.assertIn(factory_delivery.prepared(f.work).pk, self.read_api(verified['queue_output_url'])['readiness_ids'])

    def test_actual_release_without_prior_readiness_cannot_be_retroactively_prepared(self):
        f=setup();release_sources(f)
        delivery.capture_release(f.actor,f.case.pk,f.d.pk,None,timezone.now(),'SYNTHETIC-OBSERVED-RELEASE',f.e['completion'].pk,'Actual fixture event without readiness',rev(f.case))
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db()
        self.assertEqual(f.work.status,'waiting',f.work.finding);self.assertIn('actual release',f.work.finding.lower())
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='release_ready').exists())

    def test_cancellation_while_planning_retains_attempt_without_preparing_readiness(self):
        f=setup();release_sources(f)
        class Cancel:
            def choose(self,context):
                f.work.refresh_from_db();factory.manage(f.actor,f.work.pk,f.work.revision,'cancel')
                return {'activity':context['eligible'][0],'citations':context['evidence_ids']}
        factory.run_once(f.work.pk,provider=Cancel());f.work.refresh_from_db()
        self.assertEqual(f.work.status,'cancelled');self.assertEqual(f.work.budget_used,100)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='release_ready').exists())

    def test_agent_waits_for_native_gates_then_prepares_and_verifies_readiness(self):
        self.assertEqual(connection.vendor,'postgresql');f=setup();w=f.work
        factory.run_until_wait(w.pk);w.refresh_from_db()
        self.assertEqual(w.status,'waiting',w.finding);self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='release_ready').exists())
        spent=w.budget_used
        self.client.force_login(f.actor)
        api = f'/api/v1/work/{w.pk}/release-register'
        held = self.client.get(api).json()
        self.assertEqual(held['readiness_ids'], [])
        self.assertTrue(any(item['status'] != 'current' for phase in held['phases'] for item in phase['checks']))
        release_sources(f)
        opened = self.client.get(api)
        self.assertEqual(opened.status_code, 200, opened.content)
        self.assertIsNone(opened.json()['release'])
        self.assertEqual(len(opened.json()['phases']), 4)
        self.assertTrue(opened.json()['current_scope'])
        self.assertTrue(all(phase['checks'] for phase in opened.json()['phases']))
        versions = {key: opened.json()[key] for key in ('expected_revision', 'case_revision')}
        prepared = self.client.post(api, {'action': 'prepare_readiness', **versions}, content_type='application/json')
        self.assertEqual(prepared.status_code, 200, prepared.content)
        self.assertEqual(self.client.post(api, {'action': 'prepare_readiness', **versions}, content_type='application/json').status_code, 409)
        factory.run_until_wait(w.pk);w.refresh_from_db()
        self.assertEqual(w.status,'verified',w.finding);self.assertGreater(w.budget_used,spent);self.assertEqual(w.budget_limit,f.configured_limit)
        ready=factory_delivery.prepared(w);self.assertIsNotNone(ready)
        self.assertEqual(ready.snapshot,delivery.readiness_inputs(f.d))
        current = self.client.get(api).json()
        self.assertIn(ready.pk, current['readiness_ids'])
        self.assertIsNone(current['release'])
        proof=factory_delivery.verify(w);self.assertFalse(proof['deployment_authorized']);self.assertFalse(proof['financial_release_granted']);self.assertFalse(proof['external_authenticity_verified'])
        self.assertEqual(DeliveryRecord.objects.filter(dossier=f.d,kind='release_ready').count(),1)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='release_outcome').exists())
        self.assertFalse(HumanTask.objects.filter(case=f.case,kind='factory_review').exists())
        observed = self.client.post(api, {'action': 'observe_release', 'expected_revision': w.revision,
            'case_revision': rev(f.case), 'readiness_id': ready.pk, 'released_at': timezone.now().isoformat(),
            'reference': 'Synthetic actual release', 'evidence_id': f.e['requirements'].pk, 'note': 'Observed sample event',
            'environment': 'synthetic acceptance', 'private_log_id': None}, content_type='application/json')
        self.assertEqual(observed.status_code, 200, observed.content)
        self.assertEqual(delivery.valid_release(f.d).pk, observed.json()['record_id'])
        self.assertEqual(self.client.get(api).json()['release']['reference'], 'Synthetic actual release')

    def test_native_planning_decision_is_available_in_primary_ui_without_finance(self):
        f=setup();w=f.work
        for kind in delivery.PLANNING:f.source(kind,{'requires_ui':False,'client_signoff_required':False} if kind=='ui_applicability' else {})
        Grant.objects.filter(case=f.case,user=f.actor,action='finance.read').update(active=False)
        factory.run_until_wait(w.pk);w.refresh_from_db();self.assertTrue(factory_delivery.projection(f.actor,w)['can_decide'])
        self.client.force_login(f.actor)
        decision = self.queue_for(f, 'decisions')[w.pk]
        self.assertEqual(decision['action_kind'], 'decide')
        detail = self.read_api(decision['api_url'])
        self.assertEqual(detail['next_step'], 'Review this exact Planning exit')
        api = f'/api/v1/work/{w.pk}/planning-exit'
        panels = {item['key']: item['url'] for item in detail['panels']}
        self.assertEqual(panels['planning-exit'], api)
        self.assertNotIn('approve', detail['available_control'])
        self.assertNotIn('approve', self.read_api(panels['release-register'])['actions'])
        panel = self.read_api(api)
        self.assertIn('approve', panel['verdicts'])
        self.assertIn(f.e['plan'].pk, [proof['id'] for proof in panel['proofs']])
        data = {'expected_revision': panel['expected_revision'], 'case_revision': panel['case_revision'],
                'packet': panel['packet'], 'verdict': 'approve', 'evidence_id': f.e['plan'].pk,
                'note': 'Synthetic PMO Lead exact Planning exit'}
        result = self.client.post(api, data, content_type='application/json')
        self.assertEqual(result.status_code, 200, result.content)
        approval = delivery.approved_plan(f.d)
        self.assertEqual(approval.pk, result.json()['record_id'])
        self.assertEqual(approval.evidence_id, f.e['plan'].pk)
        self.assertEqual(approval.actor, f.actor)
        self.assertEqual(DeliveryRecord.objects.filter(dossier=f.d,kind='planning_decision').count(),1)
        self.assertEqual(self.client.post(api, data, content_type='application/json').status_code, 409)
        self.assertEqual(DeliveryRecord.objects.filter(dossier=f.d,kind='planning_decision').count(),1)
        factory.run_until_wait(w.pk);w.refresh_from_db();self.assertEqual(w.status,'waiting',w.finding)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='kickoff').exists())
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='release_ready').exists())
        self.assertNotIn(w.pk, self.queue_for(f, 'decisions'))
        choices = self.read_api(f'/api/v1/projects/{f.case.pk}/intake-sources', line=w.definition, field='dossier_id')
        candidates = {item['id']: item['label'] for item in choices['items']}
        self.assertIn(f.candidate.reference, candidates[f.d.pk])
        settings = self.read_api(f'/api/v1/setup/{f.case.pk}/execution-settings')
        line = next(item for item in settings['items'] if item['line'] == w.definition)
        self.assertEqual(line['title'], 'Delivery gates and release evidence')
        self.assertEqual(line['component'], f.execution_profile.component)
        profiles = self.read_api(f'/api/v1/setup/{f.case.pk}/policy-configurations', component=line['component'])
        self.assertIn(f.execution_profile.pk, [p['id'] for p in profiles['items'] if p['state'] == 'active'])

    def test_capture_before_policy_and_missing_approver_do_not_invent_decisions(self):
        f=setup(configure=False);factory.run_until_wait(f.work.pk);f.work.refresh_from_db()
        self.assertEqual(f.work.status,'configuration_needed');self.assertEqual(f.work.budget_used,0)
        value=json.loads(Path('fixtures/factory-delivery.json').read_text());value.pop('classification')
        p=draft_operator_policy(f.actor,f.case.pk,'OPS.factory_delivery_execution',value,f.e['policy_decision'].pk,timezone.now())
        transition(f.actor,p.pk,'validated');transition(f.actor,p.pk,'active')
        factory.manage(f.actor,f.work.pk,f.work.revision,'resume')
        for kind in delivery.PLANNING:f.source(kind,{'requires_ui':False,'client_signoff_required':False} if kind=='ui_applicability' else {})
        Grant.objects.filter(case=f.case,user=f.actor,action='delivery.planning_decide').update(active=False)
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db()
        self.assertEqual(f.work.status,'owner_needed',f.work.finding)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='planning_decision').exists())
        self.client.force_login(f.actor)
        api = f'/api/v1/work/{f.work.pk}'
        self.assertEqual(self.client.get(api).json()['state'], 'owner_needed')
        self.assertNotIn('approve', self.client.get(api + '/planning-exit').json()['verdicts'])
        self.assertEqual(FactoryWork.objects.filter(case=f.case).count(),1)

    def test_idempotent_intake_forged_source_and_false_completion_guards(self):
        f=setup();w=f.work
        same=factory_delivery.start(f.actor,f.case.pk,'OTHER-FORM',f.d.pk,'Same delivery intent',rev(f.case))
        self.assertEqual(same.pk,w.pk)
        with self.assertRaises(ValidationError):factory_delivery.start(f.actor,f.case.pk,'DELIVERY-1',f.d.pk,'Changed original-key payload',rev(f.case))
        forged=add_evidence(f.actor,f.case.pk,factory_delivery.KIND,w.source_head.body,'synthetic:forged-delivery')
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=w.pk).update(source_head=forged)
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=w.pk).update(status='verified')

    def test_agent_cannot_approve_or_authenticate_unverified_source_evidence(self):
        f=setup();f.source('technical_design',verify=False)
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db()
        self.assertEqual(f.work.status,'waiting',f.work.finding);self.assertFalse(DeliverySourceVerification.objects.filter(source__dossier=f.d).exists())
        class Malicious:
            def choose(self,context):return {'activity':'approval.observe','citations':context['evidence_ids']}
        source=f.source('registration',verify=False)
        factory.run_once(f.work.pk,provider=Malicious());f.work.refresh_from_db()
        self.assertEqual(f.work.status,'blocked');self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='planning_decision').exists())

    def test_revoked_intake_producer_retains_operator_readback_without_execution_authority(self):
        f=setup();Grant.objects.filter(case=f.case,user=f.actor,action='factory.start').update(active=False)
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertEqual(f.work.status,'blocked')
        self.client.force_login(f.actor)
        work = f'/api/v1/work/{f.work.pk}'
        detail = self.read_api(work)
        self.assertEqual(detail['state'], 'action_needed')
        self.assertEqual(detail['status_label'], 'Project instruction needs review')
        tracking = self.read_api(detail['tracking_url'])
        intake = next(row for row in tracking['stations'] if row['key'] == 'intake')
        self.assertEqual(intake['status'], 'recorded')
        self.assertEqual(intake['owner'], f.actor.get_full_name() or f.actor.get_username())
        panel = self.read_api(work + '/planning-exit')
        self.assertIn({'name': 'intake', 'status': 'held'}, panel['checklist'])
        self.assertEqual(panel['verdicts'], [])
        self.assertIsNone(panel['packet'])
        with self.assertRaises(PermissionDenied):
            factory_delivery.subject(f.work, f.actor)
        self.assertFalse(factory_delivery.projection(f.actor,f.work)['can_decide'])


from django.test import TransactionTestCase

class FactoryDeliveryConcurrencyTests(TransactionTestCase):
    def test_real_process_interruption_after_native_preparation_rolls_back_then_recovers_once(self):
        import sys,subprocess
        from datetime import timedelta
        f=setup();release_sources(f);env=worker_test_environment(connection)
        result=subprocess.run([sys.executable,'-m','tests.factory_worker_scenario',str(f.work.pk),'interrupt_after_action'],env=env,capture_output=True,timeout=60)
        self.assertEqual(result.returncode,38,result.stderr.decode())
        f.work.refresh_from_db();spent=f.work.budget_used;self.assertGreaterEqual(spent,200)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='release_ready').exists())
        self.assertTrue(f.work.activities.filter(attempts__phase='started').exists())
        FactoryWork.objects.filter(pk=f.work.pk).update(lease_until=timezone.now()-timedelta(seconds=1))
        resumed=subprocess.run([sys.executable,'-m','tests.factory_worker_scenario',str(f.work.pk),'resume'],env=env,capture_output=True,timeout=60)
        self.assertEqual(resumed.returncode,0,resumed.stderr.decode())
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertEqual(f.work.status,'verified',f.work.finding)
        self.assertEqual(DeliveryRecord.objects.filter(dossier=f.d,kind='release_ready').count(),1)
        self.assertGreater(f.work.budget_used,spent);self.assertEqual(f.work.budget_limit,f.configured_limit)

    def test_racing_forms_retain_one_candidate_intake_and_allowance(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import close_old_connections
        from django.contrib.auth import get_user_model
        from apps.core.models import Evidence
        f=setup();barrier=Barrier(2)
        def enter(n):
            close_old_connections()
            try:
                actor=get_user_model().objects.get(pk=f.actor.pk);barrier.wait(timeout=10)
                return factory_delivery.start(actor,f.case.pk,'FORM-'+str(n),f.d.pk,'Same native delivery intent').pk
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:ids=list(pool.map(enter,[1,2]))
        self.assertEqual(ids,[f.work.pk]*2);self.assertEqual(Evidence.objects.filter(case=f.case,kind=factory_delivery.KIND).count(),1)

    def test_planning_decision_and_cancellation_share_current_work_lock(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import close_old_connections
        f=setup()
        for kind in delivery.PLANNING:f.source(kind,{'requires_ui':False,'client_signoff_required':False} if kind=='ui_applicability' else {})
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();expected=f.work.revision;case_expected=rev(f.case);packet=factory_delivery.projection(f.actor,f.work)['decision_packet'];barrier=Barrier(2)
        def act(kind):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                if kind=='cancel':factory.manage(f.actor,f.work.pk,expected,'cancel')
                else:factory_delivery.decide(f.actor,f.work.pk,expected,'approve',f.e['plan'].pk,'Synthetic concurrent native Planning decision',case_expected,packet)
                return kind
            except ValidationError:return 'stale'
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(act,['cancel','approve']))
        self.assertEqual(results.count('stale'),1,results);f.work.refresh_from_db()
        self.assertEqual(DeliveryRecord.objects.filter(dossier=f.d,kind='planning_decision').count(),0 if f.work.cancel_requested else 1)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='release_ready').exists())
