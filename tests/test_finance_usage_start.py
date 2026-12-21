"""Accepted usage goes through the real invoice, review, delivery and cash records."""
from datetime import timedelta
from decimal import Decimal
import json
import tempfile

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from adapters.factory_invoices import MockFactoryInvoiceAdapter
from apps.agents.models import AgentRun
from apps.core.models import Audit, Case
from apps.finance import cash, report_invoices, revenue, usage_intake
from apps.finance.models import BillingPreparation, InvoiceDelivery, InvoiceIssue, InvoiceJob, InvoiceReview
from apps.identity.models import Grant
from apps.identity.services import can
from apps.workflows import factory, factory_progress
from apps.workflows.models import FactoryWork, HumanTask
from tests.billing_helpers import evidence
from tests.helpers import admit_department, rev
from tests.obligation_helpers import configure, factory_approve_identified
from tests.settlement_helpers import allocate, assign, configured
from tests.test_factory_invoice_intake import configuration
from tests.usage_intake_helpers import fixture, prices, receive


class UsageProtocolGuard(TransactionTestCase):
    def test_pdf_and_usage_lines_retain_approved_three_decimal_amounts(self):
        from apps.finance import invoice_sends
        from tests import billing_helpers as billing, settlement_helpers as settlement
        from tests.helpers import setup_case
        from tests.obligation_helpers import issue_identified
        from tests.test_psl_invoice_rules import text_of

        actor, case = setup_case()
        coverage = billing.coverage(actor, case)
        sample = json.loads(billing.FIXTURE.read_text(encoding='utf-8'))
        rule = dict(sample['rule'], coverage_id=coverage.pk, rate='10.005')
        oracles = [dict(quantity='1',rate='10.005',net='10.005',tax='0.000',total='10.005'),
                   dict(quantity=None,rate='10.005',net=None,tax=None,total=None)]
        proof = evidence(actor,case,'billing_oracle',json.dumps(oracles))
        method = dict(sample['arithmetic'],decimal_places=3,rounding='half_even',tax_rate='0',
                      oracle_evidence_id=proof.pk,oracles=oracles)
        billing.policy(actor,case,'D08.effective_price_rule_refs',[rule])
        billing.policy(actor,case,'D08.tax_tier_rounding_rules',method)
        usage = billing.usage(actor,case,coverage,sample['csv'].replace('request,12','request,1'))
        preparation = billing.prepare(actor,case,coverage,u=usage)
        settlement.configured(actor,case)
        invoice = settlement.draft(actor,case,preparation)
        self.assertEqual(invoice.payload['presentation'],dict(decimal_places=3,rounding='half_even'))
        issue = issue_identified(actor,case,invoice,dict(invoice_review=evidence(actor,case,'invoice_review','Exact amount checked')))
        _, pdf = invoice_sends.pdf(actor,case.pk,issue.pk)
        printed = text_of(pdf)
        self.assertEqual(printed.count('10.005'),4,printed)
        self.assertIn('0.000',printed)
        self.assertNotIn('10.01',printed)
        issue.invoice.payload['presentation']['decimal_places'] = 2
        with self.assertRaisesMessage(ValidationError,'cannot be shown exactly'):
            invoice_sends.document(issue)


    def test_only_the_current_exact_usage_protocol_can_start(self):
        from apps.finance import billing, invoices
        from apps.workflows import factory_invoice_intake as intake
        from tests.test_factory_invoice_intake import prepared, start

        sample = prepared('typed-usage-version')
        prep = sample['prep']
        body = dict(mode=intake.MODE, coverage=prep.coverage_id, preparation=intake.pins(prep),
                    reference='USAGE-INVOICE', due_date='2026-11-20', existing_invoice=None)
        for extra in ({}, {'usage_review': None}, {'usage_review': 'v2'},
                      {'usage_review': 'v1', 'skip_review': True}):
            payload = {**body, **extra}
            with self.subTest(extra=extra), self.assertRaisesRegex(DatabaseError, 'Exact explicit preparation'), transaction.atomic():
                FactoryWork.objects.create(case=sample['case'], actor=sample['actor'], key='EXACT-1',
                    request=payload, request_hash=billing.digest(payload),
                    preparation=prep, business_key=invoices.obligation(prep))
        work = start(sample)
        self.assertEqual(work.request, {**body, 'usage_review': 'v1'})
        self.assertEqual(start(sample).pk, work.pk)


