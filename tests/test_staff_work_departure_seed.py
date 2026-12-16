from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase

from apps.core.models import Audit, Case
from apps.documents.models import ControlledReview, Publication
from apps.finance.models import InvoiceJob
from apps.identity.models import Grant, StaffAccountChange
from apps.workflows import factory_execution
from apps.workflows.models import FactoryAttempt, FactoryWork
from tests import railway_staff_work_departure_seed as seed


class StaffWorkDepartureFixtureTests(TestCase):
    def test_started_work_recovery_then_departure_preserves_original_review_and_exact_worker(self):
        self.assertEqual(connection.vendor, 'postgresql')
        trial = get_user_model().objects.create_user(seed.TRIAL)
        data = seed.prepare()
        self.assertEqual(seed.prepare(), {**data, 'preserved': True})
        case = Case.objects.get(pk=data['case'])
        target = get_user_model().objects.get(pk=data['person'])
        active_session = Client()
        active_session.force_login(target)
        self.assertEqual(active_session.get(data['work_path']).status_code, 200)
        work = FactoryWork.objects.get(pk=data['work'])
        original_attempt = FactoryAttempt.objects.get(pk=data['original_attempt'])
        original_review = ControlledReview.objects.values().get(pk=data['older_review'])
        self.assertEqual(original_review['actor_id'], target.pk)
        self.assertGreater(data['spent'], 0)
        self.client.force_login(trial)
        held = self.client.get(data['departure']).json()
        self.assertTrue(held['blocked'])
        self.assertTrue(held['workspaces'][0]['handover_pending'])
        self.assertEqual(held['workspaces'][0]['case_id'], data['case'])
        stale = {'fingerprint': held['fingerprint'], 'operation': str(uuid4()), 'actions': [], 'evidence': [],
                 'confirmed': True, 'reason': 'SAMPLE author reviewed whole account departure.'}
        self.assertFalse(StaffAccountChange.objects.filter(user=target).exists())

        self.assertEqual(factory_execution.execution_actor(work).pk, target.pk)
        config, _, successor, reviewer = factory_execution.qualified_rule(work)
        self.assertEqual((config.pk, successor.pk, reviewer.pk), (data['recovery_config'], data['successor'], trial.pk))
        factory_execution.bind(trial, work.pk, work.revision, data['proof'], 'SAMPLE named Finance successor reviewed.')
        work.refresh_from_db()
        binding = work.execution_binding
        self.assertEqual(binding.principal_id, data['successor'])
        self.assertEqual(binding.reviewer_id, trial.pk)
        self.assertEqual((work.actor_id, work.budget_used), (target.pk, data['spent']))
        self.assertEqual(factory_execution.available_actor(work).pk, data['successor'])
        refused = self.client.post(data['departure'], stale, content_type='application/json')
        self.assertContains(refused, 'Staff access or open work changed.', status_code=422)
        target.refresh_from_db()
        self.assertTrue(target.is_active)
        self.assertFalse(StaffAccountChange.objects.filter(user=target).exists())

        ready = self.client.get(data['departure']).json()
        self.assertFalse(ready['blocked'])
        self.assertFalse(ready['workspaces'][0]['handover_pending'])
        self.assertNotEqual(ready['fingerprint'], stale['fingerprint'])
        values = {**stale, 'operation': str(uuid4()), 'fingerprint': ready['fingerprint']}
        result = self.client.post(data['departure'], values, content_type='application/json')
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json(), {'person_id': target.pk, 'active': False})
        target.refresh_from_db()
        self.assertFalse(target.is_active)
        self.assertFalse(Grant.objects.filter(user=target, active=True).exists())
        self.assertEqual(active_session.get(data['work_path']).status_code, 401)
        self.assertTrue(Audit.objects.filter(case=case, actor=trial, action='factory.execution_authority_recovered',
                                            data__binding=binding.pk).exists())
        older = self.client.get(data['earlier_review'])
        self.assertEqual(older.json()['title'], 'SAMPLE earlier progress decision')
        self.assertEqual(original_review['note'], 'SAMPLE prior decision retained under the original worker.')
        self.assertEqual(ControlledReview.objects.values().get(pk=data['older_review']), original_review)

        continued = seed.follow_up()
        self.assertEqual(continued['worker'], data['successor'])
        self.assertEqual(continued['binding'], binding.pk)
        work.refresh_from_db()
        self.assertEqual((work.actor_id, work.preparation.handoff_id), (target.pk, data['handoff']))
        self.assertEqual((work.invoice_id, work.invoice.actor_id), (continued['draft'], data['successor']))
        self.assertEqual(work.invoice.payload['amount'], '42.00')
        self.assertGreater(work.budget_used, data['spent'])
        self.assertEqual(FactoryAttempt.objects.get(pk=original_attempt.pk).result, original_attempt.result)
        self.assertFalse(InvoiceJob.objects.filter(invoice__case=case).exists())
        self.assertFalse(Publication.objects.filter(version__document__case=case).exists())
