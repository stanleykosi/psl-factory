"""P39 native closure station: actual evidence/human decision, no parallel approval ledger."""
from tests import current_factory_checks as factory_api
import json
from pathlib import Path
from django.test import TestCase
from django.utils import timezone
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import connection,DatabaseError,transaction
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.pmo.models import DeliveryRecord,DeliveryDocumentBinding
from apps.documents.controlled import register_template
from apps.workflows import factory,factory_closure as closure
from apps.workflows.models import FactoryWork,HumanTask
from tests.helpers import rev
from tests.test_delivery import DeliveryFixture


class FactoryClosureDistinctAuthorityTests(TestCase):
    def test_restarted_closure_queues_from_the_recovery_page(self):
        from apps.workflows.factory_progress import run_once
        from apps.workflows.models import FactoryProgress

        f = setup()
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        initial_decision = approve(f)
        f.work.refresh_from_db()
        closure.cancel(f.actor, f.work.pk, f.work.revision)
        f.work.refresh_from_db()
        self.client.force_login(f.actor)
        started = factory_api.start(
            self, f.case, rev(f.case), closure.DEFINITION, 'CLOSURE-REOPEN-FROM-READINESS',
            {'dossier_id': f.d.pk, 'inputs': f.inputs}, background=True,
        )
        self.assertEqual(started['work_id'], f.work.pk)
        self.assertEqual(FactoryWork.objects.filter(case=f.case, definition=closure.DEFINITION).count(), 1)
        f.work.refresh_from_db()
        self.assertFalse(f.work.cancel_requested)
        self.assertEqual(FactoryProgress.objects.get(work=f.work).status, 'queued')
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d, kind='closure').exists())
        for _ in range(20):
            run_once()
            f.work.refresh_from_db()
            if closure.document(f.work) and closure.document(f.work).pk != initial_decision.data['version_id']:
                break
        self.assertIn('approve', factory_api.row(f.actor, f.work)['closure']['verdicts'])

    def test_actual_head_principal_decides_without_worker_privileges_and_pm_cannot_impersonate_head(self):
        from django.contrib.auth import get_user_model
        from apps.policy.services import register_reference
        from tests.helpers import activate
        f=DeliveryFixture();f.setup_delivery()
        head=get_user_model().objects.create_user(username='synthetic-closure-head')
        Grant.objects.bulk_create([Grant(case=f.case,user=head,action=a) for a in
            ['case.read','factory.read','delivery.read','delivery.closure_decide']])
        ref=register_reference(f.actor,f.case.pk,'closure-head:actual','schema:psl/role-assignment/v1',
            {'role':'Head of PMO','user_id':head.pk},f.e['policy_decision'].pk)
        activate(f.actor,f.case,'D05.role_principal_assignments',['role:0',ref.ref,'role:2','role:3'],f.e['policy_decision'])
        from apps.pmo.signature_exemptions import assert_current_baseline_assurance
        from tests.signature_helpers import reaffirm_for
        with self.assertRaisesMessage(ValidationError,'Signature recorder authority changed'):
            assert_current_baseline_assurance(f.case)
        reaffirm_for(f.actor,f.case)  # Explicit same-document current-authority fixture evidence.
        f.closure_selected=f.closing();f=setup(base=f)
        # The delivery fixture also assigns the PMO Lead role to its PM. Both PMO leadership
        # roles can decide closure, so the execution account must relinquish that action.
        revoked = Grant.objects.filter(case=f.case, user=f.actor, action='delivery.closure_decide',
                                       active=True).update(active=False)
        self.assertEqual(revoked, 1)
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();version=closure.document(f.work)
        self.assertIsNotNone(version)
        self.assertNotIn('approve', factory_api.row(f.actor, f.work)['closure']['verdicts'])
        with self.assertRaises(PermissionDenied):approve(f)
        unassigned = get_user_model().objects.create_user(username='synthetic-unassigned-reviewer')
        Grant.objects.bulk_create([Grant(case=f.case, user=unassigned, action=action)
                                   for action in ('case.read', 'factory.read', 'delivery.read', 'delivery.closure_decide')])
        self.client.force_login(unassigned)
        self.assertEqual(factory_api.row(unassigned, f.work)['closure']['verdicts'], [])
        factory_api.review(self, f.work, 'closure', version_id=version.pk, verdict='approve',
                           evidence_id=f.e['requirements'].pk, note='No current leadership assignment', status=403)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d, kind='closure_decision').exists())
        self.client.force_login(head)
        row = factory_api.row(head, f.work)
        self.assertIn('approve', row['closure']['verdicts'])
        self.assertFalse(row['can_advance'])
        self.assertFalse(row['closure']['can_correct'])
        factory_api.review(self, f.work, 'closure', version_id=version.pk, verdict='approve',
                           evidence_id=f.e['requirements'].pk, note='Distinct synthetic Head reviews exact native report')
        decision = DeliveryRecord.objects.get(dossier=f.d, kind='closure_decision')
        self.assertEqual((decision.actor_id, decision.data['role']), (head.pk, 'Head of PMO'))
        self.client.force_login(f.actor)
        history = factory_api.read(self, f'work/{f.work.pk}/history', query={'kind': 'decision'})['items']
        entry = next(item for item in history if item['station'] == 'Closure decision' and item['entry_id'] == decision.pk)
        self.assertEqual(entry['actor'], head.username)
        self.assertFalse(Grant.objects.filter(case=f.case,user=head,action__in=['factory.execute','factory.manage','policy.configure']).exists())
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertEqual(f.work.status,'verified',f.work.finding)
        closed=DeliveryRecord.objects.get(dossier=f.d,kind='closure');self.assertEqual(closed.actor_id,f.actor.pk)
        self.assertEqual(closure.verify(f.work)['decision'],decision.pk)


