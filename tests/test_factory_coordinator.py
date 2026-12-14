"""Governed factory planning: real domain services, explicit modes, no provider authority."""
from tests import current_factory_checks as factory_api
from django.test import TestCase
from django.utils import timezone
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory
from tests.helpers import rev
from tests.finance_analysis_helpers import fixture,METRICS
from tests.factory_accounting_helpers import configured
from django.core.exceptions import ValidationError,PermissionDenied
from apps.policy.models import Configuration,RegisteredReference
from apps.policy.services import reference_values
from apps.core.services import add_evidence
from tests.helpers import setup_case


class FactoryCoordinatorTests(TestCase):
    def test_configured_native_coordinator_prepares_an_operational_case_without_external_provider(self):
        a,c,e,values,configs,source,template,recipient=fixture(username='coordinator-operator',recipient_username='coordinator-reader',synthetic=False)
        policy=draft_operator_policy(a,c.pk,'OPS.factory_coordinator',{
            'mode':'internal_permitted_step_v1','contract_id':None,'planner_id':a.pk,
            'data_scope':'eligible_actions_and_opaque_citations_v1','max_output_chars':2048},e['policy_decision'].pk,timezone.now())
        transition(a,policy.pk,'validated');transition(a,policy.pk,'active')
        f=configured(a,c,e,source,template,METRICS,provider='governed_factory_v1')
        factory.run_until_wait(f['work'].pk);f['work'].refresh_from_db()
        self.assertEqual(f['work'].status,'waiting',f['work'].finding)
        # Only internal workflow transitions are accounted against the old
        # profile. A provider reply now has no pre-booked size or top-up.
        work = f['work']
        self.assertGreater(work.plan_revision, 0)
        self.assertEqual(work.budget_used, work.plan_revision * factory.profile(work)[1]['tokens_per_call'])
        from apps.workflows.models import HumanTask
        self.assertTrue(HumanTask.objects.filter(case=c,kind='factory_accounting_review',context__purpose='output',status='open').exists())
        from apps.agents.models import AgentRun
        self.assertTrue(AgentRun.objects.filter(case=c,provider='internal_permitted_step_v1').exists())

    def test_unknown_mode_holds_only_coordination_and_cannot_inject_test_provider(self):
        a,c,e,values,configs,source,template,recipient=fixture(username='unknown-coordinator',recipient_username='unknown-coordinator-reader',synthetic=False)
        p=draft_operator_policy(a,c.pk,'OPS.factory_coordinator',{'mode':None,'contract_id':None,'planner_id':None,
            'data_scope':'eligible_actions_and_opaque_citations_v1','max_output_chars':512},e['policy_decision'].pk,timezone.now())
        transition(a,p.pk,'validated');transition(a,p.pk,'active')
        work=configured(a,c,e,source,template,METRICS,provider='governed_factory_v1')['work']
        self.client.force_login(a)
        row = factory_api.row(a, work)
        self.assertTrue(row['coordination_needed'])
        self.assertTrue(row['can_configure_coordination'])
        self.assertIn('Choose how this work will be coordinated', row['next_action'])
        self.assertGreater(row['accounting']['value']['max_tokens'], 0)
        self.assertEqual(work.budget_limit, 0)
        queue = factory_api.queue(self, 'exceptions')
        self.assertEqual(next(item['exception_code'] for item in queue if item['id'] == work.pk),
                         'coordination_needed')
        class Trap:
            def choose(self,context):raise AssertionError('Operational work must never invoke a test provider')
        with self.assertRaises(PermissionDenied):factory.run_once(work.pk,provider=Trap())
        work.refresh_from_db();self.assertEqual(work.budget_used,0)
        self.assertFalse(factory.run_once(work.pk));work.refresh_from_db();self.assertEqual(work.status,'configuration_needed')
        self.assertEqual(work.budget_used,0)
        from apps.finance import analysis
        mapping=analysis.map_source(a,c.pk,source.pk,[],rev(c));self.assertEqual(mapping.kind,'mapping')


class CoordinatorConfigurationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor,cls.case=setup_case(username='coordination-owner',synthetic=False)
        cls.proof=add_evidence(cls.actor,cls.case.pk,'policy_decision','Isolated test decision; no live PSL policy','synthetic:test')

    def test_openrouter_settings_keep_the_principal_undecided_and_have_no_provider_choice(self):
        a, c, e = self.actor, self.case, self.proof
        self.client.force_login(a)
        config = draft_operator_policy(a, c.pk, 'OPS.factory_coordinator', {
            'mode': 'openrouter_coordination_v1', 'planner_id': None, 'contract_id': None,
            'data_scope': 'eligible_actions_and_opaque_citations_v1', 'max_output_chars': 512,
        }, e.pk, timezone.now())
        path = f'setup/{c.pk}/policy-configurations'
        drafts = factory_api.read(self, path, query={'component': config.component})
        self.assertEqual(drafts['items'][0]['id'], config.pk)
        factory_api.csrf_denied(self, a, f'{path}/{config.pk}/review', {
            'case_revision': rev(c), 'state_id': config.states.latest('pk').pk, 'transition': 'validated',
        })
        config=Configuration.objects.get(component='OPS.factory_coordinator')
        for state in ['validated', 'active']:
            self.assertEqual(factory_api.policy_review(self, c, config, state)['state'], state)
        value=reference_values(config)[0]
        self.assertEqual(value['mode'],'openrouter_coordination_v1')
        self.assertIsNone(value['planner_id']);self.assertIsNone(value['contract_id'])

    def test_invalid_or_unauthorised_principal_and_raw_data_fields_are_rejected(self):
        a,c,e=self.actor,self.case,self.proof
        content={'mode':'internal_permitted_step_v1','planner_id':a.pk,'contract_id':None,
            'data_scope':'eligible_actions_and_opaque_citations_v1','max_output_chars':512}
        for changes in [{'planner_id':True},{'planner_id':9999999},{'data_scope':'raw_finance'},{'quotes':['Private text']},{'mode':'model_can_approve'},{'max_output_chars':2049}]:
            with self.subTest(changes=changes):
                config=draft_operator_policy(a,c.pk,'OPS.factory_coordinator',dict(content,**changes),e.pk,timezone.now())
                with self.assertRaises(ValidationError):transition(a,config.pk,'validated')
                self.assertEqual(config.states.latest('pk').state,'draft')

    def test_profile_ui_persists_explicit_v2_provider_and_preserves_v1_scope_guard(self):
        import json
        from pathlib import Path
        a,c,e=self.actor,self.case,self.proof;self.client.force_login(a)
        from apps.workflows.factory_views import ProfileForm
        value=json.loads(Path('fixtures/factory-accounting.json').read_text())
        value.update(action='draft',definition='pmo-finance/v1',provider='governed_factory_v1',required_evidence_kinds='plan,completion',evidence=e.pk,
            information_resolver_id=a.pk,executor_id=a.pk)
        form = ProfileForm(c, value)
        self.assertTrue(form.is_valid(), form.errors)
        content = {k: v for k, v in form.cleaned_data.items() if k != 'evidence'}
        content.update(definition='pmo-finance/v1', review_role='Finance',
                       required_evidence_kinds=content['required_evidence_kinds'].split(','),
                       information_resolver_id=content['information_resolver_id'].pk,
                       executor_id=content['executor_id'].pk)
        draft_operator_policy(a, c.pk, 'OPS.factory_execution', content, e.pk, timezone.now())
        config=Configuration.objects.get(component='OPS.factory_execution')
        self.assertEqual(reference_values(config)[0]['provider'],'governed_factory_v1')
        self.assertTrue(RegisteredReference.objects.get(ref=config.envelope['value']['artifact_ref']).schema_ref.endswith('/v2'))
        value['provider']='synthetic_factory_v1';before=Configuration.objects.count()
        form = ProfileForm(c, value)
        self.assertFalse(form.is_valid())
        self.assertEqual(Configuration.objects.count(),before)
        self.assertIn('Synthetic factory provider cannot activate for operational data', form.errors['provider'])
