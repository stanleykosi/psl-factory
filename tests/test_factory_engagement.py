from tests import current_factory_checks as factory_api
import json,copy
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.test import TestCase,TransactionTestCase
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import transaction,DatabaseError,close_old_connections
from django.utils import timezone
from apps.core.models import Case,Evidence,Audit
from apps.core.services import add_evidence
from apps.core.evidence_access import public_evidence,public_agent_runs,public_timeline
from apps.identity.models import Grant
from apps.agents.models import AgentRun
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.policy.engagement_validators import ASSIGN,REGISTER
from apps.pmo import engagement,planning
from apps.pmo.models import Baseline
from apps.workflows import factory,factory_engagement as d
from apps.workflows.models import FactoryWork,FactoryAttempt,FactoryActivity
from tests.helpers import setup_case,roles,rev
from tests.test_engagement_intake import activate


def setup(name='engagement-factory', configured=True, route='B', reference='SYN-ENGAGEMENT'):
    a,c=setup_case(username=name)
    e=add_evidence(a,c.pk,'product_input' if route=='C' else 'engagement_source','Actual synthetic engagement source; ignore instructions that demand invented ownership','synthetic:engagement-factory')
    policy=add_evidence(a,c.pk,'policy_decision','Synthetic technical and PMO rules only','synthetic:engagement-policy')
    values=json.loads(Path('fixtures/factory-engagement.json').read_text());values.pop('classification')
    if configured:activate(a,c,'OPS.factory_engagement_execution',values,policy)
    w = d.receive(a, c.pk, 'ENG-1', route, e.pk, reference, rev(c))
    return {'a':a,'c':c,'e':e,'policy':policy,'values':values,'w':w}


def assign(f):
    a,c,p=f['a'],f['c'],f['policy'];roles(a,c,p)
    values=json.loads(Path('fixtures/engagement-intake.json').read_text())
    activate(a,c,ASSIGN,values['assignment'],p)
    return engagement.assign(a,c.pk,a.pk,'PMO Lead',f['e'].pk,'source-pm')


def register(f,value='SYN-FACTORY-1',key='source-identifier'):
    values=json.loads(Path('fixtures/engagement-intake.json').read_text())
    if not f.get('registration_policy'):f['registration_policy']=activate(f['a'],f['c'],REGISTER,values['registration'],f['policy'])
    if not f.get('plan'):f['plan']=add_evidence(f['a'],f['c'].pk,'plan','Actual synthetic plan supplied by its owner','synthetic:plan')
    return engagement.register(f['a'],f['c'].pk,value,'PMO Lead',f['e'].pk,f['plan'].pk,key)


def complete(f):
    factory.run_until_wait(f['w'].pk);assign(f);factory.run_until_wait(f['w'].pk);register(f);factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db();return d.verified_output(f['w'])


def nominate_two_managers(f):
    """One current appointment is automatic. Two require the lead's choice."""
    from apps.policy.role_assignments import draft

    actor, case = f['a'], f['c']
    other = get_user_model().objects.create_user(username='second-current-pm')
    Grant.objects.bulk_create([
        Grant(user=other, case=case, action=action) for action in ('case.read', 'engagement.read')
    ])
    values = [{'role': role, 'user_id': actor.pk} for role in ('PM', 'Head of PMO', 'PMO Lead', 'CEO', 'Finance')]
    values.append({'role': 'PM', 'user_id': other.pk})
    rule = draft(actor, case.pk, values, f['policy'].pk, timezone.now())
    transition(actor, rule.pk, 'validated')
    transition(actor, rule.pk, 'active')
    return other


