"""Connected native accounting preparation, human Finance review and controlled receipts."""
from tests import current_factory_checks as factory_api
from django.test import TestCase,Client
from django.utils import timezone
from apps.policy.services import transition,resolve,reference_values
from apps.workflows import factory
from apps.workflows.factory_definitions import definition
from apps.workflows.models import HumanTask
from apps.finance.models import FinanceRun,FinanceReview,FinanceDocumentBinding
from apps.documents.models import PublicationReceipt
from tests.finance_analysis_helpers import fixture,METRICS

class AccountingRecoveryTests(TestCase):
    @classmethod
    def setUpTestData(cls):cls.data=fixture(username='synthetic-accounting-recovery',recipient_username='synthetic-accounting-recovery-reader')

    def output_wait(self):
        from tests.factory_accounting_helpers import configured
        from apps.workflows import factory_accounting as accounting
        a,c,e,values,configs,source,template,recipient=self.data
        work=configured(a,c,e,source,template,METRICS)['work'];factory.run_until_wait(work.pk)
        task=HumanTask.objects.get(case=c,kind='factory_accounting_review',status='open')
        return a,c,e,source,work,accounting,task

    def test_missing_formula_policy_holds_only_formula_not_native_mapping_or_allocation(self):
        from tests.factory_accounting_helpers import configured
        a,c,e,values,configs,source,template,recipient=self.data
        transition(a,configs['D06.rule_oracle_refs'].pk,'revoked')
        work=configured(a,c,e,source,template,METRICS)['work'];factory.run_until_wait(work.pk);work.refresh_from_db()
        self.assertTrue(FinanceRun.objects.filter(case=c,source=source,kind='mapping').exists())
        self.assertTrue(FinanceRun.objects.filter(case=c,source=source,kind='allocation').exists())
        self.assertFalse(FinanceRun.objects.filter(case=c,source=source,kind='formula').exists())
        self.assertEqual(work.status,'configuration_needed');self.assertIn('D06.rule_oracle_refs',work.finding)
        self.client.force_login(a)
        held = self.client.get(f'/api/v1/work/{work.pk}/accounting').json()
        self.assertIsNotNone(held['mapping_id'])
        self.assertIsNone(held['formula_id'])
        self.assertIsNone(held['publication'])

    def test_missing_independent_reviewer_keeps_other_native_decisions_and_rechecks_same_source(self):
        from django.contrib.auth import get_user_model

        from apps.identity.models import Grant
        from apps.policy.services import register_reference
        from apps.workflows import factory_accounting as accounting
        from tests.factory_accounting_helpers import configured
        from tests.finance_analysis_helpers import policy
        from tests.helpers import activate

        a, c, e, values, _, source, template, _ = fixture(
            username='sample-nonconflicting-accounting-review', recipient_username='sample-routing-receipt', review=False)
        for rule in values['authority']['finance']:
            if rule['purpose'] == 'source':
                rule['allow_preparer_review'] = False
        policy(a, c, 'D05.decision_action_matrix', values['authority'], e['policy_decision'])
        work = configured(a, c, e, source, template, METRICS)['work']
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'owner_needed')
        self.assertEqual(accounting.review_routing_hold(work), [{'purpose': 'source', 'subject': 'source', 'target': source.pk}])
        task = HumanTask.objects.get(case=c, kind='factory_accounting_review', status='open')
        self.assertEqual(task.context['purpose'], 'mapping')
        self.client.force_login(a)
        self.assertTrue(factory_api.task(self,task.pk)['can_claim'])
        api = f'/api/v1/work/{work.pk}/accounting'
        held_response = self.client.get(api)
        self.assertEqual(held_response.status_code, 200, held_response.content)
        held = held_response.json()
        self.assertEqual(self.client.get(f'/api/v1/work/{work.pk}').json()['state'], 'owner_needed')
        self.assertTrue(held['can_recheck_reviewers'])
        task = accounting.claim(a, task.pk, task.revision)
        accepted = accounting.decide(a, task.pk, task.revision, 'approve', e['finance_review'].pk,
                                     'The unaffected synthetic mapping review remains available.')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'owner_needed')
        head, spent = work.source_head_id, work.budget_used
        reviewer = get_user_model().objects.create_user('sample-independent-accounting-reviewer')
        Grant.objects.bulk_create([Grant(case=c, user=reviewer, action=action) for action in
                                   ('case.read', 'finance.read', 'factory.read', 'finance.review')])
        reference = register_reference(a, c.pk, 'sample:independent-accounting-reviewer',
                                       'schema:psl/role-assignment/v1', {'role': 'Finance', 'user_id': reviewer.pk},
                                       e['policy_decision'].pk)
        activate(a, c, 'D05.role_principal_assignments', ['finance:human', reference.ref], e['policy_decision'])
        response = self.client.post(api, {'action': 'recheck_reviewers', 'expected_revision': work.revision},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        work.refresh_from_db()
        self.assertEqual((work.source_head_id, work.budget_used), (head, spent))
        factory.run_until_wait(work.pk)
        task.refresh_from_db()
        self.assertEqual(task.status, 'completed')
        self.assertTrue(FinanceReview.objects.filter(pk=accepted.pk).exists())
        current = HumanTask.objects.get(case=c, status='open', context__purpose='source')
        self.assertEqual([candidate['id'] for candidate in current.context['packet']['candidates']], [reviewer.pk])
        self.assertFalse(PublicationReceipt.objects.filter(publication__factory_work=work).exists())
        routed = self.client.get(api)
        self.assertEqual(routed.status_code, 200, routed.content)
        self.assertIn(current.pk, [item['id'] for item in routed.json()['tasks']])

    def test_return_requires_explicit_source_owned_recheck_preserving_history_and_allowance(self):
        from apps.documents.models import Publication
        a,c,e,source,work,accounting,task=self.output_wait()
        task=accounting.claim(a,task.pk,task.revision)
        accounting.decide(a,task.pk,task.revision,'return',e['finance_review'].pk,'Synthetic output requires source-owner follow-up')
        work.refresh_from_db();old_head=work.source_head_id;original=work.request.copy();spent=work.budget_used;limit=work.budget_limit
        factory.run_until_wait(work.pk);work.refresh_from_db()
        self.assertEqual(work.status,'followup_needed');self.assertFalse(Publication.objects.filter(factory_work=work).exists())
        self.client.force_login(a)
        path=f'work/{work.pk}/accounting'
        panel=factory_api.read(self,path)
        self.assertTrue(panel['can_reassess'])
        self.assertIn(source.pk,panel['sources'])
        self.assertFalse(any(item['can_decide'] for item in panel['tasks']))
        factory_api.send(self,path,{'action':'reassess','expected_revision':work.revision,
            'case_revision':panel['case_revision'],'source_id':source.pk,'adjustment_ids':[],
            'reason':'Explicitly reassessed unchanged source and supplemental inventory'})
        work.refresh_from_db();self.assertNotEqual(work.source_head_id,old_head);self.assertEqual(work.request,original)
        self.assertEqual((work.budget_used,work.budget_limit),(spent,limit))
        factory.run_until_wait(work.pk)
        task.refresh_from_db();self.assertEqual(task.status,'returned')
        successor=HumanTask.objects.get(case=c,kind='factory_accounting_review',status='open')
        self.assertNotEqual(successor.pk,task.pk)
        self.assertEqual(FinanceReview.objects.filter(case=c,purpose='output',verdict='return').count(),1)

    def test_committed_delivery_recovers_original_receipts_after_execution_profile_withdrawal(self):
        from adapters.publications import PublicationTimeoutAfterAccept
        from apps.documents.models import PublicationJob,Publication
        a,c,e,source,work,accounting,task=self.output_wait()
        task=accounting.claim(a,task.pk,task.revision)
        accounting.decide(a,task.pk,task.revision,'approve',e['finance_review'].pk,'Synthetic exact output approved')
        # One reservation and real recipient-inbox commit, followed by transport loss.
        for _ in range(30):
            factory.run_once(work.pk,adapter=PublicationTimeoutAfterAccept())
            if PublicationJob.objects.filter(publication__factory_work=work,status='unknown').exists():break
        job=PublicationJob.objects.get(publication__factory_work=work);self.assertEqual(job.status,'unknown')
        receipts=list(PublicationReceipt.objects.filter(publication=job.publication).values_list('pk',flat=True));self.assertTrue(receipts)
        work.refresh_from_db();spent=work.budget_used
        from tests.factory_reconciliation_checks import assert_competing_claim_preserved
        assert_competing_claim_preserved(self, a, work, job)
        transition(a,work.policy_id,'revoked')
        work.refresh_from_db()
        self.client.force_login(a)
        self.assertIn('reconcile',factory_api.read(self,f'work/{work.pk}')['actions'])
        factory_api.send(self,f'work/{work.pk}/actions',{'action':'reconcile','expected_revision':work.revision},status=202)
        job.refresh_from_db();work.refresh_from_db();self.assertEqual(job.status,'confirmed')
        self.assertEqual(work.budget_used,spent);self.assertEqual(Publication.objects.filter(factory_work=work).count(),1)
        self.assertEqual(list(PublicationReceipt.objects.filter(publication=job.publication).values_list('pk',flat=True)),receipts)

    def test_authoritative_accounting_inbox_absence_is_held_without_redelivery(self):
        from unittest.mock import patch
        from adapters.publications import InternalPublicationAdapter
        from apps.documents.models import PublicationJob
        a, c, e, source, work, accounting, task = self.output_wait()
        task = accounting.claim(a, task.pk, task.revision)
        accounting.decide(a, task.pk, task.revision, 'approve', e['finance_review'].pk, 'Reviewed the output')
        with patch.object(InternalPublicationAdapter, 'deliver', side_effect=TimeoutError) as send:
            factory.run_until_wait(work.pk)
            work.refresh_from_db()
            accounting.reconcile(a, work.pk, work.revision)
            send.assert_called_once()
        self.assertEqual(PublicationJob.objects.get(publication__factory_work=work).status, 'held')
        self.assertFalse(PublicationReceipt.objects.filter(publication__factory_work=work).exists())

    def test_missing_receipt_remains_uncertain_without_a_second_delivery(self):
        from adapters.publications import InternalPublicationAdapter
        from apps.documents.models import PublicationJob,Publication
        a,c,e,source,work,accounting,task=self.output_wait()
        client = self.client
        client.force_login(a)
        api = f'/api/v1/work/{work.pk}'
        active_readbacks = []

        class LostBeforeCommit(InternalPublicationAdapter):
            deliveries=0
            def deliver(self,job_id,fence):
                active_readbacks.append(client.get(api))
                self.deliveries+=1
                raise TimeoutError('Synthetic connection lost before any inbox commit')

        task=accounting.claim(a,task.pk,task.revision)
        accounting.decide(a,task.pk,task.revision,'approve',e['finance_review'].pk,'Synthetic exact output approved')
        adapter=LostBeforeCommit();factory.run_until_wait(work.pk,adapter=adapter)
        work.refresh_from_db();self.assertEqual(work.status,'waiting_effect',work.finding);self.assertEqual(adapter.deliveries,1)
        self.assertEqual(active_readbacks[0].status_code, 200, active_readbacks[0].content)
        self.assertEqual(active_readbacks[0].json()['current_activity'],
                         {'label': 'Report delivery is in progress.', 'watching': True})
        self.assertIsNone(active_readbacks[0].json()['output_url'])
        uncertain=client.get(api).json()['current_activity']
        self.assertEqual(uncertain['label'],'Delivery is uncertain. Check the original report receipts.')
        self.assertFalse(uncertain['watching'])
        job=PublicationJob.objects.get(publication__factory_work=work);self.assertEqual(job.status,'unknown')
        spent=work.budget_used;accounting.reconcile(a,work.pk,work.revision)
        job.refresh_from_db();work.refresh_from_db();self.assertEqual(job.status,'unknown');self.assertEqual(work.status,'waiting_effect')
        self.assertEqual(work.budget_used,spent);self.assertFalse(PublicationReceipt.objects.filter(publication=job.publication).exists())
        self.assertEqual(Publication.objects.filter(factory_work=work).count(),1)
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):accounting.recheck(a,work.pk,work.revision,source.pk,[],'Must reconcile the original uncertain effect first')

