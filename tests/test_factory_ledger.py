"""Independent F01 factory, synthetic supplied evidence and real native services."""
import copy
from datetime import timedelta
from django.test import TestCase
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import connection,transaction,DatabaseError
from django.utils import timezone
from apps.identity.models import Grant
from apps.core.evidence_access import public_evidence,public_agent_runs
from apps.core.models import Evidence
from apps.agents.models import AgentRun
from apps.finance import ledger
from apps.finance.models import LedgerLineage
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory,factory_ledger as flow
from apps.workflows.models import FactoryWork
from .ledger_helpers import fixture,evidence,verify,review,capture
from .helpers import rev
from .ledger_factory_provisional import install

class FactoryLedgerTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass();install()
    fixture_factory=staticmethod(fixture)
    def setUp(self):
        self.f=self.fixture_factory();f=self.f
        value={'definition':flow.DEFINITION,'max_steps':40,'max_tokens':50000,'tokens_per_call':100,'max_children':100,'max_depth':3,'lease_seconds':30,'max_age_seconds':86400,'required_evidence_kinds':[flow.KIND],'information_resolver_id':None,'executor_id':None,'review_role':None,'provider':'synthetic_factory_v1','enabled':True}
        self.policy=draft_operator_policy(f['actor'],f['case'].pk,'OPS.factory_ledger_execution',value,f['e'].pk,timezone.now()-timedelta(seconds=1));transition(f['actor'],self.policy.pk,'validated');transition(f['actor'],self.policy.pk,'active')
        self.source=evidence(f,'ledger_source',f['v']['source'])
    def start(self):
        f=self.f;self.work=flow.start(f['actor'],f['case'].pk,'ledger-1',self.source.pk,None,rev(f['case']));return self.work
    def advance(self):
        factory.run_until_wait(self.work.pk);self.work.refresh_from_db();self.work.case.refresh_from_db();return self.work
    def accepted(self):
        self.start();self.advance();w=flow.lineage(self.work);self.assertIsNotNone(w,self.work.finding);x=verify(self.f,w);review(self.f,x);self.advance();self.assertEqual(self.work.status,'verified',self.work.finding);return w,x
    def rows(self):
        with connection.cursor() as c:
            c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename");result={}
            for n, in c.fetchall():c.execute('SELECT to_jsonb(t)::text FROM '+connection.ops.quote_name(n)+' t ORDER BY to_jsonb(t)::text');result[n]=c.fetchall()
            return result
    def test_native_chain_current_history_and_read_preservation(self):
        w,x=self.accepted();f=self.f;p=flow.verify(self.work,f['actor']);self.assertFalse(p['posting_performed']);self.assertFalse(p['native_authenticity_verified']);self.assertFalse(p['financial_completeness_verified'])
        self.assertTrue(self.work.activities.filter(kind='ACT04',status='succeeded').exists());self.assertEqual(LedgerLineage.objects.count(),1)
        self.client.force_login(f['actor'])
        before = self.rows()
        path = f'/api/v1/work/{self.work.pk}'
        self.assertEqual(self.client.get(path).json()['state'], 'verified')
        source = self.client.get(path + '/incumbent-reference')
        self.assertEqual(source.status_code, 200, source.content)
        self.assertIn('no-store', source['Cache-Control'])
        self.assertEqual(source.json()['verified']['lineage_id'], w.pk)
        self.assertEqual(source.json()['verified']['check_id'], x.pk)
        self.assertFalse(source.json()['verified']['posting_performed'])
        history = self.client.get(path + '/history').json()['items']
        self.assertTrue(any(item['actor_kind'] == 'worker' for item in history))
        self.assertEqual(before, self.rows())
        self.assertEqual(flow.start(f['actor'],f['case'].pk,'ledger-1',self.source.pk,None,rev(f['case'])).pk,self.work.pk)
        review(f,x,'reject');self.assertTrue(flow.projection(f['actor'],self.work)['readiness_changed'])
        with self.assertRaises(ValidationError):flow.verify(self.work,f['actor'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')

    def test_api_incumbent_observation_independent_review_and_private_readback(self):
        self.start()
        self.advance()
        f = self.f
        lineage = flow.lineage(self.work)
        values = {key: lineage.payload[key] for key in ('provider', 'realm', 'entity', 'source_reference',
                  'target_reference', 'transaction_date', 'accounting_period', 'treatment_evidence_id')}
        values.update(state='found', observed_at=(timezone.now() - timedelta(seconds=1)).isoformat(), incumbent_version='sync-api')
        url = f'/api/v1/work/{self.work.pk}/incumbent-reference'
        self.client.force_login(f['actor'])
        saved = self.client.post(f"/api/v1/projects/{f['case'].pk}/incumbent-evidence", {
            'case_revision': rev(f['case']), 'kind': 'quickbooks_verification', 'value': values},
            content_type='application/json')
        self.assertEqual(saved.status_code, 201, saved.content)
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200, page.content)
        self.assertTrue(page.json()['can_observe'])
        command = {key: page.json()[key] for key in ('expected_revision', 'case_revision', 'lineage_id')}
        observed = self.client.post(url, {**command, 'action': 'observe', 'evidence_id': saved.json()['id'], 'outcome': 'found'},
                                    content_type='application/json')
        self.assertEqual(observed.status_code, 201, observed.content)
        self.client.force_login(f['reviewer'])
        current = self.client.get(url).json()
        self.assertIn('approve', current['review_options'])
        decision = self.client.post(url, {'action': 'review', 'check_id': observed.json()['record_id'],
            'expected_revision': current['expected_revision'], 'case_revision': current['case_revision'],
            'evidence_id': f['e'].pk, 'verdict': 'approve', 'reason': 'Independent review of this supplied reference.'},
            content_type='application/json')
        self.assertEqual(decision.status_code, 201, decision.content)
        self.advance()
        current = self.client.get(url)
        self.assertEqual(current.status_code, 200, current.content)
        self.assertEqual(current.json()['verified']['incumbent']['incumbent_version'], 'sync-api')
        self.assertFalse(current.json()['verified']['posting_performed'])
        Grant.objects.filter(case=f['case'], user=f['reviewer'], action='ledger.private.read').update(active=False)
        self.assertIn(self.client.get(url).status_code, (403, 404))
    def test_private_reader_and_generic_disclosure_denied(self):
        self.accepted();f=self.f
        self.assertFalse(public_evidence(Evidence.objects.all()).filter(pk=self.work.source_head_id).exists());self.assertFalse(public_agent_runs(AgentRun.objects.all()).filter(process_id='F01').exists())
        Grant.objects.filter(case=f['case'],user=f['reviewer'],action='ledger.private.read').update(active=False)
        self.client.force_login(f['reviewer'])
        before = self.rows()
        for suffix in ('', '/incumbent-reference', '/history'):
            denied = self.client.get(f'/api/v1/work/{self.work.pk}{suffix}')
            self.assertIn(denied.status_code, (403, 404))
            self.assertNotIn('source', denied.json())
        self.assertEqual(before, self.rows())

    def test_live_investigation_requires_exact_private_reader_and_worker_claim(self):
        from apps.agents.factory_catalogue import SyntheticFactoryCoordinator

        self.start()
        f = self.f
        reader = f['reviewer']
        self.client.force_login(reader)
        label = 'Investigating the supplied ledger reference.'
        api = f'/api/v1/work/{self.work.pk}'
        self.assertNotIn('current_activity', self.client.get(api).json())

        class ObserveInvestigation(SyntheticFactoryCoordinator):
            def choose(provider, context):
                self.assertEqual(context['eligible'], ['ACT04'])
                active = self.client.get(api)
                self.assertEqual(active.status_code, 200, active.content)
                self.assertEqual(active.json()['current_activity'], {'label': label, 'watching': True})
                panel = self.client.get(api + '/incumbent-reference')
                self.assertEqual(panel.status_code, 200, panel.content)
                self.assertNotContains(panel, label)
                self.assertEqual(panel.json()['review_options'], [])
                for actor, action in ((reader, 'ledger.private.read'), (f['actor'], 'agent.ledger')):
                    grant = Grant.objects.filter(case=f['case'], user=actor, action=action)
                    self.assertTrue(grant.filter(active=True).exists())
                    grant.update(active=False)
                    try:
                        reduced = self.client.get(api)
                        if reduced.status_code == 200:
                            self.assertNotIn('current_activity', reduced.json())
                        else:
                            self.assertIn(reduced.status_code, (403, 404))
                    finally:
                        grant.update(active=True)
                self.assertEqual(self.client.get(api).json()['current_activity'], {'label': label, 'watching': True})
                self.assertFalse(LedgerLineage.objects.filter(case=f['case']).exists())
                return super().choose(context)

        self.assertTrue(factory.run_once(self.work.pk, provider=ObserveInvestigation()))
        self.assertNotIn('current_activity', self.client.get(api).json())
        self.assertTrue(self.work.activities.filter(kind='ACT04', status='succeeded').exists())
        self.assertFalse(LedgerLineage.objects.filter(case=f['case']).exists())

    def test_uncertain_observation_never_retries_or_verifies(self):
        self.start();self.advance();w=flow.lineage(self.work);verify(self.f,w,{'state':'unknown','target_reference':None,'incumbent_version':None});self.advance();self.assertNotEqual(self.work.status,'verified');self.assertEqual(LedgerLineage.objects.count(),1)
        with self.assertRaises(ValidationError):flow.verify(self.work,self.f['actor'])
    def test_correction_requires_new_review_preserves_prior_history(self):
        w,x=self.accepted();f=self.f;body=copy.deepcopy(f['v']['source']);body['outcome']='uncertain';e=evidence(f,'ledger_source',body)
        flow.correct(f['actor'],self.work.pk,self.work.revision,rev(f['case']),e.pk,w.pk,'Correct supplied source status');self.advance();new=flow.lineage(self.work);self.assertNotEqual(new.pk,w.pk);self.assertEqual(new.predecessor_id,w.pk);self.assertTrue(x.decisions.exists());self.assertNotEqual(self.work.status,'verified')
        nx=verify(f,new);review(f,nx);self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
    def test_typed_human_commands_and_stale_revisions(self):
        self.start();self.advance();f=self.f;w=flow.lineage(self.work);x=verify(f,w)
        with self.assertRaises(PermissionDenied):flow.command(f['actor'],self.work.pk,self.work.revision,rev(f['case']),'review',x.pk,f['e'].pk,'approve')
        with self.assertRaises(ValidationError):flow.command(f['reviewer'],self.work.pk,self.work.revision-1,rev(f['case']),'review',x.pk,f['e'].pk,'approve')
        flow.command(f['reviewer'],self.work.pk,self.work.revision,rev(f['case']),'review',x.pk,f['e'].pk,'approve');self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
    def test_duplicate_claim_and_revoked_verifier_hold_current_output(self):
        w,x=self.accepted();f=self.f;capture(f)
        with self.assertRaises(ValidationError):flow.verify(self.work,f['actor'])
        self.assertTrue(flow.projection(f['actor'],self.work)['readiness_changed'])
    def test_duplicate_factory_source_is_refused_and_can_extend_earlier_lineage(self):
        f=self.f;earlier=capture(f);self.start();self.advance()
        self.assertIsNone(flow.lineage(self.work))
        self.assertEqual(LedgerLineage.objects.filter(case=f['case']).count(),1)
        self.client.force_login(f['actor'])
        root = f'/api/v1/work/{self.work.pk}'
        panel = self.client.get(root + '/incumbent-reference').json()
        self.assertEqual((panel['stage'], panel['conflict_id']), ('duplicate', earlier.pk))
        self.assertEqual(panel['source_id'], self.source.pk)
        response = self.client.post(root + '/corrections', {
            'line': flow.DEFINITION, 'expected_revision': panel['expected_revision'],
            'case_revision': panel['case_revision'],
            'source': {'evidence_id': self.source.pk, 'predecessor_id': earlier.pk},
            'reason': 'The selected evidence is a correction to the original lineage.',
        }, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['work_id'], self.work.pk)
        self.advance();self.assertEqual(flow.lineage(self.work).predecessor_id,earlier.pk)
    def test_focused_observation_and_rejection_require_fresh_proof(self):
        self.start();self.advance();f=self.f;w=flow.lineage(self.work)
        value={k:w.payload[k] for k in ['provider','realm','entity','source_reference','target_reference',
                                      'transaction_date','accounting_period','treatment_evidence_id']}
        value.update(state='found',observed_at=(timezone.now()-timedelta(seconds=1)).isoformat(),incumbent_version='sync-1')
        proof=evidence(f,'quickbooks_verification',value)
        url = f'/api/v1/work/{self.work.pk}/incumbent-reference'
        self.client.force_login(f['actor'])
        current = self.client.get(url).json()
        self.assertTrue(current['can_observe'])
        command = {'action': 'observe', 'expected_revision': current['expected_revision'],
                   'case_revision': current['case_revision'], 'lineage_id': w.pk,
                   'evidence_id': proof.pk, 'outcome': 'unknown'}
        mismatch = self.client.post(url, command, content_type='application/json')
        self.assertEqual(mismatch.status_code, 422, mismatch.content)
        self.assertIn('selected outcome must match', mismatch.json()['message'])
        self.assertFalse(w.checks.exists())
        response = self.client.post(url, {**command, 'outcome': 'found'}, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        check = w.checks.get()
        self.assertEqual(response.json()['record_id'], check.pk)
        self.assertEqual(self.client.get(url).json()['review_hold_code'], 'independent_reviewer_required')
        self.client.force_login(f['reviewer'])
        panel = self.client.get(url).json()
        self.assertCountEqual(panel['review_options'], ['approve', 'reject'])
        response = self.client.post(url, {'action': 'review', 'expected_revision': panel['expected_revision'],
            'case_revision': panel['case_revision'], 'check_id': check.pk, 'evidence_id': f['e'].pk,
            'verdict': 'reject', 'reason': 'Sample evidence does not establish the reference.'},
            content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        rejected = self.client.get(url).json()
        self.assertEqual(rejected['stage'], 'rejected')
        self.assertEqual(rejected['latest_decision']['id'], response.json()['record_id'])
        self.assertEqual(rejected['latest_decision']['reason'], 'Sample evidence does not establish the reference.')
        self.assertEqual(rejected['review_options'], [])
        self.assertIsNone(rejected['verified'])
        with self.assertRaisesMessage(ValidationError,'Supply fresh evidence'):
            ledger.review(f['reviewer'],f['case'].pk,check.pk,f['e'].pk,'approve',rev(f['case']))
        with self.assertRaisesMessage(ValidationError,'Supply fresh evidence'):
            ledger.verify(f['actor'],f['case'].pk,w.pk,proof.pk,rev(f['case']))
        fresh=verify(f,w,{'incumbent_version':'sync-2'});review(f,fresh)
        self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        self.assertEqual(self.client.get(url).json()['check_id'], fresh.pk)
    def test_after_a_rejection_a_recheck_reopens_the_check_and_refusals_use_plain_words(self):
        self.start();self.advance();f=self.f;w=flow.lineage(self.work)
        check=verify(f,w);review(f,check,'reject');self.advance()
        url = f'/api/v1/work/{self.work.pk}/incumbent-reference'
        def post(body,user=f['actor']):
            self.client.force_login(user);page=self.client.get(url).json()
            return self.client.post(url,{'expected_revision':page['expected_revision'],'case_revision':page['case_revision'],**body},content_type='application/json')
        self.client.force_login(f['reviewer'])
        self.assertEqual(self.client.get(url).json()['stage'],'rejected')
        # "restart" is only for stopped work: the refusal says so without internal words
        refused=post({'action':'restart','reason':'Try again'})
        self.assertEqual(refused.status_code,422,refused.content)
        self.assertIn('only for work that was stopped',refused.json()['message'])
        self.assertNotIn('settled',refused.json()['message'])
        recheck=post({'action':'recheck','reason':'The reference was fixed in QuickBooks'})
        self.assertEqual(recheck.status_code,201,recheck.content)
        self.client.force_login(f['reviewer'])
        reopened=self.client.get(url).json()
        self.assertEqual(reopened['stage'],'recheck_open')
        self.assertEqual(reopened['review_options'],[])
    
    def test_cancellation_no_capture_and_unknown_command(self):
        self.start();f=self.f;factory.manage(f['actor'],self.work.pk,self.work.revision,'cancel');self.advance();self.assertEqual(self.work.status,'cancelled');self.assertEqual(LedgerLineage.objects.count(),0)
        with self.assertRaises(ValidationError):flow.command(f['reviewer'],self.work.pk,self.work.revision,rev(f['case']),'review',1,f['e'].pk,'approve')

    def test_exact_http_intake_and_commands_reject_extra_fields(self):
        from apps.core.presentation import workspace_name

        f = self.f
        self.client.force_login(f['actor'])
        choice = self.client.get('/api/v1/lines/projects', {'line': flow.DEFINITION})
        self.assertEqual(choice.status_code, 200, choice.content)
        project = next(item for item in choice.json()['items'] if item['case_id'] == str(f['case'].pk))
        self.assertIn(workspace_name(f['case']), project['title'])
        self.assertNotContains(choice, 'Case object (')
        body = {'line': flow.DEFINITION, 'case_id': project['case_id'], 'case_revision': project['case_revision'],
                'idempotency_key': 'http-ledger', 'intake': {'evidence_id': self.source.pk, 'predecessor_id': None}}
        response = self.client.post('/api/v1/work', body, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        self.work = FactoryWork.objects.get(pk=response.json()['work_id'], key='http-ledger')
        self.advance()
        url = f'/api/v1/work/{self.work.pk}/incumbent-reference'
        panel = self.client.get(url).json()
        before = self.rows()
        refused = self.client.post(url, {'action': 'observe', 'expected_revision': panel['expected_revision'],
            'case_revision': panel['case_revision'], 'lineage_id': panel['lineage_id'],
            'evidence_id': self.source.pk, 'outcome': 'found', 'post_to_quickbooks': 'yes'},
            content_type='application/json')
        self.assertEqual(refused.status_code, 422, refused.content)
        self.assertEqual(refused.json()['code'], 'invalid_input')
        self.assertEqual(before, self.rows())
        checked = verify(f, flow.lineage(self.work), {'state': 'unknown'})
        self.assertEqual(checked.status, 'held')
        detail = self.client.get(url)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()['check_id'], checked.pk)
        self.assertEqual(detail.json()['observation']['state'], 'unknown')
        self.assertIsNone(detail.json()['verified'])
        self.assertEqual(detail.json()['review_options'], [])
        self.assertIn('predecessor_id', detail.json())
        self.assertNotContains(detail, 'LedgerLineage object')
        self.assertFalse(checked.decisions.exists())
    def test_recheck_current_observation_reuses_lineage_and_budget(self):
        w,x=self.accepted();f=self.f;spent=self.work.budget_used;verify(f,w,{'state':'unknown'});flow.recheck(f['actor'],self.work.pk,self.work.revision,rev(f['case']),'Inspect changed incumbent evidence');self.advance();self.assertNotEqual(self.work.status,'verified');self.assertGreaterEqual(self.work.budget_used,spent);self.assertEqual(LedgerLineage.objects.count(),1)
        nx=verify(f,w);review(f,nx);self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)

    def test_existing_native_lineage_is_reused_not_recaptured(self):
        f=self.f;w=ledger.capture(f['actor'],f['case'].pk,self.source.pk,None,rev(f['case']));x=verify(f,w);review(f,x)
        self.start();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding);self.assertEqual(flow.lineage(self.work).pk,w.pk);self.assertEqual(LedgerLineage.objects.count(),1)
    def test_agent_cannot_select_posting_or_human_approval(self):
        self.start()
        class Malicious:
            def choose(self,context):return {'activity':'ACT13','citations':context['evidence_ids']}
        factory.run_once(self.work.pk,provider=Malicious());self.work.refresh_from_db();self.assertEqual(self.work.status,'blocked');self.assertEqual(LedgerLineage.objects.count(),0)
    def test_expired_supplied_observation_is_held_without_mutation(self):
        self.start();self.advance();f=self.f;w=flow.lineage(self.work);before=self.rows()
        with self.assertRaises(ValidationError):verify(f,w,{'observed_at':(timezone.now()-timedelta(days=2)).isoformat()})
        self.assertEqual(w.checks.count(),0)

    def test_explicit_cancelled_restart_preserves_budget_and_original_identity(self):
        self.start();f=self.f;factory.manage(f['actor'],self.work.pk,self.work.revision,'cancel');self.advance();spent=self.work.budget_used;head=self.work.source_head_id
        flow.restart(f['actor'],self.work.pk,self.work.revision,rev(f['case']),'Resume supplied reference review');self.advance();self.assertEqual(self.work.source_head_id,head);self.assertGreaterEqual(self.work.budget_used,spent);self.assertEqual(LedgerLineage.objects.count(),1)
    def test_queue_review_owner_is_independent_configured_finance(self):
        self.start();self.advance();f=self.f;verify(f,flow.lineage(self.work));self.work.case.refresh_from_db()
        from apps.workflows.factory_views import presentation
        row=presentation(f['actor'],self.work);self.assertFalse(row['ledger']['can_review']);self.assertFalse(row['needs_me']);self.assertIn(f['reviewer'].username,row['owner'])
        row=presentation(f['reviewer'],self.work);self.assertTrue(row['ledger']['can_review']);self.assertTrue(row['needs_me'])

    def test_revoked_intake_authority_cannot_prevent_safe_cancellation(self):
        self.start();f=self.f;Grant.objects.filter(case=f['case'],user=f['actor'],action='factory.start').update(active=False)
        evidence_count=Evidence.objects.count();head=self.work.source_head_id
        factory.manage(f['actor'],self.work.pk,self.work.revision,'cancel');self.advance();self.assertEqual(self.work.status,'cancelled');self.assertEqual(LedgerLineage.objects.count(),0)
        self.assertEqual(Evidence.objects.count(),evidence_count);self.assertEqual(self.work.source_head_id,head);self.assertFalse(self.work.activities.filter(kind='ACT13').exists())
        with self.assertRaises(ValidationError):factory.manage(f['actor'],self.work.pk,self.work.revision,'resume')
        with self.assertRaises(ValidationError):flow.recheck(f['actor'],self.work.pk,self.work.revision,rev(f['case']),'Cannot reopen a cancelled intent')
        self.work.refresh_from_db();self.assertEqual(self.work.status,'cancelled');self.assertEqual(Evidence.objects.count(),evidence_count)

    def test_private_investigation_identifies_exact_configured_scope_and_review_gaps(self):
        f=self.f;self.source=evidence(f,'ledger_source',dict(f['v']['source'],realm='unconfigured-realm',outcome='uncertain'));self.start();before=self.rows()
        assessment=flow.investigation(self.work,f['actor']);self.assertEqual(before,self.rows());self.assertIn({'field':'realm','matches_configured_scope':False},assessment['scope_checks']);self.assertIn('configured_scope',[x['code'] for x in assessment['findings']]);self.assertFalse(assessment['decision_assessment']['currently_approved']);self.assertEqual(assessment['observation_assessment']['state'],None);self.assertIn(self.source.pk,assessment['citations'])
        self.assertEqual(LedgerLineage.objects.count(),0);self.assertFalse(assessment['posting_performed']);self.assertFalse(assessment['cross_case_details_read'])
    def test_a_missing_permission_is_named_and_the_work_continues_once_it_is_given(self):
        from apps.core.models import Audit
        self.start();f=self.f;grant=Grant.objects.filter(case=f['case'],user=f['actor'],action='agent.ledger')
        grant.update(active=False)
        self.assertFalse(factory.run_once(self.work.pk));self.work.refresh_from_db()
        self.assertEqual(self.work.status,'blocked');self.assertIn('agent work on ledger',self.work.finding);self.assertIn('access managers',self.work.finding)
        self.client.force_login(f['actor']);row=next(r for r in self.client.get('/api/v1/work?queue=exceptions').json()['items'] if r['id']==self.work.pk)
        self.assertEqual(row['exception_code'],'permission_missing');self.assertIn('agent work on ledger',row['exception_next_step']);self.assertIn('access managers',row['exception_next_step'])
        self.assertFalse(factory.run_once(self.work.pk));self.work.refresh_from_db();self.assertEqual(self.work.status,'blocked')
        grant.update(active=True)
        self.assertTrue(factory.run_once(self.work.pk));self.work.refresh_from_db()
        self.assertEqual(self.work.status,'ready');self.assertTrue(self.work.activities.filter(kind='ACT04',status='succeeded').exists())
        self.assertEqual(list(Audit.objects.filter(data__work=self.work.pk,action__startswith='factory.permission').order_by('pk').values_list('action',flat=True)),['factory.permission_missing','factory.permission_restored'])
    def test_investigation_changes_with_native_uncertainty_and_independent_review(self):
        self.start();self.advance();f=self.f;w=flow.lineage(self.work);x=verify(f,w,{'state':'unknown','incumbent_version':None})
        unknown=flow.investigation(self.work,f['actor']);self.assertEqual(unknown['observation_assessment']['state'],'unknown');self.assertFalse(unknown['observation_assessment']['current']);self.assertTrue(unknown['findings'])
        x=verify(f,w);review(f,x);before=self.rows();accepted=flow.investigation(self.work,f['actor']);self.assertEqual(before,self.rows());self.assertTrue(accepted['observation_assessment']['current']);self.assertTrue(accepted['decision_assessment']['currently_approved']);self.assertEqual(accepted['findings'],[]);self.assertFalse(accepted['approval_granted'])

from .ledger_resolution_helpers import fixture as resolution_fixture,second_case,propose,confirm,current,fresh
class FactoryLedgerResolutionTests(FactoryLedgerTests):
    fixture_factory=staticmethod(resolution_fixture)
    # Inherit only helpers, not duplicate baseline tests with different policy assumptions.
    test_native_chain_current_history_and_read_preservation=None
    test_private_reader_and_generic_disclosure_denied=None
    test_uncertain_observation_never_retries_or_verifies=None
    test_correction_requires_new_review_preserves_prior_history=None
    test_typed_human_commands_and_stale_revisions=None
    test_duplicate_claim_and_revoked_verifier_hold_current_output=None
    test_cancellation_no_capture_and_unknown_command=None
    test_after_a_rejection_a_recheck_reopens_the_check_and_refusals_use_plain_words=None
    test_exact_http_intake_and_commands_reject_extra_fields=None
    test_recheck_current_observation_reuses_lineage_and_budget=None
    test_existing_native_lineage_is_reused_not_recaptured=None
    test_agent_cannot_select_posting_or_human_approval=None
    test_expired_supplied_observation_is_held_without_mutation=None
    test_explicit_cancelled_restart_preserves_budget_and_original_identity=None
    test_queue_review_owner_is_independent_configured_finance=None
    test_revoked_intake_authority_cannot_prevent_safe_cancellation=None
    test_private_investigation_identifies_exact_configured_scope_and_review_gaps=None
    test_investigation_changes_with_native_uncertainty_and_independent_review=None
    def resolved(self,cross=False,target=False):
        f=self.f;self.start();self.advance();selected=flow.lineage(self.work)
        if target:
            other=capture(f,dict(selected.payload,source_reference='TX-002'));verify(f,other)
            correction=evidence(f,'ledger_source',dict(selected.payload,target_reference='QB-102'))
            flow.correct(f['actor'],self.work.pk,self.work.revision,rev(f['case']),correction.pk,selected.pk,'Correct mistaken target reference');self.advance();new=flow.lineage(self.work)
            verify(f,selected,{'target_reference':'QB-102'});verify(f,new)
            r=propose(f,new,[selected],[selected,new,other],mode='reference_correction');selected=new
        else:
            g=second_case(f) if cross else f;other=capture(g);verify(f,selected);verify(g,other);r=propose(f,selected,[other])
        self.advance();self.assertNotEqual(self.work.status,'verified');confirm(f,r);current(f,selected);self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        return selected,r
    def test_resolved_same_case_alias_then_withdrawal(self):
        selected,r=self.resolved();confirm(self.f,r,'withdraw')
        with self.assertRaises(ValidationError):flow.verify(self.work,self.f['actor'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def test_resolved_cross_case_alias_then_participant_grant_revocation(self):
        selected,r=self.resolved(cross=True);other=r.members.exclude(lineage=selected).get().lineage
        Grant.objects.filter(case=other.case,user=self.f['reviewer'],action='ledger.resolve_review').update(active=False)
        with self.assertRaises(ValidationError):flow.verify(self.work,self.f['actor'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def test_resolved_target_correction_then_stale_policy(self):
        selected,r=self.resolved(target=True);transition(self.f['actor'],self.f['resolution_policy'].pk,'revoked')
        with self.assertRaises(ValidationError):flow.verify(self.work,self.f['actor'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')

    def test_resolution_uses_current_policy_context_for_existing_observations(self):
        from .ledger_helpers import policy
        from apps.policy.ledger_validators import RULES
        f=self.f;self.start();self.advance();selected=flow.lineage(self.work);other=capture(f);verify(f,selected);verify(f,other)
        policy(f,RULES,dict(f['v']['rules'],max_age_seconds=7200))
        r=propose(f,selected,[other]);confirm(f,r);current(f,selected);self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)

    def test_retained_target_claim_gets_its_own_factory_output_after_resolution(self):
        selected,r=self.resolved(target=True);f=self.f;other=r.members.get(disposition='retained').lineage;current(f,other)
        retained=flow.start(f['actor'],f['case'].pk,'retained-target',other.evidence_id,None,rev(f['case']))
        factory.run_until_wait(retained.pk);retained.refresh_from_db();self.assertEqual(retained.status,'verified',retained.finding);self.assertEqual(flow.lineage(retained).pk,other.pk)
        confirm(f,r,'withdraw')
        with self.assertRaises(ValidationError):flow.verify(retained,f['actor'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=retained.pk).update(status='verified')