class ServiceInvoiceJourney(TransactionTestCase):
    def setUp(self):
        self.owner, self.case, self.coverages, source, controls = fixture('usage-reviewer')
        self.receipt = receive(self.owner, self.case, source, controls)
        self.preparer = get_user_model().objects.create_user(username='usage-preparer')
        Grant.objects.bulk_create([
            Grant(case=self.case, user=self.preparer, action=action)
            for action in ('case.read', 'factory.start', 'factory.execute', 'factory.read', 'finance.read',
                           'finance.invoice.draft', 'finance.billing.prepare', 'agent.billing', 'agent.extract', 'evidence.add')
        ])
        self.client.force_login(self.preparer)

    def accept(self):
        acceptance = usage_intake.accept(self.owner, self.case.pk, self.receipt.source_id, rev(self.case))
        return acceptance.partitions.get(coverage=self.coverages[0])

    def options(self):
        response = self.client.get(f'/api/v1/projects/{self.case.pk}/intake-sources',
                                   {'line': 'pmo-finance/v1', 'field': 'usage_id'})
        self.assertEqual(response.status_code, 200, response.content[:500])
        return response.json()['items']

    def start(self, usage, **changes):
        body = dict(line='pmo-finance/v1', case_id=str(self.case.pk), case_revision=rev(self.case),
                    idempotency_key='usage-bill-1', background=False,
                    intake=dict(mode='usage', usage_id=usage.pk, due_date='2027-01-31'))
        body.update(changes)
        return self.client.post('/api/v1/work', body, content_type='application/json')

    def test_invoice_review_receipt_and_receivables(self):
        owner, case = self.owner, self.case
        self.assertFalse(self.options())
        usage = self.accept()
        prices(owner, case, self.coverages)
        configured(owner, case)
        proof = configuration(owner, case)
        listing = {x['id']: x['label'] for x in self.options()}
        self.assertIn('2026-09', listing[usage.pk])
        self.assertIn('C1', listing[usage.pk])
        before = rev(case)
        response = self.start(usage)
        self.assertEqual(response.status_code, 200, response.content[:500])
        work = FactoryWork.objects.get(pk=response.json()['work_id'])
        self.assertEqual(work.preparation.usage, usage)
        self.assertEqual(work.preparation.actor, self.preparer)
        from apps.agents import specialist_packets, usage_invoice_review
        self.assertTrue(usage_invoice_review.applies(work))
        skipped = specialist_packets.skipped_reviews(work)
        self.assertTrue({'P34', 'F30'}.issubset(skipped))
        self.assertNotIn('F29', skipped)
        source, kind, fields = usage_invoice_review.reading(work, self.preparer)
        self.assertEqual(source.pk, usage.evidence_id)
        self.assertEqual(kind, 'invoice_usage_check')
        self.assertIn(work.request['reference'], fields['1'])
        self.assertIn('2027-01-31', fields['1'])
        self.assertIn(work.preparation.result['total'], fields['7'])
        self.assertIn('2026-09', fields['4'])
        self.assertEqual(len(fields), 7 + len(work.preparation.result['lines']))
        self.assertEqual(self.start(usage, case_revision=before).json()['work_id'], work.pk)
        self.assertNotIn(usage.pk, [x['id'] for x in self.options()])
        self.assertEqual(BillingPreparation.objects.count(), 1)
        self.assertEqual(Audit.objects.filter(case=case, action='factory.usage_invoice_started').count(), 1)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'waiting', work.finding)
        self.assertEqual(work.invoice.amount, Decimal('20'))
        self.assertEqual(work.invoice.actor, self.preparer)
        _, _, draft_fields = usage_invoice_review.reading(work, self.preparer)
        self.assertIn(f'Saved draft {work.invoice.pk} v{work.invoice.version}', draft_fields['8'])
        self.assertIn('gross including tax', draft_fields['8'])
        self.assertEqual(fields['8'], draft_fields['9'])
        work.invoice.amount += Decimal('0.01')
        with self.assertRaisesMessage(ValidationError, 'saved invoice differs'):
            usage_invoice_review.reading(work, self.preparer)
        work.invoice.refresh_from_db()
        self.assertFalse(InvoiceIssue.objects.exists())
        factory_approve_identified(dict(actor=owner, case=case, proof=proof, work=work))
        self.assertEqual(InvoiceReview.objects.get(invoice=work.invoice).actor, owner)
        with tempfile.TemporaryDirectory() as directory:
            factory.run_until_wait(work.pk, adapter=MockFactoryInvoiceAdapter(directory))
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        issue = InvoiceIssue.objects.get(invoice=work.invoice)
        self.assertEqual(InvoiceDelivery.objects.filter(invoice=work.invoice).count(), 1)
        from apps.finance import invoice_sends
        from tests.test_psl_invoice_rules import text_of
        filename, pdf = invoice_sends.pdf(owner,case.pk,issue.pk)
        self.assertEqual(filename,issue.number.number+'.pdf')
        summary = text_of(pdf)
        self.assertIn('2026-09',summary)
        self.assertIn('NGN 2 per request',summary)
        self.assertIn('NGN 20.00',summary)
        self.assertNotIn('U1-C2',summary)
        # All downstream reads use the number from the PDF. The original
        # reference remains searchable and the immutable preparation stays intact.
        from apps.finance import invoice_numbers, payments_overview
        self.client.force_login(owner)
        registered = issue.number.number
        self.assertNotEqual(registered, work.invoice.reference)
        path = f'/api/v1/projects/{case.pk}'
        for term in (work.invoice.reference, registered.lower()):
            payment_list = self.client.get('/api/v1/payments',{'q':term})
            self.assertEqual(payment_list.status_code,200,payment_list.content[:250])
            matched, = payment_list.json()['items']
            self.assertEqual((matched['reference'],matched['issue_id']), (registered,issue.pk))
            self.assertEqual(matched['invoice_state']['code'], 'issued')
        with self.assertNumQueries(1):
            listed = list(payments_overview.invoice_rows(Case.objects.filter(pk=case.pk),registered,None))
            self.assertEqual([(invoice_numbers.reference(i),invoice_numbers.sent_on(i)) for i in listed],[(registered,None)])
        detail = self.client.get(f'{path}/billing-invoices/{work.invoice_id}').json()
        self.assertEqual(detail['reference'], registered)
        self.assertEqual(detail['printable']['number'],registered)
        money = self.client.get(path+'/money',{'figure':f'invoice-{work.invoice_id}'}).json()['items']
        self.assertEqual(len(money),1)
        self.assertFalse(money[0]['contract_stage'])
        self.assertEqual(money[0]['invoices'][0]['reference'],registered)
        self.assertEqual(money[0]['invoices'][0]['status'],'Issued')
        for shown in (detail, money[0]['invoices'][0], money[0]['invoices'][0]['state']):
            self.assertEqual((shown['paid'], shown['owed']), ('0.00', '20.00'))
        self.assertIn(registered,[s['reference'] for s in money[0]['sources'] if s['kind']=='invoice'])
        issue_url = f'{path}/invoices/{issue.pk}'
        self.assertEqual(self.client.get(issue_url+'/payments').json()['reference'], registered)
        Grant.objects.get_or_create(case=case,user=owner,action='finance.reminder.read')
        reminder = self.client.get(issue_url+'/reminder')
        self.assertEqual(reminder.status_code,200,reminder.content[:240])
        self.assertIn('outstanding balance of NGN 20.00. ',reminder.json()['suggested_message'])
        for key in ('reference','suggested_subject','suggested_message'):
            self.assertIn(registered,reminder.json()[key])
            self.assertNotIn(work.invoice.reference,reminder.json()[key])
        self.client.force_login(self.preparer)

        coverage = self.coverages[0]
        payment = json.dumps(dict(source='synthetic-bank', transaction_ref='usage-deposit',
                                  customer=coverage.customer, amount='12.00', currency='NGN',
                                  amount_basis='gross_including_tax',
                                  received_at=(timezone.now()-timedelta(minutes=1)).isoformat()))
        document = evidence(owner, case, 'cash_report', payment)
        receipt = cash.report(owner, case.pk, document.pk, rev(case))
        proof = evidence(owner, case, 'cash_verification', payment)
        lot = cash.verify(owner, case.pk, receipt.pk, 'Finance', proof.pk, rev(case))
        self.assertEqual(cash.open_amount(issue), Decimal('20'))
        proofs = {key: evidence(owner, case, key, 'Sample payment allocation')
                  for key in ('cash_correction', 'cash_allocation')}
        assign(owner, case, receipt, coverage, proofs)
        from apps.finance.report_models import ReportInput, ReportPreparation
        from apps.finance.report_calculations import period_after, period_start
        month = issue.created_at.astimezone(revenue.ZONE).strftime('%Y-%m')

        def subscribe(offset, refs, state='waiting'):
            period = period_after(period_start(month), offset)
            for version, ref in enumerate(refs,1):
                ReportInput.objects.create(case=case,actor=owner,source='bills',period=period,version=version,
                    key='test',sha256='test',size=1,records=[dict(type='factory',invoice=ref)])
            return ReportPreparation.objects.create(case=case,actor=owner,kind='receivables',
                period=period,state=state,available=timezone.now())

        number = issue.number.number
        jobs = [subscribe(-1,[number]),subscribe(0,[number]),subscribe(1,[work.invoice.reference],'draft'),
                subscribe(2,[number,'UNRELATED']),subscribe(3,[number],'submitted'),subscribe(4,[number],'approved')]
        allocate(owner, case, lot, issue, '12', proofs)
        for job in jobs:
            job.refresh_from_db()
        self.assertEqual([j.state for j in jobs],['waiting','queued','queued','waiting','submitted','approved'])
        self.assertEqual(cash.open_amount(issue), Decimal('8'))
        day = issue.created_at.astimezone(revenue.ZONE).date().isoformat()
        selection = [dict(reference='Usage', customer=coverage.customer, invoice=work.invoice.reference,
                          date=day, type='factory')]
        bills, payments, gaps = report_invoices.compiled(case, day[:7], selection)
        self.assertFalse(gaps)
        self.assertEqual([x['amount'] for x in bills], ['20.00'])
        self.assertEqual([x['amount'] for x in payments], ['12.00'])
        printed = [dict(selection[0], invoice=number, reference='Printed')]
        bills, payments, gaps = report_invoices.compiled(case, day[:7], printed)
        self.assertFalse(gaps)
        self.assertEqual([(r['invoice'], r['amount']) for r in bills + payments],
                         [(number, '20.00'), (number, '12.00')])
        bills, payments, gaps = report_invoices.compiled(case, day[:7], printed + selection)
        self.assertIn('only once', gaps[0])
        self.assertEqual((len(bills), len(payments)), (1, 1))
        for rows, duplicate in ((printed, work.invoice.reference), (selection, number)):
            _, _, gaps = report_invoices.compiled(case, day[:7], rows, manual_numbers=[duplicate])
            self.assertIn('Remove manual entries', gaps[0])

    def test_missing_rules_withdrawal_and_permissions_hold_only_this_start(self):
        usage = self.accept()
        self.assertEqual(self.start(usage, case_revision=rev(self.case)-1).status_code, 409)
        self.assertEqual(self.start(usage).json()['code'], 'setup_required')
        self.assertFalse(BillingPreparation.objects.exists())
        proof = evidence(self.owner, self.case, 'usage_intake_withdrawal', 'Sample withdrawn data')
        usage_intake.withdraw(self.owner, self.case.pk, self.receipt.source_id, proof.pk,
                              'Withdrawn pending a corrected service record', rev(self.case))
        self.assertFalse(self.options())
        self.assertEqual(self.start(usage).status_code, 422)
        Grant.objects.filter(user=self.preparer, case=self.case, action='finance.billing.prepare').update(active=False)
        self.assertEqual(self.start(usage).status_code, 403)
        self.assertFalse(FactoryWork.objects.exists())
        self.assertFalse(InvoiceIssue.objects.exists())

    def test_invited_lead_investigates_and_approves_own_usage_invoice_then_explicitly_sends(self):
        lead, member = admit_department(self.owner, self.case, 'finance-lead', member=True)
        elsewhere = Case.objects.create(tenant='other-sample', kind='project', title='Different', synthetic=True)
        self.assertTrue(can(lead, self.case, 'agent.billing'))
        self.assertFalse(can(member, self.case, 'agent.billing'))
        self.assertFalse(can(lead, elsewhere, 'agent.billing'))
        for action in ('finance.invoice.review', 'finance.invoice.issue', 'finance.invoice.deliver', 'finance.invoice.receive'):
            self.assertTrue(can(lead, self.case, action))
            self.assertFalse(can(member, self.case, action))
            self.assertFalse(can(lead, elsewhere, action))
        self.assertFalse(can(lead, self.case, 'finance.billing.capture'))
        usage = self.accept()
        prices(self.owner, self.case, self.coverages)
        configured(self.owner, self.case)
        configuration(self.owner, self.case)
        self.client.force_login(lead)
        self.assertIn(usage.pk, [x['id'] for x in self.options()])
        response = self.start(usage)
        self.assertEqual(response.status_code, 200, response.content[:500])
        work = FactoryWork.objects.get(pk=response.json()['work_id'])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'waiting', work.finding)
        self.assertTrue(AgentRun.objects.filter(case=self.case, actor=lead,
            provider='deterministic-billing-investigation-v1').exists())
        self.assertEqual(work.invoice.actor, lead)
        self.assertFalse(InvoiceIssue.objects.exists())
        self.approve_and_send(lead, member, self.owner, work)

    def post(self, path, body, expected=200):
        response = self.client.post('/api/v1' + path, body, content_type='application/json')
        self.assertEqual(response.status_code, expected, response.content[:500])
        return response.json()

    def approve_and_send(self, lead, member, owner, work):
        self.client.force_login(lead)
        work.refresh_from_db()
        task = HumanTask.objects.get(case=work.case, status='open', kind='factory_review', context__work=work.pk)
        url = f'/tasks/{task.pk}'
        initial = self.client.get('/api/v1' + url).json()['invoice_packet']
        self.assertTrue(initial['can_review_by_note'])
        if work.preparation.kind == 'usage':
            detail = initial['billing']
            self.assertEqual((detail['customer'],detail['service'],detail['due_date']),('C1','API','2027-01-31'))
            self.assertEqual(detail['amounts'],dict(basis='itemised',net='20.00',tax='0.00'))
            self.assertEqual(detail['charges'],[dict(period='2026-09',unit='request',rate='2',count=1,
                                                     quantity='10',total='20.00')])
            self.assertNotIn('C2',json.dumps(detail))
            self.assertNotIn('transaction_id',json.dumps(detail))
            screen = self.client.get(f'/api/v1/work/{work.pk}/invoice-stations')
            self.assertEqual(screen.status_code,200,screen.content[:250])
            prepared = screen.json()['invoice']
            self.assertEqual(prepared['billing'],detail)
            self.assertIn('2026-09',prepared['line'])
            self.assertNotEqual(prepared['tax'],'Tax: not applied')
            self.assertIsNone(prepared['stage'])
            self.assertIsNone(screen.json()['send']['delivery_revision'])
        self.assertEqual(initial['identity_state'], 'setup_required')
        configure(owner, work.case)
        claimed = self.post(url + '/claim', {'expected_revision': task.revision})
        identity = {'expected_revision': claimed['revision'], 'reference': 'SOURCE-INVOICE-141'}
        decision = {'expected_revision': claimed['revision'], 'evidence_id': None,
                    'note': 'Checked the billed amounts and agreed due date.', 'verdict': 'approve'}
        self.post(url + '/decision', decision, expected=422)
        self.assertFalse(InvoiceReview.objects.filter(invoice=work.invoice).exists())
        fresh = self.post(url + '/invoice-identity', identity)
        self.assertNotEqual(fresh['task_id'], task.pk)
        self.post(url + '/invoice-identity', identity, expected=409)
        url = f"/tasks/{fresh['task_id']}"
        packet = self.client.get('/api/v1' + url).json()['invoice_packet']
        self.assertEqual(packet['identity_state'], 'ready')
        self.assertEqual(packet['billing_reference'], identity['reference'])
        self.post(url + '/decision', dict(decision, expected_revision=fresh['revision']))
        review = InvoiceReview.objects.get(invoice=work.invoice)
        self.assertEqual(review.actor_id, lead.pk)
        self.assertEqual(review.authority['self_review'], work.invoice.actor_id == lead.pk)
        self.assertEqual(json.loads(review.evidence.body)['invoice'], work.invoice_id)
        # A worker may resume on approval, but cannot issue before an explicit Send.
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'waiting', work.finding)
        self.assertFalse(InvoiceJob.objects.filter(invoice=work.invoice).exists())
        detail = f'/work/{work.pk}'
        ready = self.client.get('/api/v1' + detail).json()
        self.assertIn('release_invoice', ready['actions'])
        self.assertEqual(ready['invoice_release']['reference'],work.invoice.reference)
        self.assertEqual(ready['invoice_release']['amount'],work.invoice.payload['amount'])
        queue = self.client.get('/api/v1/work?queue=needs_me&line=pmo-finance%2Fv1').json()
        self.assertIn(work.pk, [item['id'] for item in queue['items']])
        send = {'action': 'release_invoice', 'expected_revision': work.revision}
        self.client.force_login(member)
        refused = self.client.post('/api/v1' + detail + '/actions', send, content_type='application/json')
        self.assertIn(refused.status_code, (403, 404), refused.content[:500])
        self.client.force_login(lead)
        self.post(detail + '/actions', send, expected=202)
        self.post(detail + '/actions', send, expected=409)
        processing = self.client.get('/api/v1' + detail).json()
        self.assertNotIn('invoice_release',processing)
        self.assertNotIn('release_invoice',processing['actions'])
        self.assertEqual(processing['current_activity'],dict(label='Confirming the invoice number',watching=True))
        with tempfile.TemporaryDirectory() as directory, self.settings(
                FACTORY_ADAPTERS={str(work.case_id): MockFactoryInvoiceAdapter(directory)}):
            for _ in range(12):
                factory_progress.run_once(work_id=work.pk)
                work.refresh_from_db()
                if work.status == 'verified':
                    break
        self.assertEqual(work.status, 'verified', work.finding)
        self.assertEqual(InvoiceIssue.objects.get(invoice=work.invoice).job.actor_id, lead.pk)
        self.assertEqual(InvoiceDelivery.objects.get(invoice=work.invoice).job.actor_id, lead.pk)
        self.assertEqual(InvoiceJob.objects.filter(invoice=work.invoice).count(), 2)
        self.assertEqual(Audit.objects.filter(case=work.case, action='factory.invoice_send_authorised').count(), 1)
        self.assertNotIn('release_invoice', self.client.get('/api/v1' + detail).json()['actions'])
        current = self.client.get('/api/v1' + detail + '/invoice-stations')
        self.assertEqual(current.status_code,200,current.content[:250])
        self.assertEqual(current.json()['station'],'send')
        self.assertEqual(current.json()['send']['sends'],[])

    def test_invited_lead_approves_and_sends_an_assigned_team_members_milestone_invoice(self):
        from apps.identity.team_models import StaffMembership
        from tests.factory_helpers import fixture as milestone
        from tests.process_role_helpers import role_accounts

        data = milestone(username='team-billing-owner', start=False)
        case = data['case']
        users = role_accounts(case)
        lead, member = users['finance_head'], users['finance_member']
        self.client.force_login(users['pmo_head'])
        started = self.post('/work', {'line': 'pmo-finance/v1', 'case_id': str(case.pk),
            'case_revision': rev(case), 'background': True, 'idempotency_key': 'team-invoice-1',
            'intake': {'mode': 'completion', 'coverage_id': data['coverage'].pk, 'handoff_id': data['handoff'].pk}})
        work = FactoryWork.objects.get(pk=started['work_id'])
        self.client.force_login(lead)
        self.post(f'/work/{work.pk}/preparer', {'expected_revision': work.revision,
            'membership_id': StaffMembership.objects.get(user=member, active=True).pk})
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.invoice.actor, member)
        self.assertFalse(can(lead, case, 'factory.manage'))
        self.approve_and_send(lead, member, data['actor'], work)
