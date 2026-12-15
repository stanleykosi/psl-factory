"""Native restricted payroll factory integration; requires accepted payroll schema."""
from tests import current_factory_checks as factory_api
import json
from datetime import timedelta
from pathlib import Path
from django.test import TestCase
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction,DatabaseError,connection
from django.utils import timezone
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.finance import payroll as native
from apps.finance.payroll_models import PayrollPublication,PayrollReportReceipt
from apps.finance.hrfinance_models import HRHandoffRecord
from apps.workflows import factory,factory_payroll as payroll
from apps.workflows.models import FactoryWork,FactoryAttempt
from tests.payroll_helpers import fixture,approve,capture
from tests.helpers import rev


def counts_without_report(self):
    # The reader still holds payroll.read for progress counts.
    response = factory_api.read(self, f'work/{self.work.pk}')
    self.assertEqual(response['status_label'], 'Totals only')
    for key in ('receipt_id', 'report_id', 'by_bu', 'employee_id', 'E001', 'E002', 'BASIC', 'BU-A'):
        self.assertNotIn(key, str(response))
    self.assertIsNone(response['aggregate'])
    self.assertIsNone(response['output_url'])


class FactoryPayrollTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.f=fixture();f=cls.f
        value=json.loads(Path('fixtures/factory-payroll.json').read_text());value.pop('classification')
        p=draft_operator_policy(f['owner'],f['case'].pk,'OPS.factory_payroll_execution',value,f['e']['policy_decision'].pk,timezone.now())
        transition(f['owner'],p.pk,'validated');transition(f['owner'],p.pk,'active')
        Grant.objects.create(case=f['case'],user=f['manager'],action='factory.read')
    def rowsets(self):
        tables=[name for name in connection.introspection.table_names() if name.startswith(('core_','finance_','workflows_','agents_','policy_','pmo_','documents_','identity_'))]
        result={}
        with connection.cursor() as cursor:
            for name in tables:
                cursor.execute("SELECT count(*), md5(COALESCE(string_agg(row_to_json(t)::text, chr(10) ORDER BY row_to_json(t)::text),'')) FROM "+connection.ops.quote_name(name)+' t')
                result[name]=cursor.fetchone()
        return result
    def start(self,hr=True):
        f=self.f;self.inputs={'input_ids':[i.pk for i in f['inputs']],'hr_snapshot_id':f['hr'].pk if hr else None}
        self.work=payroll.start(f['preparer'],f['case'].pk,'PAYROLL-1',f['request'].pk,self.inputs,'September staff-cost work',rev(f['case']));return self.work
    def advance(self):factory.run_until_wait(self.work.pk);self.work.refresh_from_db();return self.work
    def pipeline(self):
        f=self.f;self.start();self.advance();self.assertEqual(payroll.report(self.work)['stage'],'input_review')
        for i in f['inputs']:approve(f,i)
        for stage in ['combine','match','aggregate']:
            self.advance();r=payroll.run(self.work,stage);self.assertIsNotNone(r,self.work.finding);approve(f,r)
        self.advance();self.assertEqual(payroll.report(self.work)['stage'],'publish');self.assertFalse(PayrollPublication.objects.exists())
        p=payroll.human_action(f['preparer'],self.work.pk,self.work.revision,rev(f['case']),'publish',{})
        self.advance();self.assertNotEqual(self.work.status,'verified');return p
    def test_complete_native_path_requires_reviews_human_publication_and_actual_recipient_receipt(self):
        f=self.f;p=self.pipeline();self.assertFalse(PayrollReportReceipt.objects.exists())
        payroll.human_action(f['manager'],self.work.pk,self.work.revision,rev(f['case']),'receive',{'publication_id':p.pk})
        self.advance();self.assertEqual(self.work.status,'verified',self.work.finding);result=payroll.verify(self.work)
        self.assertEqual(result['publication'],p.pk);self.assertEqual(len(result['receipt_ids']),1);self.assertFalse(result['hr_written'])
        self.assertEqual(native.read_publication(f['manager'],p.pk)['by_bu'],{'BU-A':'250.00'});self.assertEqual(connection.vendor,'postgresql')
        text=json.dumps(list(FactoryAttempt.objects.filter(activity__work=self.work).values('observation','result')))
        for secret in ['E001','E002','employee_id','effective_from','BASIC']:self.assertNotIn(secret,text)

    def test_api_start_choices_follow_current_exact_hr_recipient_and_start(self):
        f = self.f
        self.client.force_login(f['preparer'])
        url = f'/api/v1/projects/{f["case"].pk}/payroll/requests/{f["request"].pk}/start-choices'
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.content)
        choices = response.json()
        self.assertEqual({item['id'] for item in choices['inputs']}, {item.pk for item in f['inputs']})
        self.assertEqual([item['id'] for item in choices['hr_snapshots']], [f['hr'].pk])
        self.assertNotContains(response, 'E001')
        payload = {'line': payroll.DEFINITION, 'case_id': str(f['case'].pk), 'case_revision': choices['case_revision'],
                   'idempotency_key': 'API matching payroll',
                   'background': False, 'intake': {'request_id': f['request'].pk,
                       'inputs': {'input_ids': [item['id'] for item in choices['inputs']], 'hr_snapshot_id': f['hr'].pk}}}
        response = self.client.post('/api/v1/work', payload, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        Grant.objects.filter(case=f['case'], user=f['preparer'], action='hrfinance.snapshot.read').update(active=False)
        self.assertEqual(self.client.get(url).json()['hr_snapshots'], [])
    def test_focused_reviews_bind_each_subject_and_publication_has_recipient_status(self):
        self.start();self.advance();f=self.f
        url = f'work/{self.work.pk}/payroll-operations'
        self.client.force_login(f['reviewer'])
        subjects = factory_api.read(self, url)['review']['subjects']
        self.assertCountEqual([item['subject_id'] for item in subjects], [item.pk for item in f['inputs']])
        work_api = f'/api/v1/work/{self.work.pk}'

        def approve_on_screen(kind,item):
            payload={'action':'review','kind':kind,'subject_id':item.pk,'evidence_id':f['e']['payroll_review'].pk,
                     'verdict':'approve','operation_key':f'http-{kind}-{item.pk}','revision':self.work.revision,
                     'case_revision':rev(f['case'])}
            factory_api.send(self, url, payload, status=422)
            response = self.client.post(work_api + '/reviews', {
                'kind': 'payroll', 'subject': kind, 'subject_id': item.pk,
                'expected_revision': self.work.revision, 'case_revision': rev(f['case']),
                'verdict': 'approve', 'operation_key': payload['operation_key'],
                'evidence_id': payload['evidence_id'], 'note': 'Synthetic independent payroll review.',
            }, content_type='application/json')
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(item.reviews.get(verdict='approve').pk, response.json()['review_id'])
        for item in f['inputs']:approve_on_screen('input',item)
        for stage in ('combine', 'match', 'aggregate'):
            self.advance()
            run = payroll.run(self.work, stage)
            subjects = factory_api.read(self, url)['review']['subjects']
            self.assertIn(('run', run.pk), [(s['subject'], s['subject_id']) for s in subjects])
            approve_on_screen('run', run)
        self.client.force_login(f['preparer'])
        self.assertTrue(factory_api.row(f['preparer'], self.work)['payroll']['can_publish'])
        saved = self.client.post(work_api + '/payroll-operations', {
            'action': 'publish', 'expected_revision': self.work.revision, 'case_revision': rev(f['case']),
        }, content_type='application/json')
        self.assertEqual(saved.status_code, 200, saved.content)
        report=payroll.publication(self.work)
        self.assertEqual(report.pk, saved.json()['record_id'])
        self.assertFalse(PayrollReportReceipt.objects.filter(publication=report).exists())
        self.assertEqual(factory_api.read(self, url)['stage'], 'receipt')
        self.client.force_login(f['manager'])
        recipient = factory_api.read(self, f'work/{self.work.pk}')
        self.assertIsNone(recipient['aggregate']['receipt_id'])
        self.assertEqual(recipient['actions'], [])
        factory_api.read(self, url, status=403)
        FactoryWork.objects.filter(pk=self.work.pk).update(revision=self.work.revision+1,lease_until=timezone.now()+timedelta(minutes=1))
        readback = self.client.get(f'/api/v1/projects/{f["case"].pk}/payroll/reports/{report.pk}')
        self.assertEqual(readback.status_code, 200, readback.content)
        self.assertTrue(readback.json()['can_acknowledge'])
        self.assertNotContains(readback, 'E001')
        received = self.client.post(work_api + '/aggregate-receipt', {'publication_id': report.pk},
                                    content_type='application/json')
        self.assertEqual(received.status_code, 200, received.content)
        self.assertEqual(PayrollReportReceipt.objects.get(publication=report, actor=f['manager']).pk,
                         received.json()['receipt_id'])
        FactoryWork.objects.filter(pk=self.work.pk).update(lease_until=None)
        self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        receipt = self.client.get(work_api).json()
        self.assertEqual((receipt['state'], receipt['aggregate']['receipt_id']), ('verified', received.json()['receipt_id']))
    def test_operations_read_serves_review_choices_and_proofs_only_to_the_reviewer(self):
        self.start();self.advance();f=self.f
        api=f'/api/v1/work/{self.work.pk}/payroll-operations'
        self.client.force_login(f['preparer']);seen=self.client.get(api)
        self.assertEqual(seen.status_code,200,seen.content);self.assertIsNone(seen.json()['review']);self.assertIsNone(seen.json()['withdrawal'])
        self.client.force_login(f['reviewer']);served=self.client.get(api).json()['review']
        self.assertEqual([(row['subject'],row['subject_id'],row['kind'],row['verdicts']) for row in served['subjects']],
                         [('input',i.pk,'input',['approve','return']) for i in sorted(f['inputs'],key=lambda i:i.provider)])
        self.assertIn(f['e']['payroll_review'].pk,[row['id'] for row in served['proofs']])
        self.assertEqual({row['kind'] for row in served['proofs']},{'payroll_review'})
        first=served['subjects'][0]
        response=self.client.post(f'/api/v1/work/{self.work.pk}/reviews',{'kind':'payroll','subject':first['subject'],
            'subject_id':first['subject_id'],'verdict':first['verdicts'][0],'operation_key':'served-choice-1',
            'evidence_id':served['proofs'][0]['id'],'expected_revision':self.work.revision,'case_revision':rev(f['case']),
            'note':'Synthetic review using the served evidence and verdict.'},content_type='application/json')
        self.assertEqual(response.status_code,200,response.content)
        again=self.client.get(api).json()['review']
        self.assertEqual(again['subjects'][0]['verdicts'],['approve','return','revoke'])
        self.client.force_login(f['manager']);self.assertIn(self.client.get(api).status_code,(403,404))

    def test_operations_read_serves_the_withdrawal_proofs_only_while_a_report_awaits_withdrawal(self):
        f=self.f;p=self.pipeline();self.work.refresh_from_db()
        payroll.human_action(f['manager'],self.work.pk,self.work.revision,rev(f['case']),'receive',{'publication_id':p.pk})
        payroll.cancel(f['preparer'],self.work.pk,self.work.revision);self.work.refresh_from_db()
        api=f'/api/v1/work/{self.work.pk}/payroll-operations'
        self.client.force_login(f['preparer']);self.assertIsNone(self.client.get(api).json()['withdrawal'])
        self.client.force_login(f['reviewer']);served=self.client.get(api).json()['withdrawal']
        self.assertEqual(served['publication_id'],p.pk);self.assertIn(f['e']['payroll_review'].pk,[row['id'] for row in served['proofs']])
        done=self.client.post(api,{'action':'withdraw','expected_revision':self.work.revision,'case_revision':rev(f['case']),
            'publication_id':served['publication_id'],'evidence_id':served['proofs'][0]['id'],'reason':'A provider supplied a correction.'},
            content_type='application/json')
        self.assertEqual(done.status_code,200,done.content)
        self.work.refresh_from_db();self.assertTrue(payroll.withdrawal(self.work,p.pk))

    def test_request_list_serves_payroll_needs_only_to_the_person_who_may_state_a_request(self):
        from tests.upload_helpers import pdf_data, stored_upload
        f=self.f;api=f'/api/v1/projects/{f["case"].pk}/payroll/requests'
        self.client.force_login(f['owner']);listed=self.client.get(api).json()
        self.assertIn(f['e']['payroll_need'].pk,[row['id'] for row in listed['needs']])
        self.assertEqual({row['kind'] for row in listed['needs']},{'payroll_need'})
        upload=stored_upload(self,f['case'],f['owner'],'need.pdf',pdf_data())
        made=self.client.post(api+'/needs',{'revision':listed['revision'],'upload_id':upload.pk,'checked':True},content_type='application/json')
        self.assertEqual(made.status_code,201,made.content)
        created=self.client.post(api,{'revision':made.json()['revision'],'reference':'PAYROLL-FROM-UPLOAD','evidence_id':made.json()['evidence_id'],
            'metadata':{**f['request'].metadata}},content_type='application/json')
        self.assertEqual(created.status_code,201,created.content)
        self.client.force_login(f['manager']);self.assertEqual(self.client.get(api).json()['needs'],[])
        refused=self.client.post(api+'/needs',{'revision':rev(f['case']),'upload_id':upload.pk,'checked':True},content_type='application/json')
        self.assertEqual(refused.status_code,403)

    def test_missing_hr_receipt_requires_exact_matcher_and_new_match(self):
        from unittest.mock import patch
        from tests import payroll_helpers

        from tests.helpers import setup_case
        owner,case=setup_case(username='missing-receipt-owner')
        from django.contrib.auth import get_user_model
        def principal(role):return get_user_model().objects.create_user(username='missing-receipt-'+role)
        with patch.object(payroll_helpers,'setup_case',return_value=(owner,case)):
            f=fixture(principal=principal,preparer_receipt=False)
        value=json.loads(Path('fixtures/factory-payroll.json').read_text());value.pop('classification')
        policy=draft_operator_policy(owner,case.pk,'OPS.factory_payroll_execution',value,f['e']['policy_decision'].pk,timezone.now())
        transition(owner,policy.pk,'validated');transition(owner,policy.pk,'active')
        self.f=f;self.start()
        for item in f['inputs']:approve(f,item)
        self.advance();approve(f,payroll.run(self.work,'combine'));self.advance()
        held=payroll.run(self.work,'match');self.assertIn('hr_receipt_missing',held.metadata['codes'])
        path = f'work/{self.work.pk}/payroll-operations'
        data = {'action': 'receive_hr', 'revision': self.work.revision,
                'case_revision': rev(case), 'snapshot_id': f['hr'].pk, 'evidence_id': f['e']['hr_disclosure_decision'].pk}
        payload = {key: value for key, value in data.items() if key != 'revision'} | {'expected_revision': data['revision']}
        self.client.force_login(f['reviewer'])
        self.assertFalse(factory_api.read(self, path)['hr_receipt']['can_acknowledge'])
        factory_api.send(self, path, payload, status=422)
        self.client.force_login(f['preparer'])
        factory_api.send(self, path, {**payload, 'snapshot_id': 999999}, status=422)
        api = f'/api/v1/work/{self.work.pk}/payroll-operations'
        options = self.client.get(api)
        self.assertEqual(options.status_code, 200, options.content)
        self.assertTrue(options.json()['hr_receipt']['can_acknowledge'])
        command = payload
        received = self.client.post(api, command, content_type='application/json')
        self.assertEqual(received.status_code, 200, received.content)
        self.assertEqual(self.client.get(api).json()['hr_receipt']['receipt_id'], received.json()['record_id'])
        self.assertTrue(HRHandoffRecord.objects.filter(snapshot=f['hr'],kind='receipt',actor=f['preparer']).exists())
        payroll.correct(f['preparer'],self.work.pk,self.work.revision,rev(case),f['request'].pk,self.inputs,'Confirmed the assigned matcher receipt')
        self.advance();approve(f,payroll.run(self.work,'combine'));self.advance()
        new=payroll.run(self.work,'match');self.assertNotEqual(new.pk,held.pk)
        self.assertEqual(new.metadata['status'],'complete');self.assertFalse(new.reviews.exists())
    def test_exact_sources_idempotency_and_database_verified_guard(self):
        f=self.f;self.start()
        self.assertEqual(payroll.start(f['preparer'],f['case'].pk,'OTHER',f['request'].pk,self.inputs,'Same native request').pk,self.work.pk)
        with self.assertRaises(ValidationError):payroll.start(f['preparer'],f['case'].pk,'PAYROLL-2',f['request'].pk,dict(self.inputs,input_ids=[f['inputs'][0].pk]*2),'Wrong two inputs')
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def test_private_source_access_is_not_conferred_by_factory_read(self):
        f=self.f;self.start();Grant.objects.filter(case=f['case'],user=f['preparer'],action='payroll.private.read').update(active=False)
        with self.assertRaises(PermissionDenied):payroll.source(self.work,f['preparer'])
        self.client.force_login(f['preparer'])
        counts_without_report(self)
    def test_minimal_hr_selection_required_without_guessed_matching(self):
        f=self.f;self.start(hr=False)
        for i in f['inputs']:approve(f,i)
        self.advance();approve(f,payroll.run(self.work,'combine'));self.advance()
        self.assertIsNone(payroll.run(self.work,'match'));self.assertIn('HR',self.work.finding)
    def test_source_owned_replacement_preserves_history_and_budget(self):
        f=self.f;self.start();self.advance();old=self.work.source_head_id;spent=self.work.budget_used
        new=capture(f,0,'replacement',source_version='A-v2')
        inputs=dict(self.inputs,input_ids=[new.pk,f['inputs'][1].pk])
        payroll.correct(f['preparer'],self.work.pk,self.work.revision,rev(f['case']),f['request'].pk,inputs,'Source owner supplied corrected version')
        self.work.refresh_from_db();self.assertNotEqual(self.work.source_head_id,old);self.assertEqual(self.work.budget_used,spent);self.assertTrue(self.work.activities.exists())
        with self.assertRaises(ValidationError):payroll.correct(f['preparer'],self.work.pk,self.work.revision,rev(f['case']),f['request'].pk,inputs,'Unchanged retry not a replacement')
    def test_recipient_console_is_aggregate_only_and_get_preserves_revision(self):
        f = self.f
        p = self.pipeline()
        self.client.force_login(f['manager'])
        url = f'work/{self.work.pk}'
        before = self.work.revision
        detail = factory_api.read(self, url)
        self.assertEqual(detail['aggregate']['report_id'], p.pk)
        self.assertIsNone(detail['aggregate']['receipt_id'])
        self.assertEqual(detail['actions'], [])
        self.assertNotIn('E001', str(detail))
        self.work.refresh_from_db()
        self.assertEqual(self.work.revision, before)
        factory_api.send(self, url + '/aggregate-receipt', {'publication_id': p.pk})
        self.assertEqual(PayrollReportReceipt.objects.get(publication=p).actor_id,f['manager'].pk)
    def test_preparer_cannot_impersonate_recipient(self):
        f=self.f;p=self.pipeline()
        with self.assertRaises(PermissionDenied):payroll.human_action(f['preparer'],self.work.pk,self.work.revision,rev(f['case']),'receive',{'publication_id':p.pk})
        self.assertFalse(PayrollReportReceipt.objects.exists())
    def test_current_review_revocation_invalidates_verification(self):
        f=self.f;p=self.pipeline();native.receive_report(f['manager'],f['case'].pk,p.pk,rev(f['case']));self.advance();self.assertEqual(self.work.status,'verified')
        approve(f,payroll.run(self.work,'aggregate'),'revoke-aggregate','revoke')
        with self.assertRaises(ValidationError):payroll.verify(self.work)
        self.assertEqual(PayrollReportReceipt.objects.filter(publication=p).count(),1)
    def test_cancel_after_publication_retains_native_effect_and_receipt_route(self):
        f=self.f;p=self.pipeline();payroll.cancel(f['preparer'],self.work.pk,self.work.revision);self.work.refresh_from_db()
        self.assertEqual(self.work.status,'followup_needed');self.assertTrue(PayrollPublication.objects.filter(pk=p.pk).exists())
        self.assertFalse(PayrollReportReceipt.objects.exists())
        payroll.human_action(f['manager'],self.work.pk,self.work.revision,rev(f['case']),'receive',{'publication_id':p.pk})
        self.work.refresh_from_db();self.assertEqual(self.work.status,'followup_needed')
        self.assertEqual(PayrollReportReceipt.objects.get(publication=p).actor_id,f['manager'].pk)
    def test_withdrawal_preserves_original_receipt_and_requires_new_reviewed_sources(self):
        f=self.f;p=self.pipeline();self.work.refresh_from_db()
        payroll.human_action(f['manager'],self.work.pk,self.work.revision,rev(f['case']),'receive',{'publication_id':p.pk})
        payroll.cancel(f['preparer'],self.work.pk,self.work.revision);self.work.refresh_from_db()
        url = f'work/{self.work.pk}'
        api = f'/api/v1/work/{self.work.pk}/payroll-operations'

        def command(action, **fields):
            self.work.refresh_from_db()
            return self.client.post(api, {'action': action, 'expected_revision': self.work.revision,
                'case_revision': rev(f['case']), **fields}, content_type='application/json')

        self.client.force_login(f['preparer'])
        self.assertIsNone(self.client.get(api).json()['withdrawal'])
        with self.assertRaisesMessage(ValidationError,'An independent withdrawal'):
            payroll.prepare_successor(f['preparer'],self.work.pk,self.work.revision,rev(f['case']),p.pk,
                                      f['request'].pk,self.inputs,'Attempt before exact withdrawal')
        self.client.force_login(f['reviewer'])
        self.assertIsNotNone(self.client.get(api).json()['withdrawal'])
        withdrawn = command('withdraw', publication_id=p.pk, evidence_id=f['e']['payroll_review'].pk,
                            reason='A provider supplied a correction for this period.')
        self.assertEqual(withdrawn.status_code, 200, withdrawn.content)
        self.work.refresh_from_db();self.assertTrue(payroll.withdrawal(self.work,p.pk))
        self.client.force_login(f['manager'])
        withdrawn_view = factory_api.read(self, url)
        self.assertIsNone(withdrawn_view['aggregate'])
        self.assertEqual(withdrawn_view['actions'], [])
        self.assertTrue(factory_api.row(f['manager'], self.work)['payroll']['withdrawn'])
        recovery_url = f'/api/v1/work/{self.work.pk}/payroll-recovery'
        recovered = self.client.get(recovery_url)
        self.assertEqual(recovered.status_code, 200, recovered.content)
        history = recovered.json()['previous_receipt']
        self.assertEqual(history['publication'], p.pk)
        self.assertEqual(history['receipt_id'], PayrollReportReceipt.objects.get(publication=p, actor=f['manager']).pk)
        self.assertIsNone(recovered.json()['restart'])
        with self.assertRaisesMessage(ValidationError,'This published payroll version was withdrawn'):
            approve(f,p.run,'replay-withdrawn-publication')
        with self.assertRaisesMessage(ValidationError,'Choose a corrected provider input'):
            payroll.prepare_successor(f['preparer'],self.work.pk,self.work.revision,rev(f['case']),p.pk,
                                      f['request'].pk,self.inputs,'Attempt with original sources')
        replacement=capture(f,0,'publication-correction',source_version='A-v2')
        corrected=[replacement.pk,f['inputs'][1].pk]
        self.client.force_login(f['preparer'])
        recovery = factory_api.row(f['preparer'], self.work)
        self.assertEqual(recovery['state'], 'Published payroll needs follow-up')
        self.assertTrue(recovery['payroll']['can_correct'])
        self.assertFalse(recovery['payroll']['can_publish'])
        self.assertEqual(payroll.publication(self.work).pk, p.pk)
        revised = command('successor', publication_id=p.pk, request_id=f['request'].pk,
                          inputs={'input_ids': corrected, 'hr_snapshot_id': f['hr'].pk},
                          reason='The provider supplied a corrected version.')
        self.assertEqual(revised.status_code, 200, revised.content)
        self.work.refresh_from_db();self.assertFalse(self.work.cancel_requested)
        self.assertIsNone(payroll.publication(self.work));self.assertTrue(PayrollReportReceipt.objects.filter(publication=p).exists())
        self.client.force_login(f['manager'])
        self.assertEqual(self.client.get(recovery_url).json()['previous_receipt'], history)
        approve(f,replacement)
        for stage in ['combine','match','aggregate']:
            self.advance();approve(f,payroll.run(self.work,stage))
        self.advance()
        self.client.force_login(f['preparer'])
        published = command('publish')
        self.assertEqual(published.status_code, 200, published.content)
        new = PayrollPublication.objects.get(pk=published.json()['record_id'])
        self.assertGreater(new.version,p.version)
        self.client.force_login(f['manager'])
        receipt = self.client.post(f'/api/v1/work/{self.work.pk}/aggregate-receipt',
                                   {'publication_id': new.pk}, content_type='application/json')
        self.assertEqual(receipt.status_code, 200, receipt.content)
        self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        self.assertEqual(PayrollReportReceipt.objects.filter(publication__in=[p,new]).count(),2)
        self.client.force_login(f['manager'])
        self.assertEqual(self.client.get(recovery_url).json()['previous_receipt'], history)
    def test_returned_work_rebuilds_without_erasing_prior_native_result(self):
        f=self.f;self.start()
        for i in f['inputs']:approve(f,i)
        self.advance();old=payroll.run(self.work,'combine');approve(f,old,'return-first-combine','return');spent=self.work.budget_used
        payroll.correct(f['preparer'],self.work.pk,self.work.revision,rev(f['case']),f['request'].pk,self.inputs,'Reviewer returned the exact working result for controlled preparation')
        self.work.refresh_from_db();self.assertEqual(self.work.budget_used,spent);self.advance();new=payroll.run(self.work,'combine')
        self.assertNotEqual(new.pk,old.pk);self.assertTrue(old.reviews.filter(verdict='return').exists());self.assertFalse(PayrollPublication.objects.exists())
    def test_preparer_console_is_available_without_get_mutation(self):
        f=self.f;self.start();self.client.force_login(f['preparer']);before=self.work.revision
        row = factory_api.row(f['preparer'], self.work)
        self.assertTrue(row['can_advance'])
        options = factory_api.read(self, f'work/{self.work.pk}/payroll-operations')
        self.assertCountEqual(options['selected']['input_ids'], [item.pk for item in f['inputs']])
        self.work.refresh_from_db();self.assertEqual(self.work.revision,before)
    def test_foreign_native_review_subject_is_not_a_work_decision(self):
        f=self.f;self.start()
        with self.assertRaises(ValidationError):payroll.human_action(f['reviewer'],self.work.pk,self.work.revision,rev(f['case']),'review',{'kind':'input','subject_id':999999,'verdict':'approve','operation_key':'foreign-review','evidence_id':f['e']['payroll_review'].pk})

    def test_observation_and_get_preserve_all_native_rows_revisions_attempts_and_audit(self):
        f=self.f;p=self.pipeline();self.client.force_login(f['preparer']);before=self.rowsets()
        _,profile=factory.profile(self.work)
        state,*_=payroll.snapshot(self.work,profile,reader=f['preparer'])
        self.assertEqual(state['native']['stage'],'receipt')
        factory_api.read(self, f'work/{self.work.pk}')
        self.assertEqual(self.rowsets(),before)
        self.client.force_login(f['manager']);before=self.rowsets()
        factory_api.read(self, f'work/{self.work.pk}')
        self.assertEqual(self.rowsets(),before)

    def test_native_operation_identity_is_scoped_to_exact_selected_request(self):
        from tests.payroll_helpers import body
        f=self.f;self.start()
        other=native.request(f['preparer'],f['case'].pk,'other-staff-costs',f['config']['request'],f['e']['payroll_need'].pk,rev(f['case']))
        inputs=[native.capture(f['owner'],f['case'].pk,other.pk,f['config']['exports'][i]['provider'],'other-input-'+str(i),body(f,i),rev(f['case'])) for i in [0,1]]
        for i in inputs:approve(f,i)
        c=native.combine(f['preparer'],f['case'].pk,other.pk,[i.pk for i in inputs],payroll.key(self.work,'combine'),rev(f['case']));approve(f,c)
        m=native.match(f['preparer'],f['case'].pk,c.pk,f['hr'].pk,'other-match',rev(f['case']));approve(f,m)
        a=native.aggregate(f['preparer'],f['case'].pk,m.pk,'other-aggregate',rev(f['case']));approve(f,a)
        p=native.publish(f['preparer'],f['case'].pk,a.pk,payroll.key(self.work,'publish'),rev(f['case']))
        self.client.force_login(f['manager']);before=self.rowsets()
        self.assertIsNone(payroll.run(self.work,'combine'));self.assertIsNone(payroll.publication(self.work))
        counts_without_report(self)
        with self.assertRaises(ValidationError):payroll.human_action(f['manager'],self.work.pk,self.work.revision,rev(f['case']),'receive',{'publication_id':p.pk})
        self.assertEqual(self.rowsets(),before);self.assertFalse(PayrollReportReceipt.objects.exists())
    def test_uncertain_planning_blocks_replacement_and_recovers_original_receipt_after_cancel(self):
        from tests.readiness_helpers import endpoint
        from apps.core.services import add_evidence
        from apps.policy.readiness_drafts import draft_readiness_policy
        from apps.policy.readiness_validators import PROVIDER
        from apps.policy.factory_coordinator_validators import PROTOCOL,SCOPE
        from apps.workflows import readiness,readiness_delivery
        from apps.workflows.models import FactoryPlanningReceipt
        from apps.agents import factory_coordinator as coordinator
        from apps.finance.payroll_models import PayrollRun
        f=self.f;a=f['preparer'];case=f['case'];proof=lambda kind:add_evidence(a,case.pk,kind,'Synthetic opaque payroll planner evidence only','synthetic:payroll-planner')
        with endpoint() as state:
            state['contract_version']=PROTOCOL
            rules=json.loads(Path('fixtures/integration-readiness.json').read_text())['rules']
            rules.update(probe_user_id=a.pk,reviewer_id=a.pk,probe_role='Finance',reviewer_role='Finance',independent_review=False)
            p=draft_readiness_policy(a,case.pk,PROVIDER,rules,f['e']['policy_decision'].pk,timezone.now())
            transition(a,p.pk,'validated');transition(a,p.pk,'active')
            contract=readiness.capture(a,case.pk,'payroll-planner',{'kind':'provider','family':'provider','implementation':'authenticated_json_v1','target_key':'endpoint:fixture','credential_ref':'secret:fixture','credential_revision':'fixture-v1','principal_ref':'principal:fixture','contract_version':PROTOCOL,'model_id':'fixture-model','capabilities':['health','receipt_lookup','evaluation'],'data_scope':'public_canary_and_scoped_receipt_metadata_only'},proof('integration_contract').pk)
            for kind in ['health','evaluation']:
                job=readiness_delivery.reserve(a,case.pk,contract.pk,'payroll-planner-'+kind,kind);readiness_delivery.run_once(case_id=case.pk);job.refresh_from_db();self.assertEqual(job.status,'confirmed')
            assessment=readiness.assess(a,case.pk,contract.pk,'payroll-planner-ready');self.assertTrue(assessment.result['capability_ready'])
            readiness.review(a,case.pk,assessment.pk,'confirm','payroll-planner-ready',proof('integration_review').pk);readiness.select(a,case.pk,contract.pk,proof('integration_selection').pk)
            p=draft_operator_policy(a,case.pk,'OPS.factory_coordinator',{'mode':'authenticated_planner_v1','contract_id':contract.pk,'planner_id':a.pk,'data_scope':SCOPE,'max_output_chars':2048},f['e']['policy_decision'].pk,timezone.now())
            transition(a,p.pk,'validated');transition(a,p.pk,'active')
            coordination = p
            profile=json.loads(Path('fixtures/factory-payroll.json').read_text());profile.pop('classification');profile['provider']='governed_factory_v1'
            p=draft_operator_policy(a,case.pk,'OPS.factory_payroll_execution',profile,f['e']['policy_decision'].pk,timezone.now());transition(a,p.pk,'validated');transition(a,p.pk,'active')
            # New work uses internal planning. Only a reservation from before the
            # upgrade can still need a provider receipt after cancellation.
            from tests.factory_coordinator_helpers import historical_request
            self.start()
            attempt = historical_request({'work': self.work, 'coordination': coordination}, state)
            self.work.refresh_from_db()
            self.assertEqual(self.work.status, 'waiting_effect')
            self.assertFalse(FactoryPlanningReceipt.objects.exists())
            spent=self.work.budget_used;self.assertEqual(state['planning_calls'],1)
            new=capture(f,0,'uncertain-source-replacement',source_version='A-v2')
            with self.assertRaises(ValidationError):payroll.correct(a,self.work.pk,self.work.revision,rev(case),f['request'].pk,dict(self.inputs,input_ids=[new.pk,f['inputs'][1].pk]),'Source owner supplied a new native version')
            payroll.cancel(a,self.work.pk,self.work.revision);self.work.refresh_from_db();self.assertEqual(self.work.status,'waiting_effect')
            coordinator.reconcile(a,self.work.pk,self.work.revision);self.work.refresh_from_db()
            self.assertEqual(self.work.status,'cancelled');self.assertEqual(self.work.budget_used,spent);self.assertEqual(state['planning_calls'],1)
            self.assertEqual(FactoryPlanningReceipt.objects.count(),1);self.assertFalse(PayrollRun.objects.exists());self.assertFalse(PayrollPublication.objects.exists());self.assertFalse(PayrollReportReceipt.objects.exists())
            receipt = FactoryPlanningReceipt.objects.get()
            self.assertEqual(receipt.attempt_id, attempt.pk)
            self.assertTrue(receipt.valid)
            self.assertFalse(state.get('planning_inputs'))
            body = attempt.result['payload']
            self.assertEqual(set(body), {'protocol', 'model_id', 'data_scope', 'eligible', 'citation_handles',
                                        'tools', 'token_limit', 'max_output_chars'})
            for private in ['E001', 'E002', 'employee_id', 'BU-A', str(case.pk), a.username]:
                self.assertNotIn(private, json.dumps(body))

    def test_shared_schema_uses_exact_accepted_emergency_predecessor(self):
        from importlib import import_module
        migration=import_module('apps.workflows.migrations.0066_factory_payroll')
        previous=import_module('apps.workflows.migrations.0065_factory_emergency').SQL
        self.assertEqual(migration.PREVIOUS,previous)
        self.assertEqual(migration.Migration.dependencies,[('workflows','0065_factory_emergency')])
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM django_migrations WHERE app='workflows' AND name='0066_factory_payroll'")
            self.assertEqual(cursor.fetchone()[0],1)
