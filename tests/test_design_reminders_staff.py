from datetime import timedelta
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from io import BytesIO
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.utils import timezone
from pypdf import PdfWriter

from apps.agents.models import CaseUpload
from apps.core.client_contacts import save as save_contact
from apps.core.models import Case
from apps.core.services import add_evidence
from apps.finance import reminders
from apps.finance.models import PaymentReminderDispatch, PaymentReminderMailboxMessage, PaymentReminderReceipt
from apps.identity import intake, staff
from apps.identity.models import Grant
from apps.pmo.meetings import create_action
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.reminder_validators import COMPONENT
from apps.policy.role_assignments import draft as draft_roles
from apps.policy.services import transition
from tests import settlement_helpers as settlement
from tests.helpers import rev
from tests.obligation_helpers import issue_identified


def activate(actor, cfg):
    transition(actor, cfg.pk, 'validated')
    transition(actor, cfg.pk, 'active')


class PaymentReminderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor, cls.case, coverage, preparation, proofs = settlement.fixture()
        invoice = settlement.draft(cls.actor, cls.case, preparation)
        cls.issue = issue_identified(cls.actor, cls.case, invoice, proofs)
        cls.policy = add_evidence(cls.actor, cls.case.pk, 'policy_decision', 'Synthetic reminder controls', 'synthetic:test')
        cls.contact = save_contact(cls.actor, cls.case, 'billing', {'revision':rev(cls.case), 'evidence':cls.policy,
            'customer':coverage.customer, 'client_name':'Synthetic client', 'name':'Accounts',
            'email':'billing@example.invalid', 'role':'Billing'})

    def activate_delivery(self, mode, **options):
        values = {'contact_revision_ids':[self.contact.pk], 'sender_ids':[self.actor.pk],
                  'receipt_recorder_ids':[self.actor.pk], 'mode':mode, 'days_after_due':0, 'minimum_days_between':1,
                  **options}
        config = draft_operator_policy(self.actor, self.case.pk, COMPONENT, values, self.policy.pk,
                                      timezone.now() - timedelta(seconds=1))
        activate(self.actor, config)
        return config

    def test_api_schedules_checked_attachment_and_reads_verified_mailbox_receipt(self):
        actor, case, issue = self.actor, self.case, self.issue
        self.client.force_login(actor)
        setup = f'/api/v1/setup/{case.pk}/payment-reminder-rules'
        policy_url = f'/api/v1/setup/{case.pk}/policy-configurations'
        settings = self.client.get(setup)
        self.assertEqual(settings.status_code, 200, settings.content)
        self.assertIsNone(settings.json()['settings'])
        self.assertIn(actor.pk, {row['id'] for row in settings.json()['senders']})
        proposed = {'revision': settings.json()['revision'], 'latest_id': settings.json()['latest_id'],
                    'evidence_id': self.policy.pk, 'settings': {
                        'contact_revision_ids': [self.contact.pk], 'sender_ids': [actor.pk],
                        'receipt_recorder_ids': [actor.pk], 'mode': 'synthetic_mailbox',
                        'days_after_due': 0, 'minimum_days_between': 1, 'attachment_required': True, 'schedule_days_ahead': 2}}
        response = self.client.post(setup, proposed, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        state = response.json()
        self.assertEqual(state['state'], 'draft')
        duplicate = self.client.post(setup, {**proposed, 'revision': rev(case)}, content_type='application/json')
        self.assertEqual(duplicate.status_code, 409, duplicate.content)
        for transition_name in ('validated', 'active'):
            reviewed = self.client.post(f"{policy_url}/{state['id']}/review", {
                'case_revision': rev(case), 'state_id': state['state_id'], 'transition': transition_name},
                content_type='application/json')
            self.assertEqual(reviewed.status_code, 200, reviewed.content)
            state = reviewed.json()
        url = f'/api/v1/projects/{case.pk}/invoices/{issue.pk}/reminder'
        options = self.client.get(url).json()
        self.assertEqual(options['recipient']['email'], 'billing@example.invalid')
        self.assertEqual(options['timing'], {'minimum_days_between': 1,
            'earliest_date': issue.invoice.due_date.isoformat(), 'awaiting_receipt': False})
        writer, file = PdfWriter(), BytesIO()
        writer.add_blank_page(width=240, height=150)
        writer.write(file)
        pdf = file.getvalue()
        upload = CaseUpload.objects.create(case=case, actor=actor, key='api-invoice-pdf', name='Synthetic invoice.pdf',
                                           sha256=sha256(pdf).hexdigest(), size=len(pdf))
        body = {'subject': 'Sample scheduled reminder', 'message': 'Reviewed exact synthetic invoice.',
                'attachment_id': upload.pk, 'revision': options['revision']}

        def post(path, data):
            return self.client.post(path, data, content_type='application/json')

        self.assertEqual(post(url, body).status_code, 422)
        with patch('adapters.case_uploads.read', return_value=pdf):
            saved = post(url, {**body, 'attachment_checked': True})
            self.assertEqual(saved.status_code, 201, saved.content)
            draft = saved.json()
            planned = (timezone.now() + timedelta(minutes=5)).replace(microsecond=0)
            release = post(url + '/actions', {'action': 'send', 'draft_id': draft['id'], 'revision': rev(case),
                                               'scheduled_for': planned.isoformat()})
            self.assertEqual(release.status_code, 200, release.content)
            dispatch = release.json()['dispatch']
            self.assertIsNone(dispatch['receipt'])
            self.assertIsNone(reminders.run_mailbox(dispatch['id']))
            with patch('apps.finance.reminders.timezone.now', return_value=planned + timedelta(seconds=1)):
                reminders.deliver_to_mailbox(dispatch['id'])
            check = {'action': 'check_mailbox', 'dispatch_id': dispatch['id']}
            verified = post(url + '/actions', check).json()['receipt']
            self.assertTrue(verified['delivered'])
            self.assertEqual(post(url + '/actions', check).json()['receipt'], verified)
            history = self.client.get(url).json()['history'][0]
            self.assertEqual(history['dispatch']['receipt'], verified)
            message = self.client.get(history['mailbox_download_url'])
            parsed = BytesParser(policy=policy.default).parsebytes(b''.join(message.streaming_content))
            self.assertEqual(next(parsed.iter_attachments()).get_payload(decode=True), pdf)
        self.assertEqual(PaymentReminderReceipt.objects.count(), 1)
        Grant.objects.filter(case=case, user=actor, action='finance.reminder.read').update(active=False)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_edited_exact_reminder_reaches_synthetic_inbox_once(self):
        self.client.force_login(self.actor)
        url = f'/api/v1/projects/{self.case.pk}/invoices/{self.issue.pk}/reminder'
        self.assertContains(self.client.get(url), 'billing@example.invalid')
        post = {'subject':'Finance follow-up', 'message':'A human-edited message.', 'revision':rev(self.case)}
        self.assertContains(self.client.post(url, post, content_type='application/json'), 'A human-edited message.', status_code=201)
        first = self.issue.reminder_drafts.get()
        send = {'action':'send', 'draft_id':first.pk, 'revision':rev(self.case)}
        self.assertEqual(self.client.post(url + '/actions', send, content_type='application/json').status_code, 422)
        self.assertEqual(PaymentReminderDispatch.objects.count(), 0)
        self.activate_delivery('synthetic_inbox')
        post.update(message='Revised message with source figures.', revision=rev(self.case))
        self.assertEqual(self.client.post(url, post, content_type='application/json').status_code, 201)
        stale = self.client.post(url + '/actions', {**send, 'revision':rev(self.case)}, content_type='application/json')
        self.assertEqual(stale.status_code, 422, stale.content)
        current = self.issue.reminder_drafts.order_by('-pk').first()
        send.update(draft_id=current.pk, revision=rev(self.case))
        sent = self.client.post(url + '/actions', send, content_type='application/json')
        self.assertEqual(sent.status_code, 200, sent.content)
        self.assertIsNone(sent.json()['dispatch']['receipt'])
        operation = PaymentReminderDispatch.objects.get()
        a = reminders.simulate(operation.pk)
        b = reminders.simulate(operation.pk)
        self.assertEqual(a.pk, b.pk)
        self.assertEqual(a.sha256, current.sha256)
        self.assertEqual(PaymentReminderReceipt.objects.count(), 1)
        self.assertTrue(self.client.get(url).json()['history'][0]['dispatch']['receipt']['delivered'])

    def test_manual_evidence_must_match_original_and_blocks_unresolved_resend(self):
        self.activate_delivery('manual_evidence')
        a,c,i = self.actor,self.case,self.issue
        draft = reminders.draft(a,c.pk,i.pk,'Payment follow-up','Reviewed wording.',rev(c))
        dispatch = reminders.dispatch(a,c.pk,i.pk,draft.pk,rev(c))
        next_ = reminders.draft(a,c.pk,i.pk,'Second follow-up','Potential second reminder.',rev(c))
        with self.assertRaises(ValidationError):
            reminders.dispatch(a,c.pk,i.pk,next_.pk,rev(c))
        body = {'operation':str(dispatch.operation_key),'draft_sha256':draft.sha256,
                'recipient':'billing@example.invalid','reference':'synthetic-channel-record','delivered':True}
        wrong = add_evidence(a,c.pk,'payment_reminder_receipt',json.dumps({**body,'recipient':'wrong@example.invalid'}),'synthetic:test')
        with self.assertRaises(ValidationError):
            reminders.confirm(a,c.pk,i.pk,dispatch.pk,body['reference'],True,wrong.pk,rev(c))
        valid = add_evidence(a,c.pk,'payment_reminder_receipt',json.dumps(body),'synthetic:test')
        receipt = reminders.confirm(a,c.pk,i.pk,dispatch.pk,body['reference'],True,valid.pk,rev(c))
        self.assertEqual(receipt.sha256, draft.sha256)

    def test_schedule_preserves_exact_pdf_and_recovers_one_committed_message(self):
        a, c, issue = self.actor, self.case, self.issue
        config = self.activate_delivery('synthetic_mailbox', attachment_required=True, schedule_days_ahead=2)
        writer, file = PdfWriter(), BytesIO()
        writer.add_blank_page(width=240, height=150)
        writer.write(file)
        pdf = file.getvalue()
        upload = CaseUpload.objects.create(case=c,actor=a,key='synthetic-invoice-pdf',name='test-invoice.pdf',
                                           sha256=sha256(pdf).hexdigest(),size=len(pdf))
        url = f'/api/v1/projects/{c.pk}/invoices/{issue.pk}/reminder'
        self.client.force_login(a)
        values = {'revision':rev(c),'message':'Synthetic payment reminder.','subject':'Scheduled reminder',
                  'attachment_id':upload.pk}
        self.assertEqual(self.client.post(url,values,content_type='application/json').status_code,422)
        with patch('adapters.case_uploads.read',return_value=pdf):
            saved = self.client.post(url,{**values,'attachment_checked':True},content_type='application/json')
            self.assertEqual(saved.status_code,201,saved.content)
            item = issue.reminder_drafts.get()
            planned = (timezone.now()+timedelta(minutes=5)).replace(microsecond=0)
            result = self.client.post(url + '/actions', {'action':'send','revision':rev(c),'draft_id':item.pk,
                                      'scheduled_for':planned.isoformat()},content_type='application/json')
            self.assertEqual(result.status_code,200,result.content)
            self.assertIsNotNone(result.json()['dispatch']['scheduled_for'])
            dispatched = PaymentReminderDispatch.objects.get()
            self.assertEqual(dispatched.scheduled_for,planned)
            self.assertIsNone(reminders.run_mailbox(dispatched.pk))
            with patch('apps.finance.reminders.timezone.now', return_value=planned+timedelta(seconds=5)):
                reminders.deliver_to_mailbox(dispatched.pk)
            self.assertEqual(PaymentReminderReceipt.objects.count(),0)
        # Simulate losing the worker after mailbox commit and before any business receipt.
        transition(a,config.pk,'revoked')
        receipt = reminders.run_mailbox(dispatched.pk)
        self.assertEqual(reminders.run_mailbox(dispatched.pk).pk,receipt.pk)
        self.assertTrue(receipt.delivered)
        [message] = PaymentReminderMailboxMessage.objects.all()
        parsed = BytesParser(policy=policy.default).parsebytes(bytes(message.message))
        self.assertEqual(str(parsed['To']), 'billing@example.invalid')
        self.assertEqual(next(parsed.iter_attachments()).get_payload(decode=True),pdf)
        route = self.client.get(url).json()['history'][0]['mailbox_download_url']
        response = self.client.get(route)
        self.assertEqual(b''.join(response.streaming_content),bytes(message.message))
        self.assertIn('no-store',response['Cache-Control'])
        Grant.objects.filter(case=c,user=a,action='finance.reminder.read').update(active=False)
        self.assertEqual(self.client.get(route).status_code,403)

    def test_cancelled_schedule_and_changed_recipient_leave_mailbox_empty(self):
        a, c, issue = self.actor, self.case, self.issue
        self.activate_delivery('synthetic_mailbox',schedule_days_ahead=2)
        planned = timezone.now()+timedelta(minutes=5)
        first = reminders.draft(a,c.pk,issue.pk,'First reminder','Work with approved figures.',rev(c))
        reservation = reminders.dispatch(a,c.pk,issue.pk,first.pk,rev(c),scheduled_for=planned)
        reminders.cancel_schedule(a,c.pk,issue.pk,reservation.pk,rev(c))
        second = reminders.draft(a,c.pk,issue.pk,'Second reminder','Use the checked billing contact.',rev(c))
        second_reservation = reminders.dispatch(a,c.pk,issue.pk,second.pk,rev(c),scheduled_for=planned)
        save_contact(a,c,'billing',{'revision':rev(c),'evidence':self.policy,'customer':self.contact.customer,
                     'client_name':'Synthetic client','name':'Revised contact','email':'revised@example.invalid','role':'Billing'})
        with patch('apps.finance.reminders.timezone.now',return_value=planned+timedelta(seconds=5)):
            self.assertFalse(reminders.run_mailbox(reservation.pk).delivered)
            self.assertFalse(reminders.run_mailbox(second_reservation.pk).delivered)
        self.assertEqual(PaymentReminderMailboxMessage.objects.count(),0)


class StaffLifecycleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.root = users.objects.create_superuser('staff-technical')
        cls.operator = users.objects.create_user('staff-delegate')
        cls.successor = users.objects.create_user('staff-successor')
        actions = ['case.read','evidence.add','policy.read','policy.configure','policy.activate','action.manage','action.own']
        cls.scope = {'format':'psl.tenant-access/v3','create_cases':True,'manage_access':True,'kinds':['project'],
                     'allowed_actions':actions,'initial_actions':actions,'classification':'synthetic',
                     'staff_lifecycle':{'invite_minutes':30,'allow_invite':True,'allow_deactivation':True,
                                        'allow_roster':True,'allow_profile_edit':True}}
        intake.provision(cls.root,cls.operator,'staff-test',cls.scope,timezone.now()+timedelta(hours=2),True,'Synthetic delegated staff access')
        cls.case = intake.create_case(cls.operator,'staff-test','psl-staff','Staff lifecycle test','project')
        for action in ['case.read','action.own']:
            intake.change_access(cls.operator, cls.case.pk, cls.successor.pk, action, True, 'Exact synthetic successor grant')

    def test_historical_account_deactivation_reassigns_action(self):
        c,a = self.case,self.operator
        self.client.force_login(a)
        _,token = staff.invite(a,c.pk,'synthetic-join','Synthetic Staff','join@example.invalid',
                             ['case.read','action.own'],rev(c))
        password = 'Synthetic staff acceptance 8537'
        visitor = Client()
        user = staff.accept(token,password)
        self.assertTrue(visitor.login(username=user.username,password=password))

        proof = add_evidence(a,c.pk,'policy_decision','Synthetic role examples','synthetic:test')
        activate(a,draft_roles(a,c.pk,[{'role':'PMO Lead','user_id':u.pk} for u in [user,self.successor]],
                               proof.pk,timezone.now()-timedelta(seconds=1)))
        due = timezone.now()+timedelta(days=3)
        item = create_action(a,c.pk,'staff-action','Verify synthetic milestone',user.pk,due,proof.pk,'Synthetic action',rev(c))
        departure = f'/api/v1/setup/{c.pk}/people/{user.pk}/departure'
        self.assertContains(self.client.get(departure),'Verify synthetic milestone')
        result = self.client.post(departure,{'revision':rev(c),'reason':'Synthetic handover complete','evidence_id':proof.pk,
            'actions':[{'action_id':item.pk,'successor_id':self.successor.pk}]},content_type='application/json')
        self.assertEqual(result.status_code,200,result.content)
        self.assertEqual(result.json()['person_id'],user.pk)
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        item.refresh_from_db()
        self.assertEqual((item.current.owner_id,item.current.due_at),(self.successor.pk,due))
        self.assertEqual(item.states.get(number=1).owner_id,user.pk)
        self.assertEqual(visitor.get('/api/v1/me').status_code,401)

    def test_secure_invitation_form_keeps_same_origin_csrf_protection(self):
        case = self.case
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.operator)
        path = f'/api/v1/setup/{case.pk}/invitations'
        token = browser.get('/api/v1/session', secure=True).json()['csrf_token']
        page = browser.get(path, secure=True).json()
        values = {'name':'HTTPS staff','username':'https-staff','email':'https-staff@example.invalid',
                  'role':'ceo','mode':'standalone','revision':page['revision'],'authority_id':page['authority_id'],
                  'membership_id':None,'team_id':None,'preceding_id':None}
        headers = {'X-CSRFToken':token}
        denied = browser.post(path, values, secure=True, content_type='application/json',
                              headers={**headers,'Origin':'https://other.example'})
        self.assertEqual(denied.status_code,403)
        saved = browser.post(path, values, secure=True, content_type='application/json',
                             headers={**headers,'Referer':'https://testserver'+path})
        self.assertEqual(saved.status_code,201,saved.content)
        self.assertTrue(saved.json()['join_url'].startswith('/staff/join#'))
