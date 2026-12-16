"""Native human work needs its own current authority, not a functioning planner."""
from tests import current_factory_checks as factory_api
from apps.workflows import factory_invoice_review
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied,ValidationError
from apps.identity.models import Grant
from apps.policy.services import transition
from apps.workflows import factory,factory_routing
from apps.workflows.models import HumanTask,TaskEvent
from apps.finance.models import InvoiceReview,InvoiceJob,Invoice
from apps.agents.models import AgentRun
from tests.factory_helpers import fixture
from tests.helpers import rev
from tests.test_factory_coordinator_recovery import configure
from tests.test_factory_routing import configure as route_configuration


class IndependentInvoiceReviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data=fixture(username='independent-invoice-human',provider='governed_factory_v1')
        f=cls.data;cls.coordination=configure(f['actor'],f['case'],f['evidence']['policy_decision'])
        factory.run_until_wait(f['work'].pk);f['work'].refresh_from_db()
        cls.task=HumanTask.objects.get(case=f['case'],kind='factory_review',status='open')

    def withdraw(self):
        f=self.data;transition(f['actor'],self.coordination.pk,'revoked');self.client.force_login(f['actor'])
        return f, f"work/{f['work'].pk}"

    def test_exact_native_review_continues_but_no_agent_or_invoice_effect_is_authorised(self):
        f,url=self.withdraw();work=f['work'];spent=work.budget_used;runs=AgentRun.objects.count()
        page = factory_api.read(self, url)
        self.assertTrue(factory_api.task(self, self.task.pk)['can_claim'])
        self.assertEqual(page['status_label'], 'Awaiting Finance decision')
        task=factory.claim_task(f['actor'],self.task.pk,self.task.revision)
        review=factory.decide(f['actor'],task.pk,task.revision,'approve',f['proof'].pk,'Synthetic exact invoice review while planning is unavailable')
        self.assertEqual(review.publication_packet,self.task.context['packet']);self.assertEqual(InvoiceReview.objects.count(),1)
        self.assertFalse(factory.run_once(work.pk));work.refresh_from_db()
        self.assertEqual(work.budget_used,spent);self.assertEqual(AgentRun.objects.count(),runs);self.assertFalse(InvoiceJob.objects.exists())

    def test_current_finance_permission_is_still_required(self):
        f,url=self.withdraw();Grant.objects.filter(case=f['case'],user=f['actor'],action='finance.invoice.review').update(active=False)
        with self.assertRaisesMessage(ValidationError,'STALE_AUTHORITY'):
            factory.claim_task(f['actor'],self.task.pk,self.task.revision)
        self.assertFalse(factory_api.task(self, self.task.pk)['can_claim'])
        self.assertFalse(InvoiceReview.objects.exists())

    def test_changed_native_routing_still_invalidates_the_old_subject(self):
        f,_=self.withdraw();route_configuration(f)
        with self.assertRaises(ValidationError):factory.claim_task(f['actor'],self.task.pk,self.task.revision)
        self.assertFalse(InvoiceReview.objects.exists());self.assertFalse(InvoiceJob.objects.exists())

    def test_waiting_on_others_uses_current_native_work_and_viewer_authority(self):
        f = self.data
        reader = get_user_model().objects.create_user(username='synthetic-waiting-reader')
        Grant.objects.bulk_create([
            Grant(case=f['case'], user=reader, action=action)
            for action in ['case.read', 'factory.read', 'finance.read']
        ])
        self.client.force_login(reader)
        self.assertEqual([item['id'] for item in factory_api.queue(self, 'waiting')], [f['work'].pk])
        self.assertFalse(factory_api.row(reader, f['work'])['needs_me'])
        self.client.force_login(f['actor'])
        self.assertEqual(factory_api.queue(self, 'waiting'), [])
        self.client.force_login(reader)
        Grant.objects.filter(case=f['case'], user=reader, action='factory.read').update(active=False)
        self.assertEqual(factory_api.queue(self, 'waiting'), [])

    def test_reading_finance_user_can_comment_on_exact_other_review_without_any_decision(self):
        f = self.data
        reader = get_user_model().objects.create_user(username='synthetic-commenter')
        Grant.objects.bulk_create([Grant(case=f['case'], user=reader, action=action)
                                   for action in ['case.read', 'factory.read', 'finance.read']])
        url = f'tasks/{self.task.pk}/comments'
        self.client.force_login(reader)
        task = factory_api.task(self, self.task.pk)
        self.assertFalse(task['can_claim'])
        self.assertFalse(task['can_decide'])
        row = factory_api.row(reader, f['work'])
        row['invoice_context'] = factory_invoice_review.context(reader, row)
        self.assertTrue(row['invoice_context']['waiting_for_other'])
        factory_invoice_review.annotate_comments(row)
        self.assertTrue(next(item for item in row['tasks'] if item.pk == self.task.pk).can_comment)
        body = 'The fictional source was checked separately. Please confirm the signed milestone evidence.'
        payload = {'revision': self.task.revision, 'body': body}
        saved = factory_api.send(self, url, payload)
        self.assertEqual(factory_api.send(self, url, payload)['comment_id'], saved['comment_id'])
        self.assertEqual(TaskEvent.objects.filter(task=self.task, action='factory.invoice_comment').count(), 1)
        self.assertFalse(InvoiceReview.objects.exists())
        self.assertFalse(InvoiceJob.objects.exists())
        self.client.force_login(f['actor'])
        row = factory_api.row(f['actor'], f['work'])
        row['invoice_context'] = factory_invoice_review.context(f['actor'], row)
        factory_invoice_review.annotate_comments(row)
        review = next(item for item in row['tasks'] if item.pk == self.task.pk)
        self.assertEqual([item.data['body'] for item in review.comments], [body])
        self.assertTrue(factory_api.task(self, self.task.pk)['can_claim'])
        outside = get_user_model().objects.create_user(username='synthetic-unrelated-commenter')
        self.client.force_login(outside)
        factory_api.send(self, url, payload, status=404)

    def test_newer_draft_locks_previous_decision_and_shows_same_obligation_successor(self):
        from apps.finance import invoices

        f = self.data
        work = f['work']
        old = work.invoice
        current = invoices.draft(f['actor'], f['case'].pk, old.preparation_id, old.reference,
                                 old.due_date, rev(f['case']))
        self.client.force_login(f['actor'])
        row = factory_api.row(f['actor'], work)
        successor = factory_invoice_review.context(f['actor'], row)['successor']
        self.assertEqual((successor.pk, successor.version), (current.pk, current.version))
        detail = factory_api.read(self, f'tasks/{self.task.pk}')
        self.assertIsNotNone(detail['decision_hold_code'])
        with self.assertRaisesMessage(ValidationError, 'The earlier Finance decision requires a current invoice draft.'):
            factory.assert_review_task_current(work, self.task)
        self.assertFalse(detail['task']['can_claim'])
        factory_api.claim(self, self.task, status=422)
        self.assertFalse(InvoiceReview.objects.exists())
        self.assertFalse(InvoiceJob.objects.exists())


