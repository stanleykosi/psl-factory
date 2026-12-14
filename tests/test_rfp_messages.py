import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.db import close_old_connections, connection
from django.utils import timezone

from adapters.rfp_followup import SyntheticBidMailbox, expected
from apps.core.client_contacts import save as save_contact
from apps.core.services import add_evidence
from apps.pmo import rfp, rfp_followup, rfp_messages
from apps.pmo.models import RFPFollowupAttempt, RFPFollowupDispatch, RFPFollowupMailbox, RFPFollowupReceipt
from apps.identity.models import Grant
from apps.policy.change_drafts import draft_standard_policy
from apps.policy.services import reference_values, resolve, transition
from apps.workflows import factory
from tests import factory_rfp_helpers as helpers
from tests.helpers import rev


def configured(data,mode='synthetic_mailbox'):
    actor,case=data['actor'],data['case']
    contact=save_contact(actor,case,'project',{'revision':rev(case),'customer':'','client_name':'Sample procurement',
        'name':'Synthetic bid recipient','email':'procurement@example.invalid','role':'Procurement',
        'evidence':data['evidence']['policy_decision']})
    cfg=resolve('D11.adapter_configuration_refs',case).configuration
    value={'kind':'rfp_followup','key':'customer_followup','mode':mode,'contact_id':contact.pk,'sender_roles':['PM']}
    routes=[row for row in reference_values(cfg) if row.get('kind')!='rfp_followup']
    policy=draft_standard_policy(actor,case.pk,'D11.adapter_configuration_refs',routes+[value],
                                data['evidence']['policy_decision'].pk,timezone.now())
    transition(actor,policy.pk,'validated');transition(actor,policy.pk,'active')
    return contact


class BidMessageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data=helpers.configured()
        configured(cls.data)
        f=cls.data
        cls.work=helpers.start(f)
        response,_=helpers.reviewed_document(f,cls.work)
        factory.run_until_wait(cls.work.pk)
        cls.submission=response.submissions.get()
        cls.outcome=rfp.outcome(f['actor'],f['case'].pk,cls.submission.pk,'unknown',timezone.now(),
            'Client',None,'Sample no-reply check',rev(f['case']))

    def release(self):
        f=self.data
        run=rfp_followup.draft(f['actor'],f['case'].pk,self.outcome.pk,rev(f['case']))
        review=rfp_followup.review(f['actor'],f['case'].pk,self.outcome.pk,run.pk,'Sample reviewed customer message',0,rev(f['case']))
        return rfp_messages.reserve(f['actor'],f['case'].pk,self.outcome.pk,review.pk,'customer_followup',rev(f['case']))

    def test_fresh_outcome_offers_a_draft_before_any_review_exists(self):
        self.client.force_login(self.data['actor'])
        page = self.client.get(f'/api/v1/work/{self.work.pk}/bid-outcomes/{self.outcome.pk}/followup').json()
        self.assertIsNone(page['draft_id'])
        self.assertIsNone(page['review_id'])
        self.assertFalse(page['history'])

    def test_api_bid_followup_review_release_and_verified_receipt(self):
        actor, case = self.data['actor'], self.data['case']
        self.client.force_login(actor)
        url = f'/api/v1/work/{self.work.pk}/bid-outcomes/{self.outcome.pk}/followup'
        self.assertIsNone(self.client.get(url).json()['draft_id'])

        def submit(action, **fields):
            response = self.client.post(url, {'action': action, 'case_revision': rev(case), **fields},
                                        content_type='application/json')
            self.assertEqual(response.status_code, 200, response.content)
            return response.json()['record_id']

        draft_id = submit('draft')
        verified_text = 'Reviewed synthetic bid follow-up'
        review_id = submit('review', draft_id=draft_id, prior_review_id=None, message=verified_text)
        updated = self.client.get(url).json()
        self.assertEqual(updated['message'], verified_text)
        dispatch_id = submit('send', review_id=review_id, route=updated['routes'][0]['key'])
        self.assertTrue(rfp_messages.run_once(dispatch_id))
        self.assertFalse(rfp_messages.run_once(dispatch_id))
        retrieved = self.client.get(url).json()['history'][0]
        self.assertTrue(retrieved['delivered'])
        self.assertEqual(retrieved['id'], dispatch_id)
        self.assertEqual(RFPFollowupMailbox.objects.get(dispatch_id=dispatch_id).payload['body'], verified_text)

    def test_bounded_worker_scan_wraps_and_omits_verified_originals(self):
        dispatch=self.release()
        self.assertEqual(rfp_messages.next_batch(limit=1),[dispatch.pk])
        self.assertEqual(rfp_messages.next_batch(limit=1),[dispatch.pk])
        rfp_messages.run_once(dispatch.pk)
        self.assertEqual(rfp_messages.next_batch(limit=1),[])
        with self.assertRaises(ValueError):rfp_messages.next_batch(limit=0)

    def test_reviewed_message_delivers_once_and_preserves_its_exact_receipt(self):
        dispatch=self.release()
        self.assertFalse(rfp_messages.run_once(dispatch.pk,lookup_only=True))
        self.assertFalse(RFPFollowupAttempt.objects.exists())
        self.assertTrue(rfp_messages.run_once(dispatch.pk))
        self.assertFalse(rfp_messages.run_once(dispatch.pk))
        dispatch.refresh_from_db()
        self.assertEqual(dispatch.mailbox.payload['body'],'Sample reviewed customer message')
        self.assertTrue(dispatch.receipt.delivered)
        self.assertEqual(RFPFollowupMailbox.objects.count(),1)
        self.client.force_login(self.data['actor'])
        receipt, = self.client.get(f'/api/v1/work/{self.work.pk}/bid-outcomes/{self.outcome.pk}/followup').json()['history']
        self.assertTrue(receipt['delivered'])
        self.assertEqual(receipt['receipt_reference'], dispatch.receipt.reference)

    def test_uncertain_lookup_never_delivers_again_and_late_original_receipt_recovers(self):
        dispatch=self.release()

        class BeforeAcceptance(SyntheticBidMailbox):
            def deliver(self,row):
                raise TimeoutError('Sample interrupted response')

        self.assertTrue(rfp_messages.run_once(dispatch.pk,BeforeAcceptance()))
        self.assertTrue(rfp_messages.run_once(dispatch.pk))
        self.assertEqual(RFPFollowupMailbox.objects.count(),0)
        self.assertEqual(RFPFollowupReceipt.objects.count(),0)
        SyntheticBidMailbox().deliver(dispatch)
        self.assertTrue(rfp_messages.run_once(dispatch.pk))
        self.assertEqual(RFPFollowupReceipt.objects.count(),1)

    def test_manual_receipt_checks_exact_message(self):
        f=self.data
        configured(f,'manual_evidence')
        dispatch=self.release()
        source=add_evidence(f['actor'],f['case'].pk,'rfp_followup_receipt',json.dumps(expected(dispatch,'MAIL-1',True)),
                            'synthetic:manual-message-receipt')
        receipt=rfp_messages.confirm(f['actor'],f['case'].pk,dispatch.pk,source.pk,'MAIL-1',True,rev(f['case']))
        self.assertTrue(receipt.delivered)
        with self.assertRaisesMessage(ValidationError,'must match the original'):
            rfp_messages.confirm(f['actor'],f['case'].pk,dispatch.pk,source.pk,'OTHER',True,rev(f['case']))

    def test_changed_contact_and_revoked_sender_hold_before_first_effect(self):
        dispatch=self.release()
        f=self.data
        self.client.force_login(f['actor'])
        url = f'/api/v1/work/{self.work.pk}/bid-outcomes/{self.outcome.pk}/followup'
        queued = self.client.get(url)
        self.assertEqual(queued.json()['history'][0]['id'], dispatch.pk)
        self.assertIsNone(queued.json()['history'][0]['delivered'])
        self.assertIsNone(rfp_messages.pre_attempt_hold(f['actor'], f['case'], dispatch.pk))
        self.assertFalse(RFPFollowupAttempt.objects.filter(dispatch=dispatch).exists())
        save_contact(f['actor'],f['case'],'project',{'revision':rev(f['case']),'customer':'',
            'client_name':'Sample procurement','name':'Replacement recipient','email':'replacement@example.invalid',
            'role':'Procurement','evidence':f['evidence']['policy_decision']})
        self.assertIn('Delivery held before its first attempt', rfp_messages.pre_attempt_hold(f['actor'], f['case'], dispatch.pk))
        self.assertFalse(rfp_messages.run_once(dispatch.pk))
        self.assertFalse(RFPFollowupAttempt.objects.exists())
        Grant.objects.filter(case=f['case'],user=f['actor'],action='rfp.submit').update(active=False)
        self.assertIn('current sender’s bid access', rfp_messages.pre_attempt_hold(f['actor'], f['case'], dispatch.pk))
        self.assertFalse(rfp_messages.run_once(dispatch.pk))
        self.assertFalse(RFPFollowupMailbox.objects.exists())
        self.assertFalse(RFPFollowupReceipt.objects.exists())

    def test_changed_route_is_visible_to_the_original_sender_only(self):
        dispatch = self.release()
        f = self.data
        configured(f, 'manual_evidence')
        url = f'/api/v1/work/{self.work.pk}/bid-outcomes/{self.outcome.pk}/followup'
        self.client.force_login(f['actor'])
        self.assertIn('Delivery held before its first attempt', rfp_messages.pre_attempt_hold(f['actor'], f['case'], dispatch.pk))
        self.assertEqual(self.client.get(url).json()['history'][0]['id'], dispatch.pk)
        peer = get_user_model().objects.create_user(username='sample-bid-followup-read-only-peer')
        Grant.objects.bulk_create([Grant(user=peer, case=f['case'], action=action)
                                   for action in ('case.read', 'factory.read', 'rfp.read')])
        with patch('apps.pmo.rfp_messages.check_current') as preflight:
            self.assertIsNone(rfp_messages.pre_attempt_hold(peer, f['case'], dispatch.pk))
            self.client.force_login(peer)
            page = self.client.get(url)
            self.assertEqual(page.status_code, 403)
            self.assertNotContains(page, 'Sample reviewed customer message', status_code=403)
            preflight.assert_not_called()
        self.assertFalse(RFPFollowupAttempt.objects.filter(dispatch=dispatch).exists())

    def test_decision_and_recovery_readbacks_skip_private_followup_history(self):
        dispatch = self.release()
        self.client.force_login(self.data['actor'])
        table = RFPFollowupDispatch._meta.db_table
        for route in ('bid-review', 'bid-outcomes'):
            with self.subTest(route=route):
                with CaptureQueriesContext(connection) as queries:
                    page = self.client.get(f'/api/v1/work/{self.work.pk}/{route}')
                self.assertNotContains(page, 'Sample reviewed customer message')
                self.assertFalse(any(table in query['sql'] for query in queries.captured_queries))
        self.assertFalse(RFPFollowupAttempt.objects.filter(dispatch=dispatch).exists())
    def test_newer_wording_cannot_release_while_the_original_reservation_is_held(self):
        dispatch = self.release()
        f = self.data
        newer = rfp_followup.review(f['actor'], f['case'].pk, self.outcome.pk, dispatch.review.data['run'],
            'Sample replacement wording requires a separate release.', dispatch.review_id, rev(f['case']))
        self.client.force_login(f['actor'])
        url = f'/api/v1/work/{self.work.pk}/bid-outcomes/{self.outcome.pk}/followup'
        page = self.client.get(url)
        self.assertEqual(page.json()['review_id'], newer.pk)
        self.assertEqual(page.json()['history'][0]['review_id'], dispatch.review_id)
        blocked = self.client.post(url, {'action': 'send', 'review_id': newer.pk, 'route': 'customer_followup',
                                   'case_revision': rev(f['case'])}, content_type='application/json')
        self.assertEqual(blocked.status_code, 422, blocked.content)
        preserved = RFPFollowupDispatch.objects.get(outcome=self.outcome)
        self.assertEqual(preserved.review_id, dispatch.review_id)
        self.assertEqual(preserved.payload['body'], 'Sample reviewed customer message')
        self.assertFalse(RFPFollowupAttempt.objects.filter(dispatch=dispatch).exists())

    def test_attempted_original_keeps_lookup_even_when_the_route_changes(self):
        class BeforeAcceptance(SyntheticBidMailbox):
            def deliver(self, dispatch):
                raise TimeoutError('Sample interrupted response')

        dispatch = self.release()
        self.assertTrue(rfp_messages.run_once(dispatch.pk, BeforeAcceptance()))
        configured(self.data, 'manual_evidence')
        self.client.force_login(self.data['actor'])
        url = f'/api/v1/work/{self.work.pk}/bid-outcomes/{self.outcome.pk}/followup'
        with patch('apps.pmo.rfp_messages.check_current') as preflight:
            page = self.client.get(url)
            self.assertIsNone(page.json()['history'][0]['delivered'])
            self.assertIsNone(rfp_messages.pre_attempt_hold(self.data['actor'], self.data['case'], dispatch.pk))
            preflight.assert_not_called()
        self.assertEqual(RFPFollowupAttempt.objects.filter(dispatch=dispatch).count(), 1)
        self.assertFalse(RFPFollowupMailbox.objects.filter(dispatch=dispatch).exists())
        self.assertFalse(RFPFollowupReceipt.objects.filter(dispatch=dispatch).exists())


