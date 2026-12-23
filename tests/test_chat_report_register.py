"""Chidi → Finance Lead selection → native receivables, with only synthetic issues and private storage."""
from datetime import date, datetime, timezone as tz
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone

from apps.agents import assistant, chat_report_intents
from apps.agents.assistant_models import AssistantTurn
from apps.core.models import Audit, Case
from apps.finance import generation, preparation, report_register, revenue
from apps.finance.report_books import Book
from apps.finance.report_calculations import money
from apps.finance.report_models import ReportEdition, ReportInput, ReportPreparation
from apps.identity import teams
from apps.identity.team_models import StaffMembership
from apps.policy import organisation_rules

from . import billing_helpers, settlement_helpers, test_finance_register as fixtures
from .helpers import admit_department, setup_case
from .obligation_helpers import issue_identified


CONVERSATIONS = '/api/v1/assistant/conversations'
TURNS = '/api/v1/assistant/turns'
OPEN = 'Show the invoice register'
NOVEMBER = OPEN + ' for November 2026'
LINK = 'I checked the November 2026 invoice list. Link these invoices'
COVERAGE = 'Review payment coverage'
CONFIRM = ('I checked the November 2026 list. All payments and corrections are recorded here. '
           'I have no separate adjustments to add.')
CHECK = 'Check receivables for November 2026'


def clock(hour, minute):
    # Keep synthetic issue/payment events inside November without editing append-only rows.
    offset = datetime(2026, 11, 30, hour, minute, tzinfo=tz.utc) - datetime.now(tz.utc)
    return patch.object(timezone, 'now', lambda: datetime.now(tz.utc) + offset)


