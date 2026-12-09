"""9 Dec 2026: planning waits for the PM's agreed baseline before handing off to delivery; a work blocked by the old race can resume."""
from contextlib import ExitStack
from io import StringIO
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from apps.core.models import Audit
from apps.pmo.models import DeliverySource,DeliveryDossier
from unittest.mock import patch
from apps.workflows import factory,factory_planning
from apps.identity.models import Grant
from tests.planning_helpers import supplied_observation
from tests.test_factory_planning import setup

def answer_owners(test,f):
    Grant.objects.filter(case=f['c'],user=f['a'],action='finance.read').update(active=False)
    factory.run_until_wait(f['work'].pk)
    for name in ('scope','estimates'):
        receipt,proof=supplied_observation(f,name);test.client.force_login(f['owners'][name])
        api=f"/api/v1/work/{f['work'].pk}/planning-owner-requests";panel=test.client.get(api).json()
        test.assertEqual(test.client.post(api,{'expected_revision':panel['expected_revision'],'request_id':receipt.request_id,
            'receipt_id':receipt.pk,'evidence_id':proof.pk},content_type='application/json').status_code,201)

class PlanningHandoffRaceTests(TestCase):
    agreed=False

    def real_project(self):
        # The fixture is synthetic and its baseline cannot be edited behind the signature guards, so show the planning rule a real
        # Costing-backed project and say whether the PM has agreed the baseline yet. Everything else is the real code and PostgreSQL.
        original=factory_planning.eligible;test=self
        class Agreed:
            def exists(self):return test.agreed
        class Baselines:
            @staticmethod
            def filter(**kw):return Agreed()
        def as_real(work,*args):
            work.case.synthetic=False;return original(work,*args)
        stack=ExitStack()
        stack.enter_context(patch.object(factory_planning,'eligible',as_real))
        stack.enter_context(patch.object(factory_planning,'Baseline',type('B',(),{'objects':Baselines})))
        return stack

    def agree(self,f):self.agreed=True

    def command(self,*args):
        out=StringIO();call_command('resume_blocked_planning',*args,stdout=out);return out.getvalue()

    def test_handoff_waits_for_the_agreed_baseline_then_completes(self):
        f=setup();w=f['work'];answer_owners(self,f)
        with self.real_project():factory.run_until_wait(w.pk)
        w.refresh_from_db()
        self.assertEqual(w.status,'waiting',w.finding);self.assertIn('The PM agrees the project baseline',w.finding)
        self.assertFalse(DeliveryDossier.objects.filter(case=f['c']).exists())
        self.agree(f)
        with self.real_project():factory.run_until_wait(w.pk)
        w.refresh_from_db()
        self.assertEqual(w.status,'verified',w.finding)
        self.assertEqual(DeliverySource.objects.filter(dossier__case=f['c']).count(),1)

    def test_the_command_refuses_other_work_and_resumes_the_blocked_one(self):
        f=setup();w=f['work'];answer_owners(self,f)
        with self.assertRaisesMessage(CommandError,'Not blocked by the missing project baseline'):self.command('--work',str(w.pk),'--apply')
        w.refresh_from_db();w.status='blocked';w.finding='Something else failed';w.save()
        with self.assertRaisesMessage(CommandError,'Not blocked by the missing project baseline'):self.command('--work',str(w.pk),'--apply')
        w.refresh_from_db();w.finding='Project candidate and prepared plan/cost/SOW baseline required; signature is not a planning prerequisite';w.save()
        with self.real_project(),self.assertRaisesMessage(CommandError,'has not yet agreed'):self.command('--work',str(w.pk),'--apply')
        self.agree(f)
        with self.real_project():self.assertIn('would be set back',self.command('--work',str(w.pk)))
        w.refresh_from_db();self.assertEqual(w.status,'blocked')
        revision=w.revision
        from django.utils import timezone
        from apps.workflows.models import FactoryProgress
        # the background job was held when the work blocked; resuming must leave it runnable, with no separate Continue
        FactoryProgress.objects.update_or_create(work=w,defaults={'requested_by':f['a'],'status':'held','available_at':timezone.now()})
        with self.real_project():self.assertIn('ready again',self.command('--work',str(w.pk),'--apply'))
        self.assertEqual(FactoryProgress.objects.get(work=w).status,'waiting')
        w.refresh_from_db();self.assertEqual((w.status,w.finding,w.revision),('ready','',revision+1))
        self.assertTrue(Audit.objects.filter(case=f['c'],action='factory.planning_resumed_after_baseline').exists())
        with self.real_project():factory.run_until_wait(w.pk)
        w.refresh_from_db();self.assertEqual(w.status,'verified',w.finding)
        with self.assertRaises(CommandError):self.command('--work',str(w.pk),'--apply')
