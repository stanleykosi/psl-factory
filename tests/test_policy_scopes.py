import copy
import json
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, close_old_connections, transaction, connection
from django.test import TestCase, TransactionTestCase, Client
from django.utils import timezone
from apps.core.models import Case, Evidence, Audit
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.policy.models import Configuration, ScopeVersion, ScopeState, ScopeApplication
from apps.policy import organisation_rules, scopes
from apps.policy.services import save_draft, transition, resolve, register_reference, reference_values
from apps.agents.policy_scope import investigate
from adapters.policy_scope import bind
from tests.helpers import setup_case, envelope, activate, signed, rev

COMPONENT='D04.iana_timezone'


def fixture():
    actor, source = setup_case(username='scope-human')
    target = Case.objects.create(tenant=source.tenant,title='Target project',kind='project',synthetic=True)
    for action in Grant.objects.filter(user=actor,case=source).values_list('action',flat=True):
        Grant.objects.create(user=actor,case=target,action=action)
    se = add_evidence(actor,source.pk,'policy_decision','Synthetic source criteria, no real appointment','synthetic:scope')
    te = add_evidence(actor,target.pk,'policy_decision','Synthetic target decision','synthetic:scope')
    return actor,source,target,se,te


def source_version(actor,case,evidence,kind='organization',ref=None,paths=None,env=None):
    cfg=save_draft(actor,case.pk,env or envelope(case,COMPONENT,'UTC',evidence))
    transition(actor,cfg.pk,'validated')
    src=scopes.create(actor,cfg.pk,kind,ref or (case.tenant if kind=='organization' else str(case.pk)),paths or [])
    scopes.transition(actor,src.pk,'validated');scopes.transition(actor,src.pk,'active')
    return src


