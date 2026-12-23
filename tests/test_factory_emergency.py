"""Native P61/P62 station connection; only outward publication transport is mocked."""
import json
from tests import current_factory_checks as factory_api
from pathlib import Path
from unittest.mock import patch
from tests.test_authority_recovery import RecoveryFixture
from datetime import timedelta,datetime
from django.test import TestCase
from django.utils import timezone
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import DatabaseError,transaction
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.documents.controlled import register_template
from apps.documents.models import Publication,PublicationReceipt,PublicationJob
from apps.pmo.models import EmergencyAuthorization,EmergencyOutcome,EmergencyRetrospectiveRecord,ChangeClosure
from apps.pmo import emergencies as native
from apps.workflows import factory,factory_emergency as emergency
from apps.workflows.models import FactoryWork
from tests import test_emergencies as native_tests
from tests.helpers import rev
from tests.document_helpers import artifact

class FactoryEmergencyTests(native_tests.EmergencyFixture,TestCase):
    def setUp(self):
        super().setUp()
        self.template=register_template(self.actor,self.case.pk,'Emergency retrospective report',{'document_type':'project_artifact','required_fields':['executive_summary','status'],'audience_fields':{'client': ['executive_summary', 'status', 'next_steps', 'scope', 'timeline', 'risks', 'dependencies'],'internal':['executive_summary','status','next_steps']}},self.e['policy_decision'].pk,rev(self.case))
        artifact(self.actor,self.case,'D11.template_storage_retention_rules','schema:psl/document-storage/v1',{'template_ids':[self.template.pk],'repository':'internal-versioned','retention_days':30},self.e['policy_decision'])
        value=json.loads(Path('fixtures/factory-emergency.json').read_text());value.pop('classification');value.update(preparer_id=self.actor.pk,executor_id=self.actor.pk)
        config=draft_operator_policy(self.actor,self.case.pk,'OPS.factory_emergency_execution',value,self.e['policy_decision'].pk,timezone.now())
        transition(self.actor,config.pk,'validated');transition(self.actor,config.pk,'active')
        self.inputs={'template_id':self.template.pk,'authorization_id':None,'outcome_id':None,'audience':'client'}
    def configure_long_clock_fixture(self):
        value=json.loads(Path('fixtures/factory-emergency.json').read_text());value.pop('classification')
        value.update(preparer_id=self.actor.pk,executor_id=self.actor.pk,max_age_seconds=604800)
        config=draft_operator_policy(self.actor,self.case.pk,'OPS.factory_emergency_execution',value,self.e['policy_decision'].pk,timezone.now())
        transition(self.actor,config.pk,'validated');transition(self.actor,config.pk,'active')
    def start_work(self,auth=None,actual=None):
        self.inputs.update(authorization_id=auth.pk if auth else None,outcome_id=actual.pk if actual else None)
        self.work=emergency.start(self.actor,self.case.pk,'EMERGENCY-1',self.profile.pk,self.inputs,'Emergency evidence and retrospective',rev(self.case));return self.work
    def select(self,auth=None,actual=None):
        self.work.refresh_from_db();self.inputs.update(authorization_id=auth.pk if auth else None,outcome_id=actual.pk if actual else None)
        emergency.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.profile.pk,self.inputs,'Human explicitly selects exact native evidence');self.work.refresh_from_db()
    def advance(self):factory.run_until_wait(self.work.pk);self.work.refresh_from_db()
    def human(self,action,**values):
        self.work.refresh_from_db();return emergency.human_action(self.actor,self.work.pk,self.work.revision,rev(self.case),self.profile.pk,action,values)
    def ready_work(self,mode='coexist'):
        auth=self.authorized(mode);actual=self.outcome(auth);self.clocks();self.reviewed(actual)
        if mode=='defer':self.glpi()
        record=native.reconcile_retrospective(self.actor,self.case.pk,actual.pk,rev(self.case));self.start_work(auth,actual);return auth,actual,record
    def review_report(self):
        self.work.refresh_from_db();v=emergency.document(self.work);self.assertIsNotNone(v,self.work.finding)
        emergency.review(self.actor,self.work.pk,self.work.revision,rev(self.case),v.pk,'approve','Actual human outward review of exact retrospective report')
    def finish_report(self):
        self.advance();self.review_report();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        proof=emergency.verify(self.work);self.assertFalse(proof['deployment_dispatched']);self.assertFalse(proof['ordinary_change_closed']);self.assertTrue(proof['authorization_preceded_implementation']);self.assertEqual(len(proof['receipt_ids']),1);self.assertFalse(ChangeClosure.objects.exists());return proof

    def test_full_human_preauthorization_actual_capture_review_retrospective_and_report(self):
        self.start_work();self.advance();self.assertFalse(EmergencyAuthorization.objects.exists());self.assertFalse(EmergencyOutcome.objects.exists())
        self.policies('coexist');self.glpi()
        for role in ['Incident Lead','Engineering Lead','CTO']:
            self.human('preauthorization_decision',role=role,authority_role='Engineering Lead',verdict='approve',evidence=self.decision.pk,note='Actual prescribed human preauthorization decision')
        auth = self.human('authorize')
        self.work.refresh_from_db()
        self.assertEqual(emergency.source(self.work, self.actor)[1]['inputs']['authorization_id'], auth.pk)
        self.advance()
        self.assertEqual(emergency.report(self.work)['stage'], 'implementation')
        self.client.force_login(self.actor)
        api = f'/api/v1/work/{self.work.pk}/emergency'
        def record(action, **fields):
            options = self.client.get(api)
            self.assertEqual(options.status_code, 200, options.content)
            current = options.json()
            result = self.client.post(api, {'action': action, 'profile_id': self.profile.pk,
                'expected_revision': current['expected_revision'], 'case_revision': current['case_revision'],
                **fields}, content_type='application/json')
            self.assertEqual(result.status_code, 201, result.content)
            return result.json()['record_id']
        authorised=self.client.get(api).json()
        self.assertEqual(authorised['authorization_id'],auth.pk)
        self.assertNotIn('authorize',authorised['actions'])
        self.assertIn('capture_outcome',authorised['actions'])
        fields={'action':'capture_outcome','expected_revision':self.work.revision,'case_revision':rev(self.case),
                'profile_id':self.profile.pk,'implemented_at':timezone.now().isoformat(),'evidence_id':self.implementation.pk,
                'note':'Human records actual external implementation, not a dispatch request'}
        wrong=self.client.post(f'/api/v1/work/{self.work.pk}/invoice-stations/approve',fields,content_type='application/json')
        self.assertEqual(wrong.status_code,422,wrong.content)
        factory_api.send(self, f'work/{self.work.pk}/reviews', fields, status=422)
        naive=self.client.post(api,{**fields,'implemented_at':timezone.now().replace(tzinfo=None).isoformat()},
                               content_type='application/json')
        self.assertEqual(naive.status_code,422,naive.content)
        self.assertFalse(EmergencyOutcome.objects.exists())
        recorded = record('capture_outcome', implemented_at=fields['implemented_at'],
                          evidence_id=self.implementation.pk, note=fields['note'],
                          customers_affected=3, side_effects='A temporary delay in sign-in')
        actual=EmergencyOutcome.objects.get(pk=recorded, profile=self.profile);self.assertGreaterEqual(actual.implemented_at,auth.created_at)
        selected = self.client.get(api).json()
        self.assertEqual((selected['authorization_id'], selected['outcome_id']), (auth.pk, actual.pk))
        self.clocks()
        self.assertEqual(self.client.get(api).json()['outcome_impact'],
                         {'customers_affected': 3, 'side_effects': 'A temporary delay in sign-in'})
        record('record_review', evidence_id=self.review_evidence.pk, note='Actual human post-implementation review')
        for role in ['Product', 'Engineering Lead']:
            record('retrospective_decision', role=role, verdict='approve', evidence_id=self.decision.pk,
                   note='Actual review-bound retrospective decision')
        retrospective = record('reconcile_retrospective')
        proof=self.finish_report();self.assertEqual(proof['retrospective_record'],retrospective)
        before=self.work.revision
        completed=self.client.get(api).json()
        self.assertEqual(completed['outcome_id'],actual.pk)
        self.assertEqual(completed['receipt_ids'],proof['receipt_ids'])
        self.assertEqual(completed['document_version_id'],proof['document_version'])
        self.work.refresh_from_db();self.assertEqual(self.work.revision,before)
        self.assertTrue(self.work.activities.filter(kind='ACT04',status='succeeded').exists())
        readback = self.client.get(f'/api/v1/work/{self.work.pk}')
        self.assertEqual(readback.status_code, 200, readback.content)
        self.assertEqual(readback.json()['state'], 'verified')

    def test_current_cto_refusal_holds_preauthorization_and_preserves_actual_outcome_capture(self):
        from tests.document_helpers import artifact

        self.policies('coexist')
        artifact(self.actor, self.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'CTO', 'actions': ['reject']}]}, self.e['policy_decision'])
        self.start_work()
        self.client.force_login(self.actor)
        api = f'/api/v1/work/{self.work.pk}/emergency'
        current = self.client.get(api).json()
        cto = next(option for option in current['options'] if option['role'] == 'CTO')
        self.assertEqual(cto['authority_role'], 'CTO')
        self.assertIn('reject', cto['verdicts'])

        def command(action, **fields):
            self.work.refresh_from_db()
            return self.client.post(api, {'action': action, 'expected_revision': self.work.revision,
                'case_revision': rev(self.case), 'profile_id': self.profile.pk, **fields}, content_type='application/json')

        decision = {'role': 'CTO', 'authority_role': 'CTO', 'verdict': 'reject', 'evidence_id': self.decision.pk,
                    'note': 'Synthetic impact review refused the proposed rollback'}
        response = command('preauthorization_decision', **decision)
        self.assertEqual(response.status_code, 201, response.content)
        refusal_id = response.json()['record_id']
        self.assertEqual(command('preauthorization_decision', **decision).status_code, 422)
        refused = self.client.get(api).json()
        self.assertEqual(refused['stage'], 'refused')
        self.assertNotIn('authorize', refused['actions'])
        self.assertIn('capture_outcome', refused['actions'])
        self.assertIn({'id':refusal_id,'verdict':'reject','role':'CTO','authority_role':'CTO'},refused['decisions'])
        self.assertIsNone(refused['authorization_id'])
        with self.assertRaises(ValidationError):
            self.human('authorize')
        response = command('capture_outcome', implemented_at=timezone.now().isoformat(), evidence_id=self.implementation.pk,
                           note='Synthetic implementation occurred despite refusal')
        self.assertEqual(response.status_code, 201, response.content)
        actual = EmergencyOutcome.objects.get(pk=response.json()['record_id'])
        self.assertIsNone(actual.authorization_id)
        self.assertFalse(EmergencyAuthorization.objects.exists())
        self.assertFalse(PublicationReceipt.objects.filter(publication__factory_work=self.work).exists())

    def test_reviewed_report_waits_for_its_audience_and_reuses_the_approval(self):
        from apps.policy.services import register_reference
        from tests.helpers import activate

        auth, actual, _ = self.ready_work()
        self.inputs['audience'] = 'internal'
        self.select(auth, actual)
        self.advance()
        version = emergency.document(self.work)
        self.assertIsNotNone(version)
        self.client.force_login(self.actor)
        api = f'/api/v1/work/{self.work.pk}'
        readback = self.client.get(api + '/emergency')
        self.assertEqual(readback.status_code, 200, readback.content)
        prepared = readback.json()
        self.assertEqual(prepared['document_version_id'], version.pk)
        decision = self.client.post(api + '/reviews', {'kind': 'document',
            'expected_revision': prepared['expected_revision'], 'case_revision': prepared['case_revision'],
            'version_id': version.pk, 'verdict': 'approve', 'note': 'Review the exact Emergency retrospective report'},
            content_type='application/json')
        self.assertEqual(decision.status_code, 200, decision.content)
        self.advance()
        self.client.force_login(self.actor)
        self.assertIn('Report delivery needs setup. No configured recipients for the intended audience',self.work.finding)
        self.assertIn('Report delivery needs setup. No configured recipients for the intended audience',
                      factory_api.read(self, f'work/{self.work.pk}')['next_step'])
        self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())
        self.assertEqual(self.client.get(api + '/emergency').json()['receipt_ids'], [])
        approved = version.reviews.get(verdict='approve')
        receiver, _ = Grant.objects.get_or_create(case=self.case, user=self.actor, action='document.receive:internal')
        self.assertTrue(receiver.active)
        reference = register_reference(self.actor, self.case.pk, 'sample:emergency-internal',
                                       'schema:psl/document-recipient/v1',
                                       {'audience': 'internal', 'user_id': self.actor.pk}, self.e['policy_decision'].pk)
        activate(self.actor, self.case, 'D11.recipient_grant_refs', ['commercial:recipient', reference.ref],
                 self.e['policy_decision'])
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        publication = Publication.objects.get(factory_work=self.work)
        self.assertEqual((publication.version_id, publication.review_id), (version.pk, approved.pk))
        self.assertEqual(PublicationReceipt.objects.get(publication=publication).recipient_id, self.actor.pk)
        self.assertEqual(self.client.get(api + '/emergency').json()['receipt_ids'],
                         [PublicationReceipt.objects.get(publication=publication).pk])

    def test_station_pages_read_the_fix_the_outcome_and_the_drafted_report_and_the_pdf_is_that_report(self):
        # 10 Dec 2026 (L12 boards): words the station pages show, read only, and the report's PDF from the drafted version
        from apps.core.models import Evidence

        auth, actual, _ = self.ready_work()
        self.client.force_login(self.actor)
        api = f'/api/v1/work/{self.work.pk}/emergency'
        before = self.client.get(api).json()
        self.assertEqual((before['module'], before['plan']), (self.cv.module, self.cv.description))
        self.assertEqual(before['incident'], Evidence.objects.get(pk=self.cv.incident_id).body)
        self.assertIsNone(before['report'])
        self.assertEqual(self.client.get(api + '/report.pdf').status_code, 404)    # nothing is drafted yet
        self.advance()
        version = emergency.document(self.work)
        self.assertIsNotNone(version, self.work.finding)
        data = self.client.get(api).json()
        self.assertEqual(data['outcome_note'], actual.note)
        self.assertEqual(datetime.fromisoformat(data['implemented_at']), actual.implemented_at.replace(microsecond=actual.implemented_at.microsecond // 1000 * 1000))
        self.assertEqual(data['report']['title'], version.document.title)
        self.assertEqual([s['heading'] for s in data['report']['sections']], [s['heading'] for s in version.payload['sections']])
        self.assertEqual(data['report']['pdf_url'], api + '/report.pdf')
        pdf = self.client.get(data['report']['pdf_url'])
        self.assertEqual((pdf.status_code, pdf['Content-Type']), (200, 'application/pdf'))
        self.assertTrue(pdf.content.startswith(b'%PDF-'))
        self.assertEqual(pdf['Content-Disposition'], f'attachment; filename="emergency-report-v{version.number}.pdf"')
        # a reader who may not read documents gets neither the words nor the file
        Grant.objects.filter(case=self.case, user=self.actor, action='document.read').update(active=False)
        self.assertIsNone(self.client.get(api).json()['report'])
        self.assertIn(self.client.get(api + '/report.pdf').status_code, (403, 404))
        # and one who may not read the emergency gets neither the fix nor the incident
        Grant.objects.filter(case=self.case, user=self.actor, action='emergency.read').update(active=False)
        self.assertIn(self.client.get(api + '/report.pdf').status_code, (403, 404))

    def test_replace_policy_is_explicit_and_report_never_grants_deployment_or_ordinary_closure(self):
        auth,actual,record=self.ready_work('replace');self.assertEqual(auth.snapshot['glpi'],[]);proof=self.finish_report();self.assertEqual(proof['retrospective_status'],record.snapshot['status'])

    def test_deferred_glpi_holds_retrospective_only_until_real_native_gate_evidence(self):
        auth=self.authorized('defer');actual=self.outcome(auth);self.clocks();self.reviewed(actual);self.start_work(auth,actual);self.advance()
        self.assertIn('GLPI',self.work.finding);self.assertIsNone(emergency.document(self.work));self.assertFalse(EmergencyRetrospectiveRecord.objects.exists())
        self.glpi();self.human('reconcile_retrospective');self.finish_report()

    def test_actual_late_unauthorized_outcome_is_retained_and_cannot_be_repaired_retroactively(self):
        actual=self.outcome(implemented=timezone.now()-timedelta(days=3));self.clocks();self.reviewed(actual);self.start_work(actual=actual);self.advance()
        status=emergency.report(self.work);self.assertTrue(status['timing']['log_late']);self.assertFalse(status['authorization_preceded_implementation']);self.assertIn('cannot replace',self.work.finding)
        self.assertIsNone(emergency.document(self.work));self.assertFalse(EmergencyRetrospectiveRecord.objects.exists())
        with self.assertRaises(ValidationError):self.human('authorize')
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        self.client.force_login(self.actor)
        observed=self.client.get(f'/api/v1/work/{self.work.pk}/emergency').json()
        self.assertEqual(observed['outcome_id'],actual.pk)
        self.assertIsNone(observed['authorization_id'])
        self.assertNotIn('authorize',observed['actions'])
        self.assertNotIn('preauthorization_decision',observed['actions'])
        self.assertNotIn('capture_outcome',observed['actions'])
        self.assertEqual(observed['options'],[])

    def test_future_capture_and_wrong_profile_selection_rejected_without_creating_outcome(self):
        self.start_work()
        with self.assertRaises(ValidationError):self.human('capture_outcome',implemented_at=timezone.now()+timedelta(hours=1),evidence=self.implementation.pk,note='Future values cannot attest an actual event')
        self.assertFalse(EmergencyOutcome.objects.exists())
        with self.assertRaises(ValidationError):emergency.start(self.actor,self.case.pk,'WRONG',self.profile.pk,dict(self.inputs,authorization_id=999),'Foreign authority')

    def test_withdrawn_preauthorizer_grant_holds_report_without_erasing_actual_outcome(self):
        auth,actual,record=self.ready_work();Grant.objects.filter(case=self.case,user=self.actor,action='emergency.decide').update(active=False)
        self.advance();self.assertIsNone(emergency.document(self.work));self.assertNotEqual(self.work.status,'verified');self.assertTrue(EmergencyOutcome.objects.filter(pk=actual.pk).exists())

    def test_lost_report_response_reconciles_original_receipt_before_any_replacement(self):
        from adapters.publications import PublicationTimeoutAfterAccept
        self.ready_work();self.advance();self.review_report()
        for _ in range(15):
            factory.run_once(self.work.pk,adapter=PublicationTimeoutAfterAccept());self.work.refresh_from_db()
            if PublicationJob.objects.filter(publication__factory_work=self.work,status='unknown').exists():break
        job=PublicationJob.objects.get(publication__factory_work=self.work);receipt=PublicationReceipt.objects.get(publication=job.publication);self.assertEqual(job.status,'unknown')
        with self.assertRaises(ValidationError):emergency.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.profile.pk,self.inputs,'Cannot replace unresolved effect')
        from tests.factory_reconciliation_checks import assert_competing_claim_preserved
        assert_competing_claim_preserved(self, self.actor, self.work, job)
        emergency.cancel(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db();spent=self.work.budget_used
        emergency.reconcile(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db();job.refresh_from_db()
        self.assertEqual(job.status,'confirmed');self.assertEqual(self.work.status,'followup_needed');self.assertEqual(self.work.budget_used,spent);self.assertEqual(PublicationReceipt.objects.get(publication=job.publication).pk,receipt.pk);self.assertEqual(Publication.objects.filter(factory_work=self.work).count(),1)

    def test_returned_report_requires_explicit_source_review_and_new_native_document(self):
        artifact(self.actor,self.case,'D05.decision_action_matrix','schema:psl/decision-actions/v1',{'rules':[{'role':'PMO Lead','actions':['return']}]},self.e['policy_decision'])
        self.ready_work();self.advance();v=emergency.document(self.work);emergency.review(self.actor,self.work.pk,self.work.revision,rev(self.case),v.pk,'return','Actual outward report needs a reviewed replacement')
        self.advance();emergency.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.profile.pk,self.inputs,'Human explicitly requests replacement of returned report');self.advance();new=emergency.document(self.work);self.assertNotEqual(v.pk,new.pk);self.review_report();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)

    def test_post_reconciliation_authority_recovery_replaces_report_and_invalidation_holds(self):
        auth,actual,record=self.ready_work();RecoveryFixture.recovery_policy(self)
        self.advance();old=emergency.document(self.work);original=dict(record.snapshot)
        Grant.objects.filter(case=self.case,user=self.actor,action='emergency.decide').update(active=False)
        request=RecoveryFixture.request(self,actual);recovery=RecoveryFixture.approve(self,request)
        emergency.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.profile.pk,self.inputs,'Current human recovery requires newly reviewed report')
        self.finish_report();self.assertNotEqual(emergency.document(self.work).pk,old.pk)
        record.refresh_from_db();self.assertEqual(record.snapshot,original);self.assertNotEqual(record.snapshot.get('authority_recovery_id'),recovery.pk)
        Grant.objects.filter(case=self.case,user=self.actor,action='authority.decide').update(active=False)
        with self.assertRaises(PermissionDenied):emergency.verify(self.work)
        self.assertTrue(emergency.projection(self.actor,self.work)['readiness_changed'])

    def test_deadline_passing_after_reconciliation_preserves_original_completion(self):
        self.configure_long_clock_fixture();auth,actual,record=self.ready_work();original=dict(record.snapshot)
        later=datetime.fromisoformat(record.snapshot['timing']['retrospective_due_at'])+timedelta(hours=1)
        with patch('django.utils.timezone.now',return_value=later):
            self.finish_report()
        record.refresh_from_db();self.assertEqual(record.snapshot,original);self.assertEqual(record.snapshot['status'],'evidenced_on_time')

    def test_authorized_late_retrospective_keeps_exception_status(self):
        self.configure_long_clock_fixture();auth=self.authorized();actual=self.outcome(auth);self.clocks()
        later=datetime.fromisoformat(native.timing(self.case,actual)['retrospective_due_at'])+timedelta(hours=1)
        with patch('django.utils.timezone.now',return_value=later):
            self.reviewed(actual);record=native.reconcile_retrospective(self.actor,self.case.pk,actual.pk,rev(self.case))
            self.start_work(auth,actual);proof=self.finish_report()
        self.assertEqual(record.snapshot['status'],'completed_with_lateness_exception');self.assertEqual(proof['retrospective_status'],record.snapshot['status'])

    def test_changed_recipient_policy_and_current_profile_hold_existing_verification(self):
        from tests.helpers import activate
        from apps.policy.services import active_component,register_reference
        from django.contrib.auth import get_user_model
        self.ready_work();self.finish_report()
        current=active_component('D11.recipient_grant_refs',self.case)
        recipient=get_user_model().objects.create_user('new-emergency-recipient')
        Grant.objects.create(case=self.case,user=recipient,action='document.receive:client')
        reference=register_reference(self.actor,self.case.pk,'emergency:new-recipient','schema:psl/document-recipient/v1',{'audience':'client','user_id':recipient.pk},self.e['policy_decision'].pk)
        activate(self.actor,self.case,'D11.recipient_grant_refs',current.envelope['value']+[reference.ref],self.e['policy_decision'])
        with self.assertRaises(ValidationError):emergency.verify(self.work)
        native.capture_profile(self.actor,self.case.pk,self.cv.pk,self.candidate.pk,True,False,self.classification.pk,'New incident facts require their own native source',rev(self.case))
        with self.assertRaisesMessage(ValidationError,'profile changed'):emergency.source(self.work)

    def test_profile_settings_and_private_work_read_boundary(self):
        self.start_work();self.client.force_login(self.actor)
        _,settings=factory.profile(self.work)
        self.assertEqual(settings['preparer_id'], self.actor.pk)
        self.assertEqual(emergency.principal(self.work,settings,'preparer_id'),self.actor)
        url=f'/api/v1/work/{self.work.pk}/emergency'
        self.assertEqual(self.client.get(url).json()['profile_id'],self.profile.pk)
        Grant.objects.filter(case=self.case,user=self.actor,action='emergency.read').update(active=False)
        with self.assertRaises(PermissionDenied):emergency.source(self.work)
        self.assertIn(self.client.get(url).status_code,(403,404))
        factory_api.read(self, f'work/{self.work.pk}', status=404)