@patch.dict('os.environ', {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': ''})
class RegisterChatTests(TestCase):
    sample = fixtures.CompanyRegisterTests
    post = sample.post
    supply = sample.supply
    url = sample.url
    close_control = sample.close_control

    @classmethod
    def setUpTestData(cls):
        # Same native fixture as CompanyRegisterTests. Only the issue is historical.
        # PostgreSQL checks the staff invitation's validity against CURRENT_TIMESTAMP.
        with clock(22, 40):  # 23:40 Lagos, November 30
            actor, project, coverage, prep, proof = settlement_helpers.fixture()
            cls.project, cls.actor, cls.coverage, cls.proof = project, actor, coverage, proof
            cls.issue = issue_identified(actor, project, settlement_helpers.draft(actor, project, prep), proof)
        cls.admin, cls.case = setup_case(username='register-owner')
        cls.lead, cls.member = admit_department(cls.admin, cls.case, 'finance-lead', member=True)
        organisation_rules.register(cls.admin, cls.case, cls.admin)
        cls.base = f'/api/v1/finance/reports/{cls.case.pk}'
        cls.period = cls.issue.created_at.astimezone(revenue.ZONE).strftime('%Y-%m')
        cls.url_register = cls.base + '/month/' + cls.period + '/invoice-register'

    def setUp(self):
        self.enterContext(patch.object(chat_report_intents, 'today_local', return_value=date(2026, 12, 1)))
        self.sample.setUp(self)
        self.assertEqual(self.period, '2026-11')
        self.number = self.issue.number.number
        self.route = self.open_chat()

    def open_chat(self, case=None):
        options = {'case_id': str(case.pk)} if case else {}
        response = self.post(CONVERSATIONS, agent='chidi', idempotency_key=str(uuid4()), **options)
        self.assertEqual(response.status_code, 200, response.content[:300])
        result = response.json()
        self.assertEqual(result['agent'], 'chidi')
        self.assertEqual(result['scope'], 'project' if case else 'department')
        self.assertEqual(result['case_id'], str((case or self.case).pk))
        return f"{CONVERSATIONS}/{result['conversation_id']}"

    def read(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.content[:300])
        return response.json()

    def send(self, question, *, key=None, tool='register'):
        key = str(key or uuid4())
        response = self.post(self.route + '/messages', text=question, idempotency_key=key)
        self.assertEqual(response.status_code, 202, response.content[:500])
        message = response.json()['message']
        self.assertEqual(message['id'], key)
        self.assertEqual(self.operation(message).get('tool'), tool, question)
        return message

    def operation(self, message):
        return AssistantTurn.objects.get(pk=message['id']).operation or {}

    def finish(self, message):
        if message['status'] == 'queued':
            turn = assistant.claim_turn(message['id'], operational_only=True)
            self.assertIsNotNone(turn)
            self.assertTrue(assistant.answer_claim(turn, 'mock/flash'))
            self.assertFalse(assistant.answer_claim(turn, 'mock/flash'))
            message = self.read(f"{TURNS}/{message['id']}")
        self.assertEqual(message['status'], 'answered', message)
        return message

    def ask(self, question, *, stage=None, tool='register', key=None):
        message = self.finish(self.send(question, key=key, tool=tool))
        if stage:
            self.assertEqual(self.operation(message)['state'].get('stage'), stage, message['answer'])
        self.suggestions = (message.get('result') or {}).get('suggestions', [])
        return message

    def choice(self, label):
        command = self.suggestions[0]
        self.assertTrue(command.startswith(label + ' [review '), command)
        return command

    def preview(self):
        page = self.ask(NOVEMBER, stage='page')
        self.assertIn(self.number, page['answer'])
        preview = self.ask('Select row 1', stage='preview')
        self.assertTrue(preview['result']['suggestions'][0].startswith(LINK + ' [review '))
        return preview

    def second_issue(self):
        with clock(22, 50):
            actor, project, coverage = self.actor, self.project, self.coverage
            body = ('transaction_id,customer,service,contract,period,unit,quantity\n'
                    f'chat-extra-2,{coverage.customer},{coverage.service},{coverage.contract},2026-11,request,8\n')
            usage = billing_helpers.usage(actor, project, coverage, body)
            prep = billing_helpers.prepare(actor, project, coverage, u=usage)
            invoice = settlement_helpers.draft(actor, project, prep, reference='INV-EXAMPLE-2')
            return issue_identified(actor, project, invoice, self.proof)

    def test_receivables_handoff_two_explicit_decisions_and_exactly_once_receipts(self):
        preparation.request_run(self.member, self.case.pk, self.period, 'receivables')
        self.close_control(self.issue.invoice.amount)
        before = self.ask(CHECK, tool='reports')
        self.assertIn(OPEN, before['result']['suggestions'])
        scope = self.operation(before)['state']
        self.assertEqual((scope['kind'], scope['period'], scope['case_id']),
                         ('receivables', self.period, str(self.case.pk)))
        page = self.ask(OPEN, stage='page')
        target = self.operation(page)['state']
        self.assertEqual((target['period'], target['case_id']), (self.period, str(self.case.pk)))
        self.assertIn(self.number, page['answer'])
        row = self.read(self.url_register)['items'][0]
        self.assertNotIn(row['pin'], str(page))
        preview = self.ask('Select ' + self.number, stage='preview')
        self.assertIn(self.number, preview['answer'])
        self.assertIn(money(self.issue.invoice.amount), preview['answer'])
        self.assertTrue(preview['result']['suggestions'][0].startswith(LINK + ' [review '))
        self.assertNotIn(CONFIRM, preview['result']['suggestions'])
        self.assertEqual(report_register.batches(self.case, self.period), (None, None))

        key = uuid4()
        link_command = self.choice(LINK)
        pending = self.send(link_command, key=key)
        self.assertEqual(pending['status'], 'queued')
        self.assertEqual(self.send(link_command, key=key)['id'], pending['id'])
        self.assertEqual(report_register.batches(self.case, self.period), (None, None))
        linked = self.finish(pending)
        self.assertEqual(self.operation(linked)['state']['stage'], 'linked')
        self.assertIn(COVERAGE, linked['result']['suggestions'])
        self.assertIn(CHECK, linked['result']['suggestions'])
        self.assertEqual(self.ask(link_command, key=key)['answer'], linked['answer'])
        self.assertEqual(self.post(self.route + '/messages', text=CONFIRM, idempotency_key=str(key)).status_code, 422)
        # Repeating the same words with a new id must not create a second batch either.
        self.ask(LINK, stage='linked')
        bills, payments = report_register.batches(self.case, self.period)
        self.assertIsNone(payments)
        self.assertEqual(bills.actor_id, self.lead.pk)
        self.assertEqual(bills.records, [{
            'type': 'registered', 'reference': 'Issued ' + self.number, 'invoice': self.number,
            'project_id': str(self.project.pk), 'issue_id': self.issue.pk, 'date': row['date'],
            'customer': self.coverage.customer, 'due': '', 'amount': '', 'tax': '',
        }])
        job = ReportPreparation.objects.get(case=self.case, kind='receivables', period=self.period)
        self.assertEqual((job.actor_id, job.state), (self.lead.pk, 'queued'))
        self.assertFalse(self.read(self.url_register)['confirmed'])

        review = self.ask(COVERAGE, stage='coverage')
        self.assertTrue(review['result']['suggestions'][0].startswith(CONFIRM + ' [review '))
        self.assertFalse(ReportInput.objects.filter(source='settlements').exists())
        key = uuid4()
        coverage_command = self.choice(CONFIRM)
        saved = self.ask(coverage_command, key=key, stage='confirmed')
        self.assertIn(CHECK, saved['result']['suggestions'])
        self.assertEqual(self.ask(coverage_command, key=key)['answer'], saved['answer'])
        self.ask(CONFIRM, stage='confirmed')
        payment = ReportInput.objects.get(source='settlements')
        self.assertEqual(payment.actor_id, self.lead.pk)
        self.assertEqual(payment.records, [{'reference': 'none', 'date': '2026-11-30', 'registered_for': bills.pk}])
        self.assertEqual(ReportInput.objects.filter(source='bills').count(), 1)
        self.assertTrue(self.read(self.url_register)['confirmed'])
        events = Audit.objects.filter(case=self.case, actor=self.lead, action='finance.register_linked').order_by('pk')
        self.assertEqual(list(events.values_list('data', flat=True)), [
            dict(period=self.period, issues=[self.issue.pk], bills=bills.pk, settlements=None, only_recorded=False),
            dict(period=self.period, issues=[], bills=bills.pk, settlements=payment.pk, only_recorded=True),
        ])
        after = self.ask(CHECK, tool='reports')
        result = self.operation(after)['state']
        self.assertEqual((result['kind'], result['period'], result['case_id']),
                         ('receivables', self.period, str(self.case.pk)))
        run = generation.Run(self.case, self.period, 'receivables', self.lead).calculate()
        self.assertTrue(all(check['passed'] for check in run.result['checks']), run.result['checks'])
        self.assertEqual(run.result['debts'][0]['amount'], money(self.issue.invoice.amount))
        self.assertFalse(ReportEdition.objects.exists())

        # A selection is not a report or an issued invoice download.
        for suffix in ('download', 'invoice.pdf'):
            self.assertEqual(self.client.get(f"{TURNS}/{saved['id']}/{suffix}").status_code, 404)
        self.assertTrue(preparation.process())
        job.refresh_from_db()
        self.assertEqual(job.state, 'draft', job.findings)
        draft = self.ask('Show November 2026 receivables', stage='edition', tool='reports')
        link, = [entry['url'] for entry in draft['result']['links'] if entry['download']]
        self.assertEqual(link, f"{TURNS}/{draft['id']}/download")
        file = self.client.get(link)
        self.assertEqual(file.status_code, 200, file.content[:160])
        book = Book(file.content)
        self.assertEqual(book.value('SUMMARY', 'B168'), self.issue.invoice.amount)
        self.assertEqual(book.value('Source bills', 'D3'), self.number)
        self.assertEqual(book.value('Source bills', 'I3'), self.issue.invoice.amount)
        self.assertEqual(book.value('Source bills', 'J3'), self.issue.invoice.reference)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(link).status_code, 404)
        self.client.force_login(self.lead)
        organisation_rules.register(self.admin, self.project, self.admin)
        self.assertEqual(self.client.get(link).status_code, 404)
        for message in (saved, draft):
            hidden = self.read(f"{TURNS}/{message['id']}")
            self.assertEqual(hidden['status'], 'source_changed')
            self.assertIsNone(hidden['result'])
            self.assertIsNone(hidden['answer'])

    def test_selected_project_cash_reopens_only_invoice_linked_forecasts(self):
        self.ask('Prepare November 2026 receivables', tool='reports')
        self.ask('Prepare when the records arrive', tool='reports')
        self.assertTrue(preparation.process())
        self.preview()
        self.ask(self.choice(LINK))
        self.ask(COVERAGE)
        self.ask(self.choice(CONFIRM))
        self.close_control(self.issue.invoice.amount)
        self.assertTrue(preparation.process())
        debt = ReportEdition.objects.get(kind='receivables')
        checked = Audit.objects.get(action='finance.preparation_checked', case=self.case, data__missing=[])
        self.assertEqual(checked.data['registered_invoices'], 1)
        path = self.base + '/edition/' + str(debt.pk)
        draft = self.read(path)
        self.supply('banks','2026-12-01,BANK,Current,150','2026-12')
        self.supply('plan',f'2026-12-01,E1,in,8,Collection,,0,{self.coverage.customer},{self.number}\n'
                    + '\n'.join(f'2027-{m:02d}-01,none,,,,,,' for m in range(1,5)), '2026-12')
        preparation.request_run(self.lead, self.case.pk, '2026-12', 'forecast')
        self.assertTrue(preparation.process())
        forecast = ReportPreparation.objects.get(kind='forecast')
        self.assertEqual(forecast.state, 'waiting')
        for action in ('submitted', 'approved'):
            reply = self.post(path, action=action, pin=draft['pin'], note='Reviewed applied cash')
            self.assertEqual(reply.status_code, 200, reply.content[:180])
            draft = reply.json()
        signed = self.client.get(path + '/file').content
        self.assertTrue(preparation.process())
        forecast.refresh_from_db()
        self.assertEqual(forecast.state, 'draft', forecast.findings)
        first = forecast.edition
        self.assertFalse(generation.outdated(first))
        with clock(22, 55):
            cash, lot = settlement_helpers.receipt(self.actor, self.project)
            settlement_helpers.assign(self.actor, self.project, cash, self.coverage, self.proof)
            forecast.refresh_from_db()
            self.assertEqual(forecast.state, 'draft')
            settlement_helpers.allocate(self.actor, self.project, lot, self.issue, '10', self.proof)
        forecast.refresh_from_db()
        self.assertEqual(forecast.state, 'queued')
        self.assertTrue(generation.outdated(first))
        self.assertTrue(preparation.process())
        forecast.refresh_from_db()
        self.assertEqual(forecast.state, 'waiting')
        self.assertEqual(self.client.get(path + '/file').content, signed)
        self.assertFalse(preparation.process())

    def test_signed_receivables_requires_dated_correction_and_submitted_is_read_only(self):
        selection = self.sample.selection(self)
        response = self.post(self.url_register, **selection)
        self.assertEqual(response.status_code, 201, response.content[:180])
        self.close_control(self.issue.invoice.amount)
        row = self.sample.generate(self, 'receivables', self.period)
        path = self.base + '/edition/' + str(row['id'])
        response = self.post(path, action='submitted', pin=row['pin'], note='Check register and control')
        self.assertEqual(response.status_code, 200, response.content[:180])
        submitted = response.json()
        second = self.second_issue()
        first = self.ask(NOVEMBER, stage='page')
        self.assertIn('under review', first['answer'])
        self.ask('Select ' + second.number.number, stage='page')
        self.assertEqual(ReportInput.objects.filter(source='bills').count(), 1)
        response = self.post(path, action='approved', pin=submitted['pin'], note='Checked previous coverage')
        self.assertEqual(response.status_code, 200, response.content[:180])
        signed = self.client.get(path + '/file').content
        self.assertTrue(signed.startswith(b'PK'))
        self.assertEqual(self.read(f"{TURNS}/{first['id']}")['status'], 'source_changed')
        self.ask(NOVEMBER, stage='page')
        preview = self.ask('Select ' + second.number.number, stage='preview')
        exact = LINK + ' For correction of receivables v1.'
        self.assertTrue(preview['result']['suggestions'][0].startswith(exact + ' [review '))
        self.ask(LINK, stage='preview')
        self.ask(exact.replace('v1', 'v2'), stage='preview')
        self.assertEqual(ReportInput.objects.filter(source='bills').count(), 1)
        self.ask(self.choice(exact), stage='linked')
        self.ask(COVERAGE, stage='coverage')
        self.ask(CONFIRM, stage='coverage')
        checked = self.ask(self.choice(CONFIRM + ' For correction of receivables v1.'), stage='confirmed')
        self.assertIn('Prepare a corrected draft', checked['result']['suggestions'])
        self.assertEqual(ReportEdition.objects.count(), 1)
        self.assertEqual(self.client.get(path + '/file').content, signed)
        self.assertEqual(self.read(path)['state'], 'approved')
        result = self.ask('Prepare a corrected draft', tool='reports')
        self.assertIn('receivables', result['result']['title'].lower() + ' ' + result['answer'].lower())
        self.assertEqual(ReportEdition.objects.count(), 1)

    def test_clarification_no_implicit_consent_and_no_payment_confirmation_from_an_invoice_preview(self):
        first = self.ask(OPEN, stage='period')
        self.assertNotIn(self.number, str(first))
        self.ask('November 2026', stage='page')
        for question in ('Select rows 1, 1', 'Select row 99'):
            with self.subTest(question=question):
                rejected = self.ask(question)
                self.assertNotIn(LINK, rejected['result']['suggestions'])
        self.ask('Select row 1', stage='preview')
        self.assertEqual(self.post(self.route + '/messages', text='yes', idempotency_key=str(uuid4())).status_code, 409)
        self.assertFalse(ReportInput.objects.exists())
        self.preview()
        self.ask(CONFIRM)
        self.assertFalse(ReportInput.objects.exists())
        self.preview()
        self.ask(self.choice(LINK), stage='linked')
        self.ask(COVERAGE, stage='coverage')
        self.assertEqual(self.post(self.route + '/messages', text='yes', idempotency_key=str(uuid4())).status_code, 409)
        self.assertFalse(ReportInput.objects.filter(source='settlements').exists())
        self.assertEqual(Audit.objects.filter(action='finance.register_linked').count(), 1)

    def test_page_numbers_are_local_to_the_list_the_lead_can_see(self):
        newer = self.second_issue()
        # Exercise a real cursor with a two-invoice fixture instead of manufacturing 26 invoices.
        with patch.object(report_register, 'PAGE', 1):
            latest = self.ask(NOVEMBER, stage='page')
            self.assertIn(newer.number.number, latest['answer'])
            self.assertNotIn(self.number, latest['answer'])
            self.assertIn('Older invoices', latest['result']['suggestions'])
            older = self.ask('Older invoices', stage='page')
            self.assertIn(self.number, older['answer'])
            self.assertNotIn(newer.number.number, older['answer'])
            self.assertIn('Latest invoices', older['result']['suggestions'])
            self.assertIn(newer.number.number, self.ask('Latest invoices')['answer'])
            self.ask('Older invoices')
            preview = self.ask('Select row 1', stage='preview')
            self.assertIn(self.number, preview['answer'])
            self.assertNotIn(newer.number.number, preview['answer'])
            self.ask(self.choice(LINK), stage='linked')
        self.assertEqual([row['issue_id'] for row in ReportInput.objects.get().records], [self.issue.pk])
        self.assertEqual([r['state'] for r in self.read(self.url_register)['items']], ['ready', 'linked'])

    def test_new_issue_invalidates_row_numbers_then_exact_range_can_be_linked_once(self):
        page = self.ask(NOVEMBER, stage='page')
        newer = self.second_issue()
        stale = self.read(f"{TURNS}/{page['id']}")
        self.assertEqual(stale['status'], 'source_changed')
        self.assertIsNone(stale['answer'])
        self.assertIsNone(stale['result'])
        refused = self.ask('Select row 1')
        self.assertNotIn(LINK, refused['result']['suggestions'])
        self.assertFalse(ReportInput.objects.exists())
        self.ask(NOVEMBER, stage='page')
        preview = self.ask('Select rows 1-2', stage='preview')
        for number in (newer.number.number, self.number):
            self.assertIn(number, preview['answer'])
        self.ask(self.choice(LINK), stage='linked')
        self.assertEqual([r['issue_id'] for r in ReportInput.objects.get().records], [newer.pk, self.issue.pk])
        self.ask(NOVEMBER, stage='page')
        refused = self.ask('Select row 1')
        self.assertNotIn(LINK, refused['result']['suggestions'])
        self.assertEqual(ReportInput.objects.count(), 1)

    def test_invoice_or_payment_input_changed_after_send_stops_claim_without_losing_manual_rows(self):
        self.preview()
        pending = self.send(self.choice(LINK))
        self.assertEqual(pending['status'], 'queued')
        prior = self.supply('bills', '2026-11-01,M1,Other,R1,2026-11-07,invoice,20,1', self.period)
        self.finish(pending)
        self.assertEqual(ReportInput.objects.get().pk, prior)
        self.assertFalse(Audit.objects.filter(action='finance.register_linked').exists())
        payment = self.supply('settlements', '2026-11-08,C1,Other,R1,receipt,5\n2026-11-30,complete', self.period)
        self.preview()
        linked = self.ask(self.choice(LINK), stage='linked')
        self.assertNotIn(COVERAGE, linked['result']['suggestions'])
        self.assertNotIn(CONFIRM, linked['result']['suggestions'])
        bills, payments = report_register.batches(self.case, self.period)
        self.assertEqual([row['invoice'] for row in bills.records], ['R1', self.number])
        self.assertEqual(payments.pk, payment)
        self.assertEqual(payments.records[0]['reference'], 'C1')
        self.assertFalse(self.read(self.url_register)['can_confirm'])
        run = generation.Run(self.case, self.period, 'receivables', self.lead).calculate()
        self.assertEqual({r['invoice']: r['amount'] for r in run.result['debts']}['R1'], '16.00')

    def test_coverage_preview_cannot_replace_an_intervening_payment_file(self):
        self.preview()
        self.ask(self.choice(LINK))
        self.ask(COVERAGE, stage='coverage')
        pending = self.send(self.choice(CONFIRM))
        self.assertEqual(pending['status'], 'queued')
        manual = self.supply('settlements', '2026-11-08,C1,Other,R1,receipt,5', self.period)
        self.finish(pending)
        self.assertEqual(ReportInput.objects.get(source='settlements').pk, manual)
        self.assertFalse(self.read(self.url_register)['confirmed'])
        self.assertEqual(Audit.objects.filter(action='finance.register_linked').count(), 1)

    def test_every_linked_invoice_must_be_reviewed_before_payment_coverage(self):
        newer = self.second_issue()
        self.ask(NOVEMBER)
        self.ask('Select rows 1, 2', stage='preview')
        self.ask(self.choice(LINK), stage='linked')
        with patch.object(report_register, 'PAGE', 1):
            self.ask(NOVEMBER, stage='page')
            first = self.ask(COVERAGE, stage='coverage')
            self.assertIn(newer.number.number, first['answer'])
            self.assertNotIn(self.number, first['answer'])
            self.assertIn('Next linked invoices', first['result']['suggestions'])
            self.assertNotIn(CONFIRM, first['result']['suggestions'])
            self.assertEqual(self.send(CONFIRM)['status'], 'answered')
            self.assertFalse(ReportInput.objects.filter(source='settlements').exists())
            final = self.ask('Next linked invoices', stage='coverage')
            self.assertIn(self.number, final['answer'])
            self.assertTrue(final['result']['suggestions'][0].startswith(CONFIRM + ' [review '))
            self.ask(self.choice(CONFIRM), stage='confirmed')
        self.assertTrue(self.read(self.url_register)['confirmed'])

    def test_applied_payment_arriving_during_review_requires_a_fresh_reading(self):
        self.preview()
        self.ask(self.choice(LINK))
        previous = self.ask(COVERAGE, stage='coverage')
        pending = self.send(self.choice(CONFIRM))
        self.assertEqual(pending['status'], 'queued')
        with clock(22, 55):
            self.sample.pay(self)
        stopped = self.finish(pending)
        self.assertEqual(stopped['result']['status'], 'Check again')
        self.assertFalse(ReportInput.objects.filter(source='settlements').exists())
        self.assertEqual(self.read(f"{TURNS}/{previous['id']}")['status'], 'source_changed')
        self.ask(NOVEMBER, stage='page')
        latest = self.ask(COVERAGE, stage='coverage')
        self.assertIn('Applied NGN 10.00', latest['answer'])
        self.ask(self.choice(CONFIRM), stage='confirmed')
        run = generation.Run(self.case, self.period, 'receivables', self.lead).calculate()
        self.assertEqual(run.result['debts'][0]['amount'], money(self.issue.invoice.amount - 10))
        self.assertEqual([entry['amount'] for entry in run.rows['settlements']], ['10.00'])

    def test_existing_manual_reference_prevents_double_counting_an_issued_invoice(self):
        prior = self.supply('bills', f'2026-11-01,M1,Other,{self.number},2026-11-02,invoice,10,0', self.period)
        self.assertEqual(self.read(self.url_register)['items'][0]['state'], 'overlap')
        self.ask(NOVEMBER, stage='page')
        rejected = self.ask('Select row 1')
        self.assertNotIn(LINK, rejected['result']['suggestions'])
        self.assertEqual(ReportInput.objects.get().pk, prior)
        self.assertFalse(Audit.objects.filter(action='finance.register_linked').exists())

    def test_project_chats_cannot_act_on_company_invoices_or_switch_workspace_on_handoff(self):
        self.route = self.open_chat(self.case)
        declined = self.ask(NOVEMBER)
        self.assertNotIn(self.number, str(declined))
        self.assertNotIn(LINK, declined['result']['suggestions'])
        other = Case.objects.create(tenant=self.case.tenant, kind='project', title='Other project', synthetic=True)
        self.route = self.open_chat(other)
        self.assertNotIn(self.number, str(self.ask(NOVEMBER)))
        self.assertFalse(ReportInput.objects.exists())
        self.route = self.open_chat(self.project)
        self.preview()
        linked = self.ask(self.choice(LINK), stage='linked')
        self.assertEqual(ReportInput.objects.get().case_id, self.project.pk)
        self.assertIn(CHECK, linked['result']['suggestions'])
        recheck = self.ask(CHECK, tool='reports')
        state = self.operation(recheck)['state']
        self.assertEqual((state['kind'], state['case_id'], state['period']),
                         ('receivables', str(self.project.pk), self.period))

    def test_member_cannot_read_the_lead_register_or_another_persons_turn(self):
        page = self.ask(NOVEMBER, stage='page')
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(f"{TURNS}/{page['id']}").status_code, 404)
        self.assertEqual(self.client.get(self.route + '?compact=1').status_code, 404)
        self.route = self.open_chat()
        declined = self.ask(NOVEMBER)
        self.assertNotIn(self.number, str(declined))
        self.assertNotIn(self.coverage.customer, str(declined))
        self.assertNotIn(LINK, declined['result']['suggestions'])
        self.assertFalse(ReportInput.objects.exists())

    def test_moving_company_home_redacts_old_turns_replays_and_pending_choices(self):
        preview = self.preview()
        organisation_rules.register(self.admin, self.project, self.admin)
        history = self.read(self.route + '?compact=1')
        self.assertEqual(len(history['messages']), 2)
        self.assertNotIn(self.number, str(history))
        self.assertNotIn(self.coverage.customer, str(history))
        reread = self.read(f"{TURNS}/{preview['id']}")
        replay = self.send('Select row 1', key=preview['id'])
        for item in [*history['messages'], reread, replay]:
            self.assertEqual(item['status'], 'source_changed')
            self.assertIsNone(item['answer'])
            self.assertIsNone(item['result'])
            self.assertEqual(item['sources'], [])
        self.assertNotIn(self.number, str(self.ask(self.choice(LINK))))
        self.assertFalse(ReportInput.objects.exists())

    def test_role_loss_between_confirmation_and_claim_blocks_write_and_all_private_history(self):
        proposal = self.preview()
        pending = self.send(self.choice(LINK))
        self.assertEqual(pending['status'], 'queued')
        role = StaffMembership.objects.get(case=self.case, user=self.lead, active=True)
        teams.revoke(self.admin, self.case.pk, role.pk, 'End the synthetic Finance Lead appointment')
        claim = assistant.claim_turn(pending['id'], operational_only=True)
        self.assertTrue(assistant.answer_claim(claim, 'mock/flash'))
        claim.refresh_from_db()
        self.assertEqual(claim.status, 'held')
        self.assertEqual(self.client.get(self.route + '?compact=1').status_code, 404)
        self.assertEqual(self.client.get(f"{TURNS}/{proposal['id']}").status_code, 404)
        replay = self.post(self.route + '/messages', text=LINK, idempotency_key=pending['id'])
        self.assertEqual(replay.status_code, 404)
        self.assertFalse(ReportInput.objects.exists())
        self.assertFalse(Audit.objects.filter(action='finance.register_linked').exists())
