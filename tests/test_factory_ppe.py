"""F07 native connection. All fixture financial policies are explicit synthetic inputs."""
from tests import current_factory_checks as factory_api
import copy,json
from datetime import timedelta
from django.test import TestCase
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import connection,transaction,DatabaseError
from django.utils import timezone
from apps.identity.models import Grant
from apps.finance import ppe,analysis
from apps.finance.models import ScheduleWork
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory,factory_ppe as flow
from apps.workflows.models import FactoryWork,FactoryAttempt
from .ppe_helpers import fixture,capture,review,policy
from .helpers import check_investigation_progress, rev

class FactoryPPETests(TestCase):
    def setUp(self):
        self.f=fixture();f=self.f
        value={'definition':flow.DEFINITION,'max_steps':40,'max_tokens':50000,'tokens_per_call':100,'max_children':100,'max_depth':3,'lease_seconds':30,'max_age_seconds':86400,'required_evidence_kinds':['ppe_register'],'information_resolver_id':None,'executor_id':None,'review_role':None,'provider':'synthetic_factory_v1','enabled':True}
        p=draft_operator_policy(f['actor'],f['case'].pk,'OPS.factory_ppe_execution',value,f['e']['policy_decision'].pk,timezone.now()-timedelta(seconds=1));transition(f['actor'],p.pk,'validated');transition(f['actor'],p.pk,'active')
    def rows(self):
        # Snapshot every table, including audit/coordination, not a selected subset.
        with connection.cursor() as cursor:
            cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")
            names=[r[0] for r in cursor.fetchall()];result={}
            for name in names:
                cursor.execute('SELECT to_jsonb(t)::text FROM '+connection.ops.quote_name(name)+' t ORDER BY to_jsonb(t)::text')
                result[name]=cursor.fetchall()
            return result
    def start(self):
        f=self.f;self.work=flow.start(f['actor'],f['case'].pk,'PPE-1',f['register'].pk,None,f['parent'].pk,'factory-assets',rev(f['case']));return self.work
    def advance(self):factory.run_until_wait(self.work.pk);self.work.refresh_from_db();return self.work
    def test_native_chain_exact_reviews_note_and_read_only_console(self):
        f=self.f;self.start()
        check_investigation_progress(self, f['actor'], self.work, 'Investigating the asset register and supporting records.')
        self.advance();s=flow.schedule(self.work);self.assertIsNotNone(s,self.work.finding);self.assertEqual(s.result['status'],'ready');self.assertNotEqual(self.work.status,'verified')
        api = f'/api/v1/work/{self.work.pk}'
        self.client.force_login(f['reviewer'])
        scheduled = self.client.get(api + '/assets').json()
        option = next(item for item in scheduled['review_options']
                      if item['target_id'] == s.pk and item['purpose'] == 'schedule')
        self.assertIn('approve', option['verdicts'])
        approved = self.client.post(api + '/reviews', {'kind': 'asset', 'target_id': s.pk, 'purpose': 'schedule',
            'verdict': 'approve', 'evidence_id': f['e']['finance_review'].pk, 'note': 'Review exact depreciation schedule',
            'expected_revision': scheduled['expected_revision'], 'case_revision': scheduled['case_revision']},
            content_type='application/json')
        self.assertEqual(approved.status_code, 200, approved.content)
        self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        self.assertEqual(self.client.get(api + '/assets').json()['schedule_review_id'], approved.json()['review_id'])
        proof=flow.verify(self.work,f['actor']);self.assertEqual(proof['ledger'],f['parent'].pk);self.assertFalse(proof['ledger_posted']);self.assertEqual(proof['full_owner_oracle_acceptance'],'unresolved')
        self.client.force_login(f['actor']);before=self.rows()
        detail = factory_api.read(self, f'work/{self.work.pk}/assets')
        self.assertEqual(detail['schedule_id'], s.pk)
        self.assertEqual(before,self.rows())
        count=FactoryWork.objects.count();self.assertEqual(self.start().pk,self.work.pk);self.assertEqual(FactoryWork.objects.count(),count)
        review(f,s,verdict='revoke');self.assertTrue(flow.projection(f['actor'],self.work)['readiness_changed'])
        with self.assertRaises((ValidationError,PermissionDenied)):flow.verify(self.work,f['actor'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')

    def test_live_calculation_step_requires_current_lease_and_authority(self):
        from django.contrib.auth import get_user_model
        from apps.agents.factory_catalogue import SyntheticFactoryCoordinator

        f = self.f
        self.start()
        check_investigation_progress(self, f['actor'], self.work, 'Investigating the asset register and supporting records.')
        path = f'work/{self.work.pk}'
        label = 'Calculating the asset schedule.'
        reader = get_user_model().objects.create_user(username='calculation-status-reader')
        Grant.objects.bulk_create([Grant(case=f['case'], user=reader, action=action)
                                   for action in ('case.read', 'factory.read', 'finance.read', 'ppe.read')])
        self.client.force_login(reader)
        self.assertNotIn('current_activity', factory_api.read(self, path))

        class ObserveCalculation(SyntheticFactoryCoordinator):
            def choose(provider, context):
                self.assertEqual(context['eligible'], ['ACT08'])
                self.assertIsNone(flow.schedule(self.work))
                active = factory_api.read(self, path)
                self.assertEqual(active['current_activity'], {'label': label, 'watching': True})
                self.assertNotIn('current_activity', factory_api.read(self, path + '/assets'))

                grants = Grant.objects.filter(case=f['case'], user=f['actor'], action='finance.calculate')
                grants.update(active=False)
                try:
                    self.assertNotIn('current_activity', factory_api.read(self, path))
                finally:
                    grants.update(active=True)

                read_grant = Grant.objects.filter(case=f['case'], user=reader, action='ppe.read')
                read_grant.update(active=False)
                denied = factory_api.read(self, path, status=404)
                self.assertNotIn(label, str(denied))
                read_grant.update(active=True)
                self.assertEqual(factory_api.read(self, path)['current_activity']['label'], label)
                return super().choose(context)

        self.assertTrue(factory.run_once(self.work.pk, provider=ObserveCalculation()))
        self.assertNotIn('current_activity', factory_api.read(self, path))
        self.work.refresh_from_db()
        schedule = flow.schedule(self.work)
        self.assertIsNotNone(schedule, self.work.finding)
        self.assertIsNone(ppe.latest(schedule, 'schedule'))

    def test_unknown_rows_and_source_review_remain_human_with_safe_correction(self):
        f=self.f;review(f,f['register'],'register','revoke');self.start();self.advance();self.assertIsNone(flow.schedule(self.work))
        review(f,f['register'],'register');self.advance();old=flow.schedule(self.work);self.assertIsNotNone(old,self.work.finding);spent=self.work.budget_used
        body=copy.deepcopy(f['ppe']['body']);other=copy.deepcopy(body['assets'][0]);other.update(asset_id='unknown',life=None);body['assets'].append(other);r=capture(f,body);review(f,r,'register')
        self.work.refresh_from_db();flow.correct(f['actor'],self.work.pk,self.work.revision,rev(f['case']),r.pk,None,f['parent'].pk,'Select corrected supplied register')
        self.advance();new=flow.schedule(self.work);self.assertNotEqual(new.pk,old.pk);self.assertEqual(new.result['rows'][0]['charge'],'100.00');self.assertIsNone(new.result['rows'][1]['charge']);self.assertGreaterEqual(self.work.budget_used,spent)
        with self.assertRaises(ValidationError):review(f,new)
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        self.assertTrue(ScheduleWork.objects.filter(pk=old.pk).exists())
    def test_focused_asset_schedule_return_requires_a_new_exact_version(self):

        f=self.f;self.start();self.advance();original=flow.schedule(self.work)
        self.client.force_login(f['reviewer'])
        path = f'work/{self.work.pk}/assets'
        detail = factory_api.read(self, path)
        self.assertEqual(detail['stage'], 'output_review')
        factory_api.review(self, self.work, 'asset', target_id=original.pk, purpose='schedule',
                           verdict='return', evidence_id=f['e']['finance_review'].pk,
                           note='Reconcile the opening asset evidence')
        returned = factory_api.read(self, path)
        self.assertEqual(returned['stage'], 'returned')
        self.assertFalse(any(item['purpose'] == 'schedule' and 'approve' in item['verdicts']
                             for item in returned['review_options']))
        with self.assertRaisesMessage(ValidationError,'Record corrected asset evidence'):
            review(f,original)
        self.client.force_login(f['actor'])
        self.assertEqual(factory_api.read(self, path)['stage'], 'returned')
        body=copy.deepcopy(f['ppe']['body'])
        from tests.schedule_helpers import evidence
        body['opening_evidence_id']=evidence(f,'ppe_opening','Synthetic corrected opening reference').pk
        register=capture(f,body);review(f,register,'register')
        factory_api.correct(self, self.work, {'register_id': register.pk, 'ledger_id': f['parent'].pk, 'prior_id': None},
                            'Use the corrected register version')
        self.advance();successor=flow.schedule(self.work)
        self.assertNotEqual(successor.pk,original.pk)
        review(f,successor);self.advance();self.assertEqual(self.work.status,'verified')
        self.assertEqual(original.reviews.get().verdict,'return')
    def test_access_csrf_forgery_cancellation_and_no_automatic_restart(self):
        f = self.f
        self.start()
        self.client.force_login(f['actor'])
        url = f'work/{self.work.pk}'
        payload = {'expected_revision': self.work.revision, 'enabled': True}
        factory_api.send(self, url + '/background', {**payload, 'approved_by': 'Finance'}, status=422)
        self.assertIsNone(flow.schedule(self.work))
        factory_api.csrf_denied(self, f['actor'], url + '/background', payload)
        factory.manage(f['actor'],self.work.pk,self.work.revision,'cancel');self.advance();self.assertEqual(self.work.status,'cancelled');self.assertIsNone(flow.schedule(self.work))
        with self.assertRaises(ValidationError):factory.manage(f['actor'],self.work.pk,self.work.revision,'resume')
        flow.restart(f['actor'],self.work.pk,self.work.revision,rev(f['case']),'Fresh human instruction after settled cancellation');self.work.refresh_from_db();self.assertFalse(self.work.cancel_requested)
        Grant.objects.filter(user=f['actor'],case=f['case'],action='ppe.read').update(active=False)
        factory_api.read(self, url, status=404)
    def test_note_source_review_withdrawal_invalidates_exact_mapping_and_verified_schedule(self):
        f=self.f;self.start();self.advance();s=flow.schedule(self.work);review(f,s);self.advance();self.assertEqual(self.work.status,'verified')
        from apps.finance.report_gaps import lines_in
        period = f['register'].payload['period_end'][:7]
        self.assertIn('register', lines_in(f['case'], period))
        from apps.finance.month_hub import input_item
        self.assertEqual(input_item(f['actor'], f['case'], period, 'ppe')['state'], 'ready')
        before=s.pk;analysis.review(f['actor'],f['case'].pk,'source',f['source'].pk,'Finance','return',f['e']['finance_review'].pk,'Source completeness needs corrected evidence',rev(f['case']))
        with self.assertRaises((ValidationError,PermissionDenied)):flow.verify(self.work,f['actor'])
        self.assertTrue(flow.projection(f['actor'],self.work)['readiness_changed']);self.assertEqual(flow.schedule(self.work).pk,before)
        self.assertNotIn('register', lines_in(f['case'], period))
        self.assertEqual(input_item(f['actor'], f['case'], period, 'ppe')['state'], 'attention')
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def test_policy_change_and_reviewer_grant_withdrawal_hold_without_new_approval(self):
        from apps.policy.ppe_validators import CALC
        f=self.f;self.start();self.advance();s=flow.schedule(self.work);review(f,s);self.advance();self.assertEqual(self.work.status,'verified')
        policy(f,CALC,f['ppe']['calculation'])
        self.assertFalse(flow.projection(f['reviewer'],self.work)['pending_reviews'])
        with self.assertRaises(ValidationError):flow.verify(self.work,f['actor'])
        self.work.refresh_from_db();spent=self.work.budget_used
        flow.correct(f['actor'],self.work.pk,self.work.revision,rev(f['case']),f['register'].pk,None,f['parent'].pk,'Rebuild under newly activated native calculation policy')
        self.advance();new=flow.schedule(self.work);self.assertNotEqual(new.pk,s.pk);self.assertEqual(self.work.budget_used>=spent,True);self.assertFalse(new.reviews.exists())
        review(f,new);self.advance();self.assertEqual(self.work.status,'verified')
        Grant.objects.filter(user=f['reviewer'],case=f['case'],action='ppe.review').update(active=False)
        with self.assertRaises((ValidationError,PermissionDenied)):flow.verify(self.work,f['actor'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def test_private_finance_boundary_and_exact_target_review(self):
        f=self.f;self.start();self.advance();s=flow.schedule(self.work)
        with self.assertRaises(ValidationError):flow.review(f['reviewer'],self.work.pk,self.work.revision,rev(f['case']),f['register'].pk,'schedule','approve',f['e']['finance_review'].pk,'Wrong typed native target')
        self.client.force_login(f['reviewer'])
        url = f'work/{self.work.pk}/assets'
        before = self.rows()
        factory_api.read(self, url)
        self.assertEqual(before, self.rows())
        Grant.objects.filter(user=f['reviewer'], case=f['case'], action='finance.read').update(active=False)
        factory_api.read(self, url, status=404)
        self.assertNotIn(self.work.pk, [item['id'] for item in factory_api.queue(self, 'needs_me')])
        self.assertFalse(s.reviews.exists())
    def test_typed_http_intake_and_human_decisions_keep_exact_source(self):
        from apps.workflows import factory_progress

        f=self.f;review(f,f['register'],'register','revoke');self.client.force_login(f['actor'])
        result = factory_api.start(self, f['case'], rev(f['case']), flow.DEFINITION, 'PPE-HTTP', {
            'register_id': f['register'].pk, 'prior_id': None, 'ledger_id': f['parent'].pk,
        }, background=True)
        self.assertEqual(result['background'], 'queued')
        self.work=FactoryWork.objects.get(key='PPE-HTTP');job=self.work.background_progress

        def progress_to_stop():
            job.available_at=timezone.now()-timedelta(seconds=1)
            job.save(update_fields=['available_at'])
            for _ in range(20):
                self.assertEqual(factory_progress.run_once(),job.pk)
                job.refresh_from_db()
                if job.status!='queued':
                    self.work.refresh_from_db()
                    return job.status
            self.fail('The background request did not reach a step requiring a decision')

        self.assertEqual(progress_to_stop(),'waiting');self.assertIsNone(flow.schedule(self.work))
        self.client.force_login(f['reviewer'])
        factory_api.review(self, self.work, 'asset', target_id=f['register'].pk, purpose='register',
                           verdict='approve', evidence_id=f['e']['finance_review'].pk, note='Human reviewed exact selected register')
        self.assertEqual(progress_to_stop(), 'waiting')
        s = flow.schedule(self.work)
        self.assertIsNotNone(s, self.work.finding)
        factory_api.review(self, self.work, 'asset', target_id=s.pk, purpose='schedule',
                           verdict='approve', evidence_id=f['e']['finance_review'].pk, note='Human reviewed exact calculated output')
        self.assertEqual(progress_to_stop(), 'finished')
        self.assertEqual(self.work.status, 'verified', self.work.finding)
    def test_reader_without_report_permission_sees_current_verified_metadata(self):
        f=self.f;self.start();self.advance();review(f,flow.schedule(self.work));self.advance();self.assertEqual(self.work.status,'verified')
        Grant.objects.filter(user=f['reviewer'],case=f['case'],action='ppe.report').update(active=False)
        self.client.force_login(f['reviewer'])
        before = self.rows()
        self.assertIn(self.work.pk, [item['id'] for item in factory_api.queue(self, 'verified')])
        self.assertEqual(before, self.rows())
        self.assertFalse(flow.projection(f['reviewer'], self.work)['readiness_changed'])
        metadata = factory_api.read(self, f'work/{self.work.pk}/assets')
        self.assertEqual(metadata['schedule_id'], flow.schedule(self.work).pk)
        self.assertIsNone(metadata['schedule'])
        self.assertIsNone(metadata['register'])
        self.assertIsNone(metadata['accounting_note_url'])
    def test_native_human_waits_reach_decision_and_attention_queues(self):
        f=self.f;review(f,f['register'],'register','revoke');self.start();self.advance();self.client.force_login(f['reviewer'])
        for queue in ('needs_me', 'decisions'):
            self.assertIn(self.work.pk, [item['id'] for item in factory_api.queue(self, queue)])
        review(f,f['register'],'register');self.advance()
        for queue in ('needs_me', 'decisions'):
            self.assertIn(self.work.pk, [item['id'] for item in factory_api.queue(self, queue)])
    def test_superseded_file_register_station_can_switch_and_review_with_new_attachment(self):
        from .test_ppe_finish import AssetFinishTests
        f = self.f
        f['register'] = AssetFinishTests.upload(self)
        self.start()
        newer = AssetFinishTests.upload(self, b'corrected', 'corrected.csv', 'New laptop')
        self.client.force_login(f['actor'])
        base = f'/api/v1/work/{self.work.pk}'
        self.assertEqual(self.client.get(base + '/assets').status_code, 422)
        station = self.client.get(base + '/ppe-stations')
        self.assertEqual(station.status_code, 200, station.content[:300])
        read = station.json()
        correction = read['correction']
        self.assertEqual(correction['register_id'], newer.pk)
        fixed = self.client.post(base + '/corrections', {
            'line': flow.DEFINITION, 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
            'source': {k: correction[k] for k in ('register_id', 'ledger_id', 'prior_id')}, 'reason': 'Use the corrected register.'},
            content_type='application/json')
        self.assertEqual(fixed.status_code, 200, fixed.content[:300])
        self.work.refresh_from_db()
        self.assertEqual(flow.source(self.work)[0], newer)
        decision = AssetFinishTests.decide(self, newer, 'approve')
        self.assertIn('corrected.csv', decision.evidence.body)

    def test_stopped_superseded_register_recovers_only_with_fresh_instruction_and_selection(self):
        f=self.f;self.start();factory.manage(f['actor'],self.work.pk,self.work.revision,'cancel');self.advance();spent=self.work.budget_used
        r=capture(f);review(f,r,'register')
        flow.restart(f['actor'],self.work.pk,self.work.revision,rev(f['case']),'Fresh instruction to inspect successor source');self.work.refresh_from_db()
        self.advance();self.assertNotEqual(self.work.status,'verified');self.work.refresh_from_db()
        flow.correct(f['actor'],self.work.pk,self.work.revision,rev(f['case']),r.pk,None,f['parent'].pk,'Select exact current supplied register')
        self.advance();self.assertEqual(flow.schedule(self.work).payload['register_id'],r.pk);self.assertGreaterEqual(self.work.budget_used,spent)
    def test_current_native_output_can_be_reaffirmed_after_intake_authority_withdrawal(self):
        f=self.f;self.start();self.advance();review(f,flow.schedule(self.work));self.advance();old=flow.schedule(self.work);head=self.work.source_head_id;spent=self.work.budget_used
        Grant.objects.filter(user=f['actor'],case=f['case'],action='factory.start').update(active=False)
        with self.assertRaises(PermissionDenied):flow.source(self.work,f['reviewer'])
        flow.correct(f['reviewer'],self.work.pk,self.work.revision,rev(f['case']),f['register'].pk,None,f['parent'].pk,'Authorized manager reaffirms unchanged native facts after original intake grant withdrawal')
        self.advance();self.assertNotEqual(self.work.source_head_id,head);self.assertEqual(flow.schedule(self.work).pk,old.pk);self.assertGreaterEqual(self.work.budget_used,spent);self.assertEqual(self.work.status,'verified',self.work.finding)
    def test_basis_revocation_and_mapping_rule_return_reject_sql_verification(self):
        f=self.f;body=copy.deepcopy(f['ppe']['body']);body['label_as_of']='2026-03-31';r=capture(f,body);review(f,r,'register');review(f,r,'basis');f['register']=r
        self.start();self.advance();review(f,flow.schedule(self.work));self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        review(f,r,'basis','revoke')
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        review(f,r,'basis');self.work.refresh_from_db();flow.correct(f['actor'],self.work.pk,self.work.revision,rev(f['case']),r.pk,None,f['parent'].pk,'Rebuild after explicit corrected basis decision');self.advance();review(f,flow.schedule(self.work));self.advance()
        key=next(k for k,purpose in analysis.PURPOSE.items() if purpose=='mapping')
        analysis.review(f['actor'],f['case'].pk,'mapping',f['configs'][key].pk,'Finance','return',f['e']['finance_review'].pk,'Return exact selected mapping rule for correction',rev(f['case']))
        with self.assertRaises((ValidationError,PermissionDenied)):flow.verify(self.work,f['actor'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def test_expired_selected_register_cannot_be_reverified_by_sql(self):
        import time
        from apps.policy.ppe_validators import SOURCE
        f=self.f;value=copy.deepcopy(f['ppe']['source']);value['max_age_seconds']=30;policy(f,SOURCE,value)
        body=copy.deepcopy(f['ppe']['body']);at=timezone.now();body['extracted_at']=at.isoformat();r=capture(f,body);review(f,r,'register');f['register']=r
        self.start();self.advance();review(f,flow.schedule(self.work));self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        time.sleep(max(0,30-(timezone.now()-at).total_seconds())+0.1)
        with self.assertRaises((ValidationError,PermissionDenied)):flow.verify(self.work,f['actor'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def test_revoked_scoped_policy_origin_invalidates_native_and_sql_verification(self):
        from apps.policy.ppe_validators import SOURCE
        from apps.policy.ppe_drafts import draft_ppe_policy
        from apps.policy import scopes
        f=self.f;a,c=f['actor'],f['case'];e=f['e']['policy_decision']
        draft=draft_ppe_policy(a,c.pk,SOURCE,f['ppe']['source'],e.pk,timezone.now()-timedelta(seconds=1));transition(a,draft.pk,'validated')
        origin=scopes.create(a,draft.pk,'project',str(c.pk),[]);scopes.transition(a,origin.pk,'validated');scopes.transition(a,origin.pk,'active')
        applied=scopes.apply(a,origin.pk,c.pk,e.pk,[]);transition(a,applied.pk,'validated');transition(a,applied.pk,'active')
        self.start();self.advance();review(f,flow.schedule(self.work));self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        scopes.transition(a,origin.pk,'revoked')
        with self.assertRaises((ValidationError,PermissionDenied)):flow.verify(self.work,f['actor'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def scoped_policy(self,kind='project'):
        from apps.policy.ppe_validators import SOURCE
        from apps.policy.ppe_drafts import draft_ppe_policy
        from apps.policy import scopes
        f=self.f;a,c=f['actor'],f['case'];e=f['e']['policy_decision']
        draft=draft_ppe_policy(a,c.pk,SOURCE,f['ppe']['source'],e.pk,timezone.now()-timedelta(seconds=1));transition(a,draft.pk,'validated')
        origin=scopes.create(a,draft.pk,kind,str(c.pk) if kind=='project' else c.tenant,[])
        scopes.transition(a,origin.pk,'validated');scopes.transition(a,origin.pk,'active')
        applied=scopes.apply(f['reviewer'],origin.pk,c.pk,e.pk,[]);transition(a,applied.pk,'validated');transition(a,applied.pk,'active')
        return origin,applied
    def test_scoped_applicator_and_activator_withdrawal_match_native_and_sql(self):
        f=self.f;self.scoped_policy();self.start();self.advance();review(f,flow.schedule(self.work));self.advance();self.assertEqual(self.work.status,'verified')
        for actor,key in [(f['reviewer'],'policy.configure'),(f['reviewer'],'policy.read'),(f['actor'],'policy.activate')]:
            with self.subTest(grant=key):
                Grant.objects.filter(user=actor,case=f['case'],action=key).update(active=False)
                with self.assertRaises((ValidationError,PermissionDenied)):flow.verify(self.work,f['actor'])
                with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
                Grant.objects.filter(user=actor,case=f['case'],action=key).update(active=True)
                self.assertTrue(flow.verify(self.work,f['actor'])['verified']);FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def test_scope_descriptor_context_change_and_family_successor_hold(self):
        from apps.core.models import Case
        from apps.policy.ppe_validators import SOURCE
        from apps.policy.ppe_drafts import draft_ppe_policy
        from apps.policy import scopes
        f=self.f;a,c=f['actor'],f['case'];origin,_=self.scoped_policy('organization');self.start();self.advance();review(f,flow.schedule(self.work));self.advance();self.assertEqual(self.work.status,'verified')
        tenant=c.tenant;Case.objects.filter(pk=c.pk).update(tenant='changed-synthetic-tenant');self.work.case.refresh_from_db()
        with self.assertRaises((ValidationError,PermissionDenied)):flow.verify(self.work,f['actor'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        Case.objects.filter(pk=c.pk).update(tenant=tenant);self.work.case.refresh_from_db();self.assertTrue(flow.verify(self.work,f['actor'])['verified']);FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        draft=draft_ppe_policy(a,c.pk,SOURCE,f['ppe']['source'],f['e']['policy_decision'].pk,timezone.now()-timedelta(seconds=1));transition(a,draft.pk,'validated')
        successor=scopes.create(a,draft.pk,'organization',tenant,[]);scopes.transition(a,successor.pk,'validated')
        self.assertTrue(flow.verify(self.work,f['actor'])['verified']);FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        scopes.transition(a,successor.pk,'active')
        with self.assertRaises((ValidationError,PermissionDenied)):flow.verify(self.work,f['actor'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def test_unused_ppe_authority_assignee_inactivity_invalidates_policy_gate(self):
        from apps.policy.ppe_validators import AUTH
        f=self.f;value=copy.deepcopy(f['ppe']['authority']);value['assignments'].append({'user_id':f['recipient'].pk,'role':'Finance','purposes':['schedule']});policy(f,AUTH,value)
        review(f,f['register'],'register');self.start();self.advance();review(f,flow.schedule(self.work));self.advance();self.assertEqual(self.work.status,'verified')
        f['recipient'].is_active=False;f['recipient'].save(update_fields=['is_active'])
        with self.assertRaises((ValidationError,PermissionDenied)):flow.verify(self.work,f['actor'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        f['recipient'].is_active=True;f['recipient'].save(update_fields=['is_active']);self.assertTrue(flow.verify(self.work,f['actor'])['verified']);FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def test_unused_linked_note_role_assignee_inactivity_invalidates_policy_gate(self):
        from apps.policy.services import register_reference,active_component
        from .helpers import activate
        f=self.f;a,c=f['actor'],f['case'];e=f['e']['policy_decision'];key='D05.role_principal_assignments'
        current=active_component(key,c);r=register_reference(a,c.pk,'unused-ppe-reader-role','schema:psl/role-assignment/v1',{'role':'PM','user_id':f['recipient'].pk},e.pk)
        activate(a,c,key,current.envelope['value']+[r.ref],e)
        analysis.review(a,c.pk,'source',f['source'].pk,'Finance','approve',f['e']['finance_review'].pk,'Review under exact current role assignments',rev(c))
        for component,purpose in analysis.PURPOSE.items():analysis.review(a,c.pk,purpose,f['configs'][component].pk,'Finance','approve',f['e']['finance_review'].pk,'Review current configured mapping/rule authority',rev(c))
        f['parent']=analysis.map_source(a,c.pk,f['source'].pk,[],rev(c));review(f,f['register'],'register');self.start();self.advance();review(f,flow.schedule(self.work));self.advance();self.assertEqual(self.work.status,'verified')
        f['recipient'].is_active=False;f['recipient'].save(update_fields=['is_active'])
        with self.assertRaises((ValidationError,PermissionDenied)):flow.verify(self.work,a)
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        f['recipient'].is_active=True;f['recipient'].save(update_fields=['is_active']);self.assertTrue(flow.verify(self.work,a)['verified']);FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def test_scoped_authority_origin_checks_people_even_when_binding_replaces_them(self):
        from apps.policy.ppe_validators import AUTH
        from apps.policy.ppe_drafts import draft_ppe_policy
        from apps.policy import scopes
        f=self.f;a,c=f['actor'],f['case'];e=f['e']['policy_decision'];value=copy.deepcopy(f['ppe']['authority'])
        value['assignments'].append({'user_id':f['recipient'].pk,'role':'Finance','purposes':['schedule']})
        draft=draft_ppe_policy(a,c.pk,AUTH,value,e.pk,timezone.now()-timedelta(seconds=1));transition(a,draft.pk,'validated')
        path='/0/assignments/1/user_id';origin=scopes.create(a,draft.pk,'project',str(c.pk),[path]);scopes.transition(a,origin.pk,'validated');scopes.transition(a,origin.pk,'active')
        applied=scopes.apply(a,origin.pk,c.pk,e.pk,[{'path':path,'value':a.pk}]);transition(a,applied.pk,'validated');transition(a,applied.pk,'active')
        review(f,f['register'],'register');self.start();self.advance();review(f,flow.schedule(self.work));self.advance();self.assertEqual(self.work.status,'verified')
        f['recipient'].is_active=False;f['recipient'].save(update_fields=['is_active'])
        with self.assertRaises((ValidationError,PermissionDenied)):flow.verify(self.work,a)
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        f['recipient'].is_active=True;f['recipient'].save(update_fields=['is_active']);self.assertTrue(flow.verify(self.work,a)['verified']);FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
