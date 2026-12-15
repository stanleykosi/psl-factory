"""The invoice line's work page as three stations, Prepare, Send and Paid (F01 · Invoicing boards, 14 Dec 2026), over the API.

On real services and PostgreSQL, from PSL's invoice rules put in force by `apply_psl_invoice_rules` (the fixtures of
test_psl_invoice_rules): PMO completes the billing milestone → a Finance member starts the invoice and Chidi drafts it (Prepare,
drafting) → the Finance Lead approves it on the page and the factory issues it (Send) → sending by email is refused until it is set
up, then sent (Django's in-memory mail backend stands in for the provider) and sent again by hand as a copy → part payment, refused
overpayment and duplicate → paid (all three done). A second invoice goes overdue (who was alerted), is corrected (void and replace
through Prepare again), and a stopped draft reads as held with its reason. Each command is refused, in words, to a person without
the permission.
"""
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from apps.finance import invoice_state
from apps.finance.invoice_numbers import of_invoice
from apps.finance.models import Handoff, InvoiceIssue
from apps.pmo.services import complete_milestone
from apps.workflows import factory
from apps.workflows.services import run_once
from tests import test_invoicing_flow, test_psl_invoice_rules as rules
from tests.billing_helpers import evidence
from tests.helpers import rev
from tests.test_invoicing_flow import SignedSow

EMAIL = rules.EMAIL
JSON = 'application/json'