class IndependentInformationTests(TestCase):
    def test_api_claim_and_supply_information_with_held_execution(self):
        f = fixture(username='api-independent-information', provider='governed_factory_v1', missing=True)
        policy = configure(f['actor'], f['case'], f['evidence']['policy_decision'])
        factory.run_until_wait(f['work'].pk)
        transition(f['actor'], policy.pk, 'revoked')
        task = HumanTask.objects.get(case=f['case'], kind='factory_information', status='open')
        self.client.force_login(f['actor'])
        url = f'/api/v1/work/{f["work"].pk}/information/{task.pk}'
        needed = self.client.get(url)
        self.assertEqual(needed.status_code, 200, needed.content)
        self.assertTrue(needed.json()['can_claim'])
        claimed = self.client.post(url, {'action': 'claim', 'task_revision': needed.json()['task_revision']},
                                   content_type='application/json')
        self.assertEqual(claimed.status_code, 200, claimed.content)
        result = self.client.post(url, {'action': 'provide', 'task_revision': claimed.json()['task_revision'],
            'case_revision': rev(f['case']), 'kind': 'factory_information', 'content': 'SAMPLE owner supplied evidence',
            'source': 'synthetic:owner'}, content_type='application/json')
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(TaskEvent.objects.get(task=task, action='factory.information_received').data['evidence'],
                         result.json()['evidence_id'])
        self.assertFalse(Invoice.objects.exists())

    def test_requested_information_can_be_supplied_with_planning_withdrawn(self):
        f=fixture(username='independent-information-human',provider='governed_factory_v1',missing=True)
        policy=configure(f['actor'],f['case'],f['evidence']['policy_decision']);factory.run_until_wait(f['work'].pk)
        work=f['work'];work.refresh_from_db();spent=work.budget_used
        transition(f['actor'],policy.pk,'revoked');task=HumanTask.objects.get(case=f['case'],kind='factory_information',status='open')
        self.client.force_login(f['actor'])
        self.assertTrue(next(t for t in factory_api.row(f['actor'], work)['tasks'] if t.pk == task.pk).can_claim)
        task=factory.claim_task(f['actor'],task.pk,task.revision)
        proof=factory.provide_information(f['actor'],task.pk,task.revision,rev(f['case']),'factory_information',
            'Synthetic requested acceptance reference supplied by the configured owner','synthetic:human-information')
        self.assertEqual(TaskEvent.objects.get(task=task,action='factory.information_received').data['evidence'],proof.pk)
        self.assertFalse(factory.run_once(work.pk));work.refresh_from_db();self.assertEqual(work.budget_used,spent)
        self.assertFalse(Invoice.objects.exists())


