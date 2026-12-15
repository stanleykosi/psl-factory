"""Actual migrated issue coordination, privacy and durable recovery tests."""
from tests import current_factory_checks as factory_api
import json
from pathlib import Path
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import DatabaseError,transaction
from django.test import TestCase
from django.utils import timezone
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.policy.services import transition
from apps.policy.operator_drafts import draft_operator_policy
from apps.pmo.issues import log_issue,update_issue
from apps.workflows import factory,factory_issues as domain
from apps.workflows.models import FactoryWork,FactoryAttempt,HumanTask
from tests.helpers import setup_case,project_evidence,rev

class FactoryIssueTests(TestCase):
    def setUp(self):
        self.a,self.c=setup_case();self.e=project_evidence(self.a,self.c)
        self.state=log_issue(self.a,self.c.pk,'ISS-FACTORY','Investigate source issue','Delivery',self.a.pk,'Find cause',self.e['requirements'].pk,'Owner intake',rev(self.c))
        value=json.loads(Path('fixtures/factory-issues.json').read_text());value.pop('classification')
        cfg=draft_operator_policy(self.a,self.c.pk,'OPS.factory_issue_execution',value,self.e['policy_decision'].pk,timezone.now())
        transition(self.a,cfg.pk,'validated');transition(self.a,cfg.pk,'active');self.config=cfg
        self.work=domain.start(self.a,self.c.pk,'ISS-WORK',self.state.issue_id,rev(self.c))
    def advance(self):factory.run_until_wait(self.work.pk);self.work.refresh_from_db()
    def respond(self):
        self.work.refresh_from_db();t=domain.tasks(self.work).get(status='open')
        issue,_=domain.source(self.work,self.a)
        operation='progress' if issue.current.acknowledged_at else 'acknowledge'
        return domain.respond(self.a,self.work.pk,self.work.revision,rev(self.c),t.pk,t.revision,operation,self.e['requirements'].pk,'I will investigate cause','Gather source-owner evidence')

    def test_issue_console_uses_readable_records_and_current_operation_permissions(self):
        self.client.force_login(self.a)
        url = f'projects/{self.c.pk}/issues/{self.state.issue_id}'
        detail = factory_api.read(self, url)
        self.assertIsNone(detail['acknowledgement']['at'])
        self.assertNotIn('external_lifecycle_changed', detail)
        self.assertEqual(domain.report(self.work, self.a)['references']['references'], [])
        self.assertFalse(detail['team']['can_resolve'])
        self.assertTrue(domain.projection(self.a, self.work)['can_respond'])
        Grant.objects.filter(case=self.c,user=self.a,action__in=['issue.manage','issue.work','issue.reference.observe',
            'issue.reference.configure','issue.close_log','agent.issues']).update(active=False)
        detail = factory_api.read(self, url)
        self.assertEqual(detail['issue']['title'], self.state.title)
        self.assertFalse(domain.projection(self.a, self.work)['can_respond'])
        factory_api.send(self, url, {
            'action': 'update', 'operation': 'acknowledge', 'state_id': self.state.pk,
            'case_revision': rev(self.c), 'evidence_id': self.e['requirements'].pk,
            'note': 'Revoked owner attempt', 'next_action': 'Gather evidence',
            'owner_id': None, 'severity': None, 'fix_id': None, 'root_cause_id': None,
        }, status=403)
        factory_api.send(self, f'projects/{self.c.pk}/issues', {
            'case_revision': rev(self.c), 'title': 'Revoked intake', 'kind': 'Delivery',
            'owner_id': self.a.pk, 'next_action': 'Check evidence', 'evidence_id': self.e['requirements'].pk,
            'note': 'Revoked issue capture', 'severity': None, 'external_links': [],
        }, status=403)

    def test_api_issue_register_capture_and_exact_owner_acknowledgement(self):
        self.client.force_login(self.a)
        url = f'/api/v1/projects/{self.c.pk}/issues'
        submitted = self.client.post(url, {'case_revision': rev(self.c),
            'title': 'Synthetic issue for a known owner', 'kind': 'Delivery', 'owner_id': self.a.pk,
            'next_action': 'Check the original evidence.', 'evidence_id': self.e['requirements'].pk,
            'note': 'Synthetic issue intake.', 'severity': None, 'external_links': []},
            content_type='application/json')
        self.assertEqual(submitted.status_code, 201, submitted.content)
        saved = submitted.json()
        issue = f"{url}/{saved['issue_id']}"
        values = {'case_revision': saved['case_revision'], 'action': 'update', 'state_id': saved['state_id'],
                  'operation': 'acknowledge', 'evidence_id': self.e['requirements'].pk,
                  'note': 'The named owner acknowledges.', 'next_action': 'Gather the original evidence.',
                  'owner_id': None, 'severity': None, 'fix_id': None, 'root_cause_id': None}
        updated = self.client.post(issue, values, content_type='application/json')
        self.assertEqual(updated.status_code, 201, updated.content)
        self.assertNotEqual(updated.json()['state_id'], saved['state_id'])
        detail = self.client.get(issue)
        self.assertEqual(detail.status_code, 200, detail.content)
        self.assertIsNotNone(detail.json()['acknowledgement']['at'])
        self.assertIsNotNone(detail.json()['issue']['opened_at'])
        self.assertEqual(detail.json()['issue']['status'], 'Open')
        replay = self.client.post(issue, values, content_type='application/json')
        self.assertNotEqual(replay.status_code, 201)

    def test_issue_milestone_link_is_scoped_and_can_be_cleared(self):
        from apps.pmo.services import complete_milestone
        from tests.helpers import signed

        self.client.force_login(self.a)
        root = f'/api/v1/projects/{self.c.pk}/issues/{self.state.issue_id}'
        path = root + '/blocked-milestone'
        proof = signed(self.a, self.c)['completion']
        milestone = complete_milestone(self.a, self.c.pk, 'Actual test milestone', proof.pk, rev(self.c))
        options = self.client.get(path)
        self.assertEqual(options.status_code, 200, options.content)
        self.assertEqual([row['id'] for row in options.json()['choices']], [milestone.pk])
        body = {'case_revision': rev(self.c), 'state_id': self.state.pk, 'milestone_id': milestone.pk,
                'evidence_id': self.e['requirements'].pk, 'reason': 'This issue affects the recorded milestone.'}
        result = self.client.post(path, body, content_type='application/json')
        self.assertEqual(result.status_code, 201, result.content)
        self.assertEqual(self.client.get(root).json()['blocked_milestone']['id'], milestone.pk)
        changed = self.client.post(path, {**body, 'case_revision': rev(self.c), 'milestone_id': None},
                                   content_type='application/json')
        self.assertEqual(changed.status_code, 201, changed.content)
        self.assertIsNone(self.client.get(root).json()['blocked_milestone'])
    def test_scoped_investigation_owned_followup_verified_without_issue_closure(self):
        self.advance();self.assertEqual(self.work.status,'waiting',self.work.finding)
        attempt=FactoryAttempt.objects.get(activity__work=self.work,activity__kind='ACT04',phase='observed')
        self.assertEqual(attempt.result['investigation']['issue_id'],self.state.issue_id)
        self.assertFalse(attempt.result['investigation']['sla_evaluated'])
        self.respond();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        proof=domain.verify(self.work,self.a);self.assertFalse(proof['issue_resolution_verified'])
        self.state.issue.refresh_from_db();self.assertEqual(self.state.issue.current.status,'Open')
        self.assertEqual(HumanTask.objects.get().kind,'issue_followup')
    def test_line_stations_walk_from_the_issue_records(self):
        """6 Dec 2026: the work page's own stations (LINE-pmo-issues) from fresh to verified, and the next step per reader."""
        from .line_station_helpers import walk
        from apps.workflows import factory_views
        current, rows, _, other = walk(self, self.a, self.work)
        self.assertEqual((current, rows), ('investigate', {'investigate': 'current', 'owner': 'todo', 'close': 'todo'}))
        self.assertEqual(other['text'], 'Tola is reading the issue. Nothing is needed from you now.')
        self.advance()
        current, rows, mine, other = walk(self, self.a, self.work)
        self.assertEqual((current, rows['investigate']), ('owner', 'done'))
        self.assertEqual((mine['for_you'], mine['target'], mine['button']), (True, 'issue-followup', 'Go to the issue'))
        self.assertEqual(other['text'], 'Waiting for the issue’s owner to acknowledge the issue and report progress.')
        self.respond();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        # 10 Dec 2026 (live 29): an acknowledgement is not a fix. The issue is still Open, so the line stays with its owner, unfinished
        current, rows, mine, _ = walk(self, self.a, self.work)
        self.assertEqual((current, rows), ('owner', {'investigate': 'done', 'owner': 'current', 'close': 'todo'}))
        self.assertNotEqual(mine['text'], 'Done. Nothing more is needed on this line.')
        row=factory_views.presentation(self.a,self.work)
        self.assertEqual(row['blocker'],'')
        self.assertNotIn('Verify the current investigation',row['next_action'])
    def test_the_named_person_owner_is_offered_the_report_task_without_a_team_recorder(self):
        """10 Dec 2026 (live 26): an internal owner has no team recorder (can_record is false), so the form follows response_task."""
        self.advance();self.client.force_login(self.a)
        page=self.client.get(f'/api/v1/work/{self.work.pk}/issue-followup').json()
        self.assertEqual((page['team']['mode'],page['team']['can_record']),('internal',False))
        self.assertEqual(page['response_task']['id'],domain.tasks(self.work).get(status='open').pk)
    def test_a_verified_line_stays_verified_when_related_records_change_later(self):
        """10 Dec 2026 (live 27): a later change is a plain note on a verified row, never a fix, and the output is not counted broken."""
        from apps.core.factory_api import work as work_api
        from apps.workflows import factory_views
        self.advance();self.respond();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        self.state.issue.refresh_from_db()
        update_issue(self.a, self.c.pk, self.state.issue_id, self.state.issue.current_id, 'manage',
                     self.e['requirements'].pk, 'Later change', rev(self.c), next_action='A later action')
        item=work_api.queue_observations(FactoryWork.objects.filter(pk=self.work.pk),self.a).get()
        self.assertTrue(factory_views.presentation(self.a,item)['readiness_changed'])
        row=factory_views.listed_presentation(self.a,item)
        self.assertFalse(row['readiness_changed']);self.assertFalse(factory_views.exception_inbox_row(row,item.status))
        summary=work_api.queue_summary(row,'verified')
        self.assertNotEqual(summary['action_kind'],'fix');self.assertEqual(summary['station']['key'],'verified')
        self.assertEqual(summary['status_label'],factory_views.CHANGED_AFTER_VERIFIED_DEFAULT)
    def test_the_minutes_note_reads_plainly_and_only_a_verified_row_is_settled(self):
        from types import SimpleNamespace as W
        from apps.workflows.factory_views import settled
        row={'work':W(status='verified',definition='pmo-minutes/v1'),'readiness_changed':True,'needs_me':True,'state':'x'}
        self.assertEqual(settled(row)['state'],'Actions changed after these minutes. Start new minutes if needed.')
        open_row={'work':W(status='ready',definition='pmo-minutes/v1'),'readiness_changed':True,'state':'x'}
        self.assertIs(settled(open_row),open_row)
    def test_stale_source_requires_explicit_refresh_and_shared_budget_is_retained(self):
        self.advance();spent=self.work.budget_used
        update_issue(self.a,self.c.pk,self.state.issue_id,self.state.pk,'manage',self.e['requirements'].pk,'New next action',rev(self.c),next_action='New source action')
        with self.assertRaises(ValidationError):self.respond()
        domain.refresh(self.a,self.work.pk,self.work.revision,rev(self.c),'Adopt current native issue');self.work.refresh_from_db()
        self.assertEqual(self.work.budget_used,spent);self.assertEqual(HumanTask.objects.get().status,'returned')
        self.advance();self.respond();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
    def test_current_owner_only_idempotency_and_forged_completion_denied(self):
        self.assertEqual(domain.start(self.a,self.c.pk,'ISS-WORK',self.state.issue_id,rev(self.c)).pk,self.work.pk)
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        self.advance();Grant.objects.filter(case=self.c,user=self.a,action='issue.work').update(active=False)
        with self.assertRaises(PermissionDenied):self.respond()
        self.client.force_login(self.a)
        self.assertFalse(domain.projection(self.a, self.work)['owner_available'])
        self.assertIsNone(factory_api.read(self, f'work/{self.work.pk}/issue-followup')['response_task'])
        self.assertEqual(HumanTask.objects.get().status,'open')
    def test_cancel_and_explicit_restart_preserve_owner_task_and_budget(self):
        self.advance();spent=self.work.budget_used
        factory.manage(self.a,self.work.pk,self.work.revision,'cancel');factory.run_once(self.work.pk);self.work.refresh_from_db()
        self.assertEqual(self.work.status,'cancelled');self.assertEqual(HumanTask.objects.get().status,'returned')
        domain.refresh(self.a,self.work.pk,self.work.revision,rev(self.c),'Explicit new instruction',restart=True);self.work.refresh_from_db()
        self.assertEqual(self.work.budget_used,spent);self.advance();self.respond();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
    def test_staff_intake_detail_get_preservation_and_native_owner_post(self):
        self.client.force_login(self.a)
        started = factory_api.start(self, self.c, rev(self.c), 'pmo-issues/v1', self.work.key,
                                    {'issue_id': self.state.issue_id}, background=True)
        self.assertEqual(started['background'], 'queued')
        self.assertEqual(self.work.background_progress.status, 'queued')
        before=(rev(self.c),self.work.revision,FactoryAttempt.objects.count())
        path = f'work/{self.work.pk}/issue-followup'
        self.assertEqual(factory_api.read(self, path)['issue']['id'], self.state.issue_id)
        register = factory_api.read(self, f'projects/{self.c.pk}/issues')
        self.assertIn(self.state.issue_id, [item['id'] for item in register['issues']])
        self.assertEqual(before,(rev(self.c),FactoryWork.objects.get(pk=self.work.pk).revision,FactoryAttempt.objects.count()))
        self.advance();t=HumanTask.objects.get()
        self.assertEqual(factory_api.read(self, path)['response_task'], {'id': t.pk, 'revision': t.revision})
        factory_api.send(self, path, {
            'action': 'respond', 'expected_revision': self.work.revision, 'case_revision': rev(self.c),
            'task_id': t.pk, 'task_revision': t.revision, 'operation': 'acknowledge',
            'evidence_id': self.e['requirements'].pk, 'note': 'Accountable owner response',
            'next_action': 'Gather evidence', 'team_reply': None,
        })
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        current = factory_api.read(self, f'projects/{self.c.pk}/issues/{self.state.issue_id}')
        self.assertIsNotNone(current['acknowledgement']['at'])

    def reference(self,availability='available'):
        from apps.pmo import issue_references as refs
        contract=refs.configure(self.a,self.c.pk,'incident','Synthetic engineering registry',['status','owner'],'synthetic_mock',self.e['policy_decision'].pk,rev(self.c))
        identity=add_evidence(self.a,self.c.pk,'incident','Public reference identity','synthetic:incident')
        payload={'protocol':'issue-reference-readback/v1','source_identity':contract.source_identity,'source_ref':'INC-EXACT','availability':availability,'observed_at':timezone.now().isoformat(),'fields':{'status':'Investigating'} if availability=='available' else {}}
        e=add_evidence(self.a,self.c.pk,'agent_private_issue_readback',json.dumps(payload),'synthetic:issue-source')
        o=refs.observe(self.a,self.c.pk,self.state.issue_id,self.state.pk,contract.pk,'INC-EXACT',e.pk,rev(self.c))
        r=refs.correct(self.a,self.c.pk,self.state.issue_id,self.state.pk,None,[{'kind':'incident','source_ref':'INC-EXACT','evidence_id':identity.pk,'observation_id':o.pk}],[],self.e['requirements'].pk,'Human source selection',rev(self.c))
        domain.refresh(self.a,self.work.pk,self.work.revision,rev(self.c),'Adopt supplied read scope');self.work.refresh_from_db()
        return contract,o,r,payload

    def test_scoped_reference_unknown_availability_and_revoked_read_never_leak(self):
        self.reference('unavailable');self.advance()
        n=domain.report(self.work,self.a)
        self.assertEqual(n['references']['references'][0]['availability'],'unavailable')
        self.assertEqual(n['references']['references'][0]['freshness'],'unknown')
        self.assertFalse(n['external_lifecycle_changed'])
        self.respond();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        Grant.objects.filter(case=self.c,user=self.a,action='issue.reference.incident.read').update(active=False)
        with self.assertRaises(PermissionDenied):domain.verify(self.work,self.a)
        self.client.force_login(self.a)
        denied = factory_api.read(self, f'work/{self.work.pk}/issue-followup', status=403)
        for result in (denied, factory_api.queue(self, 'verified')):
            self.assertNotIn('INC-EXACT', json.dumps(result))
            self.assertNotIn('Synthetic engineering registry', json.dumps(result))

    def test_successor_source_invalidates_verification_without_overwriting_prior_result(self):
        _,o,_,payload=self.reference();self.advance();self.respond();self.advance()
        self.assertEqual(self.work.status,'verified',self.work.finding)
        before=FactoryAttempt.objects.filter(activity__work=self.work,activity__kind='ACT13',phase='observed').count()
        payload['availability']='unavailable';payload['fields']={};payload['observed_at']=timezone.now().isoformat()
        add_evidence(self.a,self.c.pk,'agent_private_issue_readback',json.dumps(payload),'synthetic:issue-source')
        with self.assertRaises(ValidationError):domain.verify(self.work,self.a)
        self.assertTrue(domain.projection(self.a,self.work)['readiness_changed'])
        self.assertEqual(before,FactoryAttempt.objects.filter(activity__work=self.work,activity__kind='ACT13',phase='observed').count())

    def test_budget_and_model_choices_do_not_authorize_issue_commands(self):
        from apps.policy.services import reference_values
        value=dict(reference_values(self.config)[0],max_tokens=100)
        p=draft_operator_policy(self.a,self.c.pk,'OPS.factory_issue_execution',value,self.e['policy_decision'].pk,timezone.now())
        transition(self.a,p.pk,'validated');transition(self.a,p.pk,'active')
        self.advance();self.assertEqual(self.work.budget_used,100);self.assertEqual(self.work.status,'blocked')
        self.assertFalse(HumanTask.objects.exists());self.state.issue.refresh_from_db();self.assertEqual(self.state.issue.current_id,self.state.pk)

    def test_forbidden_provider_tool_and_typed_human_approval_attempt_are_denied(self):
        class Wrong:
            def choose(self,context):return {'activity':'ACT11','citations':context['evidence_ids'][:1]}
        self.assertFalse(factory.run_once(self.work.pk,provider=Wrong()));self.work.refresh_from_db();self.assertEqual(self.work.status,'blocked')
        factory.manage(self.a,self.work.pk,self.work.revision,'resume');self.advance();t=HumanTask.objects.get()
        with self.assertRaises(ValidationError):domain.respond(self.a,self.work.pk,self.work.revision,rev(self.c),t.pk,t.revision,'resolve',self.e['requirements'].pk,'No model closure','Next action')
        self.state.issue.refresh_from_db();self.assertEqual(self.state.issue.current_id,self.state.pk)

    def test_independent_native_owner_response_survives_execution_permission_loss(self):
        from django.contrib.auth import get_user_model
        owner=get_user_model().objects.create_user('distinct-issue-owner')
        for action in ['case.read','issue.read','issue.work','issue.own','evidence.add','factory.read']:Grant.objects.create(user=owner,case=self.c,action=action)
        update_issue(self.a,self.c.pk,self.state.issue_id,self.state.pk,'manage',self.e['requirements'].pk,'Assign source owner',rev(self.c),owner_id=owner.pk)
        domain.refresh(self.a,self.work.pk,self.work.revision,rev(self.c),'Adopt responsible owner');self.work.refresh_from_db();self.advance()
        Grant.objects.filter(case=self.c,user=self.a,action='factory.execute').update(active=False)
        t=HumanTask.objects.get()
        domain.respond(owner,self.work.pk,self.work.revision,rev(self.c),t.pk,t.revision,'acknowledge',self.e['requirements'].pk,'Owner acknowledges independently','Gather source evidence')
        self.assertEqual(HumanTask.objects.get().status,'completed')
        self.state.issue.refresh_from_db();self.assertEqual(self.state.issue.current.actor_id,owner.pk)
        self.assertFalse(factory.run_once(self.work.pk));self.work.refresh_from_db();self.assertNotEqual(self.work.status,'verified')

    def test_execution_configuration_ui_keeps_observation_age_unknown(self):
        from apps.policy.services import reference_values

        value = reference_values(self.config)[0]
        self.assertIsNone(value['reference_max_age_seconds'])
        self.reference()
        report = domain.report(self.work, self.a, value['reference_max_age_seconds'])
        self.assertEqual(report['references']['references'][0]['freshness'], 'unknown')

    def configure_planner(self,state):
        from apps.policy.readiness_drafts import draft_readiness_policy
        from apps.policy.readiness_validators import PROVIDER
        from apps.policy.factory_coordinator_validators import PROTOCOL,SCOPE
        from apps.policy.services import reference_values
        from apps.workflows import readiness,readiness_delivery
        from tests.helpers import roles
        roles(self.a,self.c,self.e['policy_decision']);state['contract_version']=PROTOCOL
        rules=json.loads(Path('fixtures/integration-readiness.json').read_text())['rules']
        rules.update(probe_user_id=self.a.pk,reviewer_id=self.a.pk,probe_role='PM',reviewer_role='PM',independent_review=False)
        p=draft_readiness_policy(self.a,self.c.pk,PROVIDER,rules,self.e['policy_decision'].pk,timezone.now())
        transition(self.a,p.pk,'validated');transition(self.a,p.pk,'active')
        proof=lambda kind:add_evidence(self.a,self.c.pk,kind,'Explicit isolated source-independent planner proof','synthetic:issue-planner')
        contract=readiness.capture(self.a,self.c.pk,'issue-planner',{'kind':'provider','family':'provider','implementation':'authenticated_json_v1','target_key':'endpoint:fixture','credential_ref':'secret:fixture','credential_revision':'fixture-v1','principal_ref':'principal:fixture','contract_version':PROTOCOL,'model_id':'fixture-model','capabilities':['health','receipt_lookup','evaluation'],'data_scope':'public_canary_and_scoped_receipt_metadata_only'},proof('integration_contract').pk)
        for kind in ['health','evaluation']:
            job=readiness_delivery.reserve(self.a,self.c.pk,contract.pk,'issue-'+kind,kind);readiness_delivery.run_once(case_id=self.c.pk);job.refresh_from_db();self.assertEqual(job.status,'confirmed')
        assessment=readiness.assess(self.a,self.c.pk,contract.pk,'ready');self.assertTrue(assessment.result['capability_ready'])
        readiness.review(self.a,self.c.pk,assessment.pk,'confirm','issue-planner-approved',proof('integration_review').pk)
        readiness.select(self.a,self.c.pk,contract.pk,proof('integration_selection').pk)
        p=draft_operator_policy(self.a,self.c.pk,'OPS.factory_coordinator',{'mode':'authenticated_planner_v1','contract_id':contract.pk,'planner_id':self.a.pk,'data_scope':SCOPE,'max_output_chars':2048},self.e['policy_decision'].pk,timezone.now())
        transition(self.a,p.pk,'validated');transition(self.a,p.pk,'active')
        coordination = p
        value=dict(reference_values(self.config)[0],provider='governed_factory_v1')
        p=draft_operator_policy(self.a,self.c.pk,'OPS.factory_issue_execution',value,self.e['policy_decision'].pk,timezone.now())
        transition(self.a,p.pk,'validated');transition(self.a,p.pk,'active')
        # The current coordinator reconciles an existing planning reservation without sending a new request.
        from tests.factory_coordinator_helpers import historical_request
        return historical_request({'work': self.work, 'coordination': coordination}, state)

    def test_real_mock_planner_lost_response_reconciles_original_without_resend(self):
        from tests.readiness_helpers import endpoint
        from apps.workflows.models import FactoryPlanningReceipt
        with endpoint() as state:
            attempt = self.configure_planner(state)
            self.work.refresh_from_db()
            spent = self.work.budget_used
            self.assertEqual(self.work.status,'waiting_effect',self.work.finding);self.assertEqual(state['planning_calls'],1)
            with self.assertRaises(ValidationError):domain.refresh(self.a,self.work.pk,self.work.revision,rev(self.c),'No blind source replacement')
            self.assertTrue(factory.run_once(self.work.pk));self.work.refresh_from_db()
            self.assertEqual(self.work.budget_used,spent);self.assertEqual(state['planning_calls'],1);self.assertEqual(FactoryPlanningReceipt.objects.count(),1)
            self.assertTrue(factory.run_once(self.work.pk));self.work.refresh_from_db();self.assertEqual(state['planning_calls'],1)
            self.assertFalse(HumanTask.objects.exists())
            payload = attempt.result['payload']
            self.assertEqual(payload['tools'], [])
            self.assertNotIn('ISS-FACTORY', json.dumps(payload))
            self.assertNotIn(str(self.c.pk), json.dumps(payload))

    def test_stop_during_unknown_planning_waits_for_original_receipt(self):
        from tests.readiness_helpers import endpoint
        from apps.agents import factory_coordinator
        with endpoint() as state:
            self.configure_planner(state)
            self.work.refresh_from_db()
            spent = self.work.budget_used
            factory.manage(self.a,self.work.pk,self.work.revision,'cancel');self.work.refresh_from_db()
            self.assertEqual(self.work.status,'waiting_effect')
            with self.assertRaises(ValidationError):domain.refresh(self.a,self.work.pk,self.work.revision,rev(self.c),'No pending restart',restart=True)
            factory_coordinator.reconcile(self.a,self.work.pk,self.work.revision);self.work.refresh_from_db()
            self.assertEqual(self.work.status,'cancelled');self.assertEqual(self.work.budget_used,spent);self.assertEqual(state['planning_calls'],1)
            self.assertFalse(HumanTask.objects.exists())

    def test_direct_database_cannot_reverify_with_withdrawn_reference_scope(self):
        self.reference();self.advance();self.respond();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        Grant.objects.filter(case=self.c,user=self.a,action='issue.reference.incident.read').update(active=False)
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')

    def test_explicit_source_age_policy_reports_stale_without_inventing_sla(self):
        from datetime import timedelta
        from apps.pmo import issue_references as refs
        _,o,_,_=self.reference()
        result=refs.report(self.a,self.state.issue)
        self.assertEqual(result['references'][0]['freshness'],'unknown')
        self.assertEqual(refs.report(self.a,self.state.issue,31536000)['references'][0]['freshness'],'fresh')
        self.assertFalse(domain.report(self.work,self.a)['sla_evaluated'])
        with self.assertRaises(ValidationError):refs.report(self.a,self.state.issue,0)

    def test_exact_reference_identity_not_an_unrelated_record_from_same_export(self):
        from apps.pmo import issue_references as refs
        contract,o,revision,payload=self.reference();self.advance();self.respond();self.advance()
        self.assertEqual(self.work.status,'verified',self.work.finding)
        payload['source_ref']='A-DIFFERENT-INCIDENT';payload['observed_at']=timezone.now().isoformat()
        add_evidence(self.a,self.c.pk,'agent_private_issue_readback',json.dumps(payload),'synthetic:issue-source')
        self.assertEqual(refs.report(self.a,self.state.issue)['references'][0]['currentness'],'current')
        self.assertTrue(domain.verify(self.work,self.a)['verified'])
        with transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        with self.assertRaises(ValidationError):refs.observation(self.a,self.c,True,self.state.issue)
        with self.assertRaises(ValidationError):refs.configure(self.a,self.c.pk,'incident','Invalid fields',[{}],'supplied',self.e['policy_decision'].pk,rev(self.c))