def configure(f,owner=True,tokens=20000):
    value=json.loads(Path('fixtures/factory-closure.json').read_text());value.pop('classification')
    value.update(executor_id=f.actor.pk if owner else None,max_tokens=tokens)
    p=draft_operator_policy(f.actor,f.case.pk,'OPS.factory_closure_execution',value,f.e['policy_decision'].pk,timezone.now())
    transition(f.actor,p.pk,'validated');transition(f.actor,p.pk,'active');return p


def setup(known=True,profile=True,owner=True,review=False,base=None,capture=True):
    if base is None:
        f=DeliveryFixture();f.setup_delivery();selected=f.closing()
    else:f=base;selected=f.closure_selected
    closure_template=f.t
    if review:
        definition=dict(f.t.definition,internal_review_required=True)
        closure_template=register_template(f.actor,f.case.pk,'Reviewed closure report',definition,f.e['policy_decision'].pk,rev(f.case))
        from tests.document_helpers import artifact
        from apps.pmo import delivery_closure as native
        from apps.pmo.delivery_documents import draft_delivery_document
        artifact(f.actor,f.case,'D11.template_storage_retention_rules','schema:psl/document-storage/v2',
            {'template_ids':[f.t.pk,closure_template.pk],'repository':'internal-versioned','retention_days':30,
             'closure_inventory':{'required_kinds':['technical_document','test_results','project_artifact'],'archive_mode':'immutable_local_manifest'}},f.e['policy_decision'])
        previous=DeliveryRecord.objects.filter(dossier=f.d,kind='archive').latest('pk')
        native.archive_artifacts(f.actor,f.case.pk,f.d.pk,previous.data['inventory'],previous.evidence_id,'Synthetic re-index under current reviewed template storage',rev(f.case))
        previous_binding=DeliveryDocumentBinding.objects.filter(dossier=f.d,purpose='handover').latest('pk')
        handover=draft_delivery_document(f.actor,f.case.pk,f.d.pk,'handover',f.t.pk,previous_binding.data,rev(f.case));receipt=f.publish(handover)
        native.acknowledge_handover(f.actor,f.case.pk,f.d.pk,receipt.pk,'received',f.e['requirements'].pk,'Actual synthetic receipt of current-storage handover',rev(f.case))
    f.inputs={'template_id':closure_template.pk,**selected} if known else {k:None for k in closure.FIELDS}
    f.known_inputs={'template_id':closure_template.pk,**selected}
    if profile:f.profile=configure(f,owner)
    if capture:f.work=closure.start(f.actor,f.case.pk,'CLOSURE-1',f.d.pk,f.inputs,'Project closure',rev(f.case))
    return f


