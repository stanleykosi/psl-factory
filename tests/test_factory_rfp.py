"""Real native RFP factory behavior; only recipient-transport faults are synthetic."""
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import connection,transaction,DatabaseError,IntegrityError
from django.test import TestCase,TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from apps.agents.models import AgentRun
from apps.core.models import Evidence
from apps.core.services import add_evidence
from apps.documents.models import Publication,PublicationJob,PublicationReceipt,ControlledReview
from apps.identity.models import Grant
from apps.pmo import commercial, rfp
from apps.pmo.models import RFPResponse,RFPReview,RFPSubmission,RFPDisposition,CommercialDecision,Baseline
from apps.workflows import factory,factory_rfp
from apps.workflows.models import FactoryWork
from adapters.publications import PublicationTimeoutAfterAccept
from tests.helpers import rev,setup_case
from tests import factory_rfp_helpers as helpers


class FactoryRFPTests(TestCase):
    @classmethod
    def setUpTestData(cls):cls.data=helpers.configured()

    def test_final_review_page_has_bounded_pure_reads_and_rechecks_source_authority(self):
        from apps.documents.controlled import review_version, reserve_publication

        f = self.data
        work = helpers.start(f)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        response = helpers.response_review(f, work)
        helpers.costing_review(f, response)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        document = factory_rfp.document_for(work, f['value'])
        self.assertIsNotNone(document, work.finding)
        self.assertFalse(document.reviews.exists())
        self.client.force_login(f['actor'])
        url = f'/api/v1/work/{work.pk}/bid-review'
        before = (RFPReview.objects.count(), ControlledReview.objects.count(), Publication.objects.count())
        with CaptureQueriesContext(connection) as queries:
            page = self.client.get(url)
        self.assertEqual(page.status_code, 200, page.content)
        choices = page.json()['decisions']
        self.assertTrue(any(row['kind'] == 'document' and row['target'] == document.pk
                            and 'approve' in row['verdicts'] for row in choices))
        self.assertEqual(page.json()['document_preview'], [
            {'heading': section['heading'], 'text': section['text']} for section in document.payload['sections']])
        self.assertLessEqual(len(queries), 1000)
        self.assertEqual(before, (RFPReview.objects.count(), ControlledReview.objects.count(), Publication.objects.count()))

        engineering = Grant.objects.get(case=f['case'], user=f['actor'], action='rfp.contribute:Engineering')
        Grant.objects.filter(pk=engineering.pk).update(active=False)
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertFalse(page.json()['decisions'])
        self.assertFalse(page.json()['document_preview'])
        with self.assertRaises(PermissionDenied):
            rfp.current_response(f['case'], response.pk)
        Grant.objects.filter(pk=engineering.pk).update(active=True)
        review_version(f['actor'], f['case'].pk, document.pk, 'approve', 'Approved current bid', rev(f['case']))
        self.assertFalse(self.client.get(url).json()['document_preview'])
        Grant.objects.filter(pk=engineering.pk).update(active=False)
        with self.assertRaises((PermissionDenied, ValidationError)):
            reserve_publication(f['actor'], f['case'].pk, document.pk, rev(f['case']))
        self.assertFalse(Publication.objects.exists())

    def test_observed_source_checks_cannot_execute_commands_or_survive_the_read_scope(self):
        from apps.core.read_observation import observation_scope
        f = self.data
        work = helpers.start(f)
        factory.run_until_wait(work.pk)
        response = factory_rfp.response_for(work)
        with observation_scope():
            rfp.current_response(f['case'], response.pk)
            with CaptureQueriesContext(connection) as queries:
                rfp.current_response(f['case'], response.pk)
            self.assertLessEqual(len(queries), 2)
            with self.assertRaisesMessage(ValidationError, 'Read-only observation'):
                rfp.review(f['actor'], f['case'].pk, response.pk, 'PMO Lead', 'approve',
                           f['evidence']['policy_decision'].pk, 'This command must use fresh authority', rev(f['case']))
        Grant.objects.filter(case=f['case'], user=f['actor'], action='rfp.prepare').update(active=False)
        with observation_scope(), self.assertRaises(PermissionDenied):
            rfp.current_response(f['case'], response.pk)

    def test_console_decisions_wake_the_existing_request_and_preserve_a_human_pause(self):
        from apps.workflows import factory_progress
        from apps.workflows.factory_rfp_views import human_command

        f = self.data
        work = helpers.start(f)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        response = factory_rfp.response_for(work)
        job = factory_progress.set_progress(f['actor'], work.pk, work.revision, True)

        def decide(kind, target, role, verdict='approve', *, paused=False):
            work.refresh_from_db()
            job.status = 'waiting'
            job.available_at = timezone.now() + timedelta(hours=1)
            job.observation = 'previous-source-observation'
            job.save()
            if paused:
                factory_progress.set_progress(f['actor'], work.pk, work.revision, False)
                job.refresh_from_db()
            before = (job.status, job.observation, job.available_at)
            evidence = f['evidence']['rfp_outcome' if kind == 'outcome' else 'policy_decision']
            human_command(f['actor'], work.pk, work.revision, rev(f['case']), kind, target,
                          role, verdict, evidence.pk, 'Actual sample human decision',
                          observed_at=timezone.now() if kind == 'outcome' else None)
            job.refresh_from_db()
            if paused:
                self.assertEqual((job.status, job.observation, job.available_at), before)
            else:
                self.assertEqual(job.status, 'waiting')
                self.assertEqual(job.observation, '')
                self.assertLessEqual(job.available_at, timezone.now())

        for role in rfp.REVIEW_ROLES:
            decide('response', response.pk, role)
        for role in commercial.RFP_ROLES:
            decide('commercial', response.commercial_id, role, paused=role == 'PM')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        document = factory_rfp.review_document(work)
        decide('document', document.pk, 'PMO Lead')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        submission = RFPSubmission.objects.get(response=response)
        decide('outcome', submission.pk, 'Client', 'won')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified')
        self.client.force_login(f['actor'])
        url = f'/api/v1/work/{work.pk}'
        handoff = self.client.get(url + '/bid-outcomes').json()
        self.assertEqual(handoff['handoff']['kind'], 'route_a')
        self.assertFalse(handoff['handoff']['baseline_imported'])
        self.assertEqual(handoff['outcome']['submission_id'], submission.pk)
        self.assertEqual(handoff['submissions'][0]['receipt_ids'], submission.receipt_ids)
        self.assertFalse(self.client.get(url + '/bid-review').json()['decisions'])


    def test_new_price_requires_fresh_response_reviews_and_reaches_submission(self):
        from apps.pmo import bid_negotiation, rfp_pricing
        data = self.data
        pm, case, evidence = data['actor'],data['case'],data['evidence']
        lead = helpers.admit_bid_reviewer(data)
        work = helpers.start(data)
        def change(actor, action, **values):
            work.refresh_from_db()
            last = bid_negotiation.latest(work)
            return bid_negotiation.change(actor, work.pk, {'expected_revision':work.revision,'case_revision':rev(case),
                'previous': last.pk if last else None, 'reason':'Reviewed client request', 'action':action, **values})
        change(pm,'set_quote', value='1000',basis='total',terms='Full delivery')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        original = factory_rfp.response_for(work)
        self.assertIsNotNone(original,work.finding)
        change(pm,'request',proof_id=evidence['rfp_intake'].pk,mode='percentage',value='20')
        with self.assertRaises(PermissionDenied):
            change(pm,'accept')
        change(lead,'counter',mode='amount',value='100')
        with self.assertRaises(ValidationError):
            bid_negotiation.require_settled_response(original)
        change(pm,'apply',terms='Agreed full delivery')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        current = factory_rfp.response_for(work)
        self.assertNotEqual(current.pk,original.pk)
        self.assertFalse(current.reviews.exists())
        self.assertEqual(rfp_pricing.read(rfp.public_terms_for(current),rfp_pricing.QUOTE)['amount'],900)
        self.client.force_login(lead)
        url = f'/api/v1/work/{work.pk}'
        response = self.client.get(url+'/bid-review')
        self.assertEqual(response.status_code,200,response.content)
        decision = next(d for d in response.json()['decisions'] if d['role']=='PMO Lead')
        response = self.client.post(url+'/reviews',{'expected_revision':work.revision,'case_revision':rev(case),
            'kind':'bid','subject':'response','target_id':decision['target'],'role':decision['role'],'verdict':'approve',
            'note':'Review of revised client price','evidence_id':current.evidence_id},content_type='application/json')
        self.assertEqual(response.status_code,200,response.content)
        rfp.review(pm,case.pk,current.pk,'Engineering Lead','approve',current.evidence_id,'Reviewed solution',rev(case))
        helpers.costing_review(data,current)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        document = factory_rfp.review_document(work)
        self.assertIsNotNone(document,work.finding)
        from apps.documents.controlled import review_version
        review_version(lead,case.pk,document.pk,'approve','Reviewed exact pack',rev(case))
        factory.run_until_wait(work.pk)
        submitted = RFPSubmission.objects.get(response=current)
        self.assertTrue(submitted.receipt_ids)
        self.assertIn('900',str(document.payload))

    def test_intake_useful_agent_human_reviews_receipt_and_won_route_a(self):
        self.assertEqual(connection.vendor,'postgresql')
        f=self.data;work=helpers.start(f);starter=work.actor_id
        factory.run_until_wait(work.pk);work.refresh_from_db()
        response=factory_rfp.response_for(work)
        self.assertIsNotNone(response,work.finding);self.assertEqual(work.status,'waiting',work.finding)
        investigation=AgentRun.objects.filter(case=f['case'],provider='deterministic-rfp-investigation-v1').order_by('pk').first()
        self.assertIsNotNone(investigation)
        self.assertTrue(investigation.result['citations'])
        self.assertFalse(investigation.result['approval_granted']);self.assertFalse(investigation.result['submission_dispatched'])
        self.assertNotIn(f['evidence']['costing'].body,str(investigation.result))
        self.assertEqual(RFPReview.objects.count(),0);self.assertEqual(CommercialDecision.objects.count(),0)
        self.assertFalse(Publication.objects.exists());self.assertGreater(work.budget_used,0)
        helpers.response_review(f,work)
        factory.run_until_wait(work.pk);work.refresh_from_db()
        self.assertEqual(work.status,'waiting',work.finding);self.assertFalse(Publication.objects.exists())
        helpers.costing_review(f,response)
        factory.run_until_wait(work.pk);work.refresh_from_db()
        document=factory_rfp.document_for(work,f['value'])
        self.assertIsNotNone(document,work.finding);self.assertEqual(work.status,'waiting',work.finding)
        self.assertFalse(ControlledReview.objects.filter(version=document).exists())
        from apps.documents.controlled import review_version
        review_version(f['actor'],f['case'].pk,document.pk,'approve','Actual human exact outward review',rev(f['case']))
        factory.run_until_wait(work.pk);work.refresh_from_db()
        submission=RFPSubmission.objects.get(response=response)
        self.assertEqual(work.status,'waiting',work.finding);self.assertFalse(RFPDisposition.objects.exists())
        publication=Publication.objects.get(version=document)
        self.assertEqual(publication.factory_work_id,work.pk)
        receipts=list(PublicationReceipt.objects.filter(publication=publication).order_by('pk').values_list('pk',flat=True))
        self.assertEqual(submission.receipt_ids,receipts);self.assertEqual(len(receipts),1)
        self.assertFalse(Baseline.objects.exists())
        spent=work.budget_used
        outcome=rfp.outcome(f['actor'],f['case'].pk,submission.pk,'won',timezone.now(),'Client',
            f['evidence']['rfp_outcome'].pk,'Actual synthetic customer decision',rev(f['case']))
        factory.run_until_wait(work.pk);work.refresh_from_db()
        self.assertEqual(work.status,'verified',work.finding)
        disposition=RFPDisposition.objects.get(rfp=response.rfp)
        self.assertEqual(disposition.kind,'route_a');self.assertEqual(disposition.outcome_id,outcome.pk)
        self.assertFalse(disposition.snapshot['baseline_imported']);self.assertFalse(Baseline.objects.exists())
        self.assertTrue(factory_rfp.verify(work)['verified'])
        self.assertEqual(work.actor_id,starter);self.assertGreater(work.budget_used,spent)
        self.assertEqual(work.budget_limit, f['value']['max_tokens'])
        counts=(RFPResponse.objects.count(),RFPReview.objects.count(),CommercialDecision.objects.count(),PublicationReceipt.objects.count())
        factory.run_until_wait(work.pk)
        self.assertEqual(counts,(RFPResponse.objects.count(),RFPReview.objects.count(),CommercialDecision.objects.count(),PublicationReceipt.objects.count()))

    def test_lost_outcome_requires_declared_lessons_before_verified_archive(self):
        f=self.data;payload=deepcopy(f['payload']);payload['lessons']=None;work=helpers.start(f,payload=payload)
        response,document=helpers.reviewed_document(f,work)
        factory.run_until_wait(work.pk);work.refresh_from_db()
        self.assertTrue(RFPSubmission.objects.filter(response=response).exists(),work.finding)
        submission=RFPSubmission.objects.get(response=response)
        rfp.outcome(f['actor'],f['case'].pk,submission.pk,'lost',timezone.now(),'Client',f['evidence']['rfp_outcome'].pk,
            'Actual synthetic loss',rev(f['case']))
        factory.run_until_wait(work.pk);work.refresh_from_db()
        self.assertNotEqual(work.status,'verified');self.assertFalse(RFPDisposition.objects.exists())
        spent=work.budget_used;payload['lessons']=f['evidence']['rfp_lessons'].pk
        factory_rfp.correct(f['actor'],work.pk,work.revision,rev(f['case']),payload,'Record the actual loss lessons')
        factory.run_until_wait(work.pk);work.refresh_from_db()
        disposition=RFPDisposition.objects.get(rfp=response.rfp)
        self.assertEqual(disposition.kind,'loss_archive');self.assertEqual(disposition.lessons_id,payload['lessons'])
        self.assertEqual(work.status,'verified',work.finding);self.assertGreaterEqual(work.budget_used,spent)
        self.assertEqual(RFPResponse.objects.count(),1);self.assertEqual(PublicationReceipt.objects.count(),1)

    def test_outcome_variants_bound_to_verified_submission_and_optional_followup(self):
        f = self.data
        work = helpers.start(f)
        response, _ = helpers.reviewed_document(f, work)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        submission = RFPSubmission.objects.get(response=response)
        self.client.force_login(f['actor'])
        url = f'/api/v1/work/{work.pk}/rfp-outcome'
        read = f'/api/v1/work/{work.pk}/bid-outcomes'
        panel = self.client.get(read).json()
        self.assertEqual([row['id'] for row in panel['submissions']], [submission.pk])
        self.assertIsNone(panel['outcome'])
        self.assertIn('Client', panel['roles'])
        now = timezone.localtime()
        check_on = now.date() + timedelta(days=3)

        def record(verdict, evidence_id=None, *, status=200, **options):
            work.refresh_from_db()
            data = {'expected_revision': work.revision, 'case_revision': rev(f['case']),
                    'submission_id': submission.pk, 'role': 'Client', 'observed_at': now.isoformat(),
                    'note': 'Synthetic customer response check', 'verdict': verdict,
                    'evidence_id': evidence_id, **options}
            result = self.client.post(url, data, content_type='application/json')
            self.assertEqual(result.status_code, status, result.content)
            if status == 200:
                current = self.client.get(read).json()['outcome']
                self.assertEqual((current['result'], current['submission_id']), (verdict, submission.pk))
                self.assertEqual(current['followup_on'], options.get('followup_on'))
                return current

        record('pending', followup_on=check_on.isoformat(), status=422)
        self.assertFalse(submission.outcomes.exists())
        record('unknown', followup_on=check_on.isoformat())
        initial = submission.outcomes.get()
        self.assertIsNone(initial.evidence_id)
        self.assertEqual(initial.followup_on, check_on)
        proof = f['evidence']['rfp_outcome'].pk
        record('pending', proof, followup_on=check_on.isoformat())
        self.assertEqual(submission.outcomes.count(), 2)
        self.assertFalse(RFPDisposition.objects.exists())

        record('won', proof, award_amount='101.25', status=422)
        record('lost', proof, award_amount='101.25', award_currency='NGN', status=422)
        self.assertEqual(submission.outcomes.count(), 2)
        result = record('won', proof, award_amount='101.25', award_currency='NGN')
        self.assertEqual((Decimal(result['award_amount']), result['award_currency']), (Decimal('101.25'), 'NGN'))
        latest = submission.outcomes.latest('pk')
        self.assertEqual((latest.award_amount, latest.award_currency), (Decimal('101.25'), 'NGN'))
        with self.assertRaises(IntegrityError), transaction.atomic():
            submission.outcomes.create(result='lost', observed_at=now, role=latest.role, evidence=latest.evidence,
                                       actor=latest.actor, authority=latest.authority, note='Invalid direct award insert',
                                       award_amount=latest.award_amount, award_currency=latest.award_currency)

    def test_unknown_inputs_get_useful_investigation_then_source_owned_correction(self):
        f=self.data;payload=deepcopy(f['payload']);payload['response_evidence']=None;work=helpers.start(f,payload=payload)
        factory.run_until_wait(work.pk);work.refresh_from_db()
        self.assertTrue(AgentRun.objects.filter(case=f['case'],provider='deterministic-rfp-investigation-v1').exists())
        self.assertEqual(work.status,'waiting',work.finding);self.assertFalse(RFPResponse.objects.exists())
        head=work.source_head_id;spent=work.budget_used;limit=work.budget_limit;revision=work.revision
        factory_rfp.correct(f['actor'],work.pk,revision,rev(f['case']),f['payload'],'Received response wording')
        work.refresh_from_db();self.assertNotEqual(work.source_head_id,head)
        self.assertTrue(Evidence.objects.filter(pk=head).exists());self.assertEqual(work.budget_used,spent)
        self.assertEqual(work.budget_limit,limit)
        with self.assertRaises(ValidationError):
            factory_rfp.correct(f['actor'],work.pk,revision,rev(f['case']),f['payload'],'Stale correction cannot overwrite')
        factory.run_until_wait(work.pk);work.refresh_from_db()
        self.assertIsNotNone(factory_rfp.response_for(work),work.finding)

    def test_return_requires_explicit_source_successor_and_fresh_native_decisions(self):
        f=self.data;work=helpers.start(f);factory.run_until_wait(work.pk);work.refresh_from_db()
        old=factory_rfp.response_for(work)
        self.client.force_login(f['actor'])
        url = f'/api/v1/work/{work.pk}'
        body = {'kind': 'bid', 'subject': 'response', 'role': 'Engineering Lead',
                'evidence_id': f['evidence']['policy_decision'].pk}
        def review_response(target, verdict, note):
            work.refresh_from_db()
            return self.client.post(url + '/reviews', {**body, 'target_id': target, 'verdict': verdict, 'note': note,
                'expected_revision': work.revision, 'case_revision': rev(f['case'])}, content_type='application/json')
        returned = review_response(old.pk, 'return', 'Clarify the quoted requirement coverage')
        self.assertEqual(returned.status_code, 200, returned.content)
        factory.run_until_wait(work.pk);work.refresh_from_db()
        self.assertEqual(RFPResponse.objects.count(),1);self.assertNotEqual(work.status,'verified')
        payload=deepcopy(f['payload']);payload['matrix'][0]['response']='Revised cited coverage after actual review'
        factory_rfp.correct(f['actor'],work.pk,work.revision,rev(f['case']),payload,'Address returned wording')
        spent=FactoryWork.objects.get(pk=work.pk).budget_used
        factory.run_until_wait(work.pk);work.refresh_from_db()
        revised=factory_rfp.response_for(work)
        self.assertIsNotNone(revised,work.finding);self.assertNotEqual(revised.pk,old.pk)
        self.assertEqual(revised.reviews.count(),0);self.assertEqual(revised.commercial.decisions.count(),0)
        self.assertTrue(RFPReview.objects.filter(response=old,verdict='return').exists())
        self.assertGreater(work.budget_used,spent)
        self.assertEqual(self.client.get(url + '/bid-answers').json()['rows'][0]['response'],
                         payload['matrix'][0]['response'])
        approved = review_response(revised.pk, 'approve', 'Review the exact corrected coverage')
        self.assertEqual(approved.status_code, 200, approved.content)
        self.assertTrue(revised.reviews.filter(role='Engineering Lead', verdict='approve').exists())

    def test_uncertain_publication_reconciles_exact_receipts_before_cancellation(self):
        f=self.data;work=helpers.start(f);response,document=helpers.reviewed_document(f,work)
        for _ in range(10):
            publication=Publication.objects.filter(version=document).first()
            if publication:break
            progressed=factory.run_once(work.pk);work.refresh_from_db()
            if not progressed:
                # A worker can time out under load. Only its expired claim permits
                # another observation before an original publication exists.
                self.assertIsNotNone(work.lease_until, f'{work.status}: {work.finding}')
                self.assertLessEqual(work.lease_until, timezone.now(), f'{work.status}: {work.finding}')
        self.assertIsNotNone(publication,work.finding)
        self.assertEqual(publication.job.status,'pending')
        from unittest.mock import Mock
        transport = PublicationTimeoutAfterAccept()
        adapter = Mock(wraps=transport)
        def lookup(original):
            if PublicationReceipt.objects.filter(publication=original).exists():
                raise TimeoutError('Receipt lookup is temporarily unavailable after delivery.')
            return transport.lookup(original)
        adapter.lookup.side_effect = lookup
        factory.run_until_wait(work.pk, adapter=adapter)
        adapter.deliver.assert_called_once()
        publication.job.refresh_from_db();work.refresh_from_db()
        self.assertEqual(publication.job.status,'unknown')
        receipts=list(PublicationReceipt.objects.filter(publication=publication).values_list('pk',flat=True))
        self.assertEqual(len(receipts),1)
        factory.manage(f['actor'],work.pk,work.revision,'cancel')
        work.refresh_from_db()
        factory.reconcile(f['actor'],work.pk,work.revision)
        work.refresh_from_db();publication.job.refresh_from_db()
        self.assertEqual(publication.job.status,'confirmed')
        self.assertEqual(work.status,'followup_needed',work.finding)
        self.assertFalse(RFPDisposition.objects.exists())
        self.assertEqual(list(PublicationReceipt.objects.filter(publication=publication).values_list('pk',flat=True)),receipts)

    def test_idempotency_scope_exact_types_permission_and_sql_output_guards(self):
        f=self.data;work=helpers.start(f)
        self.assertEqual(helpers.start(f).pk,work.pk)
        self.assertEqual(FactoryWork.objects.count(),1)
        changed=deepcopy(f['payload']);changed['matrix'][0]['response']='Different request under the same key'
        with self.assertRaises(ValidationError):helpers.start(f,payload=changed)
        for field in ['response_evidence','public_terms','lessons']:
            invalid=deepcopy(f['payload']);invalid[field]=True
            with self.subTest(field=field),self.assertRaises(ValidationError):helpers.start(f,key='BAD-'+field,payload=invalid)
        other,case=setup_case(username='other-rfp-source')
        foreign=add_evidence(other,case.pk,'requirements','Other workspace source','synthetic:other')
        invalid=deepcopy(f['payload']);invalid['sources']['requirements']=foreign.pk
        with self.assertRaises((ValidationError,PermissionDenied)):helpers.start(f,key='CROSS-CASE',payload=invalid)
        with transaction.atomic(),self.assertRaises(DatabaseError):
            FactoryWork.objects.filter(pk=work.pk).update(status='verified')
        work.refresh_from_db();self.assertNotEqual(work.status,'verified')
        Grant.objects.filter(case=f['case'],user=f['actor'],action='factory.start').update(active=False)
        with self.assertRaises(PermissionDenied):helpers.start(f,key='NO-AUTHORITY')

    def test_primary_response_decision_uses_native_review_and_rejects_stale_csrf_and_revoked_grants(self):
        from django.test import Client
        f=self.data;work=helpers.start(f);factory.run_until_wait(work.pk);work.refresh_from_db()
        response=factory_rfp.response_for(work)
        self.assertIsNotNone(response,work.finding)
        self.client.force_login(f['actor'])
        url=f'/api/v1/work/{work.pk}/reviews'
        payload={'kind':'bid','subject':'response','expected_revision':work.revision,
            'case_revision':rev(f['case']),'target_id':response.pk, 'role':'PMO Lead','verdict':'approve',
            'evidence_id':f['evidence']['policy_decision'].pk,'note':'Actual human review through operator console'}
        csrf=Client(enforce_csrf_checks=True);csrf.force_login(f['actor'])
        self.assertEqual(csrf.post(url,payload,content_type='application/json').status_code,403)
        self.assertFalse(RFPReview.objects.exists())
        accepted=self.client.post(url,payload,content_type='application/json')
        self.assertEqual(accepted.status_code,200,accepted.content)
        review=RFPReview.objects.get(response=response,role='PMO Lead')
        self.assertEqual(review.actor_id,f['actor'].pk);self.assertEqual(review.verdict,'approve')
        self.assertEqual(review.evidence_id,f['evidence']['policy_decision'].pk)
        self.assertEqual(self.client.post(url,payload,content_type='application/json').status_code,409)
        self.assertEqual(RFPReview.objects.count(),1)
        work.refresh_from_db()
        Grant.objects.filter(case=f['case'],user=f['actor'],action='rfp.review').update(active=False)
        denied=dict(payload,expected_revision=work.revision,case_revision=rev(f['case']),role='Engineering Lead')
        self.assertEqual(self.client.post(url,denied,content_type='application/json').status_code,403)
        self.assertEqual(RFPReview.objects.count(),1)