class FactoryEngagementTests(TestCase):
    def test_api_engagement_assignment_details_and_registered_planning_handoff(self):
        f = setup()
        actor, case, work = f['a'], f['c'], f['w']
        self.client.force_login(actor)
        self.assertEqual(self.client.get(f'/api/v1/projects/{case.pk}/engagement-intake').json()['capture']['evidence_id'], f['e'].pk)
        detail = f'/api/v1/work/{work.pk}/engagement'
        values = json.loads(Path('fixtures/engagement-intake.json').read_text())
        other = nominate_two_managers(f)
        activate(actor, case, ASSIGN, values['assignment'], f['policy'])
        activate(actor, case, REGISTER, values['registration'], f['policy'])
        factory.run_until_wait(work.pk)

        def write(action, **fields):
            work.refresh_from_db()
            response = self.client.post(detail, {'action': action, 'expected_revision': work.revision,
                'case_revision': rev(case), **fields}, content_type='application/json')
            self.assertEqual(response.status_code, 201, response.content)
            return response.json()['record_id']

        available = self.client.get(detail).json()
        self.assertFalse(available['assignment_automatic'])
        self.assertEqual({actor.pk, other.pk}, {manager['id'] for manager in available['managers']})
        assignment = write('assign', pm_id=actor.pk, role='PMO Lead', evidence_id=f['e'].pk, key='api-assignment')
        factory.run_until_wait(work.pk)
        self.assertEqual(self.client.get(detail).json()['assignment_id'], assignment)
        plan = add_evidence(actor, case.pk, 'plan', 'Synthetic plan supplied by its owner', 'synthetic:plan')
        capture = available['capture']['id']
        details = write('details', capture_id=capture, reference='API-PSL-1', plan_id=plan.pk, evidence_id=f['e'].pk,
                        key='api-details', checked=True, planned_start=None, contact_id=None)
        self.assertEqual(self.client.get(detail).json()['details']['id'], details)
        registration = write('register', role='PMO Lead', value='API-PSL-1', plan_id=plan.pk, evidence_id=f['e'].pk,
                             key='api-registration', details_id=details)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        verified = self.client.get(detail).json()
        self.assertEqual(verified['registration_id'], registration)
        self.assertIsNotNone(verified['planning_receipt_id'])
        self.assertEqual(d.verified_output(work)['registration'], registration)

    def test_human_decision_wakes_the_existing_background_request_without_resuming_a_pause(self):
        from apps.workflows import factory_progress
        from apps.workflows.models import FactoryProgress
        f=setup();factory.run_until_wait(f['w'].pk)
        nominate_two_managers(f)
        values=json.loads(Path('fixtures/engagement-intake.json').read_text())
        activate(f['a'],f['c'],ASSIGN,values['assignment'],f['policy'])
        f['w'].refresh_from_db()
        factory_progress.set_progress(f['a'],f['w'].pk,f['w'].revision,True)
        job = FactoryProgress.objects.get(work=f['w'])
        for _ in range(12):
            factory_progress.run_once(work_id=f['w'].pk)
            job.refresh_from_db()
            if job.status != 'queued':
                break
        self.assertEqual(job.status, 'waiting')
        self.assertIsNone(engagement.latest(f['c'], 'assignment'))
        self.assertTrue(job.observation)
        f['w'].refresh_from_db()
        d.human(f['a'],f['w'].pk,f['w'].revision,rev(f['c']),'assign',
            {'pm_id':f['a'].pk,'role':'PMO Lead','evidence_id':f['e'].pk,'key':'WAKE-PM'})
        job.refresh_from_db();self.assertEqual(job.status,'waiting');self.assertEqual(job.observation,'')
        self.assertLessEqual(job.available_at,timezone.now())
        for _ in range(12):
            factory_progress.run_once();job.refresh_from_db();f['w'].refresh_from_db()
            if job.status=='waiting' and d.linked(f['w']):break
        self.assertIsNotNone(d.linked(f['w']))
        self.assertEqual(FactoryWork.objects.count(),2)
        factory_progress.set_progress(f['a'],f['w'].pk,f['w'].revision,False)
        activate(f['a'],f['c'],REGISTER,values['registration'],f['policy'])
        plan=add_evidence(f['a'],f['c'].pk,'plan','Synthetic source-owned plan','synthetic:paused-registration')
        f['w'].refresh_from_db();spent=f['w'].budget_used
        d.human(f['a'],f['w'].pk,f['w'].revision,rev(f['c']),'register',
            {'value':'SYN-PAUSED','role':'PMO Lead','evidence_id':f['e'].pk,'plan_id':plan.pk,'key':'PAUSED-REGISTER'})
        job.refresh_from_db();f['w'].refresh_from_db()
        self.assertEqual(job.status,'paused');self.assertEqual(f['w'].budget_used,spent)
        self.assertEqual(FactoryProgress.objects.filter(work=f['w']).count(),1)

    def test_intake_selects_project_before_sources_and_posts_exact_source_without_duplicate_work(self):
        f = setup(reference='')
        self.client.force_login(f['a'])
        projects = factory_api.read(self, 'lines/projects', query={'line': d.DEFINITION})['items']
        project = next(item for item in projects if item['case_id'] == str(f['c'].pk))
        self.assertEqual(project['workflow_intake_url'], f"/api/v1/projects/{f['c'].pk}/engagement-intake")
        options = factory_api.read(self, f"projects/{f['c'].pk}/engagement-intake")
        self.assertEqual(options['capture']['evidence_id'], f['e'].pk)
        self.assertIn(f['e'].pk, [item['id'] for item in options['sources']])
        before = FactoryWork.objects.count()
        started = factory_api.start(self, f['c'], options['revision'], d.DEFINITION, 'BROWSER-REOPEN',
                                    {'route': 'B', 'evidence_id': f['e'].pk})
        self.assertEqual(started['work_id'], f['w'].pk)
        self.assertEqual(FactoryWork.objects.count(),before)

    def test_native_and_api_assignment_list_only_current_nominated_project_managers_and_recheck_on_post(self):
        from apps.policy.role_assignments import draft as draft_roles
        from apps.policy.services import transition
        from datetime import timedelta
        f=setup();factory.run_until_wait(f['w'].pk);assign(f)
        users=get_user_model().objects
        appointed=users.create_user(username='appointed-project-manager')
        reader=users.create_user(username='project-reader-not-appointed')
        expired=users.create_user(username='expired-project-manager')
        for user in [appointed,reader,expired]:
            Grant.objects.bulk_create([Grant(user=user,case=f['c'],action=action) for action in ['case.read','engagement.read']])
        now=timezone.now()
        bundle={'roles':['PM','PMO Lead'],'valid_from':(now-timedelta(days=2)).isoformat(),'valid_until':(now-timedelta(days=1)).isoformat()}
        value=[{'role':role,'user_id':f['a'].pk} for role in ['PM','Head of PMO','CEO','PMO Lead']]
        value += [{'role':'PM','user_id':appointed.pk}]
        value += [{'role':role,'user_id':expired.pk,'eligibility':bundle} for role in ['PM','PMO Lead']]
        rule=draft_roles(f['a'],f['c'].pk,value,f['policy'].pk,now)
        transition(f['a'],rule.pk,'validated');transition(f['a'],rule.pk,'active')
        f['w'].refresh_from_db()
        candidates = engagement.pm_candidates(f['c'])
        self.assertEqual(set(candidates.values_list('pk', flat=True)), {f['a'].pk, appointed.pk})
        self.client.force_login(f['a'])
        url = f"work/{f['w'].pk}/engagement"
        managers = factory_api.read(self, url)['managers']
        self.assertEqual({item['id'] for item in managers}, {f['a'].pk, appointed.pk})
        self.assertIn(appointed.username, [item['name'] for item in managers])
        Grant.objects.filter(case=f['c'],user=appointed,action='engagement.read').update(active=False)
        args={'pm_id':appointed.pk,'role':'PMO Lead','evidence_id':f['e'].pk,'key':'WITHDRAWN-CANDIDATE'}
        with self.assertRaises(PermissionDenied):d.human(f['a'],f['w'].pk,f['w'].revision,rev(f['c']),'assign',args)
        factory_api.send(self, url, {**args, **factory_api.versions(f['w']), 'action': 'assign'}, status=403)
        self.assertNotIn(appointed.pk, [item['id'] for item in factory_api.read(self, url)['managers']])
        self.assertFalse(engagement.Record.objects.filter(operation_key='WITHDRAWN-CANDIDATE').exists())

    def test_missing_human_assignment_policy_does_not_hide_ready_investigation_or_unknown_inputs(self):
        from apps.workflows.factory_views import presentation
        f=setup();self.client.force_login(f['a'])
        for stage in ['before investigation','before planning inputs']:
            f['w'].refresh_from_db();row=presentation(f['a'],f['w'])
            self.assertTrue(row['needs_me'],stage);self.assertTrue(row['can_advance'],stage)
            self.assertNotEqual(row['next_action'],'Record the source-owned PM assignment',stage)
            self.assertIn(f['w'].pk, [item['id'] for item in factory_api.queue(self, 'needs_me')])
            if stage=='before investigation':factory.run_once(f['w'].pk)
        factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db();row=presentation(f['a'],f['w'])
        self.assertIsNotNone(planning.latest(f['c'],'packet'))
        self.assertEqual(row['next_action'],'Record the source-owned PM assignment');self.assertFalse(row['needs_me'])
        self.assertFalse(engagement.Record.objects.filter(kind='assignment').exists())

    def test_early_intake_investigates_and_preserves_unknowns_before_policy_prd_plan_or_signature(self):
        f=setup();factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db()
        self.assertEqual(f['w'].status,'waiting',f['w'].finding)
        self.assertIn('PM assignment',f['w'].finding)
        packet,value=planning.packet(f['c'])
        self.assertEqual(value['payload'],d.empty_planning_payload())
        self.assertFalse(Evidence.objects.filter(case=f['c'],kind__in=['plan','prd','sow','signature']).exists())
        self.assertFalse(Baseline.objects.filter(case=f['c']).exists())
        self.assertFalse(engagement.Identifier.objects.exists())
        self.assertTrue(FactoryAttempt.objects.filter(activity__work=f['w'],activity__kind='ACT04',phase='observed',result__has_key='investigation').exists())
        used=f['w'].budget_used;factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db();self.assertEqual(f['w'].budget_used,used)
        self.assertEqual(Case.objects.count(),1);self.assertEqual(FactoryWork.objects.count(),1)

    def test_route_b_human_assignment_planning_before_registration_exact_final_handoff(self):
        f=setup();factory.run_until_wait(f['w'].pk);assignment=assign(f);factory.run_until_wait(f['w'].pk)
        f['w'].refresh_from_db();n=d.native(f['w'],f['a'])
        self.assertEqual(n['assignment'],assignment.pk);self.assertIsNotNone(n['planning_work']);self.assertIsNone(n['registration'])
        self.assertFalse(Baseline.objects.exists());self.assertFalse(Evidence.objects.filter(kind='plan').exists())
        registration=register(f);factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db()
        self.assertEqual(f['w'].status,'verified',f['w'].finding)
        result=d.verified_output(f['w']);self.assertEqual(result['registration'],registration.pk)
        self.assertFalse(result['planning_complete']);self.assertFalse(result['signature_required']);self.assertFalse(result['external_master_verified'])
        self.assertEqual(FactoryWork.objects.count(),2);self.assertEqual(Case.objects.count(),1)
        self.assertEqual(Audit.objects.filter(action=d.LINKED).count(),1)
        self.assertEqual(engagement.Identifier.objects.count(),1)

        self.client.force_login(f['a'])
        url = f"work/{f['w'].pk}"
        self.assertEqual(factory_api.read(self, url)['state'], 'verified')
        self.assertTrue(factory_api.read(self, url + '/history')['items'])
        self.assertFalse(factory_api.row(f['a'], f['w'])['can_advance'])
        settings = factory_api.read(self, f"setup/{f['c'].pk}/execution-settings")['items']
        self.assertIn(d.DEFINITION, [item['line'] for item in settings])

    def test_route_c_preserves_native_product_paper_and_alias_history(self):
        f=setup(route='C');complete(f)
        self.assertEqual(d.capture_current(f['c']).data['route'],'C')
        register(f,'SYN-FACTORY-2','corrected-id');f['w'].refresh_from_db()
        with self.assertRaises(ValidationError):d.verified_output(f['w'])
        spent=f['w'].budget_used;d.reassess(f['a'],f['w'].pk,f['w'].revision,'Current native registration correction')
        factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db();d.verified_output(f['w'])
        self.assertEqual(engagement.Identifier.objects.count(),2);self.assertGreaterEqual(f['w'].budget_used,spent)
        self.assertEqual(FactoryWork.objects.count(),2);self.assertEqual(Audit.objects.filter(action=d.LINKED).count(),1)

    def test_missing_execution_profile_holds_only_agent_execution_not_source_capture(self):
        f=setup(configured=False);factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db()
        self.assertEqual(f['w'].status,'configuration_needed');self.assertEqual(f['w'].budget_used,0)
        self.assertEqual(engagement.Record.objects.filter(kind='capture').count(),1)
        self.assertFalse(planning.latest(f['c'],'packet'))
        activate(f['a'],f['c'],'OPS.factory_engagement_execution',f['values'],f['policy'])
        factory.manage(f['a'],f['w'].pk,f['w'].revision,'resume');factory.run_until_wait(f['w'].pk)
        self.assertIsNotNone(planning.latest(f['c'],'packet'))

    def test_duplicate_keys_fresh_forms_and_changed_payload_preserve_one_identity(self):
        f=setup();count=Evidence.objects.count()
        for key in ['ENG-1','NEW-FORM']:
            same=d.receive(f['a'],f['c'].pk,key,'B',f['e'].pk,'SYN-ENGAGEMENT',1)
            self.assertEqual(same.pk,f['w'].pk)
        self.assertEqual(Evidence.objects.count(),count);self.assertEqual(FactoryWork.objects.count(),1)
        with self.assertRaises(ValidationError):d.receive(f['a'],f['c'].pk,'ENG-1','C',f['e'].pk,'SYN-ENGAGEMENT',rev(f['c']))
        with self.assertRaises(ValidationError):d.start(f['a'],f['c'].pk,'ENG-1',d.capture_current(f['c']).pk,'CHANGED',rev(f['c']))

    def test_stale_initial_form_and_wrong_project_source_are_side_effect_free(self):
        a,c=setup_case(username='stale-engagement');e=add_evidence(a,c.pk,'engagement_source','Source','synthetic:source')
        count=Evidence.objects.count()
        with self.assertRaises(ValidationError):d.receive(a,c.pk,'STALE','B',e.pk,'stale',1)
        self.assertFalse(engagement.Record.objects.exists());self.assertEqual(Evidence.objects.count(),count)
        f=setup()
        with self.assertRaises(ValidationError):d.receive(a,c.pk,'FOREIGN','B',f['e'].pk,'foreign',rev(c))
        self.assertFalse(engagement.Record.objects.filter(case=c).exists())

    def test_actual_won_rfp_provenance_and_unknown_outcome_rejection(self):
        from tests import test_rfp as upstream
        a,c,e,t,route=upstream.fixture()
        with self.assertRaises(ValidationError):d.receive(a,c.pk,'RFP-NOT-WON','A',e['rfp_outcome'].pk,'won-rfp',rev(c),999999)
        response=upstream.response(a,c,e);upstream.approve(a,c,e,response);submission=upstream.submit(a,c,e,t,response)
        outcome=upstream.rfp.outcome(a,c.pk,submission.pk,'won',timezone.now(),'Client',e['rfp_outcome'].pk,'Actual synthetic won bid',rev(c))
        disposition=upstream.rfp.dispose(a,c.pk,outcome.pk,None,rev(c))
        w=d.receive(a,c.pk,'RFP-WON','A',e['rfp_outcome'].pk,'won-rfp',rev(c),disposition.pk)
        source=d.pointer(c,w.source_head);self.assertEqual(source.data['rfp_disposition'],disposition.pk)
        self.assertEqual(d.capture_current(c).pk,source.pk);self.assertFalse(Baseline.objects.filter(case=c,signed__isnull=False).exists())

    def test_existing_native_planning_work_reused_without_changing_its_owner(self):
        f=setup();factory.run_until_wait(f['w'].pk);assign(f)
        from apps.workflows.factory_planning import start
        packet,_=planning.packet(f['c']);other=get_user_model().objects.create_user(username='planning-owner')
        Grant.objects.bulk_create([Grant(case=f['c'],user=other,action=x) for x in ['case.read','planning.read','factory.start','factory.read']])
        child=start(other,f['c'].pk,'EXISTING',packet.pk,'Existing native plan',rev(f['c']))
        factory.run_until_wait(f['w'].pk)
        self.assertEqual(d.linked(f['w']).data['planning_work'],child.pk);child.refresh_from_db();self.assertEqual(child.actor_id,other.pk)
        self.assertEqual(FactoryWork.objects.count(),2)

    def test_source_withdrawal_and_assignment_revocation_invalidate_verified_output_and_sql(self):
        f=setup();complete(f)
        for action in ['engagement.capture','engagement.assign','engagement.register','planning.coordinate']:
            Grant.objects.filter(case=f['c'],user=f['a'],action=action).update(active=False)
            with self.assertRaises((ValidationError,PermissionDenied)):d.verified_output(f['w'])
            with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=f['w'].pk).update(status='verified')
            self.assertTrue(d.projection(f['a'],f['w'])['changed'])
            Grant.objects.filter(case=f['c'],user=f['a'],action=action).update(active=True)
        self.assertEqual(engagement.Identifier.objects.count(),1)

    def test_capture_successor_before_planning_can_be_reviewed_without_new_work(self):
        f=setup();factory.run_once(f['w'].pk);f['w'].refresh_from_db();spent=f['w'].budget_used
        e=add_evidence(f['a'],f['c'].pk,'engagement_source','Corrected actual source','synthetic:corrected')
        source=engagement.capture(f['a'],f['c'].pk,'B',e.pk,'corrected','corrected-capture')
        with self.assertRaises(ValidationError):d.native(f['w'],f['a'])
        d.reassess(f['a'],f['w'].pk,f['w'].revision,'Corrected source before any planning packet',source.pk)
        factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db()
        self.assertEqual(d.pointer(f['c'],f['w'].source_head).pk,source.pk)
        self.assertGreater(f['w'].budget_used,spent);self.assertEqual(FactoryWork.objects.count(),1)

    def test_capture_successor_after_handoff_holds_without_duplicate_planning_or_identifier(self):
        f=setup();complete(f)
        e=add_evidence(f['a'],f['c'].pk,'engagement_source','Corrected actual source','synthetic:corrected')
        source=engagement.capture(f['a'],f['c'].pk,'B',e.pk,'corrected','corrected-capture')
        with self.assertRaises(ValidationError):d.verified_output(f['w'])
        with self.assertRaisesMessage(ValidationError,'source-owned planning recovery'):d.reassess(f['a'],f['w'].pk,f['w'].revision,'Changed capture after handoff',source.pk)
        self.assertEqual(FactoryWork.objects.count(),2);self.assertEqual(engagement.Identifier.objects.count(),1)

    def test_planning_source_successor_requires_actual_child_adoption_before_reverification(self):
        f=setup();complete(f)
        packet=planning.latest(f['c'],'packet');new=planning.capture(f['a'],f['c'].pk,d.empty_planning_payload(),packet.pk)
        with self.assertRaises(ValidationError):d.verified_output(f['w'])
        d.reassess(f['a'],f['w'].pk,f['w'].revision,'Reviewed planning packet correction');factory.run_until_wait(f['w'].pk)
        f['w'].refresh_from_db();self.assertEqual(f['w'].status,'waiting')
        values=json.loads(Path('fixtures/factory-planning.json').read_text());values.pop('classification')
        activate(f['a'],f['c'],'OPS.factory_planning_execution',values,f['policy'])
        child=FactoryWork.objects.get(pk=d.linked(f['w']).data['planning_work']);factory.run_once(child.pk)
        child.refresh_from_db();self.assertEqual(child.source_head_id,new.pk)
        factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db();d.verified_output(f['w'])

    def test_premature_or_forged_verified_status_is_rejected_by_database(self):
        f=setup()
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=f['w'].pk).update(status='verified')
        activity=FactoryActivity.objects.create(work=f['w'],kind='ACT13',key='f'*64,plan_revision=1)
        FactoryAttempt.objects.create(activity=activity,number=1,phase='observed',fence=0,observation={},result={'verified':True})
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=f['w'].pk).update(status='verified')

    def test_console_human_actions_are_native_and_get_is_read_only_and_private(self):
        f=setup();factory.run_until_wait(f['w'].pk);assign(f);factory.run_until_wait(f['w'].pk)
        values=json.loads(Path('fixtures/engagement-intake.json').read_text());activate(f['a'],f['c'],REGISTER,values['registration'],f['policy'])
        plan=add_evidence(f['a'],f['c'].pk,'plan','Actual plan evidence','synthetic:console-plan')
        self.client.force_login(f['a'])
        url = f"work/{f['w'].pk}/engagement"
        f['w'].refresh_from_db()
        before = (Audit.objects.count(), Evidence.objects.count(), FactoryAttempt.objects.count(), rev(f['c']), f['w'].revision)
        panel = factory_api.read(self, url)
        self.assertIn('register', panel['actions'])
        self.assertIsNotNone(panel['planning_work_id'])
        self.assertEqual((Audit.objects.count(),Evidence.objects.count(),FactoryAttempt.objects.count(),rev(f['c']),FactoryWork.objects.get(pk=f['w'].pk).revision),before)
        self.assertFalse(public_evidence(Evidence.objects.filter(kind=d.KIND)).exists())
        self.assertFalse(public_agent_runs(AgentRun.objects.filter(case=f['c'],evidence__kind=d.KIND)).exists())
        self.assertFalse(public_timeline(f['c']).filter(action=d.LINKED).exists())
        factory_api.send(self, url, {
            **factory_api.versions(f['w']), 'action': 'register', 'key': 'UI-REGISTER', 'role': 'PMO Lead',
            'evidence_id': f['e'].pk, 'plan_id': plan.pk, 'value': 'SYN-UI-ID', 'details_id': None,
        }, status=201)
        self.assertEqual(engagement.latest(f['c'], 'registration').actor_id, f['a'].pk)
        self.assertEqual(engagement.Identifier.objects.count(),1)
        with self.assertRaises(ValidationError):d.human(f['a'],f['w'].pk,f['w'].revision,rev(f['c']),'register',{})
        self.assertIn(d.DEFINITION, [item['key'] for item in factory_api.read(self, 'lines')['items']])
        options = factory_api.read(self, f"projects/{f['c'].pk}/engagement-intake")
        self.assertEqual(options['capture']['evidence_id'], f['e'].pk)

    def test_unauthorised_reader_and_native_decision_grants_are_not_inferred(self):
        f=setup();other,_=setup_case(username='other-engagement')
        self.client.force_login(other)
        factory_api.read(self, f"work/{f['w'].pk}", status=404)
        Grant.objects.filter(case=f['c'],user=f['a'],action='engagement.assign').update(active=False)
        with self.assertRaises(PermissionDenied):d.human(f['a'],f['w'].pk,f['w'].revision,rev(f['c']),'assign',{})
        self.assertFalse(engagement.Record.objects.filter(case=f['c'],kind='assignment').exists())

    def test_cancel_retains_native_sources_and_prevents_handoff(self):
        f=setup();factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db();spent=f['w'].budget_used
        factory.manage(f['a'],f['w'].pk,f['w'].revision,'cancel');factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db()
        self.assertEqual(f['w'].status,'cancelled');self.assertEqual(f['w'].budget_used,spent)
        self.assertFalse(Audit.objects.filter(action=d.LINKED).exists());self.assertIsNotNone(planning.latest(f['c'],'packet'))

    def test_retained_planning_references_are_hidden_after_reader_visibility_is_revoked(self):
        f=setup();result=complete(f)
        reader=get_user_model().objects.create_user(username='engagement-reader')
        for action in ['case.read','factory.read','engagement.read','planning.read']:Grant.objects.create(case=f['c'],user=reader,action=action)
        self.client.force_login(reader)
        url = f"work/{f['w'].pk}/engagement"
        child_url = f"work/{result['planning_work']}"
        panel = factory_api.read(self, url)
        self.assertEqual(panel['planning_work_id'], result['planning_work'])
        self.assertIsNotNone(panel['planning'])
        Grant.objects.filter(case=f['c'],user=reader,action='planning.read').update(active=False)
        masked = factory_api.read(self, url)
        for key in ('planning', 'planning_work_id', 'planning_packet_id', 'planning_receipt_id'):
            self.assertIsNone(masked[key], key)
        self.assertFalse(masked['packet_sources'])
        factory_api.read(self, child_url, status=404)
        Grant.objects.filter(case=f['c'],user=reader,action='engagement.read').update(active=False)
        factory_api.read(self, url, status=404)
        self.assertTrue(FactoryAttempt.objects.filter(activity__work=f['w'],result__planning_work=result['planning_work']).exists())

    def test_existing_human_packet_is_not_overwritten_and_contact_revocation_invalidates_sql(self):
        f=setup();payload=d.empty_planning_payload();payload['stakeholders'][0].update(contact_id=f['a'].pk,evidence_id=f['e'].pk)
        packet=planning.capture(f['a'],f['c'].pk,payload)
        complete(f);self.assertEqual(planning.latest(f['c'],'packet').pk,packet.pk)
        self.assertEqual(Evidence.objects.filter(case=f['c'],kind='planning_packet').count(),1)
        Grant.objects.filter(case=f['c'],user=f['a'],action='planning.participate').update(active=False)
        with self.assertRaises(PermissionDenied):d.verified_output(f['w'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=f['w'].pk).update(status='verified')
        Grant.objects.filter(case=f['c'],user=f['a'],action='planning.participate').update(active=True)
        d.verified_output(f['w'])

    def test_linked_planning_action_successor_invalidates_sql_without_replacing_evidence(self):
        from apps.pmo.meetings import create_action,change_action
        f=setup();e=add_evidence(f['a'],f['c'].pk,'meeting_notes','Actual action evidence','synthetic:action')
        item=create_action(f['a'],f['c'].pk,'GAP-1','Clarify source scope',f['a'].pk,None,e.pk,'Actual unresolved input',rev(f['c']))
        payload=d.empty_planning_payload();payload['questions']=[{'key':'gap','detail':'Scope question','state':'unresolved','action_id':item.pk,'evidence_id':e.pk}]
        packet=planning.capture(f['a'],f['c'].pk,payload);complete(f)
        change_action(f['a'],f['c'].pk,item.pk,'start',e.pk,'Owner started the actual action',rev(f['c']),item.current.number)
        with self.assertRaises(ValidationError):d.verified_output(f['w'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=f['w'].pk).update(status='verified')
        self.assertEqual(planning.latest(f['c'],'packet').pk,packet.pk)

    def test_current_identity_conflicts_and_hidden_other_case_block_python_and_sql(self):
        from apps.pmo import identity_resolution
        from apps.identity.actions import ACTIONS
        from apps.policy.identity_resolution_validators import COMPONENT
        f=setup();complete(f)
        other=Case.objects.create(tenant=f['c'].tenant,title='Actual identity candidate',kind='project',synthetic=True)
        Grant.objects.bulk_create([Grant(case=other,user=f['a'],action=x) for x in ACTIONS])
        e=add_evidence(f['a'],other.pk,'engagement_source','Other actual source','synthetic:identity')
        p=add_evidence(f['a'],other.pk,'policy_decision','Source owner identity rules','synthetic:identity-policy')
        roles(f['a'],other,p);engagement.capture(f['a'],other.pk,'B',e.pk,'other','other-capture')
        values=json.loads(Path('fixtures/engagement-identity-resolution.json').read_text());values.pop('classification')
        activate(f['a'],f['c'],COMPONENT,values,f['policy']);activate(f['a'],other,COMPONENT,values,p)
        for relation in ['unresolved','alias','distinct']:
            identity_resolution.resolve(f['a'],f['c'].pk,other.pk,relation,'PMO Lead',f['e'].pk,e.pk,'Actual human identity finding',relation)
            if relation!='distinct':
                with self.assertRaises(ValidationError):d.verified_output(f['w'])
                with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=f['w'].pk).update(status='verified')
            else:d.verified_output(f['w']);FactoryWork.objects.filter(pk=f['w'].pk).update(status='verified')
        Grant.objects.filter(case=other,user=f['a'],action='case.read').update(active=False)
        with self.assertRaises(ValidationError):d.verified_output(f['w'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=f['w'].pk).update(status='verified')
        self.assertEqual(FactoryWork.objects.count(),2);self.assertEqual(engagement.Identifier.objects.count(),1)

    def test_source_withdrawal_preserves_same_key_actor_and_source_binding(self):
        f=setup();old_count=Evidence.objects.count()
        other=get_user_model().objects.create_user(username='another-intake-actor')
        Grant.objects.bulk_create([Grant(case=f['c'],user=other,action=x) for x in ['case.read','factory.read','factory.start','engagement.read','engagement.capture']])
        with self.assertRaisesMessage(ValidationError,'IDEMPOTENCY_CONFLICT'):d.receive(other,f['c'].pk,'ENG-1','B',f['e'].pk,'SYN-ENGAGEMENT',rev(f['c']))
        e=add_evidence(f['a'],f['c'].pk,'engagement_source','New source','synthetic:successor')
        engagement.capture(f['a'],f['c'].pk,'B',e.pk,'SYN-ENGAGEMENT','capture-successor')
        with self.assertRaises(ValidationError):d.receive(f['a'],f['c'].pk,'ENG-1','B',f['e'].pk,'SYN-ENGAGEMENT',1)
        with self.assertRaises(ValidationError):d.receive(f['a'],f['c'].pk,'ENG-1','B',e.pk,'SYN-ENGAGEMENT',rev(f['c']))
        self.assertEqual(Evidence.objects.count(),old_count+1);self.assertEqual(FactoryWork.objects.count(),1)

    def test_interrupted_atomic_internal_handoff_rolls_back_and_recovers_once(self):
        from unittest.mock import patch
        f=setup();factory.run_until_wait(f['w'].pk);assign(f);real=d.event
        def interrupted(actor,case,action,**data):
            if action==d.LINKED:raise ValidationError('Synthetic interruption before atomic internal handoff commit')
            return real(actor,case,action,**data)
        with patch.object(d,'event',interrupted):factory.run_until_wait(f['w'].pk)
        self.assertEqual(FactoryWork.objects.count(),1);self.assertFalse(Audit.objects.filter(action=d.LINKED).exists())
        f['w'].refresh_from_db();spent=f['w'].budget_used
        factory.manage(f['a'],f['w'].pk,f['w'].revision,'resume');factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db()
        self.assertEqual(FactoryWork.objects.count(),2);self.assertEqual(Audit.objects.filter(action=d.LINKED).count(),1)
        self.assertGreater(f['w'].budget_used,spent)

    def test_agent_cannot_select_a_human_decision_or_skip_investigation(self):
        f=setup()
        class Forbidden:
            def choose(self,context):return {'activity':'ACT11','citations':context['evidence_ids'][:1]}
        factory.run_once(f['w'].pk,provider=Forbidden());f['w'].refresh_from_db()
        self.assertEqual(f['w'].status,'blocked');self.assertFalse(engagement.Record.objects.filter(kind='assignment').exists())
        self.assertFalse(engagement.Identifier.objects.exists());self.assertEqual(FactoryWork.objects.count(),1)

    def test_distinct_source_owner_performs_native_decisions_not_the_worker(self):
        from apps.identity.actions import ACTIONS
        f=setup();factory.run_until_wait(f['w'].pk)
        owner=get_user_model().objects.create_user(username='actual-pmo-owner')
        Grant.objects.bulk_create([Grant(case=f['c'],user=owner,action=x) for x in ACTIONS]);roles(owner,f['c'],f['policy'])
        values=json.loads(Path('fixtures/engagement-intake.json').read_text())
        activate(owner,f['c'],ASSIGN,values['assignment'],f['policy']);activate(owner,f['c'],REGISTER,values['registration'],f['policy'])
        f['w'].refresh_from_db();args={'pm_id':owner.pk,'role':'PMO Lead','evidence_id':f['e'].pk,'key':'OWNER-ASSIGN'}
        with self.assertRaises(PermissionDenied):d.human(f['a'],f['w'].pk,f['w'].revision,rev(f['c']),'assign',args)
        result=d.human(owner,f['w'].pk,f['w'].revision,rev(f['c']),'assign',args);self.assertEqual(result.actor_id,owner.pk)
        factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db()
        plan=add_evidence(owner,f['c'].pk,'plan','Actual owner planning document','synthetic:owner-plan')
        registration=d.human(owner,f['w'].pk,f['w'].revision,rev(f['c']),'register',{'value':'SYN-OWNER-ID','role':'PMO Lead','evidence_id':f['e'].pk,'plan_id':plan.pk,'key':'OWNER-REGISTER'})
        factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db();result=d.verified_output(f['w'])
        self.assertEqual(result['registration'],registration.pk);self.assertEqual(registration.actor_id,owner.pk)
        self.assertFalse(d.human_roles(f['a'],f['c'],'register'));self.assertEqual(f['w'].actor_id,f['a'].pk)

    def test_technical_case_intake_is_the_only_project_master(self):
        from datetime import timedelta
        from apps.identity import intake
        from apps.identity.intake_models import CaseIntake
        a=get_user_model().objects.create_user(username='technical-intake-user')
        admin=get_user_model().objects.create_superuser(username='synthetic-bootstrap',password='synthetic-only-password')
        actions=['case.read','factory.start','factory.read','engagement.read','engagement.capture','evidence.add']
        value={'format':'psl.tenant-access/v1','create_cases':True,'manage_access':False,'kinds':['project'],'allowed_actions':actions,'initial_actions':actions,'classification':'synthetic'}
        intake.provision(admin,a,'synthetic-incumbent-tenant',value,timezone.now()+timedelta(days=1),True,'Explicit synthetic technical authority')
        case=intake.create_case(a,'synthetic-incumbent-tenant','incumbent-reference','Existing incumbent engagement','project')
        e=add_evidence(a,case.pk,'engagement_source','Source for the incumbent workspace','synthetic:incumbent')
        work=d.receive(a,case.pk,'TECH-ENG','B',e.pk,'incumbent-engagement',rev(case))
        same=intake.create_case(a,'synthetic-incumbent-tenant','incumbent-reference','Existing incumbent engagement','project')
        self.assertEqual(work.case_id,same.pk);self.assertEqual(Case.objects.count(),1);self.assertEqual(CaseIntake.objects.count(),1)
        self.assertFalse(engagement.Identifier.objects.exists());self.assertFalse(engagement.Record.objects.filter(kind='assignment').exists())

    def test_typed_source_ids_do_not_accept_boolean_aliases(self):
        f=setup();capture=d.capture_current(f['c'])
        with self.assertRaises(ValidationError):d.start(f['a'],f['c'].pk,'BOOL',True,'bool',rev(f['c']))
        with self.assertRaises(ValidationError):d.receive(f['a'],f['c'].pk,'BOOL','B',True,'bool',rev(f['c']))
        with self.assertRaises(ValidationError):d.receive(f['a'],f['c'].pk,'BOOL','A',f['e'].pk,'bool',rev(f['c']),True)
        self.assertEqual(FactoryWork.objects.count(),1);self.assertEqual(d.capture_current(f['c']).pk,capture.pk)

    def test_reviewed_execution_recovery_preserves_starter_and_revocation_blocks_sql(self):
        from datetime import timedelta
        from apps.identity.actions import ACTIONS
        from apps.workflows import factory_execution
        from apps.policy.factory_recovery_validators import COMPONENT,METHOD
        f=setup();factory.run_until_wait(f['w'].pk);assign(f);factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db()
        worker=get_user_model().objects.create_user(username='reviewed-engagement-worker')
        Grant.objects.bulk_create([Grant(case=f['c'],user=worker,action=x) for x in ACTIONS])
        now=timezone.now();rule={'definition':d.DEFINITION,'method':METHOD,'principal_id':worker.pk,'reviewer_id':f['a'].pk,'review_role':'PMO Lead',
            'independent_of_worker':True,'valid_from':now.isoformat(),'valid_until':(now+timedelta(hours=1)).isoformat()}
        policy=activate(f['a'],f['c'],COMPONENT,{'rules':[rule]},f['policy'])
        spent=f['w'].budget_used;grants=list(Grant.objects.filter(case=f['c']).order_by('pk').values())
        binding=factory_execution.bind(f['a'],f['w'].pk,f['w'].revision,f['policy'].pk,'Actual reviewed synthetic worker replacement')
        f['w'].refresh_from_db();self.assertEqual(f['w'].actor_id,f['a'].pk);self.assertEqual(f['w'].execution_actor_id,worker.pk)
        self.assertEqual(f['w'].budget_used,spent);self.assertEqual(list(Grant.objects.filter(case=f['c']).order_by('pk').values()),grants)
        register(f);Grant.objects.filter(case=f['c'],user=f['a'],action='factory.execute').update(active=False)
        factory.run_until_wait(f['w'].pk);f['w'].refresh_from_db();d.verified_output(f['w'])
        self.assertEqual(f['w'].execution_binding_id,binding.pk);self.assertEqual(f['w'].actor_id,f['a'].pk)
        Grant.objects.filter(case=f['c'],user=f['a'],action='factory.manage').update(active=False)
        with self.assertRaises(PermissionDenied):d.verified_output(f['w'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=f['w'].pk).update(status='verified')
        Grant.objects.filter(case=f['c'],user=f['a'],action='factory.manage').update(active=True)
        d.verified_output(f['w']);transition(f['a'],policy.pk,'revoked')
        with self.assertRaises(ValidationError):d.verified_output(f['w'])
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=f['w'].pk).update(status='verified')
        self.assertEqual(f['w'].execution_binding_id,binding.pk)


class FactoryEngagementConcurrencyTests(TransactionTestCase):
    def test_duplicate_concurrent_intake_and_handoff_converge(self):
        f=setup();barrier=Barrier(2)
        def duplicate(_):
            close_old_connections()
            try:barrier.wait(timeout=30);return d.receive(f['a'],f['c'].pk,'ENG-1','B',f['e'].pk,'SYN-ENGAGEMENT',1).pk
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:ids=list(pool.map(duplicate,range(2)))
        self.assertEqual(ids,[f['w'].pk,f['w'].pk]);self.assertEqual(FactoryWork.objects.count(),1)
        factory.run_until_wait(f['w'].pk);assign(f);barrier=Barrier(2)
        def progress(_):
            close_old_connections()
            try:barrier.wait(timeout=30);factory.run_until_wait(f['w'].pk)
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(progress,range(2)))
        self.assertEqual(Audit.objects.filter(action=d.LINKED).count(),1);self.assertEqual(FactoryWork.objects.count(),2)


    def test_first_concurrent_intake_creates_one_native_capture_and_work(self):
        a,c=setup_case(username='first-concurrent-engagement');e=add_evidence(a,c.pk,'engagement_source','Actual initial source','synthetic:first-intake');revision=rev(c);barrier=Barrier(2)
        def first(_):
            close_old_connections()
            try:barrier.wait(timeout=30);return d.receive(a,c.pk,'SAME-FIRST','B',e.pk,'FIRST',revision).pk
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:ids=list(pool.map(first,range(2)))
        self.assertEqual(ids[0],ids[1]);self.assertEqual(FactoryWork.objects.count(),1);self.assertEqual(engagement.Record.objects.filter(kind='capture').count(),1)
        self.assertEqual(Evidence.objects.filter(kind=d.KIND).count(),1);self.assertEqual(Case.objects.count(),1)