class IndependentResponsibilityTests(TestCase):
    def test_human_owner_recheck_is_not_planning_or_finance_approval(self):
        f=fixture(username='independent-responsibility-human',provider='governed_factory_v1',responsibility=False)
        route_configuration(f,process_owner_id=None);policy=configure(f['actor'],f['case'],f['evidence']['policy_decision'])
        factory.run_until_wait(f['work'].pk);f['work'].refresh_from_db();spent=f['work'].budget_used
        transition(f['actor'],policy.pk,'revoked');task=HumanTask.objects.get(case=f['case'],kind='factory_governance',status='open')
        task=factory.claim_task(f['actor'],task.pk,task.revision);route_configuration(f)
        self.client.force_login(f['actor'])
        self.assertIn(f['work'].pk, [item['id'] for item in factory_api.queue(self, 'needs_me')])
        row = factory_api.row(f['actor'], f['work'])
        self.assertEqual(row['next_action'],'Review responsibility assignments and recheck the current Finance route')
        factory_routing.recheck(f['actor'],task.pk,task.revision,'Synthetic current owners validated independently of planning')
        self.assertFalse(TaskEvent.objects.get(task=task,action='factory.owners_rechecked').data['approval_granted'])
        self.assertFalse(factory.run_once(f['work'].pk));f['work'].refresh_from_db()
        self.assertEqual(f['work'].budget_used,spent);self.assertFalse(InvoiceReview.objects.exists());self.assertFalse(InvoiceJob.objects.exists())


from django.test import TransactionTestCase

class IndependentResponsibilityConcurrencyTests(TransactionTestCase):
    def test_two_connections_close_one_wait_while_planning_is_withdrawn(self):
        from concurrent.futures import ThreadPoolExecutor
        from django.db import close_old_connections
        f=fixture(username='independent-concurrent-human',provider='governed_factory_v1',responsibility=False)
        route_configuration(f,policy_owner_id=None);policy=configure(f['actor'],f['case'],f['evidence']['policy_decision'])
        factory.run_until_wait(f['work'].pk)
        task=HumanTask.objects.get(case=f['case'],kind='factory_governance',status='open')
        task=factory.claim_task(f['actor'],task.pk,task.revision);route_configuration(f);transition(f['actor'],policy.pk,'revoked')
        def recheck():
            close_old_connections()
            try:factory_routing.recheck(f['actor'],task.pk,task.revision,'Synthetic concurrent owner recheck');return 'recorded'
            except ValidationError:return 'stale'
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:recheck(),range(2)))
        self.assertEqual(sorted(results),['recorded','stale'])
        self.assertEqual(TaskEvent.objects.filter(task=task,action='factory.owners_rechecked').count(),1)
        self.assertFalse(InvoiceReview.objects.exists());self.assertFalse(InvoiceJob.objects.exists())
