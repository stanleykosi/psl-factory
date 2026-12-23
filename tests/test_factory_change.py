"""Independent native controlled-change connection, external delivery mock only."""
from tests import current_factory_checks as factory_api
import json
from pathlib import Path
from unittest.mock import patch
from django.test import TestCase
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import DatabaseError,transaction,connection
from django.utils import timezone
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.pmo.changes import log_change,assess_change
from apps.pmo.models import ChangeClosure,ChangeAuthorization,ChangeDocumentBinding
from apps.documents.models import Publication,PublicationReceipt,PublicationJob
from apps.workflows import factory,factory_change as change
from apps.workflows.models import FactoryWork
from tests.helpers import rev
from tests import test_commercial_changes as native_tests

class FactoryChangeTests(TestCase):
    assessments=native_tests.ControlledChangeTests.assessments
    authorized=native_tests.ChangeExecutionTests.authorized
    ready=native_tests.ChangeExecutionTests.ready
    change_template=native_tests.ChangeExecutionTests.change_template
    def setUp(self):
        native_tests.ControlledChangeTests.setUp(self)
        self.template=self.change_template()
        value=json.loads(Path('fixtures/factory-change.json').read_text());value.pop('classification')
        value.update(preparer_id=self.actor.pk,executor_id=self.actor.pk)
        self.profile=draft_operator_policy(self.actor,self.case.pk,'OPS.factory_change_execution',value,self.e['policy_decision'].pk,timezone.now())
        transition(self.actor,self.profile.pk,'validated');transition(self.actor,self.profile.pk,'active')
    def start(self,auth=None,version=None):
        self.inputs={'template_id':self.template.pk,'authorization_id':auth.pk if auth else None}
        self.work=change.start(self.actor,self.case.pk,'CHANGE-1',(version or self.cv).pk,self.inputs,'Controlled change',rev(self.case));return self.work
    def advance(self):
        factory.run_until_wait(self.work.pk);self.work.refresh_from_db();return self.work
    def review(self,purpose):
        self.work.refresh_from_db();v=change.document(self.work,purpose);self.assertIsNotNone(v,self.work.finding)
        change.review(self.actor,self.work.pk,self.work.revision,rev(self.case),v.pk,'approve','Human reviewed the exact controlled change')
    def test_complete_native_flow_requires_human_assessment_review_execution_signatures_and_receipts(self):
        self.start();self.advance();self.assertEqual(change.report(self.work)['stage'],'impact');self.assertEqual(ChangeAuthorization.objects.count(),0)
        auth=self.authorized();self.work.refresh_from_db()
        change.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.cv.pk,dict(self.inputs,authorization_id=auth.pk),'Human selected exact native authorization')
        self.advance();self.review('notice');self.advance();self.assertEqual(change.report(self.work)['stage'],'execution')
        self.assertFalse(ChangeClosure.objects.exists());self.assertEqual(PublicationReceipt.objects.filter(publication__factory_work=self.work).count(),1)
        self.ready(auth);self.advance();self.review('go_live');self.advance();self.assertEqual(change.report(self.work)['stage'],'signatures')
        pm=add_evidence(self.actor,self.case.pk,'signature','Synthetic PM signature of exact report','synthetic:PM')
        client=add_evidence(self.actor,self.case.pk,'signature','Synthetic Client signature of exact report','synthetic:Client')
        receipt=PublicationReceipt.objects.get(publication__version=change.document(self.work,'go_live'))
        self.client.force_login(self.actor)
        url = f'work/{self.work.pk}/change'
        before=self.work.revision
        with patch.object(change, 'published', wraps=change.published) as published:
            ready = factory_api.read(self, url)
        self.assertTrue(ready['can_close'])
        self.assertIsNone(ready['closure_id'])
        self.assertEqual({row['purpose'] for row in ready['documents'] if row['receipt_ids']}, {'notice', 'go_live'})
        self.assertEqual([call.args[1] for call in published.call_args_list], ['notice', 'go_live'])
        self.work.refresh_from_db();self.assertEqual(self.work.revision,before)
        from .change_signature_helpers import declaration_for
        declaration = declaration_for(self.actor, auth, receipt, pm, client)
        signatures = {key: {field: item for field, item in value.items() if field not in ('evidence', 'purpose')}
                      for key, value in declaration['signatures'].items()}
        closed = factory_api.send(self, url, {
            **factory_api.versions(self.work), 'action': 'close', 'change_version_id': self.cv.pk,
            'receipt_id': receipt.pk, 'pm_signature_id': pm.pk, 'client_signature_id': client.pk,
            'pm_signature': signatures['PM'], 'client_signature': signatures['Client'],
            'mode': 'signed', 'operation_key': None,
            'note': 'Actual PM attests supplied signatures on this exact delivered version',
        }, status=201)
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.assertEqual(len(change.verify(self.work)['receipt_ids']),2);self.assertFalse(change.verify(self.work)['deployment_authorized'])
        complete = factory_api.read(self, url)
        self.assertEqual(complete['closure_id'], closed['record_id'])
        self.assertEqual(complete['closure_id'], ChangeClosure.objects.get().pk)
        self.assertEqual(complete['stage'], 'complete')
        self.assertFalse(complete['can_close'])
        self.assertEqual(complete['documents'], ready['documents'])
        self.assertIn('Inspect the recorded signed closure', complete['next_action'])
        self.assertFalse(change.projection(self.actor, self.work)['can_correct'])
        self.assertIn('executive_summary', [part['heading'] for part in receipt.payload['sections']])
        self.assertEqual(connection.vendor,'postgresql')

    def test_api_normal_change_review_execution_and_signed_receipts(self):
        from .change_signature_helpers import declaration_for

        self.start()
        self.client.force_login(self.actor)
        url = f'/api/v1/work/{self.work.pk}/change'

        def read():
            page = self.client.get(url)
            self.assertEqual(page.status_code, 200, page.content)
            return page.json()

        def revisions(page):
            return {key: page[key] for key in ('expected_revision', 'case_revision')}

        def send(action, **fields):
            page = read()
            values = {**revisions(page), 'action': action, 'change_version_id': page['change_version_id'], **fields}
            response = self.client.post(url, values, content_type='application/json')
            self.assertEqual(response.status_code, 201, response.content)
            return response.json()['record_id']

        self.assertEqual(read()['stage'], 'impact')
        self.assertFalse(read()['deployment_authorized'])
        for team in ('Engineering', 'QA', 'Infra', 'Security'):
            send('assess', contributor=team, cost_impact=False, timeline_impact=False, client_facing=False,
                 evidence=self.source.pk, note='Recorded synthetic owner impact.', proof_upload=None,
                 effort_person_days=None, **native_tests.impact_fixture(team))
        self.assertEqual({item['role'] for item in read()['decisions']}, {'Product', 'Engineering'})
        self.assertEqual(len([item for item in read()['impact'] if item['assessment_id']]), 4)
        for role in ('Product', 'Engineering'):
            send('decide', role=role, verdict='approve', evidence=self.source.pk, note='Reviewed the actual exact impact.')
        auth_id = send('authorize', commercial=None)
        current = read()
        self.assertIn(auth_id, current['authorization_choices'])
        changed = self.client.post(f'/api/v1/work/{self.work.pk}/corrections',
            {**revisions(current), 'line': change.DEFINITION, 'reason': 'Select the exact recorded authorization.',
             'source': {'version_id': self.cv.pk, 'inputs': {**self.inputs, 'authorization_id': auth_id}}},
            content_type='application/json')
        self.assertEqual(changed.status_code, 200, changed.content)
        self.advance()
        notice, = read()['documents']
        send('document_review', version_id=notice['id'], verdict='approve', note='Exact notice reviewed.')
        self.advance()
        self.assertEqual(read()['stage'], 'execution')
        self.assertTrue(next(item for item in read()['documents'] if item['purpose'] == 'notice')['receipt_ids'])
        for kind, source_kind in [('plan_updated', 'plan'), ('implemented', 'change_implementation'),
                                  ('testing_validated', 'change_validation'), ('documentation_updated', 'document')]:
            proof = add_evidence(self.actor, self.case.pk, source_kind, 'Synthetic ' + kind, 'synthetic:change-api')
            send('execution', kind=kind, evidence=proof.pk, note='Recorded exact execution proof.',
                 scope_items=['CR-001/item-1'] if kind == 'implemented' else None, dossier_id=None, candidate_id=None)
        self.advance()
        go_live = next(item for item in read()['documents'] if item['purpose'] == 'go_live')
        self.assertFalse(read()['deployment_authorized'])
        send('document_review', version_id=go_live['id'], verdict='approve', note='Exact go-live notice reviewed.')
        self.advance()
        self.assertEqual(len(next(item for item in read()['documents'] if item['purpose'] == 'go_live')['receipt_ids']), 1)
        pm = add_evidence(self.actor, self.case.pk, 'signature', 'Synthetic PM proof', 'synthetic:PM')
        client = add_evidence(self.actor, self.case.pk, 'signature', 'Synthetic client proof', 'synthetic:client')
        receipt = PublicationReceipt.objects.get(publication__version_id=go_live['id'])
        declaration = declaration_for(self.actor, ChangeAuthorization.objects.get(pk=auth_id), receipt, pm, client)
        signatures = {key: {field: item for field, item in value.items() if field not in ('evidence', 'purpose')}
                      for key, value in declaration['signatures'].items()}
        closure = send('close', receipt_id=receipt.pk, pm_signature_id=pm.pk, client_signature_id=client.pk,
                       pm_signature=signatures['PM'], client_signature=signatures['Client'],
                       mode='signed', operation_key=None, note='Actual source evidence for both signatures reviewed.')
        self.advance()
        complete = read()
        self.assertEqual(complete['closure_id'], closure)
        self.assertEqual(complete['stage'], 'complete')
        self.assertEqual(len([receipt for item in complete['documents'] for receipt in item['receipt_ids']]), 2)

    def test_api_standard_intake_only_catalogue_binding_waits_for_owner_configuration(self):
        self.client.force_login(self.actor)
        url = f'/api/v1/projects/{self.case.pk}/ordinary-changes'
        options = self.client.get(url)
        self.assertEqual(options.status_code, 200, options.content)
        self.assertTrue(options.json()['catalogue_finding'])
        record = {'action': 'capture', 'case_revision': options.json()['case_revision'], 'category': 'Standard',
                  'reference': 'API-STANDARD', 'module': 'Synthetic project module', 'description': 'Routine test change.',
                  'reason': 'Establish exact project intake.', 'evidence_id': self.source.pk}
        created = self.client.post(url, record, content_type='application/json')
        self.assertEqual(created.status_code, 201, created.content)
        page = self.client.get(url).json()
        self.assertIn(created.json()['id'], [row['version_id'] for row in page['records']])
        self.assertFalse(page['catalogue'])
        missing = self.client.post(url, {'action': 'bind_standard', 'case_revision': page['case_revision'],
            'version_id': created.json()['id'], 'key': 'CONFIGURATION-PENDING', 'evidence_id': self.source.pk,
            'note': 'Only the documented current procedure may be bound.'}, content_type='application/json')
        self.assertNotEqual(missing.status_code, 201)
    def test_idempotent_intake_and_cross_case_or_revision_references_rejected(self):
        self.start();old=self.work.pk
        self.assertEqual(change.start(self.actor,self.case.pk,'OTHER',self.cv.pk,self.inputs,'Same native business intent').pk,old)
        self.assertEqual(FactoryWork.objects.filter(case=self.case).count(),1)
        with self.assertRaises(ValidationError):change.start(self.actor,self.case.pk,'CHANGE-1',self.cv.pk,dict(self.inputs,authorization_id=999),'Controlled change')
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=old).update(status='verified')
    def test_normal_change_displays_current_required_roles_and_hides_unconfigured_refusal(self):
        from apps.pmo.changes import decide_change
        from tests.document_helpers import artifact

        self.start()
        self.assessments(cost=False, timeline=True, client=True)
        for role in ['Product', 'Engineering', 'Client']:
            decide_change(self.actor, self.case.pk, self.cv.pk, role, 'approve', self.source.pk,
                          'Synthetic decision for the exact current assessments', rev(self.case))
        self.client.force_login(self.actor)
        api = f'/api/v1/work/{self.work.pk}/change'
        projected = self.client.get(api).json()
        decisions = {item['role']: item for item in projected['decisions']}
        for role in ('Product', 'Engineering', 'Client'):
            self.assertEqual(decisions[role]['status'], 'Approved')
        self.assertNotIn('reject', decisions['Client']['verdicts'])
        for role in ('Engineering Lead', 'Security Manager'):
            self.assertEqual(decisions[role]['status'], 'Waiting')

        artifact(self.actor, self.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'Client', 'actions': ['reject']}]}, self.e['policy_decision'])
        updated = self.client.get(api).json()
        self.assertIn('reject', next(item for item in updated['decisions'] if item['role'] == 'Client')['verdicts'])
        posted = self.client.post(api, {'action': 'decide', 'role': 'Client', 'verdict': 'reject',
            'expected_revision': self.work.revision, 'case_revision': rev(self.case), 'change_version_id': self.cv.pk,
            'evidence': self.source.pk, 'note': 'The fictional client declined this exact revision.'},
            content_type='application/json')
        self.assertEqual(posted.status_code, 201, posted.content)
        refused = self.client.get(api).json()
        self.assertEqual(next(item for item in refused['decisions'] if item['role'] == 'Client')['status'], 'Rejected')
        self.assertFalse(refused['can_authorize'])
        self.assertIn('Change rejected', refused['finding'])
        self.assertIsNone(refused['authorization_id'])
        self.assertEqual(refused['authorization_choices'], [])
        self.assertFalse(refused['deployment_authorized'])
        factory_api.send(self, f'work/{self.work.pk}/change', {
            'action': 'authorize', 'change_version_id': self.cv.pk, 'commercial': None,
            'expected_revision': refused['expected_revision'], 'case_revision': refused['case_revision'],
        }, status=422)
        self.assertFalse(ChangeAuthorization.objects.filter(version=self.cv).exists())
        self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())
        self.assertEqual(list(self.cv.decisions.filter(role='Client').order_by('pk').values_list('verdict', flat=True)),
                         ['approve', 'reject'])

        self.assessments(cost=False, timeline=True, client=True)
        updated = self.client.get(api).json()
        self.assertEqual(next(item for item in updated['decisions'] if item['role'] == 'Client')['status'], 'Needs review')
    def test_emergency_holds_on_separate_native_route_without_ordinary_authorization(self):
        incident=add_evidence(self.actor,self.case.pk,'incident','Synthetic critical incident','synthetic:incident')
        v=log_change(self.actor,self.case.pk,'CR-001','Emergency','Production','Actual incident','Incident evidence',self.source.pk,rev(self.case),incident.pk)
        self.start(version=v);self.advance();self.assertIn('P61/P62',self.work.finding);self.assertFalse(ChangeAuthorization.objects.exists());self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())
    def test_standard_catalogue_is_not_invented(self):
        v=log_change(self.actor,self.case.pk,'CR-001','Standard','Delivery','Catalogue candidate','Owner evidence',self.source.pk,rev(self.case))
        self.start(version=v);self.advance();self.assertNotEqual(self.work.status,'verified');self.assertFalse(ChangeAuthorization.objects.exists())
    def test_revoked_source_reader_cannot_continue_or_read_console(self):
        self.start();Grant.objects.filter(case=self.case,user=self.actor,action='change.read').update(active=False)
        with self.assertRaises(PermissionDenied):change.source(self.work)
        self.client.force_login(self.actor)
        factory_api.read(self, f'work/{self.work.pk}', status=404)
        self.assertIn(self.client.get(f'/api/v1/work/{self.work.pk}/change').status_code, (403, 404))
    def test_changed_assessment_invalidates_authorization_and_no_draft_is_prepared(self):
        auth=self.authorized();self.start(auth)
        assess_change(self.actor,self.case.pk,self.cv.pk,'QA',False,False,False,self.source.pk,'Fresh owner assessment',rev(self.case))
        self.advance();self.assertIsNone(change.document(self.work,'notice'));self.assertNotEqual(self.work.status,'verified')
    def test_source_correction_does_not_reset_budget_and_history_is_retained(self):
        self.start();self.advance();spent=self.work.budget_used;head=self.work.source_head_id
        auth=self.authorized();self.work.refresh_from_db()
        change.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.cv.pk,dict(self.inputs,authorization_id=auth.pk),'Native human approval selected')
        self.work.refresh_from_db();self.assertEqual(self.work.budget_used,spent);self.assertNotEqual(self.work.source_head_id,head);self.assertTrue(self.work.activities.exists())
    def test_missing_preparer_is_precise_hold_without_authority_grant(self):
        auth=self.authorized();self.start(auth)
        Grant.objects.filter(case=self.case,user=self.actor,action='document.draft').update(active=False)
        self.advance();self.assertEqual(self.work.status,'owner_needed',self.work.finding);self.assertIsNone(change.document(self.work,'notice'))

    def test_lost_delivery_response_must_reconcile_original_effect_before_correction(self):
        from adapters.publications import PublicationTimeoutAfterAccept
        auth=self.authorized();self.start(auth);self.advance();self.review('notice')
        for _ in range(16):
            factory.run_once(self.work.pk,adapter=PublicationTimeoutAfterAccept());self.work.refresh_from_db()
            if PublicationJob.objects.filter(publication__factory_work=self.work,status='unknown').exists():break
        job=PublicationJob.objects.get(publication__factory_work=self.work);receipt=PublicationReceipt.objects.get(publication=job.publication)
        self.assertEqual(job.status,'unknown')
        with self.assertRaises(ValidationError):change.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.cv.pk,self.inputs,'No replacement while receipt is uncertain')
        from tests.factory_reconciliation_checks import assert_competing_claim_preserved
        assert_competing_claim_preserved(self, self.actor, self.work, job)
        change.cancel(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db();spent=self.work.budget_used
        change.reconcile(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db();job.refresh_from_db()
        self.assertEqual(job.status,'confirmed');self.assertEqual(self.work.status,'followup_needed');self.assertEqual(self.work.budget_used,spent)
        self.assertEqual(Publication.objects.filter(factory_work=self.work).count(),1);self.assertEqual(PublicationReceipt.objects.get(publication=job.publication).pk,receipt.pk)
        self.assertFalse(ChangeClosure.objects.exists())

    def test_returned_document_rework_retains_old_draft_and_requires_fresh_review(self):
        from tests.document_helpers import artifact
        artifact(self.actor,self.case,'D05.decision_action_matrix','schema:psl/decision-actions/v1',{'rules':[{'role':'PMO Lead','actions':['return']}]},self.e['policy_decision'])
        auth=self.authorized();self.start(auth);self.advance();v=change.document(self.work,'notice');spent=self.work.budget_used
        change.review(self.actor,self.work.pk,self.work.revision,rev(self.case),v.pk,'return','Human returned this exact report for correction')
        self.advance();self.assertEqual(change.document(self.work,'notice').pk,v.pk)
        change.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.cv.pk,self.inputs,'Reviewed redraft of returned exact document')
        self.advance();new=change.document(self.work,'notice');self.assertNotEqual(v.pk,new.pk);self.assertGreater(self.work.budget_used,spent)
        history = change.projection(self.actor, self.work)['document_history']
        self.assertIn(v.pk, [version for version, head in history])
        self.assertNotIn(new.pk, [version for version, head in history])
        self.client.force_login(self.actor)
        current = factory_api.read(self, f'work/{self.work.pk}/change')['documents']
        self.assertEqual([row['id'] for row in current], [new.pk])
        self.assertEqual(set(ChangeDocumentBinding.objects.filter(authorization=auth, purpose='notice')
                             .values_list('version_id', flat=True)), {v.pk, new.pk})
        self.assertFalse(Publication.objects.filter(version=v).exists());self.review('notice');self.advance()
        self.assertEqual(PublicationReceipt.objects.filter(publication__factory_work=self.work).count(),1)

    def test_exact_work_human_commands_and_configuration_console(self):
        self.start()
        self.client.force_login(self.actor)
        url = f'work/{self.work.pk}/change'
        page = factory_api.read(self, url)
        self.assertEqual(page['stage'], 'impact')
        self.assertIn('QA', page['assessors'])
        factory_api.send(self, url, {
            **factory_api.versions(self.work), 'action': 'assess', 'change_version_id': self.cv.pk,
            'contributor': 'QA', 'cost_impact': None, 'timeline_impact': False, 'client_facing': False,
            'evidence': self.source.pk, 'note': 'QA owner declares cost unknown', 'proof_upload': None,
            'effort_person_days': None, **native_tests.impact_fixture('QA'),
        }, status=201)
        self.assertIsNone(self.cv.assessments.get().cost_impact)
        self.work.refresh_from_db()
        with self.assertRaises(ValidationError):change.human_action(self.actor,self.work.pk,self.work.revision,rev(self.case),self.cv.pk+999,'authorize',{})
        config, profile = factory.profile(self.work)
        self.assertEqual(config.pk, self.profile.pk)
        for role in ('preparer_id', 'executor_id'):
            self.assertEqual(change.principal(self.work, profile, role), self.actor)
        from apps.policy.execution_settings import FIELD_LABELS
        settings = factory_api.read(self, f'setup/{self.case.pk}/execution-settings')['items']
        row = next(item for item in settings if item['line'] == change.DEFINITION)
        self.assertCountEqual([item['field'] for item in row['people']],
                              [FIELD_LABELS['preparer_id'], FIELD_LABELS['executor_id']])

    def test_unobserved_publication_cannot_bind_to_factory_work(self):
        from apps.pmo.change_execution import draft_change_document
        auth=self.authorized();self.start(auth);self.advance()
        foreign=draft_change_document(self.actor,self.case.pk,auth.pk,self.template.pk,'notice',rev(self.case))
        with self.assertRaises(ValidationError):change.publication_scope(self.actor,self.case,foreign,self.work.pk)

    def test_withdrawn_decision_authority_invalidates_selected_authorization(self):
        auth=self.authorized();self.start(auth)
        Grant.objects.filter(case=self.case,user=self.actor,action='change.decide').update(active=False)
        self.advance();self.assertIsNone(change.document(self.work,'notice'));self.assertNotEqual(self.work.status,'verified')

    def reserve_notice(self):
        auth=self.authorized();self.start(auth);self.advance();self.review('notice')
        for _ in range(10):
            factory.run_once(self.work.pk);self.work.refresh_from_db()
            job=PublicationJob.objects.filter(publication__factory_work=self.work,status='pending').first()
            if job:return job
        self.fail('Expected reserved, undispatched native notice')

    def test_cancelled_undelivered_publication_permits_explicit_same_source_redraft(self):
        job=self.reserve_notice();old=change.document(self.work,'notice');spent=self.work.budget_used
        change.operate(self.actor,self.work.pk,self.work.revision,rev(self.case),job.pk,'cancel','Human stops this undispatched exact document');self.work.refresh_from_db()
        change.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.cv.pk,self.inputs,'Explicit human request for fresh reviewed package after cancellation')
        self.advance();new=change.document(self.work,'notice');self.assertNotEqual(old.pk,new.pk);self.review('notice');self.advance()
        job.refresh_from_db();self.assertEqual(job.status,'cancelled');self.assertFalse(PublicationReceipt.objects.filter(publication=job.publication).exists())
        self.assertEqual(PublicationReceipt.objects.filter(publication__factory_work=self.work).count(),1);self.assertGreater(self.work.budget_used,spent)

    def test_stopped_pending_delivery_exposes_cancel_only_and_settled_restart(self):
        job=self.reserve_notice();change.cancel(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db();self.assertEqual(self.work.status,'waiting_effect')
        self.client.force_login(self.actor)
        url = f'work/{self.work.pk}/change'
        held = next(item for item in change.projection(self.actor, self.work)['jobs'] if item.pk == job.pk)
        self.assertTrue(held.can_operate)
        self.assertFalse(held.can_retry)
        page = factory_api.read(self, url)
        self.assertEqual([(row['id'], row['can_retry']) for row in page['jobs']], [(job.pk, False)])
        self.assertFalse(page['can_restart'])
        factory_api.send(self, url, {
            **factory_api.versions(self.work), 'action': 'operate_delivery', 'change_version_id': self.cv.pk,
            'job_id': job.pk, 'operation': 'cancel', 'reason': 'Stop original undispatched effect',
        }, status=201)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'cancelled')
        self.assertTrue(factory_api.read(self, url)['can_restart'])
        head, spent = self.work.source_head_id, self.work.budget_used
        factory_api.send(self, url, {
            **factory_api.versions(self.work), 'action': 'restart', 'change_version_id': self.cv.pk,
            'reason': 'Fresh explicit preparation instruction after settled stop',
        }, status=201)
        self.work.refresh_from_db()
        self.assertFalse(self.work.cancel_requested)
        self.assertNotEqual(self.work.source_head_id, head)
        self.assertEqual(self.work.budget_used, spent)
        self.advance();self.review('notice');self.advance();self.assertEqual(PublicationReceipt.objects.filter(publication__factory_work=self.work).count(),1)
