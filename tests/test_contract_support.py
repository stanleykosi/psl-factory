from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.identity.models import Grant
from apps.pmo import delivery_closure, support_handover
from apps.workflows import factory, factory_handover
from .helpers import rev
from .test_delivery import DeliveryFixture
from .test_factory_handover import configure


class ContractHandoverTests(DeliveryFixture, TestCase):
    def setUp(self):
        self.setup_delivery(contract_handover=True)
        self.client.force_login(self.actor)
        self.url = f'/api/v1/projects/{self.case.pk}/delivery/{self.d.pk}/support-contract'

    def command(self, action, **values):
        return self.client.post(self.url, {'revision': rev(self.case), 'action': action, **values}, content_type='application/json')

    def choose(self, required, **values):
        return self.command('terms', **support_handover.signed_contract(self.d), required=required, **values)

    def gate(self):
        values={'retrospective_id':None,'report_evidence_id':None}
        result = delivery_closure.closure_requirements(self.d, values)
        return next(c for c in result['checks'] if c['key']=='handover')

    def verify_work(self, *, before_go_live=False):
        self.publisher = self.actor
        configure(self)
        work = factory_handover.start(self.actor,self.case.pk,'contract-test',self.d.pk,
            {k:None for k in factory_handover.FIELDS}, 'Post-handover Support', rev(self.case))
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        if before_go_live:
            self.assertEqual(work.status, 'waiting', work.finding)
            self.assertIn('go-live', work.finding)
            self.accepted()
            factory.run_until_wait(work.pk)
            work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        self.assertEqual(factory_handover.verify(work)['support_outcome'], support_handover.completion(self.d).pk)

    def test_direct_handover_closure_and_work(self):
        self.assertTrue(self.d.contract_handover)
        self.assertEqual(self.client.get(self.url).json()['state'], 'undecided')
        result = self.choose(False)
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()['state'], 'direct')
        self.assertEqual(self.gate()['status'],'current')
        self.assertFalse(self.command('receive',terms_id=result.json()['terms']['id']).status_code == 200)
        self.verify_work(before_go_live=True)

    def test_pm_receives_after_go_live_and_archive_and_wrong_role_cannot_override(self):
        self.assertNotEqual(self.choose(True).status_code, 200)
        terms = self.choose(True, timing='After transition', duration='As agreed in the signed SLA').json()['terms']
        self.assertNotEqual(self.command('receive',terms_id=terms['id']).status_code,200)
        self.accepted()
        self.archive()
        future = (timezone.localdate()+timedelta(days=1)).isoformat()
        later = self.choose(True, starts_on=future, duration='30 days').json()['terms']
        self.assertNotEqual(self.command('receive',terms_id=later['id']).status_code,200)
        terms = self.choose(True, timing='After transition', duration='30 days').json()['terms']
        self.assertNotEqual(self.command('receive',terms_id=later['id']).status_code,200)
        other = get_user_model().objects.create_user('support-reader')
        Grant.objects.bulk_create([Grant(user=other,case=self.case,action=a) for a in ('case.read','delivery.read')])
        self.client.force_login(other)
        self.assertFalse(self.client.get(self.url).json()['can_confirm'])
        self.assertEqual(self.command('receive',terms_id=terms['id']).status_code,403)
        self.client.force_login(self.actor)
        done = self.command('receive',terms_id=terms['id'])
        self.assertEqual(done.status_code,200,done.content)
        self.assertEqual(done.json()['receipt']['by'],self.actor.username)
        self.assertEqual(self.command('receive',terms_id=terms['id']).status_code,200)
        self.assertEqual(self.d.records.filter(kind=support_handover.RECEIVED).count(),1)
        self.assertEqual(self.gate()['status'],'current')
        self.verify_work()
        self.criteria()
        self.observations()
        delivery_closure.evaluate_hypercare(self.actor, self.case.pk, self.d.pk, self.e['requirements'].pk,
                                           'Compare stability to the agreed criteria', rev(self.case))
        inputs = self.closure_sources()
        from apps.pmo.delivery_documents import draft_delivery_document
        v = draft_delivery_document(self.actor, self.case.pk, self.d.pk, 'closure', self.t.pk, inputs, rev(self.case))
        delivery_closure.decide_closure(self.actor, self.case.pk, v.pk, 'approve', self.e['requirements'].pk,
                                        'Final closure review', rev(self.case))
        closed = delivery_closure.finalize_closure(self.actor, self.case.pk, self.d.pk, rev(self.case))
        self.assertEqual(closed.snapshot['handover_ids'], [support_handover.completion(self.d).pk])
        self.assertFalse(closed.snapshot['debt_waived'])
