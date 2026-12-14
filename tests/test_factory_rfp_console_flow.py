"""An existing bid continues through staff decisions and one exact recipient receipt."""
from django.db import connection
from django.test import TestCase
from django.utils import timezone
from apps.agents.models import AgentRun
from apps.documents.models import Publication,PublicationReceipt,ControlledReview
from apps.pmo.models import (RFPResponse,RFPReview,RFPSubmission,RFPOutcome,RFPDisposition,
    CommercialDecision,Baseline)
from apps.pmo import commercial
from apps.workflows import factory_rfp, factory_progress
from apps.workflows.models import FactoryWork
from tests import factory_rfp_helpers as helpers
from tests.helpers import rev


class FactoryRFPConsoleFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):cls.data=helpers.configured()

    def test_structured_intake_primary_decisions_and_customer_outcome_keep_one_native_chain(self):
        self.assertEqual(connection.vendor,'postgresql')
        f=self.data;actor=f['actor'];case=f['case'];e=f['evidence'];declared=f['payload']
        self.client.force_login(actor)
        # D-242 removed the standalone Start work line. Existing bids must still finish.
        work=helpers.start(f,key='RFP-CONSOLE-1')
        job=factory_progress.set_progress(actor,work.pk,work.revision,True)
        self.assertEqual(job.status, 'queued')
        self.assertEqual(factory_rfp.inputs(work)['matrix'],declared['matrix'])
        self.assertEqual(FactoryWork.objects.filter(case=case).count(),1)
        starter=work.actor_id;head=work.source_head_id
        url=f'/api/v1/work/{work.pk}'

        def advance():
            for _ in range(f['value']['max_steps']):
                self.assertEqual(factory_progress.run_once(work_id=work.pk), job.pk)
                job.refresh_from_db()
                if job.status != 'queued':
                    break
            self.assertNotIn(job.status, ('queued','held'))
            work.refresh_from_db()

        def post(action, *, target, evidence=None, status=200, **fields):
            work.refresh_from_db()
            data = {'expected_revision': work.revision, 'case_revision': rev(case), 'evidence_id': evidence, **fields}
            if action == 'outcome':
                path = '/rfp-outcome'
                data.update(submission_id=target)
            else:
                path = '/reviews'
                data.update(kind='bid', subject=action, target_id=target)
            result=self.client.post(url+path, data, content_type='application/json')
            self.assertEqual(result.status_code,status,result.content)
            work.refresh_from_db()
            return result

        advance()
        response=factory_rfp.response_for(work)
        self.assertIsNotNone(response,work.finding)
        self.assertEqual(work.status,'waiting',work.finding)
        investigation=AgentRun.objects.filter(case=case,provider='deterministic-rfp-investigation-v1').first()
        self.assertIsNotNone(investigation)
        self.assertTrue(investigation.result['citations'])
        self.assertFalse(investigation.result['approval_granted']);self.assertFalse(investigation.result['submission_dispatched'])
        self.assertEqual(RFPReview.objects.filter(response=response).count(),0)
        self.assertEqual(CommercialDecision.objects.filter(revision=response.commercial).count(),0)
        self.assertFalse(Publication.objects.filter(version__document__case=case).exists())
        page=self.client.get(url+'/bid-review')
        self.assertCountEqual([d['role'] for d in page.json()['decisions'] if d['kind']=='response'],
                              ['PMO Lead','Engineering Lead'])
        self.assertIn('no-store',page['Cache-Control'])

        for role in ['Engineering Lead','PMO Lead']:
            post('response',target=response.pk,role=role,verdict='approve',evidence=e['policy_decision'].pk,
                note='Actual configured human review of the exact cited response')
        self.assertEqual(RFPReview.objects.filter(response=response).count(),2)
        # A valid human identity cannot bypass the source-defined costing sequence.
        work.refresh_from_db()
        post('commercial', target=response.commercial_id, role='CEO', verdict='approve', status=422,
             note='Premature decision must not bypass earlier reviews')
        self.assertEqual(CommercialDecision.objects.filter(revision=response.commercial).count(),0)
        for role in commercial.RFP_ROLES:
            post('commercial',target=response.commercial_id,role=role,verdict='approve',
                note='Actual configured costing decision in the required order')
        self.assertEqual(list(CommercialDecision.objects.filter(revision=response.commercial).order_by('pk').values_list('role',flat=True)),
            commercial.RFP_ROLES)

        advance()
        document=factory_rfp.document_for(work,f['value'])
        self.assertIsNotNone(document,work.finding)
        self.assertEqual(work.status,'waiting',work.finding)
        self.assertEqual(ControlledReview.objects.filter(version=document).count(),0)
        self.assertFalse(PublicationReceipt.objects.filter(publication__version=document).exists())
        choices=self.client.get(url+'/bid-review').json()['decisions']
        self.assertTrue(any(d['kind']=='document' and d['target']==document.pk for d in choices))
        post('document',target=document.pk,role='PMO Lead',verdict='approve',
            note='Actual human review of this exact outward client projection')
        self.assertEqual(ControlledReview.objects.filter(version=document).count(),1)

        advance()
        publication=Publication.objects.get(version=document)
        submission=RFPSubmission.objects.get(response=response)
        receipts=list(PublicationReceipt.objects.filter(publication=publication).order_by('pk').values_list('pk',flat=True))
        self.assertEqual(len(receipts),1);self.assertEqual(submission.receipt_ids,receipts)
        self.assertEqual(publication.factory_work_id,work.pk)
        self.assertEqual(work.status,'waiting',work.finding)
        self.assertFalse(RFPDisposition.objects.filter(rfp=response.rfp).exists())
        submitted=self.client.get(url+'/bid-outcomes').json()
        self.assertEqual(submitted['submissions'][0]['receipt_ids'],receipts)
        self.assertIsNone(submitted['outcome'])
        self.assertIsNone(submitted['handoff'])
        spent=work.budget_used
        post('outcome',target=submission.pk,role='Client',verdict='won',observed_at=timezone.now().isoformat(),
            evidence=e['rfp_outcome'].pk,note='Actual evidenced synthetic customer award')
        advance()
        self.assertEqual(work.status,'verified',work.finding)
        disposition=RFPDisposition.objects.get(rfp=response.rfp)
        self.assertEqual(disposition.kind,'route_a');self.assertFalse(disposition.snapshot['baseline_imported'])
        self.assertEqual(disposition.outcome_id,RFPOutcome.objects.get(submission=submission).pk)
        self.assertFalse(Baseline.objects.filter(case=case).exists())
        self.assertTrue(factory_rfp.verify(work)['verified'])
        self.assertEqual((work.actor_id,work.source_head_id),(starter,head))
        self.assertGreater(work.budget_used,spent)
        self.assertEqual(work.budget_limit,f['value']['max_tokens'])
        self.assertEqual(RFPResponse.objects.filter(rfp__case=case).count(),1)
        self.assertEqual(RFPSubmission.objects.filter(response__rfp__case=case).count(),1)
        self.assertEqual(Publication.objects.filter(version__document__case=case).count(),1)
        self.assertEqual(list(PublicationReceipt.objects.filter(publication=publication).values_list('pk',flat=True)),receipts)
        verified=self.client.get(url+'/bid-outcomes').json()
        self.assertEqual(verified['handoff']['kind'],'route_a')
        self.assertEqual(verified['handoff']['outcome_id'], disposition.outcome_id)
        self.assertIsNone(factory_progress.run_once(work_id=work.pk))
        # A delayed original intake retry reads its existing completed work; it
        # cannot reopen the won RFP, reset allowance or create another effect.
        repeated=helpers.start(f,key='RFP-CONSOLE-1')
        self.assertEqual((repeated.pk, repeated.status, repeated.budget_used), (work.pk,'verified',work.budget_used))
        self.assertEqual(FactoryWork.objects.filter(case=case).count(),1)
        self.assertEqual(PublicationReceipt.objects.filter(publication=publication).count(),1)