class InvoiceStationTests(SignedSow, TransactionTestCase):
    adopt = test_invoicing_flow.InvoicingFlowTests.adopt
    ready = rules.PslInvoiceRulesTests.ready
    one_finance_lead = rules.PslInvoiceRulesTests.one_finance_lead
    organisation = rules.PslInvoiceRulesTests.organisation
    person = rules.PslInvoiceRulesTests.person
    command = rules.PslInvoiceRulesTests.command

    def setUp(self):
        today = timezone.localdate()
        self.f, self.coverage = self.ready(today + timedelta(days=7 - today.weekday()))
        self.lead, self.case = self.f['actor'], self.f['case']
        self.organisation(self.case.tenant)
        self.command()
        self.member = self.person(self.f, 'finance-member', rules.MEMBER_ACTIONS)
        self.year = today.year

    # --- helpers ---------------------------------------------------------------------------------------------------------------

    def start(self, handoff, reference):
        work = factory.start(self.member, self.case.pk, reference, self.coverage.pk, handoff.pk if handoff else None, reference,
                             rev(self.case))
        return work

    def read(self, user, work, status=200):
        self.client.force_login(user)
        response = self.client.get(f'/api/v1/work/{work.pk}/invoice-stations')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def post(self, user, work, path, body, status):
        self.client.force_login(user)
        response = self.client.post(f'/api/v1/work/{work.pk}/invoice-stations/{path}', body, content_type=JSON)
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def pay(self, user, work, amount, reference, status, proof=None):
        self.client.force_login(user)
        body = {'amount': amount, 'received_on': timezone.localdate().isoformat(), 'how': 'Bank transfer', 'bank_reference': reference}
        if proof:
            body['proof'] = proof
        response = self.client.post(f'/api/v1/work/{work.pk}/invoice-stations/payments', body)
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def approve(self, work, status=200, user=None):
        work.refresh_from_db()
        return self.post(user or self.lead, work, 'approve', {'expected_revision': work.revision, 'case_revision': rev(self.case)}, status)

    def tracking(self, user, work):
        self.client.force_login(user)
        return self.client.get(f'/api/v1/work/{work.pk}/tracking').json()['line']

    def issued(self, work):
        """A Finance Lead confirms issue. The worker files it and verifies the receipts."""
        from apps.workflows import factory_progress
        work.refresh_from_db()
        if factory.invoices.invoice_lead(self.lead,work.case):
            self.assertFalse(InvoiceIssue.objects.filter(invoice=work.invoice).exists())
            self.assertTrue(factory_progress.invoice_release_ready(work,self.lead))
            factory_progress.queue_invoice_release(self.lead, work.pk, work.revision)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        return InvoiceIssue.objects.get(invoice=work.invoice)

    # --- the main path ---------------------------------------------------------------------------------------------------------

    def test_prepare_send_and_paid_from_drafting_to_paid_in_full(self):
        lead, member, c = self.lead, self.member, self.case
        outsider = self.person(self.f, 'no-finance', ('case.read', 'factory.read'))
        complete_milestone(lead, c.pk, 'UAT passed', evidence(lead, c, 'completion', 'Client signed off UAT.').pk, rev(c))
        run_once(case_id=c.pk)
        work = self.start(Handoff.objects.get(case=c), 'INV-UAT')
        self.client.force_login(member)
        detail = self.client.get(f'/api/v1/work/{work.pk}')
        self.assertEqual([p['key'] for p in detail.json()['panels']], ['invoice-stations'])     # no raw engine panels

        # Prepare, drafting: Chidi's progress in words; nothing to approve yet.
        read = self.read(member, work)
        self.assertEqual((read['station'], read['prepare']['state'], read['invoice']), ('prepare', 'drafting', None))
        self.assertEqual(read['prepare']['doing'], 'Chidi is checking the milestone evidence.')
        self.assertFalse(read['prepare']['can_approve'])
        line = self.tracking(member, work)
        self.assertEqual([s['key'] for s in line['stations']], ['prepare', 'send', 'paid'])
        self.assertEqual(line['next_step']['text'], 'Chidi is checking the milestone evidence. Nothing is needed from you now.')
        self.client.force_login(outsider)
        self.assertIn(self.client.get(f'/api/v1/work/{work.pk}/invoice-stations').status_code, (403, 404))   # no Finance read

        # Ready to approve: Chidi's filled-in invoice, each value with its reason; no tax line, no number yet.
        factory.run_until_wait(work.pk)
        read = self.read(lead, work)
        invoice = read['invoice']
        self.assertEqual((read['prepare']['state'], read['prepare']['can_approve'], read['prepare']['held']), ('ready', True, None))
        self.assertEqual((invoice['number'], invoice['amount'], invoice['currency'], invoice['tax'], invoice['payment_instructions']),
                         (None, '8316000.00', 'NGN', 'Tax: not applied', 'PSL to confirm'))
        self.assertEqual((invoice['stage']['name'], invoice['stage']['percent'], invoice['stage']['position'], invoice['stage']['count']),
                         ('UAT passed', '40', 2, 3))
        self.assertEqual(invoice['milestone']['name'], 'UAT passed')
        self.assertEqual(invoice['milestone']['proof'], 'Client signed off UAT.')
        self.assertEqual(invoice['contact']['email'], 'procurement@client.example')
        self.assertIn('No tax is added', invoice['why']['amount'])
        self.assertIn('issue date', invoice['why']['due'])
        self.assertNotIn('day it is sent', invoice['why']['due'])
        self.assertTrue(all(invoice['why'][key] for key in ('client', 'contact', 'stage', 'milestone', 'due', 'number')))
        self.assertIsNone(invoice['pdf_url'])
        self.assertEqual(read['contract']['record']['contract'], '20790000.00')
        self.assertTrue(self.tracking(lead, work)['next_step']['for_you'])
        member_read = self.read(member, work)
        self.assertEqual((member_read['prepare']['can_approve'], member_read['prepare']['approve_reason']),
                         (False, 'Only the Finance Lead named for this project approves invoices.'))

        # Approve: refused to a Finance member and on an old copy; the Finance Lead's approval issues it with its number.
        self.assertEqual(self.approve(work, 403, member)['message'], 'Only the Finance Lead approves invoices.')
        work.refresh_from_db()
        stale = self.post(lead, work, 'approve', {'expected_revision': work.revision - 1, 'case_revision': rev(c)}, 409)
        self.assertEqual(stale['code'], 'stale_version')
        self.assertEqual(self.approve(work)['approved_by'], lead.get_full_name() or lead.get_username())
        issue = self.issued(work)
        number = f'PSL-INV-{self.year}-0001'
        self.assertEqual(of_invoice(issue.invoice), number)
        self.assertEqual(self.approve(work, 409)['code'], 'already_approved')
        read = self.read(lead, work)
        self.assertEqual((read['station'], read['prepare']['state'], read['invoice']['number']), ('send', 'issued', number))
        self.assertEqual(read['prepare']['approved']['by'], lead.get_full_name() or lead.get_username())
        self.assertEqual(read['invoice']['pdf_url'], f'/api/v1/work/{work.pk}/invoice-stations/pdf')

        # Send: email is not set up, so it says so and the page offers "I sent it myself"; the PDF downloads.
        send = read['send']
        self.assertEqual((send['email']['set_up'], send['can_email'], send['can_record']), (False, False, True))
        self.assertIn('not set up yet', send['email_reason'])
        refused = self.post(lead, work, 'email', {'last_send_id': None, 'delivery_revision': send['delivery_revision']}, 422)
        self.assertEqual(refused['code'], 'email_not_set_up')
        self.client.force_login(member)
        pdf = self.client.get(f'/api/v1/work/{work.pk}/invoice-stations/pdf')
        self.assertEqual((pdf.status_code, pdf['Content-Type']), (200, 'application/pdf'))
        self.assertIn(f'{number}.pdf', pdf['Content-Disposition'])
        self.assertIn('Tax: not applied', rules.text_of(pdf.content))
        self.assertEqual(self.post(member, work, 'email', {'last_send_id': None, 'delivery_revision': send['delivery_revision']}, 403)['message'], 'Only Finance sends invoices.')

        # Sent from PSL Factory by email; a second send on an old copy of the page is refused; then a copy sent by hand.
        with override_settings(**EMAIL):
            read = self.read(lead, work)
            self.assertEqual((read['send']['can_email'], read['send']['email']['to']['email']), (True, 'procurement@client.example'))
            self.assertEqual(read['send']['email']['subject'], f'Invoice {number}')
            send_body={'last_send_id':None,'delivery_revision':read['send']['delivery_revision']}
            bad = {**send_body,'delivery_revision':'0'*64}
            self.assertEqual(self.post(lead, work, 'email', bad, 409)['code'],'stale_version')
            sent = self.post(lead, work, 'email', send_body, 201)['send']
            self.assertEqual((sent['status'], sent['kind'], sent['copy']), ('sent', 'email', False))
            self.assertEqual(self.post(lead, work, 'email', send_body, 409)['code'], 'stale_version')
        self.assertEqual(len(mail.outbox), 1)
        body = {'how': 'by_hand', 'sent_to': 'Client finance office', 'sent_on': timezone.localdate().isoformat(), 'last_send_id': sent['id']}
        body['delivery_revision'] = self.read(lead,work)['send']['delivery_revision']
        self.assertEqual(self.post(member, work, 'sent', body, 403)['message'], 'Only Finance records how an invoice was sent.')
        copy = self.post(lead, work, 'sent', body, 201)['send']
        self.assertEqual((copy['kind'], copy['how_label'], copy['copy']), ('recorded', 'By hand', True))
        future = {**body, 'last_send_id': copy['id'], 'sent_on': (timezone.localdate() + timedelta(days=2)).isoformat()}
        future['delivery_revision'] = self.read(lead,work)['send']['delivery_revision']
        self.assertEqual(self.post(lead, work, 'sent', future, 422)['message'], 'The send date cannot be in the future.')
        before_issue = {**future, 'sent_on': (timezone.localdate() - timedelta(days=2)).isoformat()}
        self.assertEqual(self.post(lead, work, 'sent', before_issue, 422)['message'],
                         'The send date cannot be before this invoice was issued.')
        read = self.read(lead, work)
        self.assertEqual((read['station'], read['paid']['state']['code']), ('paid', 'sent'))
        self.assertEqual(read['texts']['send'], f'Sent {timezone.localdate().day} {timezone.localdate():%b}')
        self.assertTrue(read['paid']['can_record'])
        self.assertEqual([e['key'] for e in read['events']][:3], ['milestone', 'alerted', 'approved'])

        # Paid: refused without Finance's cash permissions and for an overpayment; a part payment leaves the balance.
        self.assertEqual(self.pay(member, work, '1000.00', 'GTB-1', 403)['message'], 'Only Finance records payments.')
        over = self.pay(lead, work, '9000000.00', 'GTB-1', 422)
        self.assertEqual(over['code'], 'overpaid')
        self.assertIn('PSL to confirm', over['message'])
        stored = {}
        with mock.patch('adapters.case_uploads.put', side_effect=stored.__setitem__):
            part = self.pay(lead, work, '3000000.00', 'GTB-1', 201, SimpleUploadedFile('remittance.pdf', b'%PDF-1.4 remittance'))
        self.assertEqual((part['paid'], part['owed'], part['state']['code']), ('3000000.00', '5316000.00', 'part_paid'))
        self.assertEqual(self.pay(lead, work, '3000000.00', 'GTB-1', 409)['code'], 'duplicate_payment')
        read = self.read(lead, work)
        payment = read['paid']['payments'][0]
        self.assertEqual((payment['amount'], payment['how'], payment['reference'], payment['proof']['name']),
                         ('3000000.00', 'Bank transfer', 'GTB-1', 'remittance.pdf'))
        self.assertEqual((read['station'], read['texts']['paid']), ('paid', 'Part-paid'))
        correction = read['paid']['correction']
        self.assertFalse(correction['can_request'])
        self.assertIn('PSL to confirm', correction['request_reason'])
        refused = self.post(lead, work, 'correction', {'action': 'request', 'reason': 'Wrong office', 'case_revision': rev(c)}, 409)
        self.assertIn('PSL to confirm', refused['message'])

        self.pay(lead, work, '5316000.00', 'GTB-2', 201)
        read = self.read(lead, work)
        self.assertIsNone(read['station'])                                            # all three stations done
        self.assertEqual(read['paid']['state']['code'], 'paid')
        self.assertTrue(read['texts']['paid'].startswith('Paid in full'))
        self.assertEqual(read['events'][-1]['label'], 'Paid in full')
        self.assertFalse(read['paid']['can_record'])
        self.assertEqual(self.pay(lead, work, '1.00', 'GTB-3', 409)['code'], 'already_paid')
        self.assertEqual(self.tracking(lead, work)['next_step']['text'], 'Done. Nothing more is needed on this line.')

    # --- overdue, correction and a held draft -------------------------------------------------------------------------------------

    def test_overdue_with_who_was_alerted_then_void_and_replace_and_a_stopped_draft_held(self):
        lead, member, c = self.lead, self.member, self.case
        work = self.start(None, 'INV-SIGNING')                                     # the stage billed on signing
        factory.run_until_wait(work.pk)
        self.approve(work)
        issue = self.issued(work)
        first = of_invoice(issue.invoice)
        self.assertEqual(first, f'PSL-INV-{self.year}-0001')
        work.refresh_from_db()
        sent = {'how': 'email', 'sent_to': 'Client procurement', 'sent_on': timezone.localdate().isoformat(), 'last_send_id': None}
        sent['delivery_revision'] = self.read(lead,work)['send']['delivery_revision']
        self.post(lead, work, 'sent', sent, 201)

        # Overdue: three days after its due date, red with the days, and who Finance's alert reaches on this project.
        later = invoice_state.of_invoice(issue.invoice)['due_date'] + timedelta(days=3)
        real = timezone.localdate
        with mock.patch('django.utils.timezone.localdate', side_effect=lambda value=None, *a, **k: later if value is None else real(value, *a, **k)):
            read = self.read(lead, work)
        self.assertEqual((read['station'], read['paid']['state']['code'], read['paid']['state']['days_overdue']), ('paid', 'overdue', 3))
        self.assertEqual(read['tag'], {'text': 'OVERDUE · 3 DAYS', 'tone': 'overdue'})
        self.assertEqual(read['texts']['paid'], 'Overdue · 3 days')
        self.assertNotIn('Finance alerted', str(read['events']))
        alerted = {row['name'] for row in read['paid']['alerted']}
        self.assertIn(member.get_full_name() or member.get_username(), alerted)
        self.assertTrue(read['paid']['correction']['can_request'])
        self.assertEqual((read['paid']['correction']['can_approve'], self.read(member, work)['paid']['correction']['can_approve']), (True, False))

        # Correct this invoice: a member asks (it waits for the Finance Lead); the Finance Lead approves the void and the
        # replacement comes back to Prepare, naming the voided invoice; its approval issues it with the next number.
        reason = {'action': 'request', 'reason': 'The client asked for their purchase order number on it.', 'case_revision': rev(c)}
        self.assertEqual(self.post(member, work, 'correction', reason, 200), {'state': 'requested', 'replacement_id': None})
        read = self.read(member, work)
        self.assertEqual(read['paid']['correction']['pending']['by'], member.get_full_name() or member.get_username())
        self.assertFalse(read['paid']['correction']['pending']['can_approve'])
        self.assertEqual(self.post(member, work, 'correction', {'action': 'approve', 'case_revision': rev(c)}, 403)['message'],
                         'Only the Finance Lead approves corrections.')
        self.assertEqual(self.post(lead, work, 'correction', reason | {'case_revision': rev(c)}, 409)['message'],
                         'A correction is already waiting for the Finance Lead.')
        replaced = self.post(lead, work, 'correction', {'action': 'approve', 'case_revision': rev(c)}, 200)
        self.assertEqual(replaced['state'], 'replaced')
        self.assertEqual(invoice_state.of_invoice(issue.invoice)['code'], 'voided')
        read = self.read(lead, work)
        self.assertEqual((read['station'], read['prepare']['state'], read['prepare']['replacement']), ('prepare', 'ready', True))
        self.assertEqual((read['invoice']['id'], read['invoice']['replaces'], read['invoice']['number']), (replaced['replacement_id'], first, None))
        self.assertTrue(read['prepare']['can_approve'])
        self.assertEqual(self.tracking(lead, work)['next_step']['text'], 'Check the replacement invoice, then approve it.')
        self.assertEqual(self.approve(work, 403, member)['message'], 'Only the Finance Lead approves invoices.')
        self.assertTrue(self.approve(work)['issued'])
        read = self.read(lead, work)
        second = f'PSL-INV-{self.year}-0002'
        self.assertEqual((read['station'], read['invoice']['number'], read['invoice']['replaces']), ('send', second, first))
        self.assertEqual([row['reference'] for row in read['paid']['correction']['chain']], [first, second])
        self.assertEqual(read['paid']['correction']['chain'][0]['state'], 'Voided')
        self.assertEqual(self.post(lead, work, 'sent', sent, 409)['code'], 'stale_version')
        sent['delivery_revision'] = read['send']['delivery_revision']
        self.assertFalse(self.post(lead,work,'sent',sent,201)['send']['copy'])
        self.assertEqual(invoice_state.stage_list(c)[0]['invoice_reference'], second)

        # A stopped draft reads as held, with the reason in words and what to do, never the factory's hold fields.
        complete_milestone(lead, c.pk, 'UAT passed', evidence(lead, c, 'completion', 'Client signed off UAT.').pk, rev(c))
        run_once(case_id=c.pk)
        uat = self.start(Handoff.objects.get(case=c, milestone__name='UAT passed'), 'INV-UAT')
        factory.run_until_wait(uat.pk)
        uat.refresh_from_db()
        factory.manage(lead, uat.pk, uat.revision, 'cancel')
        read = self.read(lead, uat)
        self.assertEqual((read['station'], read['prepare']['state'], read['prepare']['can_approve']), ('prepare', 'held', False))
        self.assertEqual(read['prepare']['held']['reason'], 'This invoice was stopped before it was issued.')
        self.assertEqual(read['prepare']['approve_reason'], 'This invoice was stopped before it was issued.')
        self.assertEqual(self.approve(uat, 409)['code'], 'not_ready')

    def test_an_out_of_date_approval_request_is_put_together_again_then_approved(self):
        """14 Dec 2026, Ogun work 15 on production: the Finance Lead's approval request was opened under rules computed by other code,
        so the page held it ("A rule, an assignment or the invoice changed") and its advice pointed at a menu item the page does not
        show. Put it together again reruns the step that opens the request: the old one is returned, never decided, and the new one
        is approved as usual."""
        from apps.workflows.models import HumanTask

        from apps.workflows import factory_routing
        from apps.workflows.models import HumanTask

        lead, c = self.lead, self.case
        complete_milestone(lead, c.pk, 'UAT passed', evidence(lead, c, 'completion', 'Client signed off UAT.').pk, rev(c))
        run_once(case_id=c.pk)
        work = self.start(Handoff.objects.get(case=c), 'INV-UAT')
        real = factory_routing.evaluate

        def other_code(item):
            # the routing as another build computed it when it opened the request (an authority fact this build does not compute)
            routed = real(item)
            return {**routed, 'authority': [{**value, 'invoice_finance_lead': 4} for value in routed['authority']]}

        with mock.patch.object(factory_routing, 'evaluate', other_code):
            factory.run_until_wait(work.pk)
        stale = HumanTask.objects.get(case=c, kind='factory_review', status='open', factory_key__startswith=f'factory:{work.pk}:')
        read = self.read(lead, work)
        held = read['prepare']['held']
        self.assertEqual((read['prepare']['state'], read['prepare']['can_approve'], read['prepare']['can_refresh']), ('held', False, True))
        self.assertEqual(held['reason'], 'A rule, an assignment or the invoice changed after it was put together for approval.')
        self.assertIn('Put it together again', held['todo'])
        self.assertNotIn('More menu', held['todo'])
        # the Finance member who started it may put it together again too (as on the old page): it decides nothing
        self.assertTrue(self.read(self.member, work)['prepare']['can_refresh'])
        outsider = self.person(self.f, 'no-finance', ('case.read', 'factory.read'))
        self.client.force_login(outsider)
        self.assertIn(self.client.post(f'/api/v1/work/{work.pk}/invoice-stations/refresh', {'expected_revision': 1},
                                       content_type=JSON).status_code, (403, 404))
        work.refresh_from_db()
        self.assertEqual(self.post(lead, work, 'refresh', {'expected_revision': work.revision - 1}, 409)['code'], 'stale_version')

        # Put it together again: the old request is returned, a new one opens under the current rules, nothing is decided
        work.refresh_from_db()
        self.assertEqual(self.post(lead, work, 'refresh', {'expected_revision': work.revision}, 200)['state'], 'waiting')
        stale.refresh_from_db()
        self.assertEqual(stale.status, 'returned')
        fresh = HumanTask.objects.get(case=c, kind='factory_review', status='open', factory_key__startswith=f'factory:{work.pk}:')
        self.assertNotEqual(fresh.pk, stale.pk)
        self.assertFalse(InvoiceIssue.objects.filter(invoice=work.invoice).exists())
        read = self.read(lead, work)
        self.assertEqual((read['prepare']['state'], read['prepare']['can_approve'], read['prepare']['held'], read['prepare']['can_refresh']),
                         ('ready', True, None, False))

        # and it is approved and issued as usual
        self.approve(work)
        issue = self.issued(work)
        self.assertEqual(of_invoice(work.invoice), f'PSL-INV-{self.year}-0001')
        self.assertEqual(issue.invoice_id, work.invoice_id)
