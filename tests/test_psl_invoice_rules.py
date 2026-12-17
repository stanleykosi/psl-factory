"""PSL's invoice rules (design engineer, 14 Dec 2026, on PSL's behalf), end to end on real services and PostgreSQL.

The project starts with no invoice policy at all (no demo seed for D08, D14 or the invoice line's owners), as production
does. `manage.py apply_psl_invoice_rules` puts PSL's rules in force; then: the client signs → the billing record exists →
PMO completes the billing milestone → a Finance member prepares the invoice → the Finance Lead approves it → it is issued as
PSL-INV-<year>-0001 → (a) emailed to the client contact on the signed SOW (Django's in-memory mail backend stands in for the
provider) and (b) downloaded and recorded as sent by hand, as a copy → part payment (balance shown) → the rest → Paid.
A second invoice gets 0002; its correction voids it and the replacement gets 0003 naming 0002. The Finance Lead approves an
invoice and a correction of her own (design engineer decided 14 Dec 2026): 0004, voided, replaced by 0005. Nothing on the
path holds for a missing rule, and a person without Finance permission cannot record a payment.
"""
from datetime import timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from apps.core.models import Case
from apps.finance import invoice_replacements, invoice_sends, invoice_state, payment_records, psl_invoice_rules
from apps.finance.invoice_numbers import of_invoice
from apps.finance.models import BillingCoverage, Handoff, InvoiceIssue, InvoiceNumber
from apps.identity.models import Grant
from apps.pmo.services import complete_milestone
from apps.policy.services import reference_values, resolve
from apps.workflows.services import run_once
from tests import test_psl_sow
from tests.billing_helpers import evidence
from tests.helpers import rev
from tests import test_invoicing_flow
from tests.test_invoicing_flow import STAGES, SignedSow, engagement_start, plan

RULES = [c for c in psl_invoice_rules.COMPONENTS if c != psl_invoice_rules.MATRIX]
MEMBER_ACTIONS = ('case.read', 'factory.read', 'factory.start', 'factory.execute', 'finance.read', 'agent.extract', 'evidence.add',
                  'finance.billing.prepare', 'finance.invoice.draft', 'finance.invoice.correction.draft')
EMAIL = {'INVOICE_EMAIL_FROM': 'invoices@psl.invalid', 'EMAIL_BACKEND': 'django.core.mail.backends.locmem.EmailBackend'}


def text_of(pdf):
    from pypdf import PdfReader

    return PdfReader(BytesIO(pdf)).pages[0].extract_text()


