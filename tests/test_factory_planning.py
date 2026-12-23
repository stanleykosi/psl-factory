from tests import current_factory_checks as factory_api
import json,copy
from pathlib import Path
from django.test import TestCase
from django.db import connection,transaction,DatabaseError
from django.core.exceptions import ValidationError,PermissionDenied
from django.utils import timezone
from apps.identity.models import Grant
from apps.core.models import Evidence,Audit
from apps.core.evidence_access import public_evidence,public_timeline
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.pmo import planning
from apps.pmo.models import DeliverySource,DeliveryDossier,ApprovalRequest,ApprovalRouteJob,ApprovalRouteReceipt
from apps.workflows import factory,factory_planning
from apps.workflows.models import FactoryWork,FactoryActivity,FactoryAttempt,HumanTask
from tests.planning_helpers import fixture,observe,evidence,supplied_observation
from tests.helpers import rev

def setup(configured=True,department_configured=True):
    f=fixture(configured=department_configured,username='factory-planning-human')
    value=json.loads(Path('fixtures/factory-planning.json').read_text());value.pop('classification')
    f['profile_values']=value
    if configured:
        p=draft_operator_policy(f['a'],f['c'].pk,'OPS.factory_planning_execution',value,f['e']['policy_decision'].pk,timezone.now())
        transition(f['a'],p.pk,'validated');transition(f['a'],p.pk,'active');f['profile']=p
    f['work']=factory_planning.start(f['a'],f['c'].pk,'PLAN-1',f['packet'].pk,'Planning factory example',rev(f['c']))
    return f