class FactoryRFPConcurrencyTests(TransactionTestCase):
    def test_two_workers_share_the_same_reservation_and_do_not_duplicate_response(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from django.db import close_old_connections,connections
        from apps.agents.factory_catalogue import SyntheticFactoryCoordinator
        f=helpers.configured();work=helpers.start(f);entered=Event();release=Event();backend=[]
        class HeldCoordinator(SyntheticFactoryCoordinator):
            def choose(self,context):
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_backend_pid()');backend.append(cursor.fetchone()[0])
                entered.set()
                if not release.wait(20):raise AssertionError('Second worker did not finish while original claim was held')
                return super().choose(context)
        def advance():
            close_old_connections()
            try:return factory.run_once(work.pk,provider=HeldCoordinator())
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=1) as pool:
            first=pool.submit(advance)
            try:
                self.assertTrue(entered.wait(20),'Original worker never reached its persisted planning reservation')
                self.assertFalse(factory.run_once(work.pk))
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_backend_pid()');self.assertNotEqual(cursor.fetchone()[0],backend[0])
            finally:release.set()
            self.assertTrue(first.result(timeout=20))
        factory.run_until_wait(work.pk);work.refresh_from_db()
        self.assertEqual(RFPResponse.objects.count(),1)
        self.assertIsNotNone(factory_rfp.response_for(work),work.finding)
        self.assertFalse(PublicationReceipt.objects.exists())