class FactoryAccountingTests(TestCase):
    def test_controlled_trial_balance_reaches_reviewed_report_and_native_recipient_receipt(self):
        a,c,e,values,configs,source,template,recipient=fixture(username='synthetic-accounting-maker')
        definition('finance-accounts/v1')
        from tests.factory_accounting_helpers import configured
        from apps.workflows import factory_accounting as accounting
        from apps.agents.factory_catalogue import SyntheticFactoryCoordinator
        f=configured(a,c,e,source,template,METRICS)
        work=f['work']
        client=Client();client.force_login(a)
        activity_api = {}
        work_api = f'/api/v1/work/{work.pk}'

        class InspectNativeClaim(SyntheticFactoryCoordinator):
            def choose(self, context):
                selection = super().choose(context)
                activity = selection['activity']
                if activity in ('ACT04', 'ACT08', 'ACT09') and activity not in activity_api:
                    activity_api[activity] = client.get(work_api)
                return selection

        self.assertNotIn('current_activity',client.get(work_api).json())
        factory.run_until_wait(work.pk, provider=InspectNativeClaim())
        self.assertEqual(activity_api['ACT04'].status_code, 200, activity_api['ACT04'].content)
        self.assertEqual(activity_api['ACT04'].json()['current_activity']['label'], 'Investigating the accounting sources.')
        self.assertEqual(activity_api['ACT08'].json()['current_activity']['label'],'Calculating the accounting figures.')
        self.assertNotIn('ACT09',activity_api)
        task=HumanTask.objects.get(case=c,kind='factory_accounting_review',status='open')
        self.assertEqual(task.context['purpose'],'output')
        self.assertTrue(factory_api.task(self,task.pk,client=client)['can_claim'])
        task=accounting.claim(a,task.pk,task.revision)
        self.assertTrue(factory_api.task(self,task.pk,client=client)['can_decide'])
        factory_api.decide(self,task,'approve',e['finance_review'].pk,'Synthetic exact accounting output and lineage reviewed',client=client)
        factory.run_until_wait(work.pk, provider=InspectNativeClaim());work.refresh_from_db()
        self.assertEqual(activity_api['ACT09'].status_code, 200, activity_api['ACT09'].content)
        self.assertEqual(activity_api['ACT09'].json()['current_activity']['label'], 'Drafting the accounting report.')
        self.assertEqual(work.status,'verified',work.finding)
        output=FinanceRun.objects.filter(case=c,kind='formula').latest('pk')
        self.assertEqual(output.result['company']['pbt']['value'],'609.99')
        self.assertEqual(output.result['bu_comparison']['pbt']['difference'],'0.00')
        self.assertEqual(FinanceReview.objects.filter(case=c,purpose='output',run=output,verdict='approve').count(),1)
        binding=FinanceDocumentBinding.objects.get(run=output)
        receipt=PublicationReceipt.objects.get(publication__version=binding.version)
        self.assertEqual(receipt.recipient_id,recipient.pk)
        account = client.get(work_api + '/accounting').json()
        self.assertEqual(account['publication']['receipt_ids'], [receipt.pk])
        self.assertEqual(account['publication']['run_id'], output.pk)
        self.assertEqual(len(account['review_stations']), 6)
        self.assertEqual(client.get(work_api).json()['state'], 'verified')
        self.assertNotIn('opaque-synthetic',str(receipt.payload));self.assertFalse(output.result['ledger_posted'])
        self.assertEqual(account['state'],'Verified')
        self.assertEqual(account['publication']['version_id'],binding.version_id)
        self.assertEqual(factory_api.row(a,work)['accounting']['formula'].result['company']['pbt']['value'],'609.99')
        from apps.finance import analysis
        from tests.helpers import rev
        analysis.capture_source(a,c.pk,source.batch_id,source.entity,source.accounting_basis,source.extracted_at,
            source.completeness,source.control_total,e['finance_source'].pk,rev(c))
        changed=factory_api.row(a,work)
        self.assertTrue(changed['readiness_changed'])
        self.assertEqual(changed['state'],'Published report needs review')
        factory_api.changed_after_verification(self, work, client=client)
        self.assertIsNone(client.get(work_api + '/accounting').json()['publication'])
        self.assertEqual(PublicationReceipt.objects.get(pk=receipt.pk).payload_sha256,receipt.payload_sha256)