class PolicyScopeTests(TestCase):
    def test_expired_replacements_leave_local_and_scoped_predecessors_active(self):
        current = activate(self.a, self.t, COMPONENT, 'UTC', self.te)
        source = source_version(self.a, self.s, self.se)
        now = timezone.now()
        for case, proof in ((self.s, self.se), (self.t, self.te)):
            env = envelope(case, COMPONENT, 'Africa/Lagos', proof)
            env.update(effective_from=(now - timedelta(days=2)).isoformat(), effective_until=now.isoformat())
            with self.assertRaisesMessage(ValidationError, 'expired'):
                if case == self.s:
                    source_version(self.a, case, proof, env=env)
                else:
                    draft = save_draft(self.a, case.pk, env)
                    transition(self.a, draft.pk, 'validated')
                    transition(self.a, draft.pk, 'active')
        self.assertEqual(scopes.state(source), 'active')
        self.assertEqual(resolve(COMPONENT, self.t).configuration, current)

    def test_db_local_lifecycle_and_rule_set_immutability(self):
        from apps.policy.models import OrganisationRuleSet, PolicyState

        config = Configuration.objects.create(case=self.s, component=COMPONENT, revision=1,
                                              envelope={}, created_by=self.a)
        for state in ('active', 'draft', 'revoked', 'validated', 'active', 'draft', 'revoked', 'active'):
            last = config.states.order_by('-pk').first()
            if (last and last.state, state) in ((None, 'draft'), ('draft', 'validated'),
                                                ('validated', 'active'), ('active', 'revoked')):
                PolicyState.objects.create(configuration=config, state=state, actor=self.a)
            else:
                with self.assertRaises(DatabaseError), transaction.atomic():
                    PolicyState.objects.create(configuration=config, state=state, actor=self.a)
        with self.assertRaises(DatabaseError), transaction.atomic():
            OrganisationRuleSet.objects.create(home=self.s, tenant=self.s.tenant, synthetic=not self.s.synthetic,
                                               actor=self.a, applier=self.a)
        row = organisation_rules.register(self.a, self.s, self.a)
        with self.assertRaises(DatabaseError), transaction.atomic():
            OrganisationRuleSet.objects.filter(pk=row.pk).update(home=self.t)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Case.objects.filter(pk=self.s.pk).update(tenant='changed')
        with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute('DELETE FROM policy_organisationruleset WHERE id = %s', [row.pk])

    def test_version_listing_filters_unreadable_origins_before_pagination(self):
        from apps.policy.impact import readable_configurations
        from django.test.utils import CaptureQueriesContext

        local = save_draft(self.a, self.t.pk, envelope(self.t, COMPONENT, 'UTC', self.te))
        source = source_version(self.a, self.s, self.se)
        scopes.apply(self.a, source.pk, self.t.pk, self.te.pk, [])
        with CaptureQueriesContext(connection) as before:
            self.assertEqual(len(list(readable_configurations(self.a, self.t))), 2)
        for _ in range(25):
            scopes.apply(self.a, source.pk, self.t.pk, self.te.pk, [])
        # Compare two fresh request principals, without a warm named-reader cache.
        fresh = get_user_model().objects.get(pk=self.a.pk)
        with self.assertNumQueries(len(before)):
            self.assertEqual(len(list(readable_configurations(fresh, self.t))), 27)
        Grant.objects.filter(user=self.a, case=self.s, action='policy.read').update(active=False)
        self.client.force_login(self.a)
        response = self.client.get(f'/api/v1/setup/{self.t.pk}/policy-configurations')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual([row['id'] for row in response.json()['items']], [local.pk])
        self.assertIsNone(response.json()['next_page'])

    def test_direct_reference_lengths(self):
        for ref, schema in (('x' * 151, 'schema:example'), ('x', 'schema:' + 's' * 194)):
            with self.assertRaisesMessage(ValidationError, 'at most'):
                register_reference(self.a, self.s.pk, ref, schema, {}, self.se.pk)

    def test_activation_query_cost_does_not_grow_with_inactive_versions(self):
        from django.test.utils import CaptureQueriesContext

        def publish():
            draft = save_draft(self.a, self.s.pk, envelope(self.s, COMPONENT, 'UTC', self.se))
            transition(self.a, draft.pk, 'validated')
            with CaptureQueriesContext(connection) as queries:
                transition(self.a, draft.pk, 'active')
            return len(queries)

        publish()
        before = publish()
        for _ in range(8):
            save_draft(self.a, self.s.pk, envelope(self.s, COMPONENT, 'UTC', self.se))
        self.assertEqual(publish(), before)

    def test_scheduled_first_version_is_allowed_but_cannot_displace_an_active_version_early(self):
        future = (timezone.now() + timedelta(days=1)).isoformat()
        for case, evidence in ((self.s, self.se), (self.t, self.te)):
            if case == self.t:
                current = activate(self.a, case, COMPONENT, 'UTC', evidence)
            env = envelope(case, COMPONENT, 'Africa/Lagos', evidence)
            env['effective_from'] = future
            config = save_draft(self.a, case.pk, env)
            transition(self.a, config.pk, 'validated')
            if case == self.s:
                transition(self.a, config.pk, 'active')
                self.assertEqual(resolve(COMPONENT, case).status, 'MISSING')
                self.assertEqual(resolve(COMPONENT, case, at=timezone.now() + timedelta(days=2)).configuration, config)
            else:
                with self.assertRaisesMessage(ValidationError, 'Wait until'):
                    transition(self.a, config.pk, 'active')
                self.assertEqual(resolve(COMPONENT, case).configuration, current)
                self.assertEqual(config.states.order_by('-pk').first().state, 'validated')

    def test_future_scope_cannot_supersede_a_live_source(self):
        source, current = self.applied()
        env = envelope(self.s, COMPONENT, 'UTC', self.se)
        env['effective_from'] = (timezone.now() + timedelta(days=1)).isoformat()
        with self.assertRaisesMessage(ValidationError, 'Wait until'):
            source_version(self.a, self.s, self.se, env=env)
        self.assertEqual(scopes.state(source), 'active')
        self.assertEqual(resolve(COMPONENT, self.t).configuration, current)

    def test_apply_inline_project_permission_without_artifact_lookup(self):
        component = 'OPS.payroll_chat_totals'
        value = {'fields': ['eligible_total'], 'audience': 'current_acknowledged_recipient', 'delivery': 'local_reply_only'}
        src = source_version(self.a, self.s, self.se, env=envelope(self.s, component, value, self.se))
        _, config = self.applied(src)
        self.assertEqual(config.envelope['value'], value)
        self.assertEqual(resolve(component, self.t).configuration, config)

    def test_api_reference_lengths_follow_storage_limits(self):
        self.client.force_login(self.a)
        path = f'/api/v1/setup/{self.s.pk}/policy-configurations/references'
        body = {'case_revision': rev(self.s), 'ref': 'r' * 150, 'schema_ref': 'schema:' + 's' * 193,
                'content': {}, 'evidence_id': self.se.pk}
        for field in ('ref', 'schema_ref'):
            response = self.client.post(path, body | {field: body[field] + 'x'}, content_type='application/json')
            self.assertEqual(response.status_code, 422, response.content)
        response = self.client.post(path, body, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)

    def test_resolution_metadata_is_bounded_and_commands_recheck_state(self):
        from apps.core.read_observation import observation_scope
        from apps.policy.services import _resolution_candidate, _latest_state

        config = activate(self.a, self.s, COMPONENT, 'UTC', self.se)
        for _ in range(4):
            save_draft(self.a, self.s.pk, envelope(self.s, COMPONENT, 'UTC', self.se))
        with observation_scope(), self.assertNumQueries(1):
            observed = _resolution_candidate(COMPONENT, self.s)
            self.assertEqual(observed.pk, config.pk)
            self.assertIn('envelope', observed.get_deferred_fields())
            self.assertEqual(_latest_state(observed), 'active')
        self.assertIsNone(_resolution_candidate(COMPONENT, self.t))
        with self.assertNumQueries(1):
            candidate = _resolution_candidate(COMPONENT, self.s)
        transition(self.a, config.pk, 'revoked')
        self.assertEqual(_latest_state(candidate), 'revoked')
        self.assertEqual(resolve(COMPONENT, self.s).status, 'REVOKED')

    def test_incomplete_history_cannot_hide_behind_newer_active_revision(self):
        from apps.policy.models import PolicyState

        # Synthetic broken history cannot be created through normal activation.
        Configuration.objects.create(case=self.s, component=COMPONENT, revision=1,
                                     envelope={}, created_by=self.a)
        newer = save_draft(self.a, self.s.pk, envelope(self.s, COMPONENT, 'UTC', self.se))
        for state in ('validated', 'active'):
            PolicyState.objects.create(configuration=newer, state=state, actor=self.a)
        with self.assertRaisesMessage(ValidationError, 'missing its state'):
            resolve(COMPONENT, self.s)

    def setUp(self):
        self.a,self.s,self.t,self.se,self.te=fixture()

    def applied(self,src=None):
        src=src or source_version(self.a,self.s,self.se)
        cfg=scopes.apply(self.a,src.pk,self.t.pk,self.te.pk,[])
        transition(self.a,cfg.pk,'validated');transition(self.a,cfg.pk,'active')
        return src,cfg

    def test_api_scope_requires_explicit_application_and_current_source_reader(self):
        self.client.force_login(self.a)
        origin = f'/api/v1/setup/{self.s.pk}/policy-scopes'
        target = f'/api/v1/setup/{self.t.pk}/policy-scopes'
        config = save_draft(self.a, self.s.pk, envelope(self.s, COMPONENT, 'UTC', self.se))
        transition(self.a, config.pk, 'validated')

        def write(url, **body):
            response = self.client.post(url, body, content_type='application/json')
            self.assertEqual(response.status_code, 201, response.content)
            return response.json()

        source = write(origin, action='create', configuration_id=config.pk, kind='organization', ref=self.s.tenant,
                       binding_paths=[])
        for state in ('validated', 'active'):
            self.assertEqual(write(origin, action='transition', source_id=source['id'], state=state)['state'], state)
        self.assertEqual(self.client.get(origin).json()['sources'][0]['health'], 'ACTIVE')
        self.assertEqual(resolve(COMPONENT, self.t).status, 'MISSING')
        target_config = write(target, action='apply', source_id=source['id'], evidence_id=self.te.pk, bindings=[])
        transition(self.a, target_config['id'], 'validated')
        transition(self.a, target_config['id'], 'active')
        self.assertEqual(self.client.get(target).json()['applications'][0]['source_id'], source['id'])
        denied = Grant.objects.filter(user=self.a, case=self.s, action='policy.read')
        denied.update(active=False)
        hold = self.client.get(target).json()['applications'][0]
        self.assertEqual(hold['status'], 'source_access_needed')
        self.assertIsNone(hold['source_id'])
        response = self.client.post(target, {'action': 'apply', 'source_id': source['id'],
            'evidence_id': self.te.pk, 'bindings': []}, content_type='application/json')
        self.assertEqual(response.status_code, 403)

    def test_only_registered_home_distributes_and_legacy_source_still_needs_explicit_adoption(self):
        old = source_version(self.a, self.t, self.te)
        self.assertEqual(organisation_rules.active_sources(self.s.tenant, True), [])
        organisation_rules.register(self.a, self.s, self.a)
        self.assertEqual(organisation_rules.active_sources(self.s.tenant, True), [])
        home = source_version(self.a, self.s, self.se)
        self.assertEqual(organisation_rules.active_sources(self.s.tenant, True), [home])
        with self.assertRaises(PermissionDenied):
            source_version(self.a, self.t, self.te)
        self.assertEqual(scopes.state(old), 'active')
        explicit = scopes.apply(self.a, old.pk, self.s.pk, self.se.pk, [])
        self.assertEqual(scopes.application_health(explicit), 'ACTIVE')
        self.assertEqual(organisation_rules.active_sources(self.s.tenant, True), [home])

    def test_organisation_publication_rechecks_home_after_draft(self):
        draft = save_draft(self.a, self.t.pk, envelope(self.t, COMPONENT, 'UTC', self.te))
        transition(self.a, draft.pk, 'validated')
        source = scopes.create(self.a, draft.pk, 'organization', self.t.tenant, [])
        scopes.transition(self.a, source.pk, 'validated')
        organisation_rules.register(self.a, self.s, self.a)
        with self.assertRaises(PermissionDenied):
            scopes.transition(self.a, source.pk, 'active')
        self.assertEqual(scopes.state(source), 'validated')

    def test_explicit_application_preserves_local_fk_and_narrow_holds(self):
        src=source_version(self.a,self.s,self.se)
        self.assertEqual(resolve(COMPONENT,self.t).status,'MISSING')
        cfg=scopes.apply(self.a,src.pk,self.t.pk,self.te.pk,[])
        self.assertEqual(resolve(COMPONENT,self.t).status,'MISSING')
        transition(self.a,cfg.pk,'validated');transition(self.a,cfg.pk,'active')
        self.assertEqual(resolve(COMPONENT,self.t).configuration.pk,cfg.pk)
        self.assertEqual(cfg.envelope['subject_scope']['ref'],str(self.t.pk))
        self.assertEqual(ScopeApplication.objects.get(configuration=cfg).source_id,src.pk)
        self.assertEqual(resolve('D13.human_authority_role_ref',self.t).status,'MISSING')
        self.assertEqual(scopes.resolve_source(self.a,self.s.pk,COMPONENT,'organization',self.s.tenant,expected_revision=src.revision).configuration.pk,src.pk)
        self.assertEqual(scopes.resolve_source(self.a,self.s.pk,COMPONENT,'organization',self.s.tenant,expected_revision=99).status,'INVALID')
        self.assertEqual(scopes.resolve_source(self.a,self.s.pk,COMPONENT,'contract','evidence:unknown').status,'MISSING')
        with self.assertRaises(ValidationError):transition(self.a,src.configuration_id,'active')
        with self.assertRaises(ValidationError):scopes.create(self.a,cfg.pk,'organization',self.t.tenant,[])

    def test_four_scope_identities_and_no_cross_case_precedence(self):
        for kind,ref in [('project',str(self.s.pk)),('contract','evidence:'+str(add_evidence(self.a,self.s.pk,'sow','Draft SOW','synthetic').pk))]:
            src=source_version(self.a,self.s,self.se,kind,ref)
            with self.assertRaises(ValidationError):scopes.apply(self.a,src.pk,self.t.pk,self.te.pk,[])
            local=scopes.apply(self.a,src.pk,self.s.pk,self.se.pk,[])
            transition(self.a,local.pk,'validated');transition(self.a,local.pk,'active')
            self.assertEqual(resolve(COMPONENT,self.s).configuration.pk,local.pk)
        self.s.kind='support';self.s.save(update_fields=['kind'])
        service=source_version(self.a,self.s,self.se,'service')
        local=scopes.apply(self.a,service.pk,self.s.pk,self.se.pk,[])
        transition(self.a,local.pk,'validated');transition(self.a,local.pk,'active')
        self.assertEqual(scopes.source_health(service),'ACTIVE')

    def test_invalid_scope_and_unrecorded_contract_rejected(self):
        cfg=save_draft(self.a,self.s.pk,envelope(self.s,COMPONENT,'UTC',self.se));transition(self.a,cfg.pk,'validated')
        for kind,ref in [('organization','other'),('project',str(self.t.pk)),('service',str(self.s.pk)),('contract','evidence:999999'),('arbitrary','text')]:
            with self.assertRaises(ValidationError):scopes.create(self.a,cfg.pk,kind,ref,[])
        self.assertEqual(ScopeVersion.objects.count(),0)

    def test_revoked_superseded_expired_and_explicit_local_successor(self):
        src,cfg=self.applied()
        new=source_version(self.a,self.s,self.se)
        self.assertEqual(scopes.state(src),'superseded')
        self.assertEqual(resolve(COMPONENT,self.t).status,'INVALID')
        self.assertEqual(Configuration.objects.get(pk=cfg.pk).envelope,cfg.envelope)
        src2,cfg2=self.applied(new)
        self.assertEqual(resolve(COMPONENT,self.t,expected_revision=cfg.revision).status,'INVALID')
        scopes.transition(self.a,new.pk,'revoked')
        self.assertEqual(resolve(COMPONENT,self.t).status,'REVOKED')
        local=activate(self.a,self.t,COMPONENT,'Africa/Lagos',self.te)
        self.assertEqual(resolve(COMPONENT,self.t).configuration.pk,local.pk)
        env=envelope(self.s,COMPONENT,'UTC',self.se);env['effective_until']=(timezone.now()+timedelta(hours=1)).isoformat()
        expiring=source_version(self.a,self.s,self.se,env=env)
        _,derived=self.applied(expiring)
        self.assertEqual(resolve(COMPONENT,self.t,at=timezone.now()+timedelta(days=1)).status,'EXPIRED')

    def test_current_source_target_access_and_classification(self):
        src=source_version(self.a,self.s,self.se)
        for field,value in [('tenant','foreign'),('synthetic',False)]:
            old=getattr(self.t,field);setattr(self.t,field,value);self.t.save(update_fields=[field])
            with self.assertRaises(PermissionDenied):scopes.apply(self.a,src.pk,self.t.pk,self.te.pk,[])
            setattr(self.t,field,old);self.t.save(update_fields=[field])
        Grant.objects.filter(user=self.a,case=self.s,action='policy.read').update(active=False)
        with self.assertRaises(PermissionDenied):scopes.apply(self.a,src.pk,self.t.pk,self.te.pk,[])
        Grant.objects.filter(user=self.a,case=self.s,action='policy.read').update(active=True)
        src,cfg=self.applied(src)
        Grant.objects.filter(user=self.a,case=self.s,action='policy.activate').update(active=False)
        self.assertEqual(resolve(COMPONENT,self.t).status,'INVALID')
        Grant.objects.filter(user=self.a,case=self.s,action='policy.activate').update(active=True)
        Grant.objects.filter(user=self.a,case=self.t,action='policy.configure').update(active=False)
        self.assertEqual(resolve(COMPONENT,self.t).status,'INVALID')

    def test_registered_reference_binding_revalidates_real_target_schema(self):
        component='D04.working_calendar_ref'
        ref=register_reference(self.a,self.s.pk,'calendar','schema:psl/working-calendar/v1',{'weekdays':[0,1,2,3,4],'holidays':[],'due_time':'17:00'},self.se.pk)
        env=envelope(self.s,component,ref.ref,self.se)
        src=source_version(self.a,self.s,self.se,paths=['/0/due_time'],env=env)
        with self.assertRaises(ValidationError):scopes.apply(self.a,src.pk,self.t.pk,self.te.pk,[])
        before=Configuration.objects.count()
        with self.assertRaises(ValidationError):scopes.apply(self.a,src.pk,self.t.pk,self.te.pk,[{'path':'/0/due_time','value':'99:00'}])
        self.assertEqual(Configuration.objects.count(),before)
        cfg=scopes.apply(self.a,src.pk,self.t.pk,self.te.pk,[{'path':'/0/due_time','value':'16:30'}])
        transition(self.a,cfg.pk,'validated');transition(self.a,cfg.pk,'active')
        self.assertEqual(reference_values(cfg)[0]['due_time'],'16:30')
        self.assertEqual(reference_values(src.configuration)[0]['due_time'],'17:00')
        self.assertEqual(resolve(component,self.t).status,'ACTIVE')

    def test_binding_protocol_is_finite_closed_and_scalar(self):
        values=[{'id':1,'text':'old','nested':{'x':3}}]
        for paths,bindings in [(['/0'],[]),(['/missing'],[]),(['/0/id'],[{'path':'/0/id','value':True}]),(['/0/id'],[{'path':'/0/id','value':float('nan')}]),(['/0/id'],[{'path':'/0/text','value':'new'}]),(['/0/id'],[{'path':'/0/id','value':2,'code':'x'}]),(['/0/id','/0/id'],[])]:
            with self.assertRaises(ValidationError):bind(values,paths,bindings)
        self.assertEqual(values[0]['id'],1)

    def test_source_lifecycle_staleness_and_activation_rechecks_origin(self):
        src=source_version(self.a,self.s,self.se)
        cfg=scopes.apply(self.a,src.pk,self.t.pk,self.te.pk,[])
        transition(self.a,cfg.pk,'validated')
        scopes.transition(self.a,src.pk,'revoked')
        with self.assertRaises(ValidationError):transition(self.a,cfg.pk,'active')
        self.assertEqual(resolve(COMPONENT,self.t).status,'MISSING')
        with self.assertRaises(ValidationError):scopes.transition(self.a,src.pk,'active')

    def test_new_drafts_do_not_displace_published_source_and_stale_draft_cannot_publish(self):
        first=source_version(self.a,self.s,self.se)
        drafts=[]
        for _ in range(2):
            cfg=save_draft(self.a,self.s.pk,envelope(self.s,COMPONENT,'UTC',self.se));transition(self.a,cfg.pk,'validated')
            draft=scopes.create(self.a,cfg.pk,'organization',self.s.tenant,[])
            scopes.transition(self.a,draft.pk,'validated');drafts.append(draft)
        self.assertEqual(scopes.source_health(first),'ACTIVE')
        with self.assertRaises(ValidationError):scopes.transition(self.a,drafts[0].pk,'active')
        scopes.transition(self.a,drafts[1].pk,'active')
        self.assertEqual(scopes.source_health(first),'INVALID')

    def test_actual_pmo_decisions_pin_local_policy_and_revoked_origin_holds_signature_only(self):
        from tests.helpers import prepared,roles
        from apps.pmo.services import decide,sign_baseline
        from apps.pmo.models import Decision,Baseline
        from apps.policy.services import PolicyHold
        ev=prepared(self.a,self.t)
        role_config=roles(self.a,self.s,self.se)
        src=source_version(self.a,self.s,self.se,env=envelope(self.s,'D05.role_principal_assignments',role_config.envelope['value'],self.se))
        cfg=scopes.apply(self.a,src.pk,self.t.pk,self.te.pk,[])
        transition(self.a,cfg.pk,'validated');transition(self.a,cfg.pk,'active')
        for role in ['PM','Head of PMO','CEO','PMO Lead']:decide(self.a,self.t.pk,role,rev(self.t))
        self.assertEqual(set(Decision.objects.values_list('policy_id',flat=True)),{cfg.pk})
        scopes.transition(self.a,src.pk,'revoked')
        with self.assertRaises(PolicyHold):sign_baseline(self.a,self.t.pk,ev['signature'].pk,rev(self.t))
        self.assertIsNone(Baseline.objects.get(case=self.t).signed_id)
        self.assertEqual(Decision.objects.count(),4)
        add_evidence(self.a,self.t.pk,'document','Unrelated document work continues','synthetic:scope')

    def test_postgresql_immutable_history_and_edge_guards(self):
        src,cfg=self.applied()
        self.assertEqual(connection.vendor,'postgresql')
        for model in [ScopeVersion,ScopeState,ScopeApplication]:
            with self.assertRaises(DatabaseError),transaction.atomic():model.objects.all().delete()
        with self.assertRaises(DatabaseError),transaction.atomic():ScopeVersion.objects.filter(pk=src.pk).update(ref='tampered')
        with self.assertRaises(DatabaseError),transaction.atomic():ScopeState.objects.create(source=src,state='draft',actor=self.a)
        cfg=save_draft(self.a,self.s.pk,envelope(self.s,COMPONENT,'UTC',self.se));transition(self.a,cfg.pk,'validated')
        draft=scopes.create(self.a,cfg.pk,'organization',self.s.tenant,[])
        with self.assertRaises(DatabaseError),transaction.atomic():ScopeState.objects.create(source=draft,state='revoked',actor=self.a)
        cfg2=save_draft(self.a,self.s.pk,envelope(self.s,COMPONENT,'UTC',self.se));transition(self.a,cfg2.pk,'validated')
        with self.assertRaises(DatabaseError),transaction.atomic():
            unstarted=ScopeVersion.objects.create(configuration=cfg2,kind='organization',ref=self.s.tenant,revision=3,binding_paths=[],created_by=self.a)
            ScopeState.objects.create(source=unstarted,state='validated',actor=self.a)
        with self.assertRaises(DatabaseError),transaction.atomic():ScopeApplication.objects.create(configuration=src.configuration,source=src,bindings=[],actor=self.a)

    def test_ui_csrf_authority_errors_and_bounded_agent(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.a)
        origin = f'/api/v1/setup/{self.s.pk}/policy-scopes'
        target = f'/api/v1/setup/{self.t.pk}/policy-scopes'
        initial = client.get(origin)
        self.assertEqual(initial.status_code, 200, initial.content)
        self.assertTrue(initial.json()['can_configure'])
        self.assertTrue(initial.json()['can_activate'])
        self.assertEqual(initial.json()['sources'], [])
        cfg = save_draft(self.a, self.s.pk, envelope(self.s, COMPONENT, 'UTC', self.se))
        transition(self.a, cfg.pk, 'validated')
        create = {'action': 'create', 'configuration_id': cfg.pk, 'kind': 'organization',
                  'ref': self.s.tenant, 'binding_paths': []}
        csrf = client.get('/api/v1/session').json()['csrf_token']
        missing = client.post(origin, create, content_type='application/json')
        self.assertEqual((missing.status_code, missing.json()['code']), (403, 'csrf_failed'))
        self.assertFalse(ScopeVersion.objects.exists())

        def post(url, body, status=201):
            response = client.post(url, body, content_type='application/json', HTTP_X_CSRFTOKEN=csrf)
            self.assertEqual(response.status_code, status, response.content)
            return response.json()

        source = post(origin, create)
        self.assertEqual(source['state'], 'draft')
        request = {'action': 'transition', 'source_id': source['id']}
        self.assertEqual(post(origin, request | {'state': 'validated'})['state'], 'validated')
        activation = Grant.objects.filter(user=self.a, case=self.s, action='policy.activate')
        activation.update(active=False)
        self.assertFalse(client.get(origin).json()['can_activate'])
        self.assertEqual(post(origin, request | {'state': 'active'}, 403)['code'], 'forbidden')
        self.assertEqual(scopes.state(ScopeVersion.objects.get(pk=source['id'])), 'validated')
        activation.update(active=True)
        self.assertEqual(post(origin, request | {'state': 'active'})['state'], 'active')
        applied = post(target, {'action': 'apply', 'source_id': source['id'],
                                'evidence_id': self.te.pk, 'bindings': []})
        self.assertEqual(applied['state'], 'draft')

        before = Audit.objects.count()
        report = investigate(self.a, self.t.pk)
        self.assertEqual(report['effect_tools'], [])
        self.assertFalse(report['owner_values_inferred'])
        self.assertFalse(report['evidence']['automatic_precedence'])
        self.assertEqual(report['evidence']['limit'], 100)
        self.assertEqual(report['evidence']['applications'], [
            {'configuration': applied['id'], 'source': source['id'], 'status': 'ACTIVE'}])
        self.assertEqual(Audit.objects.count(), before)
        self.assertEqual(resolve(COMPONENT, self.t).status, 'MISSING')
        Grant.objects.filter(user=self.a, case=self.s, action='policy.read').update(active=False)
        denied = client.get(origin)
        self.assertEqual((denied.status_code, denied.json()['code']), (403, 'forbidden'))
        with self.assertRaises(PermissionDenied):
            investigate(self.a, self.s.pk)
        held = investigate(self.a, self.t.pk)
        self.assertEqual(held['evidence']['applications'], [
            {'configuration': applied['id'], 'source': None, 'status': 'source_access_needed'}])
        self.assertEqual(held['held_applications'], held['evidence']['applications'])

    def test_report_and_api_check_reader_access_separately_from_application_authority(self):
        source, local = self.applied()
        reader = get_user_model().objects.create_user('scope-reader')
        for case in (self.s, self.t):
            for action in ('case.read', 'policy.read'):
                Grant.objects.create(case=case, user=reader, action=action)
        self.client.force_login(reader)
        url = f'/api/v1/setup/{self.t.pk}/policy-scopes'
        grant = Grant.objects.filter(user=reader, case=self.s, action='policy.read')
        for allowed in (True, False, True):
            grant.update(active=allowed)
            expected = source.pk if allowed else None
            status = 'ACTIVE' if allowed else 'source_access_needed'
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(response.json()['applications'], [
                {'configuration_id': local.pk, 'source_id': expected, 'status': status}])
            report = investigate(reader, self.t.pk)
            self.assertEqual(report['evidence']['applications'], [
                {'configuration': local.pk, 'source': expected, 'status': status}])
            self.assertEqual(report['held_applications'], [] if allowed else report['evidence']['applications'])
            self.assertEqual(resolve(COMPONENT, self.t).status, 'ACTIVE')

    def test_archived_scope_history_cannot_restore_authority(self):
        src,cfg=self.applied()
        # Same account/grant transformation performed by the native archive adapter.
        get_user_model().objects.filter(pk=self.a.pk).update(is_active=False,password='!')
        Grant.objects.all().delete()
        self.assertEqual(ScopeVersion.objects.count(),1)
        self.assertEqual(ScopeApplication.objects.count(),1)
        self.assertEqual(scopes.source_health(src),'INVALID')
        self.assertEqual(resolve(COMPONENT,self.t).status,'INVALID')

    def test_committed_uncertain_effect_reconciles_after_scope_revocation(self):
        from apps.pmo.services import complete_milestone
        from apps.workflows.services import run_once
        from apps.workflows.models import Outbox
        from apps.finance.models import Handoff
        from adapters.finance import TimeoutAfterAccept
        e=signed(self.a,self.t)
        src,cfg=self.applied()
        complete_milestone(self.a,self.t.pk,'Scoped recovery regression',e['completion'].pk,rev(self.t))
        run_once(TimeoutAfterAccept(),case_id=self.t.pk)
        self.assertEqual(Outbox.objects.get().status,'unknown')
        scopes.transition(self.a,src.pk,'revoked')
        Grant.objects.filter(user=self.a,case=self.t,action='milestone.complete').update(active=False)
        self.assertEqual(resolve(COMPONENT,self.t).status,'REVOKED')
        run_once(TimeoutAfterAccept(),case_id=self.t.pk)
        self.assertEqual(Outbox.objects.get().status,'confirmed');self.assertEqual(Handoff.objects.count(),1)