class FactoryPlanningTests(TestCase):
    def test_saved_planning_work_starts_background_and_waits_for_sources(self):
        f = setup()
        work = f['work']
        self.client.force_login(f['a'])
        url = f'/api/v1/work/{work.pk}'
        page = self.client.get(url).json()
        self.assertEqual(page['state'], 'ready')
        self.assertIsNone(page['progress'])
        accepted = self.client.post(url + '/background', {'expected_revision': page['revision'], 'enabled': True},
                                    content_type='application/json')
        self.assertEqual(accepted.status_code, 202, accepted.content)
        factory.run_until_wait(work.pk)
        held = self.client.get(url).json()
        self.assertEqual(held['state'], 'waiting')
        self.assertIn('department', held['blocker'].lower())
        self.assertEqual(ApprovalRequest.objects.filter(case=f['c']).count(), 2)

    def test_missing_department_policy_retains_requests_and_holds_only_delivery(self):
        f=setup(department_configured=False);w=f['work']
        successor=planning.capture(f['a'],f['c'].pk,f['payload'],f['packet'].pk)
        factory.run_until_wait(w.pk);w.refresh_from_db()
        self.assertEqual(w.status,'owner_needed',w.finding);self.assertEqual(w.source_head_id,successor.pk)
        self.assertEqual(ApprovalRequest.objects.filter(case=f['c']).count(),4)
        self.assertFalse(ApprovalRouteJob.objects.filter(request__case=f['c']).exists())
        pair=planning.open_requests(f['a'],f['c'].pk,successor.pk)
        self.assertEqual(len(pair['requests']),2)
        used=w.budget_used;factory.run_until_wait(w.pk);w.refresh_from_db();self.assertEqual(w.budget_used,used)
        self.assertFalse(HumanTask.objects.filter(case=f['c']).exists())
        self.client.force_login(f['a'])
        from apps.policy.approval_validators import ROUTES

        row = factory_api.row(f['a'], w)
        self.assertTrue(row['department_requests'])
        self.assertTrue(all(item['status'] == 'configuration_required' for item in row['department_requests']))
        self.assertNotIn('None:', row['blocker'])
        settings = f"setup/{f['c'].pk}/policy-configurations"
        self.assertEqual(factory_api.read(self, settings, query={'component': ROUTES})['items'], [])
        Grant.objects.filter(case=f['c'], user=f['a'], action='policy.read').update(active=False)
        factory_api.read(self, f'work/{w.pk}')
        factory_api.read(self, settings, query={'component': ROUTES}, status=403)

    def test_exact_department_panel_records_only_native_owner_observation(self):
        f=setup();w=f['work'];factory.run_until_wait(w.pk)
        receipt,proof=supplied_observation(f,'scope');other,wrong=supplied_observation(f,'estimates')
        self.client.force_login(f['owners']['scope'])
        w.refresh_from_db();revision=w.revision
        with self.assertRaises(PermissionDenied):factory_planning.observe_department(f['owners']['scope'],w.pk,revision,receipt.request_id,receipt.pk,wrong.pk)
        api = f'/api/v1/work/{w.pk}/planning-owner-requests'
        options = self.client.get(api)
        self.assertEqual(options.status_code, 200, options.content)
        self.assertEqual([(row['receipt_id'], row['role']) for row in options.json()['requests']],
                         [(receipt.pk, 'Product Owner')])
        data = {'expected_revision': revision, 'request_id': receipt.request_id, 'receipt_id': receipt.pk, 'evidence_id': proof.pk}
        self.assertEqual(self.client.post(api, data | {'evidence_id': wrong.pk}, content_type='application/json').status_code, 403)
        response = self.client.post(api, data, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        observation=receipt.observations.get();self.assertEqual(observation.actor_id,f['owners']['scope'].pk)
        self.assertEqual(observation.evidence_id,proof.pk);self.assertFalse(HumanTask.objects.filter(case=f['c']).exists())
        with self.assertRaises(ValidationError):factory_planning.observe_department(f['owners']['scope'],w.pk,revision,receipt.request_id,receipt.pk,proof.pk)
        self.assertEqual(self.client.get(api).json()['requests'], [])
        self.assertFalse(other.observations.exists());self.assertFalse(DeliverySource.objects.filter(dossier__case=f['c']).exists())

    def test_connected_owner_wait_then_current_readiness_and_delivery_handoff(self):
        self.assertEqual(connection.vendor,'postgresql');f=setup();w=f['work']
        Grant.objects.filter(case=f['c'],user=f['a'],action='finance.read').update(active=False)
        factory.run_until_wait(w.pk);w.refresh_from_db()
        self.assertEqual(w.status,'waiting',w.finding);self.assertIn('department',w.finding)
        used=w.budget_used;factory.run_until_wait(w.pk);w.refresh_from_db();self.assertEqual(w.budget_used,used)
        self.assertFalse(HumanTask.objects.filter(case=f['c']).exists())
        self.client.force_login(f['a'])
        planning_api = f"/api/v1/projects/{f['c'].pk}/planning"
        self.assertIsNone(self.client.get(planning_api).json()['readiness'])
        owner_api = f'/api/v1/work/{w.pk}/planning-owner-requests'
        receipts = []
        for name in ('scope', 'estimates'):
            receipt, proof = supplied_observation(f, name)
            receipts.append(receipt.pk)
            self.client.force_login(f['owners'][name])
            panel = self.client.get(owner_api).json()
            [item] = panel['requests']
            self.assertEqual(item['receipt_id'], receipt.pk)
            self.assertEqual(self.client.post(owner_api, {'expected_revision': panel['expected_revision'],
                'request_id': receipt.request_id, 'receipt_id': receipt.pk, 'evidence_id': proof.pk},
                content_type='application/json').status_code, 201)
        self.assertEqual(len(set(receipts)), 2)
        factory.run_until_wait(w.pk);w.refresh_from_db()
        self.assertEqual(w.status,'verified',w.finding)
        self.assertEqual(DeliveryDossier.objects.filter(case=f['c']).count(),1)
        self.assertEqual(DeliverySource.objects.filter(dossier__case=f['c']).count(),1)
        result=FactoryAttempt.objects.get(activity__work=w,activity__kind='ACT13',phase='observed').result
        self.assertFalse(result['native_verified']);self.assertEqual(result['verification_scope'],'current_planning_artifact_and_internal_handoff')
        self.assertEqual(set(result['owner_observations']),{'scope','estimates'})
        self.assertFalse(w.invoice_id);self.assertFalse(w.preparation_id)
        self.assertEqual(ApprovalRequest.objects.filter(case=f['c']).count(),2)
        self.assertEqual(ApprovalRouteReceipt.objects.filter(job__request__case=f['c']).count(),2)
        self.assertTrue(all(not r.payload['approval_granted'] for r in ApprovalRouteReceipt.objects.filter(job__request__case=f['c'])))
        self.client.force_login(f['a'])
        ready = self.client.get(planning_api).json()['readiness']
        self.assertEqual(ready['source_ids'], list(DeliverySource.objects.filter(dossier__case=f['c']).values_list('pk', flat=True)))

    def test_successor_packet_keeps_business_identity_and_spent_allowance(self):
        f=setup();w=f['work'];factory.run_until_wait(w.pk);w.refresh_from_db();spent=w.budget_used
        successor=planning.capture(f['a'],f['c'].pk,f['payload'],f['packet'].pk)
        same=factory_planning.start(f['a'],f['c'].pk,'NEW-FORM',successor.pk,'Revised planning',rev(f['c']))
        self.assertEqual(same.pk,w.pk)
        factory.run_until_wait(w.pk);w.refresh_from_db()
        self.assertEqual(w.source_head_id,successor.pk);self.assertEqual(w.budget_limit, f['profile_values']['max_tokens']);self.assertGreater(w.budget_used,spent)
        self.assertEqual(w.request['packet'],f['packet'].pk);self.assertEqual(w.status,'waiting',w.finding)
        self.assertEqual(ApprovalRequest.objects.filter(case=f['c']).count(),4)
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=w.pk).update(source_head=f['packet'])

    def test_missing_profile_holds_execution_not_capture(self):
        f=setup(False);factory.run_until_wait(f['work'].pk);f['work'].refresh_from_db()
        self.assertEqual(f['work'].status,'configuration_needed');self.assertEqual(f['work'].budget_used,0)
        self.client.force_login(f['a'])
        held = self.client.get(f'/api/v1/work/{f["work"].pk}').json()
        self.assertEqual(held['state'], 'setup_needed')
        self.assertIsNone(held['output_url'])
        self.assertEqual(f['work'].source_head_id, f['packet'].pk)

    def test_restricted_source_and_invented_reviewer_rejected(self):
        f=setup(False)
        for values in [dict(f['profile_values'],required_evidence_kinds=['planning_packet']),dict(f['profile_values'],review_role='PM')]:
            with self.assertRaises(ValidationError):
                with transaction.atomic():
                    p=draft_operator_policy(f['a'],f['c'].pk,'OPS.factory_planning_execution',values,f['e']['policy_decision'].pk,timezone.now());transition(f['a'],p.pk,'validated')

    def test_forged_packet_and_premature_verified_status_rejected(self):
        f=setup();w=f['work']
        forged=evidence(f,'planning_packet',f['packet'].body)
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=w.pk).update(source_head=forged)
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=w.pk).update(status='verified')
        with self.assertRaises(ValidationError):factory_planning.start(f['a'],f['c'].pk,'FORGED',forged.pk,'forged',rev(f['c']))

    def test_private_projection_is_not_generic_evidence_or_timeline(self):
        f=setup();factory.run_until_wait(f['work'].pk)
        self.assertFalse(public_evidence(Evidence.objects.filter(case=f['c'])).filter(kind__startswith='planning_').exists())
        self.assertFalse(public_timeline(f['c']).filter(action__startswith='factory.').exists())
        from apps.agents import specialists
        from apps.agents.models import AgentRun
        runs = AgentRun.objects.filter(case=f['c'], provider='synthetic_factory_v1').select_related('evidence')
        self.assertTrue(runs.exists())
        for run in runs:
            self.assertNotIn(run.evidence.kind, planning.KINDS.values())
            self.assertEqual(set(run.result), {'activity', 'citations', 'assignment'})
            self.assertEqual(run.result['assignment'], specialists.assignment(run.process_id, run.result['activity']))
        self.client.force_login(f['a'])
        self.assertTrue(factory_api.row(f['a'], f['work'])['department_requests'])
        Grant.objects.filter(case=f['c'],user=f['a'],action='planning.read').update(active=False)
        factory_api.read(self, f"work/{f['work'].pk}", status=404)

    def test_history_does_not_disclose_another_department_through_investigation(self):
        f=setup();observe(f);factory.run_until_wait(f['work'].pk)
        run=FactoryAttempt.objects.get(activity__work=f['work'],activity__kind='ACT04',phase='observed')
        self.assertIn('readiness_inputs',run.result['investigation']) # The durable native fact is retained.
        self.client.force_login(f['owners']['scope'])
        path = f"work/{f['work'].pk}/history"
        history = factory_api.read(self, path)
        self.assertNotIn('readiness_inputs', json.dumps(history))
        self.assertNotIn('owner_observations', json.dumps(history))
        report = planning.report(f['owners']['scope'], f['c'].pk)
        self.assertIn('Some department sources are outside your current access.', report['finding'])
        Grant.objects.filter(case=f['c'],user=f['a'],action='planning.coordinate').update(active=False)
        history = factory_api.read(self, path)
        self.assertNotIn(f['packet'].body, str(history))
        report = planning.report(f['owners']['scope'], f['c'].pk)
        self.assertEqual(report['status'], 'dependent_readiness_held')
        self.assertNotIn('readiness_inputs', report)

    def test_malicious_activity_cannot_record_owner_acceptance(self):
        f=setup()
        class Malicious:
            def choose(self,context):return {'activity':'approval.observe','citations':context['evidence_ids'][:1]}
        factory.run_once(f['work'].pk,provider=Malicious());f['work'].refresh_from_db()
        self.assertEqual(f['work'].status,'blocked');self.assertFalse(DeliverySource.objects.filter(dossier__case=f['c']).exists())

    def test_planning_ui_and_profile_are_available_without_finance_grant(self):
        f=setup();Grant.objects.filter(case=f['c'],user=f['a'],action='finance.read').update(active=False)
        self.client.force_login(f['a'])
        self.assertIn('planning/v1', [item['key'] for item in factory_api.read(self, 'lines')['items']])
        choices = factory_api.sources(self, f['c'], 'planning/v1', 'packet_id')
        self.assertEqual([item['id'] for item in choices], [f['packet'].pk])
        self.assertNotIn('Case object (', choices[0]['label'])
        self.assertEqual(factory.profile(f['work'])[0].pk, f['profile'].pk)

    def test_department_owner_sees_own_wait_in_primary_queue(self):
        f=setup();factory.run_until_wait(f['work'].pk)
        owner=f['owners']['scope'];self.client.force_login(owner)
        self.assertIn(f['work'].pk, [item['id'] for item in factory_api.queue(self, 'needs_me')])
        self.assertIn('record your own observation', factory_api.row(owner, f['work'])['next_action'])
        observe(f)
        self.assertFalse(factory_api.row(owner, f['work'])['department_wait'])
        # The queue is keyed to the work revision. Let the worker consume the department observations.
        factory.run_until_wait(f['work'].pk)
        self.assertNotIn(f['work'].pk, [item['id'] for item in factory_api.queue(self, 'decisions')])

    def test_routing_deadline_is_checked_again_after_validating_intent(self):
        from unittest.mock import patch
        from apps.pmo import approval_routing
        f = setup()
        factory.run_once(f['work'].pk)
        factory.run_once(f['work'].pk)
        pk, token = approval_routing.claim(case_id=f['c'].pk)
        job = ApprovalRouteJob.objects.get(pk=pk)
        original = approval_routing.intent
        with patch.object(timezone, 'now', return_value=timezone.now()) as clock:
            def delayed(*args):
                value = original(*args)
                clock.return_value = job.lease_until
                return value
            with patch.object(approval_routing, 'intent', delayed), self.assertRaisesMessage(ValidationError, 'Expired'):
                approval_routing.deliver_local(pk, token)
        self.assertFalse(ApprovalRouteReceipt.objects.filter(job=job).exists())

    def test_expired_pre_delivery_lease_reconciles_absence_then_reuses_original_key(self):
        from datetime import timedelta
        from apps.pmo import approval_routing
        from apps.workflows import factory_progress

        f = setup()
        work = f['work']
        background = factory_progress.set_progress(f['a'], work.pk, work.revision, True)
        factory.run_once(work.pk)
        factory.run_once(work.pk)
        work.refresh_from_db()
        job = ApprovalRouteJob.objects.filter(request__case=f['c']).first()
        key = job.operation_key
        pk, fence = approval_routing.claim(job_id=job.pk)
        ApprovalRouteJob.objects.filter(pk=pk).update(lease_until=timezone.now() - timedelta(seconds=1))
        factory_progress.run_once(work_id=work.pk)
        background.refresh_from_db()
        self.assertEqual(background.status, 'held')
        self.assertTrue(factory_planning.operator_projection(f['a'], work)['can_reconcile'])
        factory_planning.reconcile(f['a'], work.pk, work.revision)
        job.refresh_from_db()
        self.assertEqual(job.status, 'pending')
        self.assertTrue(Audit.objects.filter(case=f['c'], action='approval.route_absence_reconciled',
                                             data__job=pk, data__operation_key=key).exists())
        with self.assertRaises(ValidationError):
            approval_routing.deliver_local(pk, fence)
        self.assertFalse(ApprovalRouteReceipt.objects.filter(job=job).exists())
        background.refresh_from_db()
        self.assertEqual(background.status, 'waiting')
        self.assertTrue(approval_routing.run_once(job_id=pk))
        self.assertEqual(ApprovalRouteReceipt.objects.get(job=job).operation_key, key)

    def test_reviewed_replacement_routes_and_cannot_reuse_a_superseded_binding(self):
        from datetime import timedelta
        from django.contrib.auth import get_user_model
        from apps.policy.factory_recovery_validators import COMPONENT, METHOD
        from apps.pmo import approval_routing
        from apps.workflows import factory_execution
        from tests.helpers import grant_fixture_actions

        f = setup()
        actor, case, work = f['a'], f['c'], f['work']
        replacement = get_user_model().objects.create_user('replacement-planner')
        grant_fixture_actions(case, replacement)
        now = timezone.now()
        proof = f['e']['policy_decision']
        rule = dict(definition=work.definition, method=METHOD, principal_id=replacement.pk,
                    reviewer_id=actor.pk, review_role='PM', independent_of_worker=True,
                    valid_from=now.isoformat(), valid_until=(now + timedelta(hours=1)).isoformat())
        config = draft_operator_policy(actor, case.pk, COMPONENT, {'rules': [rule]}, proof.pk, now)
        transition(actor, config.pk, 'validated')
        transition(actor, config.pk, 'active')
        binding = factory_execution.bind(actor, work.pk, work.revision, proof.pk, 'Reviewed replacement')
        factory.run_once(work.pk)
        factory.run_once(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.actor_id, actor.pk)
        jobs = list(ApprovalRouteJob.objects.filter(request__case=case).order_by('pk'))
        self.assertEqual(len(jobs), 2, work.finding)
        first, other = jobs
        self.assertEqual(first.actor_id, replacement.pk)
        self.assertEqual(first.intent['factory_execution']['binding'], binding.pk)
        approval_routing.run_once(job_id=first.pk)
        self.assertTrue(ApprovalRouteReceipt.objects.filter(job=first).exists())
        newer = factory_execution.bind(actor, work.pk, work.revision, proof.pk, 'Renew the reviewed appointment')
        approval_routing.run_once(job_id=other.pk)
        other.refresh_from_db()
        self.assertEqual(other.status, 'held')
        self.assertFalse(ApprovalRouteReceipt.objects.filter(job=other).exists())
        approval_routing.operate(replacement, case.pk, other.pk, 'replace_intent', 'Use the renewed binding')
        successor = ApprovalRouteJob.objects.get(request=other.request, status='pending')
        self.assertEqual(successor.intent['factory_execution']['binding'], newer.pk)
        approval_routing.run_once(job_id=successor.pk)
        self.assertTrue(ApprovalRouteReceipt.objects.filter(job=successor).exists())

    def test_lost_internal_route_response_reconciles_same_receipt_without_approval(self):
        f=setup();w=f['work']
        from adapters.approvals import InternalApprovalRoutingAdapter
        from apps.pmo import approval_routing
        from apps.workflows import factory_progress

        class Lost(InternalApprovalRoutingAdapter):
            def deliver(self,pk,fence):
                super().deliver(pk,fence);raise TimeoutError('Synthetic response lost after internal receipt')

        class DelayedLookup(InternalApprovalRoutingAdapter):
            def lookup(self, job):
                return None

            def deliver(self, pk, fence):
                raise AssertionError('An uncertain original may only be looked up')

        background = factory_progress.set_progress(f['a'], w.pk, w.revision, True)
        # Investigation, reservation, selected delivery loses its response.
        factory.run_once(w.pk);factory.run_once(w.pk);factory.run_once(w.pk,adapter=Lost())
        job=ApprovalRouteJob.objects.filter(request__case=f['c'],status='unknown').get()
        self.assertEqual(ApprovalRouteReceipt.objects.filter(job=job).count(),1)
        self.assertEqual(factory_progress.run_once(), background.pk)
        background.refresh_from_db()
        self.assertEqual(background.status, 'held')
        self.assertTrue(approval_routing.run_once(DelayedLookup(), job_id=job.pk))
        job.refresh_from_db()
        self.assertEqual(job.status, 'unknown')
        factory.run_until_wait(w.pk);job.refresh_from_db();w.refresh_from_db()
        self.assertEqual(job.status,'confirmed');self.assertEqual(w.status,'waiting',w.finding)
        self.assertEqual(ApprovalRouteReceipt.objects.filter(job=job).count(),1)
        self.assertFalse(DeliverySource.objects.filter(dossier__case=f['c']).exists())

    def test_changed_execution_profile_holds_native_request_before_delivery(self):
        f=setup();w=f['work'];factory.run_once(w.pk);factory.run_once(w.pk)
        job=ApprovalRouteJob.objects.filter(request__case=f['c']).first()
        values=dict(f['profile_values'],max_tokens=30000)
        p=draft_operator_policy(f['a'],f['c'].pk,'OPS.factory_planning_execution',values,f['e']['policy_decision'].pk,timezone.now())
        transition(f['a'],p.pk,'validated');transition(f['a'],p.pk,'active')
        from apps.pmo import approval_routing
        approval_routing.run_once(case_id=f['c'].pk,job_id=job.pk);job.refresh_from_db()
        self.assertEqual(job.status,'held');self.assertFalse(ApprovalRouteReceipt.objects.filter(job=job).exists())
        w.refresh_from_db();spent=w.budget_used
        factory.adopt_profile(f['a'],w.pk,w.revision,p.pk,'Synthetic reviewed execution profile successor')
        w.refresh_from_db();self.assertEqual(w.budget_used,spent);self.assertEqual(w.budget_limit, f['profile_values']['max_tokens'])

    def test_cancelled_factory_cannot_dispatch_reserved_department_requests(self):
        f=setup();w=f['work'];factory.run_once(w.pk);factory.run_once(w.pk);w.refresh_from_db()
        factory.manage(f['a'],w.pk,w.revision,'cancel')
        w.refresh_from_db()
        self.assertEqual(w.status, 'waiting_effect')
        from apps.pmo import approval_routing
        for job in ApprovalRouteJob.objects.filter(request__case=f['c']):
            approval_routing.run_once(case_id=f['c'].pk,job_id=job.pk);job.refresh_from_db();self.assertEqual(job.status,'held')
        self.assertFalse(ApprovalRouteReceipt.objects.filter(job__request__case=f['c']).exists())

    def test_readiness_is_reprepared_after_criteria_successor_without_losing_history(self):
        f=setup();observe(f)
        old=planning.prepare(f['a'],f['c'].pk,f['packet'].pk)
        from tests.planning_helpers import criteria
        criteria(f,dict(f['rules'],alignment_max_age_seconds=f['rules']['alignment_max_age_seconds']+1))
        factory.run_until_wait(f['work'].pk);f['work'].refresh_from_db()
        self.assertEqual(f['work'].status,'verified',f['work'].finding)
        self.assertTrue(Evidence.objects.filter(pk=old.pk).exists())
        self.assertNotEqual(planning.latest(f['c'],'ready').pk,old.pk)

    def test_verified_handoff_detects_changed_sources_and_requires_reviewed_reassessment(self):
        f=setup();observe(f);w=f['work'];factory.run_until_wait(w.pk);w.refresh_from_db()
        self.assertEqual(w.status,'verified',w.finding);spent=w.budget_used
        case_work = FactoryWork.objects.filter(case=f['c'])
        original_ids = set(case_work.values_list('pk', flat=True))
        self.assertEqual(case_work.get(definition=factory_planning.DEFINITION).pk, w.pk)
        with self.assertRaises(ValidationError):factory_planning.reassess(f['a'],w.pk,w.revision,'No changes')
        successor=planning.capture(f['a'],f['c'].pk,f['payload'],f['packet'].pk)
        self.client.force_login(f['a'])
        factory_api.changed_after_verification(self, w)
        row = factory_api.row(f['a'], w)
        self.assertEqual(row['state'], 'Prior handoff needs recheck')
        self.assertTrue(row['readiness_changed'])
        self.assertTrue(row['can_reassess'])
        factory_planning.reassess(f['a'],w.pk,w.revision,'Review exact successor planning packet')
        factory.run_until_wait(w.pk);w.refresh_from_db()
        self.assertEqual(w.source_head_id,successor.pk);self.assertEqual(w.status,'waiting',w.finding)
        self.assertGreater(w.budget_used,spent);self.assertEqual(w.budget_limit, f['profile_values']['max_tokens'])
        for purpose,meeting in f['meetings'].items():planning.align(f['a'],f['c'].pk,successor.pk,purpose,meeting.pk)
        f['pair']=planning.open_requests(f['a'],f['c'].pk,successor.pk);observe(f)
        factory.run_until_wait(w.pk);w.refresh_from_db();self.assertEqual(w.status,'verified',w.finding)
        self.assertEqual(DeliverySource.objects.filter(dossier__case=f['c']).count(),2)
        self.assertIn(w.pk, [item['id'] for item in factory_api.queue(self, 'verified')])
        self.assertEqual(case_work.get(definition=factory_planning.DEFINITION).pk, w.pk)
        # Each packet has its own native delivery candidate and its own Release gate.
        dossier_ids = list(DeliveryDossier.objects.filter(case=f['c']).values_list('pk', flat=True))
        self.assertEqual(len(dossier_ids), 2)
        release = case_work.filter(definition='delivery-release/v1')
        self.assertCountEqual(release.values_list('request__dossier', flat=True), dossier_ids)
        self.assertTrue(original_ids <= set(case_work.values_list('pk', flat=True)))
        self.assertEqual(case_work.count(), 1 + len(dossier_ids))

from django.test import TransactionTestCase

class FactoryPlanningConcurrencyTests(TransactionTestCase):
    def test_two_connections_share_intake_and_one_claim(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import close_old_connections
        from django.contrib.auth import get_user_model
        f=setup();barrier=Barrier(2)
        def intake(n):
            close_old_connections()
            try:
                actor=get_user_model().objects.get(pk=f['a'].pk);barrier.wait(timeout=10)
                return factory_planning.start(actor,f['c'].pk,'FORM-'+str(n),f['packet'].pk,'Same planning engagement',None).pk
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:ids=list(pool.map(intake,[1,2]))
        self.assertEqual(ids,[f['work'].pk]*2)
        barrier=Barrier(2)
        def claim(n):
            close_old_connections()
            try:barrier.wait(timeout=10);return factory.claim(f['work'].pk)
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:claims=list(pool.map(claim,[1,2]))
        self.assertEqual(sum(value is not None for value in claims),1)