class AccountingOperatorTests(TestCase):
    @classmethod
    def setUpTestData(cls):cls.data=fixture(username='synthetic-accounting-operator',recipient_username='synthetic-accounting-reader',review=False)

    def test_intake_requires_explicit_adjustment_inventory_and_uses_current_native_source(self):
        a,c,e,values,configs,source,template,recipient=self.data;client=Client();client.force_login(a)
        line='finance-accounts/v1'
        sources=factory_api.read(self,f'projects/{c.pk}/intake-sources',client=client,query={'line':line,'field':'source_id'})
        self.assertIn(source.pk,[item['id'] for item in sources['items']])
        body={'line':line,'case_id':str(c.pk),'case_revision':sources['case_revision'],'background':False,
              'idempotency_key':'controlled-accounting','intake':{'source_id':source.pk}}
        self.assertEqual(factory_api.send(self,'work',body,client=client,status=422)['code'],'invalid_input')
        from apps.workflows.models import FactoryWork
        self.assertFalse(FactoryWork.objects.exists())
        body['intake']['adjustment_ids']=[]
        started=factory_api.send(self,'work',body,client=client)
        work=FactoryWork.objects.get(pk=started['work_id'])
        self.assertEqual(work.definition,'finance-accounts/v1');self.assertEqual(work.request['adjustment_ids'],[])
        self.assertEqual(work.source_head.kind,'agent_private_accounting_intake');self.assertEqual(work.budget_used,0)
        self.assertEqual(factory_api.read(self,f'work/{work.pk}',client=client)['line'],line)
        invalid=factory_api.send(self,'work',{**body,'case_id':'not-a-workspace'},client=client,status=422)
        self.assertEqual(invalid['code'],'invalid_input')

    def test_continue_queues_accounting_on_the_worker_and_preserves_native_review(self):
        from apps.workflows import factory_progress
        from apps.workflows.models import FactoryProgress
        from tests.factory_accounting_helpers import configured

        actor, case, evidence, _, _, source, template, _ = self.data
        work = configured(actor, case, evidence, source, template, METRICS)['work']
        self.client.force_login(actor)
        path=f'work/{work.pk}/background'
        fields={'enabled':True,'expected_revision':work.revision}
        factory_api.send(self,path,{**fields,'expected_revision':work.revision+1},status=409)
        self.assertFalse(FactoryProgress.objects.filter(work=work).exists())
        for _ in range(2):
            factory_api.send(self,path,fields,status=202)
        request = FactoryProgress.objects.get(work=work)
        self.assertEqual(request.status, 'queued')
        work.refresh_from_db()
        self.assertEqual(work.budget_used, 0)
        self.assertFalse(work.activities.exists())

        for _ in range(12):
            factory_progress.run_once()
            request.refresh_from_db()
            if request.status == 'waiting':
                break
        self.assertEqual(request.status, 'waiting')
        self.assertTrue(HumanTask.objects.filter(case=case, kind='factory_accounting_review',
            context__work=work.pk, context__purpose='source', status='open').exists())

    def test_accounting_configuration_uses_typed_native_lifecycle_and_can_leave_output_slots_unknown(self):
        import json
        from pathlib import Path
        from apps.policy.operator_drafts import draft_operator_policy
        a,c,e,*_=self.data
        value=json.loads(Path('fixtures/factory-accounting.json').read_text())
        value.pop('classification')
        value.update(information_resolver_id=a.pk,executor_id=None,template_id=None,audience=None,
                     bu_metrics=None,allocation_mode=None)
        config=draft_operator_policy(a,c.pk,'OPS.factory_accounting_execution',value,e['policy_decision'].pk,timezone.now())
        self.assertEqual(config.states.latest('pk').state,'draft');self.assertEqual(resolve(config.component,c).status,'MISSING')
        for state in ['validated','active']:
            transition(a,config.pk,state)
        actual=reference_values(config)[0]
        for field in ['template_id','audience','executor_id','allocation_mode','bu_metrics']:self.assertIsNone(actual[field])

    def test_source_rule_decisions_have_current_ui_authority_csrf_and_no_context_override(self):
        from tests.factory_accounting_helpers import configured
        from apps.workflows import factory_accounting as accounting
        a,c,e,values,configs,source,template,recipient=self.data;f=configured(a,c,e,source,template,METRICS);work=f['work'];factory.run_until_wait(work.pk)
        task=HumanTask.objects.get(case=c,kind='factory_accounting_review',context__purpose='source',status='open')
        self.client.force_login(a)
        self.assertTrue(factory_api.task(self,task.pk)['can_claim'])
        detail=factory_api.read(self,f'work/{work.pk}/accounting')
        self.assertIsNone(detail['publication'])
        self.assertFalse(factory_api.row(a,work)['can_advance'])
        factory_api.csrf_denied(self,a,f'tasks/{task.pk}/claim',{'expected_revision':task.revision})
        factory_api.claim(self,task)
        task.refresh_from_db();self.assertEqual(task.claimed_by_id,a.pk)
        before=FinanceReview.objects.count()
        factory_api.decide(self,task,'waive_controls',e['finance_review'].pk,
                           'Must not manufacture an allowed decision',status=422)
        self.assertEqual(FinanceReview.objects.count(),before)
        task.refresh_from_db();self.assertEqual(task.status,'open')
        missing=factory_api.send(self,f'tasks/{task.pk+1000000}/claim',{'expected_revision':task.revision},status=404)
        self.assertEqual(missing['code'],'not_found')
        accounting.decide(a,task.pk,task.revision,'approve',e['finance_review'].pk,'Synthetic current source review')
        with self.assertRaises(Exception) as caught:
            accounting.decide(a,task.pk,task.revision,'approve',e['finance_review'].pk,'Must not replay the earlier revision')
        from django.core.exceptions import ValidationError
        self.assertIsInstance(caught.exception,ValidationError)

    def test_database_refuses_verified_status_without_native_report_and_recipient_receipts(self):
        from django.db import transaction,IntegrityError,DatabaseError
        from tests.factory_accounting_helpers import configured
        from apps.workflows.models import FactoryWork
        a,c,e,values,configs,source,template,recipient=self.data
        work=configured(a,c,e,source,template,METRICS)['work']
        with self.assertRaises(DatabaseError),transaction.atomic():
            FactoryWork.objects.filter(pk=work.pk).update(status='verified')
        work.refresh_from_db();self.assertNotEqual(work.status,'verified')

    def test_claim_does_not_survive_withdrawn_native_review_grant(self):
        from django.core.exceptions import PermissionDenied
        from apps.identity.models import Grant
        from tests.factory_accounting_helpers import configured
        from apps.workflows import factory_accounting as accounting
        a,c,e,values,configs,source,template,recipient=self.data
        work=configured(a,c,e,source,template,METRICS)['work'];factory.run_until_wait(work.pk)
        task=HumanTask.objects.get(case=c,kind='factory_accounting_review',context__purpose='source',status='open')
        task=accounting.claim(a,task.pk,task.revision);before=FinanceReview.objects.count()
        Grant.objects.filter(case=c,user=a,action='finance.review').update(active=False)
        with self.assertRaises(PermissionDenied):accounting.decide(a,task.pk,task.revision,'approve',e['finance_review'].pk,'Old claim cannot grant continuing authority')
        self.assertEqual(FinanceReview.objects.count(),before);task.refresh_from_db();self.assertEqual(task.status,'open');self.assertEqual(task.claimed_by_id,a.pk)
        self.client.force_login(a)
        self.assertFalse(factory_api.task(self,task.pk)['can_decide'])

    def test_withdrawn_execution_profile_surfaces_in_shared_exceptions_without_running_a_worker(self):
        from tests.factory_accounting_helpers import configured
        a,c,e,values,configs,source,template,recipient=self.data
        work=configured(a,c,e,source,template,METRICS)['work'];factory.run_until_wait(work.pk);work.refresh_from_db()
        transition(a,work.policy_id,'revoked')
        row=factory_api.row(a,work)
        self.assertEqual(row['state'],'Execution rules need review');self.assertFalse(row['can_advance'])

    def test_native_source_review_outside_console_reuses_the_same_decision_and_retires_wait(self):
        from tests.factory_accounting_helpers import configured
        from apps.workflows import factory_accounting as accounting
        from apps.finance import analysis
        from tests.helpers import rev
        a,c,e,values,configs,source,template,recipient=self.data
        work=configured(a,c,e,source,template,METRICS)['work'];factory.run_until_wait(work.pk)
        task=HumanTask.objects.get(case=c,kind='factory_accounting_review',context__purpose='source',status='open');original=task.context.copy()
        review=analysis.review(a,c.pk,'source',source.pk,'Finance','approve',e['finance_review'].pk,'Synthetic source review entered through native Finance',rev(c))
        factory.run_until_wait(work.pk);task.refresh_from_db()
        self.assertEqual(task.status,'completed');self.assertEqual(task.context,original)
        self.assertEqual(FinanceReview.objects.filter(source=source,purpose='source').count(),1)
        self.assertTrue(task.events.filter(action='factory.native_review_observed',data__domain='accounting').exists())