class ScopeConcurrencyTests(TransactionTestCase):
    def test_concurrent_supersession_between_candidate_and_state_read(self):
        actor, case, _, decision, _ = fixture()
        old = activate(actor, case, COMPONENT, 'UTC', decision)
        new = save_draft(actor, case.pk, envelope(case, COMPONENT, 'Africa/Lagos', decision))
        transition(actor, new.pk, 'validated')

        def supersede():
            try:
                transition(actor, new.pk, 'active')
            finally:
                connection.close()

        def after_selection(execute, sql, params, many, context):
            result = execute(sql, params, many, context)
            if 'latest.state AS observed_state' in sql:
                pool.submit(supersede).result(timeout=30)
            return result

        with ThreadPoolExecutor(max_workers=1) as pool, connection.execute_wrapper(after_selection):
            result = resolve(COMPONENT, case, expected_revision=old.revision)
        self.assertEqual(result.status, 'INVALID')
        self.assertIsNone(result.configuration)
        self.assertEqual(resolve(COMPONENT, case).configuration.pk, new.pk)

    def test_rollout_waits_for_local_decision_before_checking_project_ownership(self):
        from apps.identity import intake
        from tests.test_lines_by_role import organisation

        _, actor, home = organisation('rollout-race')
        project = intake.create_case(actor, home.tenant, 'LOCAL', 'Local decision', 'project')
        organisation_rules.register(actor, home, actor)
        decision = add_evidence(actor, home.pk, 'policy_decision', 'Organisation timezone', 'synthetic:home')
        source_version(actor, home, decision)
        proof = add_evidence(actor, project.pk, 'policy_decision', 'Project timezone', 'synthetic:project')
        waiting = Event()

        def before_lock(execute, sql, params, many, context):
            if 'FROM "core_case"' in sql and 'FOR UPDATE' in sql:
                waiting.set()
            return execute(sql, params, many, context)

        def rollout():
            try:
                with connection.execute_wrapper(before_lock):
                    return organisation_rules.apply_to_existing_projects(home.tenant, True, refresh=[COMPONENT])
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                Case.objects.select_for_update().get(pk=project.pk)
                future = pool.submit(rollout)
                self.assertTrue(waiting.wait(30))
                local = activate(actor, project, COMPONENT, 'Africa/Lagos', proof)
            self.assertEqual(future.result(timeout=30), [])
        self.assertEqual(resolve(COMPONENT, project).configuration.pk, local.pk)
        self.assertFalse(Audit.objects.filter(case=project, action='policy.organisation_rule_copied').exists())

    def test_two_applications_serialize_local_revisions(self):
        a,s,t,se,te=fixture();src=source_version(a,s,se);barrier=Barrier(2)
        def worker(_):
            close_old_connections();u=get_user_model().objects.get(pk=a.pk);barrier.wait()
            try:return scopes.apply(u,src.pk,t.pk,te.pk,[]).revision
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:result=list(pool.map(worker,range(2)))
        self.assertEqual(sorted(result),[1,2]);self.assertEqual(ScopeApplication.objects.count(),2)

    def test_revocation_waits_for_runtime_transaction_boundary(self):
        a,s,t,se,te=fixture();src=source_version(a,s,se)
        cfg=scopes.apply(a,src.pk,t.pk,te.pk,[]);transition(a,cfg.pk,'validated');transition(a,cfg.pk,'active')
        acquired,started,finished=Event(),Event(),Event()
        def reader():
            close_old_connections()
            try:
                with transaction.atomic():
                    self.assertEqual(resolve(COMPONENT,t).status,'ACTIVE');acquired.set()
                    self.assertTrue(started.wait(10));self.assertFalse(finished.wait(.2))
            finally:close_old_connections()
        def revoker():
            close_old_connections()
            try:
                self.assertTrue(acquired.wait(10));started.set()
                scopes.transition(get_user_model().objects.get(pk=a.pk),src.pk,'revoked');finished.set()
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(reader),pool.submit(revoker)]
            for future in futures:future.result(timeout=30)
        self.assertTrue(finished.is_set());self.assertEqual(resolve(COMPONENT,t).status,'REVOKED')