class PslInvoiceRulesTests(SignedSow, TransactionTestCase):
    adopt = test_invoicing_flow.InvoicingFlowTests.adopt

    def ready(self, start):
        """Signed and planned as in the invoicing flow test, but Finance has no invoice policy at all.

        Only the invoice line's execution setting is in force, as production already has it (apply_execution_settings):
        the Finance Lead issues and delivers."""
        from apps.pmo import commercial_client_response as witness
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.policy.services import transition
        from tests.signature_helpers import contract

        with mock.patch.object(test_psl_sow, 'STAGES', STAGES):
            f = self.make(sending=False)
            revision, version = self.reviewed_sow(f)
        sent = self.record_send(f, version)
        contract(f['actor'], f['case'], f['sources']['policy_decision'])
        record = witness.record
        with mock.patch.object(witness, 'record', lambda *args, **values: record(*args, **values, party_ref='synthetic-client')):
            _, response = self.answer(f, revision, sent)
        engagement_start(f, start)
        a, c = f['actor'], f['case']
        value = {'definition': 'pmo-finance/v1', 'max_steps': 40, 'max_tokens': 1000000, 'tokens_per_call': 100, 'max_children': 100,
                 'max_depth': 1, 'lease_seconds': 120, 'max_age_seconds': 86400, 'required_evidence_kinds': ['completion'],
                 'information_resolver_id': a.pk, 'executor_id': a.pk, 'review_role': 'Finance', 'provider': 'synthetic_factory_v1',
                 'enabled': True}
        setting = draft_operator_policy(a, c.pk, 'OPS.factory_execution', value,
                                        evidence(a, c, 'policy_decision', 'Execution setting as production has it (test data)').pk,
                                        timezone.now())
        transition(a, setting.pk, 'validated')
        transition(a, setting.pk, 'active')
        self.adopt(f, revision, response)
        plan(c, response.evidence, [('Designs approved', 2, None), ('UAT passed', 3, STAGES[1]), ('Go-live', 1, STAGES[2])])
        self.one_finance_lead(f)
        return f, BillingCoverage.objects.get(case=c)

    def one_finance_lead(self, f):
        """One Finance in Who does what, as role sync gives the one Finance Lead: the costing fixture's price-check tester,
        who also held Finance, has left (an inactive account holds no role at run time)."""
        f['tester'].is_active = False
        f['tester'].save(update_fields=['is_active'])

    def organisation(self, tenant):
        """The organisation's home workspace and set-up account, as start_organisation makes them (test data)."""
        from apps.identity import intake
        from apps.identity.actions import ACTIONS
        from apps.policy import organisation_rules

        users = get_user_model().objects
        root = users.create_superuser(f'{tenant}-root')
        setup = users.create_user(f'{tenant}-setup', first_name='Organisation set-up')
        intake.provision(root, setup, tenant, {
            'format': 'psl.tenant-access/v3', 'create_cases': True, 'manage_access': True, 'kinds': ['project'],
            'allowed_actions': sorted(set(ACTIONS)), 'initial_actions': sorted(set(ACTIONS)), 'classification': 'synthetic',
            'staff_lifecycle': {'invite_minutes': 30, 'allow_invite': True, 'allow_deactivation': True, 'allow_profile_edit': True,
                                'allow_roster': True}}, timezone.now() + timedelta(days=1), True, 'Synthetic organisation set-up')
        home = intake.create_case(setup, tenant, 'HOME', 'Organisation home', 'project')
        organisation_rules.register(setup, home, setup)
        return home, setup

    def person(self, f, username, actions):
        user = get_user_model().objects.create_user(username, first_name=username.title())
        Grant.objects.bulk_create([Grant(case=f['case'], user=user, action=action) for action in actions])
        return user

    def command(self, *args):
        out = StringIO()
        call_command('apply_psl_invoice_rules', '--tenant', 'test-tenant', '--synthetic', *args, stdout=out)
        return out.getvalue()

    def approve(self, lead, work):
        from apps.workflows import factory, factory_progress
        from apps.workflows.models import HumanTask

        c = work.case
        task = HumanTask.objects.get(case=c, kind='factory_review', status='open', context__work=work.pk)
        task = factory.claim_task(lead, task.pk, task.revision)
        factory.decide(lead, task.pk, task.revision, 'approve', evidence(lead, c, 'invoice_review', 'Checked the invoice').pk,
                       'Checked the amount, client and due date')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        if factory.invoices.invoice_lead(lead, work.case):
            # The real staff path has a separate Send decision. A background
            # tick between approval and Send must not issue an invoice.
            self.assertEqual(work.status, 'waiting', work.finding)
            self.assertFalse(InvoiceIssue.objects.filter(invoice=work.invoice).exists())
            self.assertTrue(factory_progress.invoice_release_ready(work, lead))
            factory_progress.queue_invoice_release(lead, work.pk, work.revision)
            factory.run_until_wait(work.pk)
            work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        return InvoiceIssue.objects.get(invoice=work.invoice)

    def prepare(self, member, f, coverage, handoff, reference):
        from apps.workflows import factory

        c = f['case']
        work = factory.start(member, c.pk, reference, coverage.pk, handoff.pk if handoff else None, reference, rev(c))
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        if work.finding != 'Awaiting Finance review':
            from apps.workflows.factory_routing import evaluate
            self.fail(f'{work.finding}: {evaluate(work)}')
        self.assertIsNone(of_invoice(work.invoice))                         # a draft has no number
        return work

    def test_psl_rules_from_empty_policy_to_a_paid_invoice(self):
        from apps.finance import obligations
        from apps.policy.models import Configuration
        from apps.workflows.models import HumanTask

        # This journey may span midnight in Lagos. Check each invoice against
        # its issue date, including a new series if the year changes mid-run.
        counts = {}

        def expected_number(issued):
            year = timezone.localdate(issued.created_at).year
            counts[year] = counts.get(year, 0) + 1
            return f'PSL-INV-{year}-{counts[year]:04d}'

        start_day = timezone.localdate()
        f, coverage = self.ready(start_day + timedelta(days=7 - start_day.weekday()))
        lead, c = f['actor'], f['case']             # the project's Finance in Who does what (and its PM, as test data)
        member = self.person(f, 'finance-member', MEMBER_ACTIONS)
        outsider = self.person(f, 'no-finance', ('case.read', 'evidence.add'))

        # Production's state: no invoice policy at all.
        self.assertEqual({name: resolve(name, c).status for name in RULES}, {name: 'MISSING' for name in RULES})
        matrix = resolve(psl_invoice_rules.MATRIX, c)
        self.assertFalse([e for e in reference_values(matrix.configuration)[0].get('finance', [])] if matrix.status == 'ACTIVE' else [])
        home, setup = self.organisation(c.tenant)

        # A dry run validates and saves nothing.
        before = Configuration.objects.count()
        out = self.command('--dry-run')
        self.assertIn('dry run: nothing was saved', out)
        self.assertIn('D14.recorder_authority_ref: would put in force', out)
        self.assertEqual(Configuration.objects.count(), before)
        self.assertEqual(resolve('D08.adapter_contract_ref', c).status, 'MISSING')

        out = self.command()
        self.assertNotIn('NOT CHANGED', out)
        self.assertEqual({name: resolve(name, c).status for name in psl_invoice_rules.COMPONENTS},
                         {name: 'ACTIVE' for name in psl_invoice_rules.COMPONENTS})
        self.assertEqual(reference_values(resolve('D08.adapter_contract_ref', c).configuration)[0]['recipient_id'], setup.pk)
        self.assertEqual(reference_values(resolve('D14.recorder_authority_ref', c).configuration)[0],
                         {'roles': ['Finance'], 'allow_reporter_verify': True})
        review_rules = {e['purpose']: e['allow_preparer_review']
                        for e in reference_values(resolve(psl_invoice_rules.MATRIX, c).configuration)[0]['finance']}
        self.assertEqual(review_rules, {'invoice': True, 'invoice_correction': True})
        obligations.contract(c)                                              # linked to the organisation's identity rule
        # Idempotent: a second run changes nothing.
        count = Configuration.objects.count()
        again = self.command()
        self.assertNotIn('put in force ->', again)
        self.assertEqual(Configuration.objects.count(), count)

        # PMO completes the billing milestone; a Finance member prepares; the Finance Lead approves; it is issued.
        complete_milestone(lead, c.pk, 'UAT passed', evidence(lead, c, 'completion', 'Client signed off UAT.').pk, rev(c))
        run_once(case_id=c.pk)
        work = self.prepare(member, f, coverage, Handoff.objects.get(case=c), 'INV-UAT')
        self.assertEqual(work.invoice.actor, member)
        self.assertEqual(obligations.current(work.invoice).local_key.claim.key, f'sow:{coverage.pk}:stage:1')
        issue = self.approve(lead, work)
        issued_on = timezone.localdate(issue.created_at)
        first = of_invoice(issue.invoice)
        self.assertEqual(first, expected_number(issue))
        self.assertEqual(invoice_state.stage_list(c)[1]['invoice_reference'], first)
        url = f'/api/v1/projects/{c.pk}/billing-invoices/{work.invoice_id}'
        self.client.force_login(outsider)
        self.assertIn(self.client.get(url+'/pdf').status_code,(403,404))
        self.client.force_login(lead)
        detail = self.client.get(url).json()['printable']
        self.assertEqual(detail['number'],first)
        self.assertEqual(detail['amounts']['basis'],'not_applied')
        self.assertIsNone(detail['amounts']['tax'])
        self.assertTrue(detail['pdf'])
        self.assertIsNone(detail['delivery']['latest'])
        def project_stage(position):
            rows = self.client.get(f'/api/v1/projects/{c.pk}/money').json()['items']
            matches = [r for r in rows if r['stage_position']==position and r['contract_stage']]
            self.assertEqual(len(matches), 1)
            return matches[0]
        self.assertEqual(project_stage(2)['invoices'][0]['reference'],first)
        self.assertEqual(project_stage(2)['state']['code'],'issued')
        self.assertIsNone(invoice_state.billing(c)[0][1]['sent_on'])
        def project_facts():
            response = self.client.get(f'/api/v1/projects/{c.pk}')
            self.assertEqual(response.status_code, 200, response.content[:240])
            facts = response.json()['facts']
            self.assertIsNone(facts['engagement']['reference'])
            return facts['finance']
        self.assertTrue(project_facts()['can_read_invoices'])
        self.assertEqual(project_facts()['delivered'], 0)

        send = dict(action='email',revision=detail['delivery']['revision'])
        self.assertEqual(self.client.post(url+'/send',{**send,'address':'stranger@example.test'},
                         content_type='application/json').status_code,422)

        # (a) Sent from PSL Factory by email to the client contact on the signed SOW, with the PDF attached.
        with override_settings(**EMAIL):
            response = self.client.post(url+'/send',send,content_type='application/json')
            self.assertEqual(response.status_code,200,response.content[:300])
            emailed = invoice_sends.InvoiceSend.objects.get(pk=response.json()['id'])
            self.assertEqual(self.client.post(url+'/send',send,content_type='application/json').status_code,409)
        self.assertEqual((emailed.status, emailed.kind, emailed.address, emailed.copy), ('sent', 'email', 'procurement@client.example', False))
        self.assertEqual(project_stage(2)['state']['code'], 'sent')
        self.assertEqual(invoice_state.billing(c)[0][1]['sent_on'], emailed.sent_on)
        self.assertEqual(project_facts()['delivered'], 1)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual((message.to, message.subject, message.from_email), (['procurement@client.example'], f'Invoice {first}', 'invoices@psl.invalid'))
        name, pdf, kind = message.attachments[0]
        self.assertEqual((name, kind), (f'{first}.pdf', 'application/pdf'))
        printed = text_of(pdf)
        self.assertIn(first, printed)
        self.assertIn('Tax: not applied', printed)
        self.assertIn('₦8,316,000', printed)
        self.assertNotIn('VAT', printed)

        # (b) Downloaded and sent by hand: a copy of the same invoice, recorded with how, to whom and when.
        filename, download = invoice_sends.pdf(member, c.pk, issue.pk)
        self.assertEqual(filename, f'{first}-copy.pdf')
        self.assertIn('COPY', text_of(download))
        self.assertEqual(self.client.get(url+'/pdf').content,download)
        copy = self.client.get(url).json()['printable']['delivery']
        self.assertTrue(copy['copy'])
        manual = dict(action='record', revision=copy['revision'], how='by_hand', recipient='Client finance office',
                      date=emailed.sent_on.isoformat(), address='')
        early = {**manual, 'date': (issued_on - timedelta(days=1)).isoformat()}
        refused = self.client.post(url + '/send', early, content_type='application/json')
        self.assertEqual(refused.status_code, 422)
        self.assertIn('cannot predate issue', refused.json()['message'])
        recorded = self.client.post(url+'/send',manual,content_type='application/json')
        self.assertEqual(recorded.status_code,200,recorded.content[:300])
        by_hand = invoice_sends.InvoiceSend.objects.get(pk=recorded.json()['id'])
        self.assertEqual(self.client.post(url+'/send',manual,content_type='application/json').status_code,409)
        self.assertEqual((by_hand.status, by_hand.kind, by_hand.copy), ('sent', 'recorded', True))
        self.assertEqual((InvoiceIssue.objects.filter(invoice__case=c).count(), InvoiceNumber.objects.count()), (1, 1))
        # Without a mail provider nothing is sent and Finance is told to send it by hand.
        with self.assertRaisesMessage(ValidationError, 'not set up yet'):
            invoice_sends.send_email(lead, c.pk, issue.pk)

        # Losing the sender after a reservation must not invite a duplicate. A
        # mailbox finding can settle a stale attempt, never an active one.
        with override_settings(**EMAIL):
            attempt, _ = invoice_sends._reserve(lead,c.pk,issue.pk,dict(
                kind='email',how='email',sent_to=emailed.sent_to,address=emailed.address,
                sent_on=emailed.sent_on,status='pending'))
        reconcile = dict(action='reconcile',send_id=attempt.pk,sent=False,
                         note='Checked the mailbox and transport records for this copy.')
        self.assertEqual(self.client.post(url+'/send',reconcile,content_type='application/json').status_code,422)
        self.assertEqual((attempt.address,attempt.sent_to),(emailed.address,emailed.sent_to))
        self.assertEqual(len(mail.outbox),1)
        invoice_sends.InvoiceSend.objects.filter(pk=attempt.pk).update(created_at=timezone.now()-timedelta(hours=1))
        delivery = self.client.get(url).json()['printable']['delivery']
        self.assertEqual(delivery['latest']['status'],'unknown')
        self.assertEqual(self.client.post(url+'/send',{**manual,'revision':delivery['revision']},
                         content_type='application/json').status_code,422)
        settled = self.client.post(url+'/send',reconcile,content_type='application/json')
        self.assertEqual(settled.json()['status'],'failed')
        self.assertEqual(self.client.post(url+'/send',reconcile,content_type='application/json').status_code,422)
        self.assertEqual(invoice_sends._finish(attempt,'sent',receipt='Late confirmation').status,'unknown')
        self.assertEqual(self.client.post(url+'/send',{**reconcile,'sent':True,'note':'Found the confirmed copy.'},
                         content_type='application/json').json()['status'],'sent')
        self.assertEqual(len(mail.outbox),1)

        # Payments: someone without Finance permission cannot record one; an overpayment stays for PSL to confirm.
        with self.assertRaises(PermissionDenied):
            payment_records.record(outsider, c.pk, issue.pk, '1000.00', emailed.sent_on, 'Bank transfer', 'GTB-1')
        with self.assertRaisesMessage(ValidationError, 'PSL to confirm'):
            payment_records.record(lead, c.pk, issue.pk, '9000000.00', emailed.sent_on, 'Bank transfer', 'GTB-1')
        stored = {}
        with mock.patch('adapters.case_uploads.put', side_effect=stored.__setitem__):    # the private file store (provider)
            part = payment_records.record(lead, c.pk, issue.pk, '3000000.00', emailed.sent_on, 'Bank transfer', 'GTB-1',
                                          proof=SimpleUploadedFile('remittance.pdf', b'%PDF-1.4 remittance advice'))
        self.assertEqual(list(stored.values()), [b'%PDF-1.4 remittance advice'])
        self.assertEqual(part['proof'].name, 'remittance.pdf')
        self.assertEqual((part['paid'], part['owed']), (Decimal('3000000.00'), Decimal('5316000.00')))
        state = invoice_state.of_invoice(issue.invoice)
        self.assertEqual(state['code'], 'part_paid')
        self.assertIn('₦5,316,000 owed', state['detail'])
        with self.assertRaises(ValidationError):                     # the same payment twice is refused
            payment_records.record(lead, c.pk, issue.pk, '3000000.00', emailed.sent_on, 'Bank transfer', 'GTB-1')
        rest = payment_records.record(lead, c.pk, issue.pk, '5316000.00', emailed.sent_on, 'Bank transfer', 'GTB-2')
        self.assertEqual(rest['owed'], Decimal('0'))
        self.assertEqual(invoice_state.of_invoice(issue.invoice)['code'], 'paid')

        # A second invoice (the stage billed on signing) takes the next number.
        second = self.approve(lead, self.prepare(member, f, coverage, None, 'INV-SIGNING'))
        second_number = expected_number(second)
        self.assertEqual(of_invoice(second.invoice), second_number)

        # Its correction: Finance asks, the Finance Lead approves, the original is voided; the replacement names it.
        correction = invoice_replacements.request_void(member, c.pk, second.pk, 'The due date was wrong', rev(c))
        from apps.finance import financial_reviews
        financial_reviews.review(lead, c.pk, 'invoice', correction.pk, 'Finance', 'approve',
                                 evidence(lead, c, 'financial_correction_review', 'Checked the void').pk, 'Void approved', rev(c))
        invoice_replacements.void(lead, c.pk, correction.pk, rev(c))
        self.assertEqual(invoice_state.of_invoice(second.invoice)['code'], 'voided')
        replacement = invoice_replacements.prepare_replacement(member, c.pk, second.pk, 'INV-SIGNING-R1', rev(c))
        from apps.finance import invoices
        invoices.review(lead, c.pk, replacement.pk, 'Finance', 'approve', evidence(lead, c, 'invoice_review', 'Checked').pk,
                        'Checked the replacement', rev(c))
        third = invoice_replacements.issue(lead, c.pk, replacement.pk)
        number = InvoiceNumber.objects.get(issue=third)
        self.assertEqual((number.number, number.replaces.number), (expected_number(third), second_number))
        self.assertEqual(invoice_state.of_invoice(second.invoice)['code'], 'voided')         # the original stays, Voided
        self.assertEqual(invoice_state.stage_list(c)[0]['invoice_reference'], number.number)
        self.assertEqual(invoice_state.stage_list(c)[0]['state']['code'], 'issued')
        self.assertIsNone(invoice_state.billing(c)[0][0]['sent_on'])
        row = project_stage(1)
        self.assertEqual({i['reference']: i['state']['code'] for i in row['invoices']},
                         {number.number:'issued',number.replaces.number:'voided'})
        self.assertIn(f'Replaces invoice {second_number}', text_of(invoice_sends.pdf(member, c.pk, third.pk)[1]))
        with self.assertRaisesMessage(ValidationError, 'voided'):
            invoice_sends.record_sent(lead, c.pk, second.pk, 'by_hand', 'Client', timezone.localdate(second.created_at))

        # Design engineer decided 14 Dec 2026: the Finance Lead may approve an invoice she prepared herself, and a correction
        # she asked for herself. Each issues with the next number; the replacement names the voided one.
        complete_milestone(lead, c.pk, 'Go-live', evidence(lead, c, 'completion', 'The system went live.').pk, rev(c))
        run_once(case_id=c.pk)
        own = self.prepare(lead, f, coverage, Handoff.objects.get(case=c, milestone__name='Go-live'), 'INV-GO-LIVE')
        self.assertEqual(own.invoice.actor, lead)
        fourth = self.approve(lead, own)
        fourth_number = expected_number(fourth)
        self.assertEqual(of_invoice(fourth.invoice), fourth_number)
        mine = invoice_replacements.request_void(lead, c.pk, fourth.pk, 'The wrong client office', rev(c))
        financial_reviews.review(lead, c.pk, 'invoice', mine.pk, 'Finance', 'approve',
                                 evidence(lead, c, 'financial_correction_review', 'Own void').pk, 'Own void approved', rev(c))
        invoice_replacements.void(lead, c.pk, mine.pk, rev(c))
        self.assertEqual(invoice_state.of_invoice(fourth.invoice)['code'], 'voided')
        redo = invoice_replacements.prepare_replacement(lead, c.pk, fourth.pk, 'INV-GO-LIVE-R1', rev(c))
        invoices.review(lead, c.pk, redo.pk, 'Finance', 'approve', evidence(lead, c, 'invoice_review', 'Checked').pk,
                        'Checked my own replacement', rev(c))
        fifth = InvoiceNumber.objects.get(issue=invoice_replacements.issue(lead, c.pk, redo.pk))
        self.assertEqual((fifth.number, fifth.replaces.number), (expected_number(fifth.issue), fourth_number))
        self.assertEqual(invoice_state.stage_list(c)[2]['invoice_reference'], fifth.number)

        # Nothing on the path waited for a missing rule or an owner.
        self.assertFalse(HumanTask.objects.filter(case=c, kind='factory_governance').exists())

        # A different value already in force is refused unless --replace; then it is replaced, versioned.
        from tests.billing_helpers import policy
        policy(lead, c, 'D14.recorder_authority_ref', {'roles': ['Finance'], 'allow_reporter_verify': False})
        out = self.command()
        self.assertIn('D14.recorder_authority_ref: NOT CHANGED', out)
        self.assertFalse(reference_values(resolve('D14.recorder_authority_ref', c).configuration)[0]['allow_reporter_verify'])
        out = self.command('--replace')
        self.assertIn('D14.recorder_authority_ref: replaced', out)
        self.assertTrue(reference_values(resolve('D14.recorder_authority_ref', c).configuration)[0]['allow_reporter_verify'])

        # A project created afterwards starts with the rules, its identity linked to the organisation's.
        from apps.identity import intake
        later = intake.create_case(setup, 'test-tenant', 'LATER', 'A later project', 'project')
        self.assertEqual({name: resolve(name, later).status for name in psl_invoice_rules.COMPONENTS},
                         {name: 'ACTIVE' for name in psl_invoice_rules.COMPONENTS})
        obligations.contract(later)

    def test_a_project_running_the_organisation_matrix_takes_its_new_version(self):
        """A project that copied the organisation's decision matrix (not its own version) gets the organisation's new
        version as a copy, so later organisation changes still reach it."""
        from apps.identity import intake
        from apps.policy import organisation_rules

        home, setup = self.organisation('test-tenant')
        earlier = [dict(e, allow_preparer_review=False) for e in psl_invoice_rules.matrix_entries()]
        with mock.patch.object(psl_invoice_rules, 'matrix_entries', lambda: earlier):
            self.command()
        project = intake.create_case(setup, 'test-tenant', 'P-1', 'A project', 'project')
        self.assertFalse(organisation_rules._drafted(project, psl_invoice_rules.MATRIX))
        self.assertIn(psl_invoice_rules.MATRIX + ': NOT CHANGED', self.command())
        self.assertIn(psl_invoice_rules.MATRIX + ': replaced', self.command('--replace'))
        matrix = resolve(psl_invoice_rules.MATRIX, project).configuration
        entries = [e for e in reference_values(matrix)[0]['finance'] if e['purpose'] in psl_invoice_rules.REVIEWED]
        self.assertEqual(entries, psl_invoice_rules.matrix_entries())
        self.assertFalse(organisation_rules._drafted(project, psl_invoice_rules.MATRIX))
        self.assertEqual(organisation_rules.report(project)[psl_invoice_rules.MATRIX],
                         psl_invoice_rules._source('test-tenant', True, psl_invoice_rules.MATRIX).revision)

    def test_a_demo_organisation_without_a_home_is_refused_and_nothing_changes(self):
        from django.core.management.base import CommandError

        with self.assertRaisesMessage(CommandError, 'has no home workspace'):
            call_command('apply_psl_invoice_rules', '--tenant', 'nobody', '--synthetic', '--dry-run', stdout=StringIO())
        self.assertFalse(Case.objects.exists())