from django.test import TransactionTestCase

class AccountingConcurrencyTests(TransactionTestCase):
    def test_two_postgresql_connections_cannot_claim_the_same_task_revision_twice(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import close_old_connections
        from django.core.exceptions import ValidationError
        from tests.factory_accounting_helpers import configured
        from apps.workflows import factory_accounting as accounting
        from apps.workflows.models import TaskEvent
        a,c,e,values,configs,source,template,recipient=fixture(username='synthetic-accounting-race',recipient_username='synthetic-accounting-race-reader',review=False)
        work=configured(a,c,e,source,template,METRICS)['work'];factory.run_until_wait(work.pk)
        task=HumanTask.objects.get(case=c,kind='factory_accounting_review',context__purpose='source',status='open');revision=task.revision;barrier=Barrier(2)
        def claim():
            close_old_connections()
            try:
                barrier.wait(timeout=10);accounting.claim(a,task.pk,revision);return 'claimed'
            except ValidationError:return 'stale'
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(claim);second=pool.submit(claim)
            results=[first.result(timeout=30),second.result(timeout=30)]
        self.assertCountEqual(results,['claimed','stale']);task.refresh_from_db()
        self.assertEqual(task.revision,revision+1);self.assertEqual(task.claimed_by_id,a.pk)
        self.assertEqual(TaskEvent.objects.filter(task=task,action='factory.accounting_claimed').count(),1)
        self.assertFalse(FinanceReview.objects.filter(case=c).exists())