class BidMessageConcurrencyTests(TransactionTestCase):
    def test_competing_workers_preserve_one_original_attempt_and_message(self):
        self.assertEqual(connection.vendor,'postgresql')
        data=helpers.configured()
        configured(data)
        work=helpers.start(data)
        response,_=helpers.reviewed_document(data,work)
        factory.run_until_wait(work.pk)
        result=rfp.outcome(data['actor'],data['case'].pk,response.submissions.get().pk,'unknown',
            timezone.now(),'Client',None,'Sample no-reply check',rev(data['case']))
        run=rfp_followup.draft(data['actor'],data['case'].pk,result.pk,rev(data['case']))
        review=rfp_followup.review(data['actor'],data['case'].pk,result.pk,run.pk,
            'One reviewed message',0,rev(data['case']))
        dispatch=rfp_messages.reserve(data['actor'],data['case'].pk,result.pk,review.pk,
            'customer_followup',rev(data['case']))
        barrier=Barrier(2)
        deliveries=[]

        class CountedMailbox(SyntheticBidMailbox):
            def deliver(self,row):
                deliveries.append(row.pk)
                return super().deliver(row)

        def compete():
            close_old_connections()
            try:
                barrier.wait(timeout=20)
                return rfp_messages.run_once(dispatch.pk,CountedMailbox())
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as workers:
            list(workers.map(lambda _:compete(),range(2)))
        self.assertEqual(deliveries,[dispatch.pk])
        self.assertEqual(RFPFollowupAttempt.objects.filter(dispatch=dispatch).count(),1)
        self.assertEqual(RFPFollowupMailbox.objects.filter(dispatch=dispatch).count(),1)
        self.assertEqual(RFPFollowupReceipt.objects.filter(dispatch=dispatch).count(),1)