def approve(f):
    f.work.refresh_from_db();v=closure.document(f.work)
    return closure.decide(f.actor,f.work.pk,f.work.revision,rev(f.case),v.pk,'approve',f.e['requirements'].pk,'Synthetic Head of PMO reviewed the exact report and current native prerequisites')


class FactoryClosureTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        f=DeliveryFixture();f.setup_delivery();f.closure_selected=f.closing();cls.base=f

    def assert_stopped_history(self,f):
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();version=closure.document(f.work)
        self.assertIsNotNone(version);spent=f.work.budget_used
        closure.cancel(f.actor,f.work.pk,f.work.revision);f.work.refresh_from_db()
        self.assertEqual(f.work.status,'cancelled');self.client.force_login(f.actor)
        row = factory_api.row(f.actor, f.work)
        self.assertEqual(row['state'],'Cancelled');self.assertEqual(row['owner'],'No action required')
        self.assertEqual(row['blocker'],'');self.assertEqual(row['next_action'],'Inspect the stopped work and its retained history')
        for key in ['can_advance','can_cancel','can_reconcile','can_reassess','needs_me','department_wait']:self.assertFalse(row[key],key)
        self.assertTrue(row['closure']['can_restart']);self.assertFalse(row['closure']['verdicts'])
        self.assertEqual(f.work.budget_used,spent);self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').exists())
        with self.assertRaises(ValidationError):closure.decide(f.actor,f.work.pk,f.work.revision,rev(f.case),version.pk,'approve',f.e['requirements'].pk,'Stopped work cannot accept a Head decision')
        self.assertFalse(factory.run_once(f.work.pk));return version

    def test_stopped_native_head_decision_wait_does_not_own_or_reactivate_cancelled_work(self):
        f=setup(base=self.base);version=self.assert_stopped_history(f)
        self.assertTrue(DeliveryDocumentBinding.objects.filter(version=version).exists())
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure_decision').exists())

    def test_stopped_native_quality_review_remains_independent_without_false_active_owner(self):
        f=setup(base=self.base,review=True);version=self.assert_stopped_history(f)
        task=HumanTask.objects.get(version=version);self.assertEqual(task.status,'open')
        self.assertFalse(task.events.filter(action='withdraw').exists())
        self.assertTrue(task.events.filter(action='requested').exists())

    def test_agent_prepares_waits_for_actual_head_decision_then_finalises_and_verifies_native_closure(self):
        f=setup(base=self.base);factory.run_until_wait(f.work.pk);f.work.refresh_from_db();v=closure.document(f.work)
        self.assertIsNotNone(v);self.assertEqual(f.work.status,'waiting',f.work.finding)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind__in=['closure_decision','closure']).exists())
        self.assertFalse(HumanTask.objects.filter(case=f.case,kind='factory_review').exists())
        self.client.force_login(f.actor)
        row = factory_api.row(f.actor, f.work)
        self.assertEqual(row['closure']['document'], v)
        self.assertIn('approve', row['closure']['verdicts'])
        self.assertFalse(row['can_advance'])
        work_api = f'/api/v1/work/{f.work.pk}'
        self.assertEqual(self.client.get(work_api).json()['state'], 'waiting')
        active = factory_api.read(self, 'projects', query={'status': 'active'})
        closed = factory_api.read(self, 'projects', query={'status': 'closed'})
        self.assertIn(str(f.case.pk), [row['case_id'] for row in active['items']])
        self.assertNotIn(str(f.case.pk), [row['case_id'] for row in closed['items']])
        decision_response = self.client.post(work_api + '/reviews', {'kind': 'closure',
            'expected_revision': f.work.revision, 'case_revision': rev(f.case), 'version_id': v.pk,
            'evidence_id': f.e['requirements'].pk, 'verdict': 'approve',
            'note': 'Synthetic Head of PMO reviewed the exact report and current native prerequisites'},
            content_type='application/json')
        self.assertEqual(decision_response.status_code, 200, decision_response.content)
        decision = DeliveryRecord.objects.get(dossier=f.d, kind='closure_decision')
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db()
        self.assertEqual(f.work.status,'verified',f.work.finding);proof=closure.verify(f.work)
        self.assertTrue(proof['verified']);self.assertEqual(proof['decision'],decision.pk)
        self.assertEqual(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').count(),1)
        self.assertEqual(DeliveryDocumentBinding.objects.filter(dossier=f.d,purpose='closure').count(),1)
        for flag in ['debt_waived','deployment_authorized','external_authenticity_verified','separate_retrospective_approval','finance_attestation_inferred']:self.assertIs(proof[flag],False)
        self.assertEqual(connection.vendor,'postgresql');self.assertGreater(f.work.budget_used,0)
        self.assertEqual(factory_api.row(f.actor, f.work)['closure']['closure'].pk, proof['closure'])
        from apps.pmo.delivery_closure import closure_requirements
        result=closure_requirements(f.d,{k:f.inputs[k] for k in ['retrospective_id','report_evidence_id']})
        self.assertEqual(result['checks'][0]['status'],'closed');self.assertFalse(result['ready_to_prepare'])
        self.assertEqual(result['recorded_closure_id'],proof['closure'])
        active = self.client.get('/api/v1/projects', {'status': 'active'}).json()
        closed = self.client.get('/api/v1/projects', {'status': 'closed'}).json()
        self.assertNotIn(str(f.case.pk), [row['case_id'] for row in active['items']])
        self.assertIn(str(f.case.pk), [row['case_id'] for row in closed['items']])
        self.assertEqual(self.client.get(work_api).json()['state'], 'verified')
        checklist = self.client.get(f'/api/v1/projects/{f.case.pk}/delivery/{f.d.pk}/closure-checklist').json()
        self.assertEqual(checklist['recorded_closure_id'], proof['closure'])

    def test_checklist_serves_the_closure_version_and_decision_proofs_only_to_the_person_who_may_decide(self):
        from django.contrib.auth import get_user_model
        from apps.pmo.services import subject
        f=setup(base=self.base);factory.run_until_wait(f.work.pk);f.work.refresh_from_db();v=closure.document(f.work)
        url=f'/api/v1/projects/{f.case.pk}/delivery/{f.d.pk}/closure-checklist'
        reader=get_user_model().objects.create_user(username='closure-reader-only')
        Grant.objects.bulk_create([Grant(case=f.case,user=reader,action=a) for a in ['case.read','delivery.read','factory.read']])
        self.client.force_login(reader);seen=self.client.get(url)
        self.assertEqual(seen.status_code,200,seen.content);self.assertIsNone(seen.json()['decision'])
        self.client.force_login(f.actor);served=self.client.get(url).json()['decision']
        self.assertEqual(served['version_id'],v.pk);self.assertTrue(served['proofs'])
        for proof in served['proofs']:self.assertEqual(subject(f.case,proof['id']).pk,proof['id'])
        evidence=next(p['id'] for p in served['proofs'] if p['id']==f.e['requirements'].pk)
        decided=self.client.post(f'/api/v1/work/{f.work.pk}/reviews',{'kind':'closure','expected_revision':f.work.revision,
            'case_revision':rev(f.case),'version_id':served['version_id'],'evidence_id':evidence,'verdict':'approve',
            'note':'Synthetic Head of PMO used the ids the read served'},content_type='application/json')
        self.assertEqual(decided.status_code,200,decided.content)
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertEqual(f.work.status,'verified',f.work.finding)
        after=self.client.get(url).json();self.assertIsNotNone(after['recorded_closure_id']);self.assertIsNone(after['decision'])

    def test_unknown_intake_and_missing_profile_capture_correct_and_continue_with_same_allowance(self):
        f=setup(known=False,profile=False,base=self.base);factory.run_until_wait(f.work.pk);f.work.refresh_from_db()
        self.assertEqual(f.work.status,'configuration_needed');self.assertEqual(f.work.budget_used,0)
        self.client.force_login(f.actor)
        work_api = f'/api/v1/work/{f.work.pk}'
        self.assertEqual(self.client.get(work_api).json()['state'], 'setup_needed')
        closure.correct(f.actor,f.work.pk,f.work.revision,rev(f.case),f.known_inputs,'Declare the actual synthetic source records')
        configure(f,owner=False);factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertIsNotNone(closure.document(f.work))
        approve(f);factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertEqual(f.work.status,'owner_needed',f.work.finding)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').exists());spent=f.work.budget_used
        p=configure(f,tokens=40000);factory.adopt_profile(f.actor,f.work.pk,f.work.revision,p.pk,'Explicit current finaliser configuration adoption')
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertEqual(f.work.status,'verified',f.work.finding)
        self.assertEqual(f.work.budget_limit,20000);self.assertGreater(f.work.budget_used,spent)
        self.assertEqual(self.client.get(work_api).json()['state'], 'verified')

    def test_configured_document_review_is_native_and_head_decision_does_not_get_inferred(self):
        f=setup(review=True,base=self.base);factory.run_until_wait(f.work.pk);f.work.refresh_from_db();v=closure.document(f.work)
        self.assertIsNotNone(v);self.assertEqual(HumanTask.objects.filter(version=v,status='open').count(),1)
        with self.assertRaises(ValidationError):approve(f)
        closure.review(f.actor,f.work.pk,f.work.revision,rev(f.case),v.pk,'approve','Synthetic configured exact document review')
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').exists())
        approve(f);factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertEqual(f.work.status,'verified',f.work.finding)
        self.assertFalse(HumanTask.objects.filter(case=f.case,kind='factory_review').exists())

    def test_corrected_report_requires_new_head_decision_and_preserves_native_history_and_budget(self):
        f=setup(base=self.base);factory.run_until_wait(f.work.pk);f.work.refresh_from_db();first=closure.document(f.work);old=approve(f)
        self.client.force_login(f.actor)
        api = f'/api/v1/work/{f.work.pk}/closure-report'
        body = {'expected_revision': f.work.revision, 'case_revision': rev(f.case),
                'previous_evidence_id': f.inputs['report_evidence_id'], 'report_text': 'Corrected synthetic PM closure report',
                'source_reference': 'Synthetic current final report',
                'reason': 'Correct the PM report before finalisation'}
        corrected = self.client.post(api, body, content_type='application/json')
        self.assertEqual(corrected.status_code, 201, corrected.content)
        report_id = corrected.json()['report_evidence_id']
        self.assertEqual(f.case.evidence.get(pk=report_id).body, body['report_text'])
        self.assertEqual(self.client.post(api, body, content_type='application/json').status_code, 409)
        spent=f.work.budget_used;factory.run_until_wait(f.work.pk);f.work.refresh_from_db();second=closure.document(f.work)
        self.assertNotEqual(first.pk,second.pk);self.assertEqual(f.work.status,'waiting',f.work.finding)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').exists());self.assertTrue(DeliveryRecord.objects.filter(pk=old.pk).exists())
        approve(f);factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertEqual(f.work.status,'verified',f.work.finding)
        self.assertGreater(f.work.budget_used,spent);self.assertEqual(f.work.budget_limit,20000)
        checklist = self.client.get(f'/api/v1/projects/{f.case.pk}/delivery/{f.d.pk}/closure-checklist')
        self.assertEqual(checklist.status_code, 200, checklist.content)
        projection = checklist.json()
        self.assertFalse(projection['ready_to_prepare'])
        self.assertEqual(projection['recorded_closure_id'], DeliveryRecord.objects.get(dossier=f.d, kind='closure').pk)
        self.assertEqual(next(row for row in projection['checks'] if row['key'] == 'report')['references'], [report_id])

    def test_foreign_private_boolean_and_raw_false_verified_requests_are_rejected(self):
        f=setup(base=self.base)
        for key in closure.FIELDS:
            with self.assertRaises(ValidationError):closure.input_rows(f.case,dict(f.inputs,**{key:True}))
        private=f.evidence('agent_private_closure','PRIVATE RAW INPUT')
        with self.assertRaises(ValidationError):closure.input_rows(f.case,dict(f.inputs,report_evidence_id=private.pk))
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=f.work.pk).update(status='verified')
        f.work.refresh_from_db();self.assertNotEqual(f.work.status,'verified')
        with self.assertRaises(ValidationError):closure.start(f.actor,f.case.pk,'CLOSURE-1',f.d.pk,f.inputs,'Changed intent',rev(f.case))

    def test_invalid_execution_configuration_cannot_appoint_or_expand_a_closure_operator(self):
        from django.contrib.auth import get_user_model
        from tests.helpers import envelope
        from apps.policy.services import save_draft
        f=setup(profile=False,base=self.base)
        other=get_user_model().objects.create_user(username='unappointed-closure-operator')
        original=json.loads(Path('fixtures/factory-closure.json').read_text());original.pop('classification')
        for changes in [{'executor_id':other.pk},{'review_role':'Head of PMO'},
                        {'information_resolver_id':f.actor.pk},{'definition':'delivery-handover/v1'},
                        {'provider':'operational_provider'},{'max_tokens': 20000, 'tokens_per_call': 20001},
                        {'required_evidence_kinds':['p14_inputs']},{'automatic_head_approval':True}]:
            with self.subTest(changes=changes),self.assertRaises(ValidationError):
                draft=save_draft(f.actor,f.case.pk,envelope(f.case,'OPS.factory_closure_execution',dict(original,**changes),f.e['policy_decision']))
                transition(f.actor,draft.pk,'validated')
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').exists())

    def test_provider_cannot_self_approve_select_finalisation_early_or_invent_citations(self):
        f=setup(base=self.base)
        class BadChoice:
            def choose(self,context):return {'activity':'ACT11','citations':context['evidence_ids']}
        self.assertFalse(factory.run_once(f.work.pk,provider=BadChoice()));f.work.refresh_from_db()
        self.assertEqual(f.work.status,'blocked');self.assertIn('outside current capabilities',f.work.finding)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind__in=['closure_decision','closure']).exists())
        spent=f.work.budget_used;factory.manage(f.actor,f.work.pk,f.work.revision,'resume')
        class BadCitation:
            def choose(self,context):return {'activity':context['eligible'][0],'citations':[True]}
        self.assertFalse(factory.run_once(f.work.pk,provider=BadCitation()));f.work.refresh_from_db()
        self.assertEqual(f.work.status,'blocked');self.assertIn('Unsupported citation',f.work.finding)
        self.assertGreater(f.work.budget_used,spent);self.assertEqual(f.work.budget_limit,20000)
        self.assertIsNone(closure.document(f.work))

    def test_http_typed_denied_csrf_and_invalid_dossier_requests_have_no_effect(self):
        from django.contrib.auth import get_user_model
        f = setup(base=self.base)
        url = f'work/{f.work.pk}'
        self.client.force_login(f.actor)
        factory_api.start(self, f.case, rev(f.case), closure.DEFINITION, 'INVALID-CLOSURE-DOSSIER',
                          {'dossier_id': 'malformed', 'inputs': f.inputs}, status=422)
        factory_api.send(self, url + '/reviews', {'kind': 'closure', 'expected_revision': 'malformed'}, status=422)
        command = {'enabled': True, 'expected_revision': f.work.revision}
        factory_api.csrf_denied(self, f.actor, url + '/background', command)
        stranger=get_user_model().objects.create_user(username='foreign-closure-viewer');self.client.force_login(stranger)
        factory_api.read(self, url, status=404)
        factory_api.send(self, url + '/background', command, status=404)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind__in=['closure_decision','closure']).exists())
        self.assertIsNone(closure.document(f.work));f.work.refresh_from_db();self.assertEqual(f.work.budget_used,0)

    def test_native_quality_and_head_return_reject_rework_need_fresh_exact_reports(self):
        f=setup(review=True,base=self.base)
        from tests.document_helpers import artifact
        artifact(f.actor,f.case,'D05.decision_action_matrix','schema:psl/decision-actions/v1',
            {'rules':[{'role':'PMO Lead','actions':['return','reject']},{'role':'Head of PMO','actions':['return','reject']}]},f.e['policy_decision'])
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();first=closure.document(f.work)
        self.client.force_login(f.actor)
        self.assertIn('return', factory_api.row(f.actor, f.work)['closure']['review_verdicts'])
        closure.review(f.actor,f.work.pk,f.work.revision,rev(f.case),first.pk,'return','Actual synthetic quality review asks for corrected report evidence')
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').exists())
        report=f.evidence('closure_report','Synthetic report corrected after native quality return')
        inputs=dict(f.inputs,report_evidence_id=report.pk)
        closure.correct(f.actor,f.work.pk,f.work.revision,rev(f.case),inputs,'Reviewed source correction after quality return')
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();second=closure.document(f.work)
        self.assertNotEqual(first.pk,second.pk)
        closure.review(f.actor,f.work.pk,f.work.revision,rev(f.case),second.pk,'approve','Exact corrected quality document reviewed')
        closure.decide(f.actor,f.work.pk,f.work.revision,rev(f.case),second.pk,'return',f.e['requirements'].pk,'Actual Head of PMO return under configured action authority')
        row = factory_api.row(f.actor, f.work)
        self.assertEqual(row['closure']['decision'].data['verdict'], 'return')
        self.assertTrue(row['closure']['can_correct'])
        self.assertNotIn('approve', row['closure']['verdicts'])
        with self.assertRaisesMessage(ValidationError, 'Record corrected source'):
            approve(f)
        closure.decide(f.actor,f.work.pk,f.work.revision,rev(f.case),second.pk,'reject',f.e['requirements'].pk,'Actual Head of PMO rejection retained independently')
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').exists())
        report=f.evidence('closure_report','Synthetic final report after Head return and rejection')
        closure.correct(f.actor,f.work.pk,f.work.revision,rev(f.case),dict(inputs,report_evidence_id=report.pk),'Current source after actual Head rejection')
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();third=closure.document(f.work)
        closure.review(f.actor,f.work.pk,f.work.revision,rev(f.case),third.pk,'approve','Exact final controlled document reviewed')
        approve(f);factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertEqual(f.work.status,'verified',f.work.finding)
        self.assertEqual(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').count(),1);self.assertEqual(f.work.budget_limit,20000)
        self.assertTrue(HumanTask.objects.filter(version=first,status='returned').exists())
        def history():
            items = factory_api.read(self, f'work/{f.work.pk}/history', query={'kind': 'decision'})['items']
            return [item for item in items if item['station'] == 'Closure decision']

        decisions = history()
        self.assertEqual([item['actor'] for item in decisions], [f.actor.username] * 3)
        self.assertIn('Actual Head of PMO return under configured action authority', [item['reason'] for item in decisions])
        self.assertIn('Actual Head of PMO rejection retained independently', [item['reason'] for item in decisions])
        from django.contrib.auth import get_user_model
        reader = get_user_model().objects.create_user('closure-history-reader')
        Grant.objects.bulk_create([Grant(case=f.case, user=reader, action=action)
                                   for action in ('case.read', 'factory.read', 'delivery.read')])
        self.client.force_login(reader)
        read_only = history()
        self.assertEqual([item['entry_id'] for item in read_only], [item['entry_id'] for item in decisions])
        for item in read_only:
            self.assertNotIn('actor', item)
            self.assertNotIn('reason', item)
        Grant.objects.filter(case=f.case, user=reader, action='delivery.read').update(active=False)
        Grant.objects.create(case=f.case, user=reader, action='document.read')
        denied = factory_api.read(self, f'work/{f.work.pk}/history', query={'kind': 'decision'}, status=404)
        self.assertNotIn('items', denied)

    def test_revoked_finaliser_during_plan_cannot_record_closure_and_fresh_authority_recovers(self):
        f=setup(base=self.base);factory.run_until_wait(f.work.pk);approve(f)
        class Revoke:
            def choose(self,context):
                if 'ACT11' in context['eligible']:Grant.objects.filter(user=f.actor,case=f.case,action='delivery.manage').update(active=False)
                return {'activity':context['eligible'][0],'citations':context['evidence_ids'][:1]}
        factory.run_until_wait(f.work.pk,provider=Revoke());f.work.refresh_from_db()
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').exists())
        spent=f.work.budget_used;Grant.objects.filter(user=f.actor,case=f.case,action='delivery.manage').update(active=True)
        factory.manage(f.actor,f.work.pk,f.work.revision,'resume');factory.run_until_wait(f.work.pk);f.work.refresh_from_db()
        self.assertEqual(f.work.status,'verified',f.work.finding);self.assertGreater(f.work.budget_used,spent);self.assertEqual(f.work.budget_limit,20000)

    def test_superseded_controlled_version_holds_and_same_input_reassessment_needs_fresh_head_decision(self):
        from apps.documents.controlled import create_version
        f=setup(base=self.base);factory.run_until_wait(f.work.pk);f.work.refresh_from_db();v=closure.document(f.work);old=approve(f)
        create_version(f.actor,f.case.pk,v.template_id,v.document.title,v.audience,v.fields,rev(f.case),document_id=v.document_id)
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').exists())
        closure.correct(f.actor,f.work.pk,f.work.revision,rev(f.case),f.inputs,'Reassess actual controlled version supersession')
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertNotEqual(closure.document(f.work).pk,v.pk)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').exists());self.assertTrue(DeliveryRecord.objects.filter(pk=old.pk).exists())
        approve(f);factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertEqual(f.work.status,'verified',f.work.finding)

    def test_stop_restart_keeps_original_allowance_and_requires_new_exact_head_decision(self):
        f=setup(base=self.base);factory.run_until_wait(f.work.pk);f.work.refresh_from_db();old=approve(f);spent=f.work.budget_used
        closure.cancel(f.actor,f.work.pk,f.work.revision);f.work.refresh_from_db();self.assertEqual(f.work.status,'cancelled')
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').exists())
        closure.restart(f.actor,f.work.pk,f.work.revision,rev(f.case),'New explicit human closure instruction after stop')
        factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertEqual(f.work.status,'waiting',f.work.finding)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d,kind='closure').exists());self.assertTrue(DeliveryRecord.objects.filter(pk=old.pk).exists())
        approve(f);factory.run_until_wait(f.work.pk);f.work.refresh_from_db();self.assertEqual(f.work.status,'verified',f.work.finding)
        self.assertEqual(f.work.budget_limit,20000);self.assertGreater(f.work.budget_used,spent)
