"""Chidi's posted-sales review through the real assistant endpoints and Finance services.

The posted lines are synthetic. The native fixture replaces external file storage
only. No live provider, language model, cash receipt or customer contact is needed.
"""
import json
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from adapters import case_uploads
from apps.agents import assistant, chat_operations
from apps.agents.assistant_models import AssistantConversation, AssistantTurn
from apps.agents.models import CaseUpload
from apps.core.models import Audit, Case
from apps.finance import generation, ledger_layout, ledger_sales, report_inputs
from apps.finance.report_books import Book
from apps.finance.report_layout import Layout
from apps.finance.report_models import ReportAction, ReportEdition, ReportInput, ReportLedgerSource
from apps.identity import teams
from apps.identity.team_models import StaffMembership
from . import test_ledger_sales as native
from .test_intuit_connection import ORIGIN


CHATS = '/api/v1/assistant/conversations'
TURNS = '/api/v1/assistant/turns'
OPEN = 'Review posted sales for January 2026'
UNITS = 'Review posted sales for business units for January 2026'
CHECK = 'Check this sales sheet'
REASON = 'Checked against the January delivery log GL-45'
NOTE = 'Review note: ' + REASON
SAVE = 'I reviewed all January 2026 sales postings. Save this breakdown'
RECHECK = 'Check report inputs again'
CUSTOMER = 'Private sheet customer 91'
DESCRIPTION = 'Private worksheet-only note'


@override_settings(CSRF_TRUSTED_ORIGINS=[ORIGIN])
@patch.dict('os.environ', {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': ''})
class LedgerSalesChat(TestCase):
    # Same Finance Lead grant, registered company layout + reconciled January
    # journal debit/credit as the native sales endpoint's PostgreSQL tests.
    sample = native.PostedSales
    fixtures_class = sample.fixtures_class
    setUpTestData = classmethod(sample.setUpTestData.__func__)
    post, url, supply = sample.post, sample.url, sample.supply
    snapshot, preview = sample.snapshot, sample.preview
    operating, finances, generate = sample.operating, sample.finances, sample.generate
    approved_report = sample.approved_report

    def setUp(self):
        self.sample.setUp(self)
        self.open_chat()

    def open_chat(self, case=None):
        extra = {'case_id': str(case.pk)} if case else {}
        response = self.post(CHATS, agent='chidi', idempotency_key=str(uuid4()), **extra)
        self.assertEqual(response.status_code, 200, response.content[:300])
        room = response.json()
        self.assertEqual(room['scope'], 'project' if case else 'department')
        self.route = f"{CHATS}/{room['conversation_id']}"
        return AssistantConversation.objects.get(pk=room['conversation_id'])

    def get_json(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.content[:180])
        return response.json()

    def operation(self, message):
        return AssistantTurn.objects.get(pk=message['id']).operation or {}

    def send(self, text, *, files=None, key=None, tool='ledger_sales'):
        key = str(key or uuid4())
        response = self.post(self.route + '/messages', text=text, idempotency_key=key, file_upload_ids=files or [])
        self.assertEqual(response.status_code, 202, response.content[:350])
        message = response.json()['message']
        self.assertEqual(message['id'], key)
        self.assertEqual(self.operation(message).get('tool'), tool, text)
        return message

    def finish(self, message):
        if message['status'] == 'queued':
            turn = assistant.claim_turn(message['id'], operational_only=True)
            self.assertIsNotNone(turn)
            self.assertTrue(assistant.answer_claim(turn, 'mock/flash'))
            self.assertFalse(assistant.answer_claim(turn, 'mock/flash'))
            message = self.get_json(f"{TURNS}/{message['id']}")
        self.assertEqual(message['status'], 'answered', message)
        operation = self.operation(message)
        if operation['tool'] == 'ledger_sales':
            for private in (CUSTOMER, DESCRIPTION, 'Second private buyer', 'person@example.com', 'Private account 401'):
                self.assertNotIn(private, str(message))
                self.assertNotIn(private, str(operation))
        return message

    def ask(self, text, *, stage=None, **options):
        message = self.send(text, **options)
        if options.get('files'):
            self.assertEqual(message['status'], 'queued')
        message = self.finish(message)
        if stage:
            self.assertEqual(self.operation(message)['state'].get('stage'), stage, message['answer'])
        self.suggestions = message['result']['suggestions']
        return message

    def download(self, message):
        path, = [item['url'] for item in message['result']['links'] if item['download']]
        self.assertEqual(path, f"{TURNS}/{message['id']}/download")
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.content[:180])
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('.xlsx', response['Content-Disposition'])
        self.assertEqual(list(Book(response.content).paths), [ledger_sales.SHEET])
        rows = report_inputs.read_rows('sales', SimpleUploadedFile('sales.xlsx', response.content),
                                       response.content, headings=ledger_sales.COLUMNS)
        self.assertEqual(tuple(rows[0]), ledger_sales.COLUMNS)
        self.assertEqual([row[4] for row in rows[1:]], ['1100.00', '-100.00'])
        self.assertTrue(all(not row[-1] for row in rows[1:]))
        return rows

    def reviewed(self, message):
        rows = self.download(message)
        for row in rows[1:]:
            self.assertEqual(row[5:8], ['', '', ''])
            row[5:8] = [CUSTOMER, 'verification', 'BaaS']
        rows[1][-2:] = ['Finance-1', DESCRIPTION]
        return rows

    def upload(self, rows):
        workbook = Layout()
        for i, cols in enumerate(rows, 1):
            workbook.row(ledger_sales.SHEET, i, cols, i == 1)
        file = SimpleUploadedFile('sales-reviewed.xlsx', workbook.render())
        response = self.client.post(f'/api/v1/cases/{self.case.pk}/files', {'file': file})
        self.assertEqual(response.status_code, 200, response.content[:200])
        return response.json()['upload_id']

    def proposal(self, prompt=OPEN):
        sheet = self.ask(prompt, stage='sheet')
        self.assertEqual(sheet['result']['upload_case_id'], str(self.case.pk))
        self.ask(CHECK, files=[self.upload(self.reviewed(sheet))], stage='note')
        return self.ask(NOTE, stage='confirm')

    def pending_save(self, phrase=SAVE):
        self.command = self.suggestions[0]
        self.assertTrue(self.command.startswith(phrase + ' [review '))
        pending = self.send(self.command)
        self.assertEqual(pending['status'], 'queued', pending)
        return pending

    def stale(self, message):
        row = self.get_json(f"{TURNS}/{message['id']}")
        self.assertEqual(row['status'], 'source_changed')
        self.assertIsNone(row['answer'])
        self.assertIsNone(row['result'])
        self.assertEqual(row['file_upload_ids'], [])
        self.assertEqual(self.client.get(f"{TURNS}/{message['id']}/download").status_code, 404)

    def test_sheet_split_credit_explicit_attestation_one_receipt_and_report_handoff(self):
        self.ask('Show the sales review sheet', stage='period')
        sheet = self.ask('January 2026', stage='sheet')
        self.assertEqual(sheet['result']['upload_case_id'], str(self.case.pk))
        rows = self.reviewed(sheet)
        event = Audit.objects.get(case=self.case, action='finance.sales_sheet_downloaded')
        self.assertEqual(event.actor_id, self.lead.pk)
        self.assertFalse(event.data['descriptions'])
        rows[1][9] = '900.00'
        split = rows[1].copy()
        split[5:8] = ['Second private buyer', 'inward', 'Bank']
        split[9] = '200.00'
        rows.append(split)
        upload = self.upload(rows)
        note = self.ask(CHECK, stage='note', files=[upload])
        self.assertIn('NGN 1,000.00', note['answer'])
        self.assertIn('3 shares', note['answer'])
        self.assertEqual(note['file_upload_ids'], [upload])
        self.assertNotIn(SAVE, note['result']['suggestions'])
        self.ask('yes', stage='note')
        self.assertFalse(ReportInput.objects.exists())
        proposal = self.ask(NOTE, stage='confirm')
        self.assertIn(REASON, proposal['answer'])
        self.assertTrue(proposal['result']['suggestions'][0].startswith(SAVE + ' [review '))
        self.assertEqual(self.post(self.route + '/messages', text='yes', idempotency_key=str(uuid4())).status_code, 409)
        pending = self.pending_save()
        self.assertFalse(ReportInput.objects.exists())
        saved = self.finish(pending)
        self.assertEqual(self.operation(saved)['state']['stage'], 'saved')
        self.assertIn(RECHECK, saved['result']['suggestions'])
        self.assertEqual(self.ask(self.command, key=saved['id'])['answer'], saved['answer'])
        self.assertIsNone(assistant.claim_turn(saved['id']))
        decision = ReportLedgerSource.objects.select_related('batch').get()
        self.assertEqual((decision.reason, decision.reading_id), (REASON, self.read.pk))
        batch = decision.batch
        self.assertEqual((batch.actor_id, batch.case_id, batch.period, batch.source, batch.version),
                         (self.lead.pk, self.case.pk, '2026-01', 'sales', 1))
        self.assertEqual([row['posted_amount'] for row in batch.records], ['900.00', '-100.00', '200.00'])
        self.assertEqual(batch.records[0]['classification_ref'], 'Finance-1')
        self.assertEqual(batch.records[0]['customer'], CUSTOMER)
        self.assertFalse(any(row['quantity'] or row['rate'] for row in batch.records))
        self.assertNotIn(DESCRIPTION, str(batch.records))
        self.assertEqual(Audit.objects.filter(action='finance.ledger_schedule_confirmed').count(), 1)
        self.assertFalse(ReportEdition.objects.exists())
        self.stale(sheet)
        self.stale(proposal)
        for kind in ('accounts', 'units'):
            run = generation.Run(self.case, '2026-01', kind, self.lead).calculate()
            self.assertEqual(run.result['ledger_sources']['sales']['reading'], self.read.pk)
            self.assertEqual(run.rows['sales'], batch.records)
        reading = self.ask(RECHECK, tool='reports')
        state = self.operation(reading)['state']
        self.assertEqual((state['kind'], state['period'], state['case_id']), ('accounts', '2026-01', str(self.case.pk)))

    def test_units_ledger_handoff_and_other_tools_stay_distinct(self):
        ledger = 'Review ledger proposals for January 2026 business-unit financials'
        menu = self.ask(ledger, stage='ledger', tool='reports')
        self.assertEqual(self.operation(menu)['state']['kind'], 'units')
        self.assertIn('Review posted sales', menu['result']['suggestions'])
        sheet = self.ask('Review posted sales', stage='sheet')
        state = self.operation(sheet)['state']
        self.assertEqual((state['kind'], state['period'], state['case_id']), ('units', '2026-01', str(self.case.pk)))
        room = self.open_chat(self.case)
        direct = self.ask(UNITS, stage='sheet')
        state = self.operation(direct)['state']
        self.assertEqual(state['kind'], 'units')
        self.assertEqual(direct['result']['upload_case_id'], str(self.case.pk))
        for question, expected in [(RECHECK, 'reports'), (ledger, 'reports'), ('Review my invoices', 'lines'),
                                   ('Record service activity', 'lines'), ('Show the invoice register', 'register')]:
            self.assertEqual(chat_operations._route(room, question, 'ledger_sales', state, []), expected, question)
        self.assertNotEqual(chat_operations._route(room, SAVE, '', {}, []), 'ledger_sales')
        room.persona = 'tola'
        self.assertNotEqual(chat_operations._route(room, OPEN, '', {}, []), 'ledger_sales')
        self.assertFalse(ReportInput.objects.exists())

    def test_bad_or_incomplete_shares_never_reach_attestation_and_can_be_corrected(self):
        sheet = self.ask(OPEN, stage='sheet')
        rows = self.reviewed(sheet)
        for row, field, value in [(1, 5, ''), (1, 9, '1099.99'), (2, 9, '100.00'), (1, 11, 'unknown')]:
            with self.subTest(row=row, field=field):
                changed = [r.copy() for r in rows]
                changed[row][field] = value
                result = self.ask(CHECK, files=[self.upload(changed)], stage='sheet')
                self.assertEqual(result['result']['upload_case_id'], str(self.case.pk))
                self.assertNotIn(SAVE, result['result']['suggestions'])
        self.ask(CHECK, files=[self.upload(rows[:2])], stage='sheet')
        self.ask(CHECK, files=[self.upload(rows), self.upload(rows[:2])], stage='sheet')
        self.ask(CHECK, files=[self.upload(rows)], stage='note')
        for command in ('Review note: yes', 'Reference: ' + SAVE, SAVE):
            note = self.ask(command, stage='note')
            self.assertNotIn(SAVE, note['result']['suggestions'])
        self.ask(NOTE, stage='confirm')
        self.ask('Change review note', stage='note')
        self.ask('Reference: GL-44 and invoices', stage='confirm')
        self.ask('Cancel', stage='cancelled')
        self.assertFalse(ReportInput.objects.exists())
        self.assertFalse(ReportLedgerSource.objects.exists())

    def test_private_file_ownership_project_boundary_and_member_restrictions(self):
        sheet = self.ask(OPEN, stage='sheet')
        rows = self.reviewed(sheet)
        self.client.force_login(self.admin)
        other_file = self.upload(rows)
        self.client.force_login(self.lead)
        response = self.post(self.route + '/messages', text=CHECK, idempotency_key=str(uuid4()),
                             file_upload_ids=[other_file])
        self.assertEqual(response.status_code, 422)
        self.assertEqual(AssistantTurn.objects.count(), 1)
        self.client.force_login(self.member)
        path = f"{TURNS}/{sheet['id']}"
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get(path + '/download').status_code, 404)
        self.open_chat()
        denied = self.ask(OPEN, stage='denied')
        self.client.force_login(self.lead)
        self.open_chat(Case.objects.create(tenant=self.case.tenant, kind='project', title='Other project', synthetic=True))
        foreign = self.ask(OPEN, stage='denied')
        for reply in (denied, foreign):
            self.assertFalse(reply['result']['links'])
            self.assertFalse(reply['result']['upload_case_id'])
            self.assertFalse(reply['sources'])
            self.assertEqual(self.client.get(f"{TURNS}/{reply['id']}/download").status_code, 404)
        self.assertFalse(ReportInput.objects.exists())

    def test_missing_reading_and_open_period_never_allow_a_save(self):
        missing = self.ask('Review posted sales for February 2026', stage='blocked')
        self.assertFalse(missing['result']['upload_case_id'])
        self.assertFalse(any(link['download'] for link in missing['result']['links']))
        self.assertEqual(self.client.get(f"{TURNS}/{missing['id']}/download").status_code, 404)
        self.snapshot(complete=False)
        sheet = self.ask(OPEN, stage='sheet')
        self.assertEqual(sheet['result']['status'], 'Open period')
        self.assertFalse(sheet['result']['upload_case_id'])
        upload = self.upload(self.reviewed(sheet))
        response = self.post(self.route + '/messages', text=CHECK, idempotency_key=str(uuid4()), file_upload_ids=[upload])
        self.assertEqual(response.status_code, 422)
        self.ask(SAVE, stage='sheet')
        self.assertFalse(ReportInput.objects.exists())

    def stopped(self, pending, proposal):
        result = self.finish(pending)
        self.assertEqual(result['result']['status'], 'Check again')
        self.assertFalse(ReportLedgerSource.objects.exists())
        self.assertFalse(Audit.objects.filter(action='finance.ledger_schedule_confirmed').exists())
        self.stale(proposal)

    def test_new_reading_while_save_queued_redacts_stale_sources_and_replay(self):
        proposal = self.proposal()
        pending = self.pending_save()
        self.snapshot(changed=True)
        self.stopped(pending, proposal)
        history = self.get_json(self.route + '?compact=1')['messages']
        self.assertEqual(len(history), 4)
        self.assertNotIn(REASON, json.dumps([row.get('answer') for row in history]))
        for row in history[:3]:
            self.assertEqual(row['status'], 'source_changed')
            self.assertFalse(row['sources'])
            self.assertFalse(row['file_upload_ids'])
        replay = self.send(OPEN, key=history[0]['id'])
        self.assertEqual(replay['status'], 'source_changed')
        self.stale(replay)
        self.assertFalse(ReportInput.objects.exists())
        fresh = self.ask(OPEN, stage='sheet')
        self.assertEqual(fresh['result']['upload_case_id'], str(self.case.pk))

    def test_prior_manual_sales_arriving_during_review_are_never_overwritten(self):
        proposal = self.proposal()
        pending = self.pending_save()
        prior = self.supply('sales', '2026-01-03,SALE1,Example,baas,verification,BaaS,10,100,')
        self.stopped(pending, proposal)
        self.assertEqual(ReportInput.objects.get().pk, prior)

    def test_new_layout_invalidates_a_pending_review(self):
        proposal = self.proposal()
        pending = self.pending_save()
        ledger_layout.register(self.case, self.reference.company, dict(self.reference.rows, sha256='a' * 64),
                               actor=self.lead)
        self.stopped(pending, proposal)
        self.assertFalse(ReportInput.objects.exists())

    def test_worker_rechecks_unchanged_length_but_replaced_file_content(self):
        proposal = self.proposal()
        upload = CaseUpload.objects.get(pk=self.operation(proposal)['state']['file']['id'])
        pending = self.pending_save()
        # Simulate a damaged object in the fixture's storage adapter without
        # changing the recorded size, owner, digest or review in PostgreSQL.
        raw = case_uploads.read(upload)
        case_uploads.put(upload.key, bytes([raw[0] ^ 1]) + raw[1:])
        blocked = self.finish(pending)
        self.assertEqual(self.operation(blocked)['state']['stage'], 'changed')
        self.assertFalse(ReportInput.objects.exists())
        self.assertFalse(ReportLedgerSource.objects.exists())
        self.assertFalse(Audit.objects.filter(action='finance.ledger_schedule_confirmed').exists())

    def test_disconnected_books_remove_download_and_stop_pending_confirmation(self):
        proposal = self.proposal()
        sheet = self.get_json(self.route + '?compact=1')['messages'][0]
        pending = self.pending_save()
        self.consent.status = 'disconnected'
        self.consent.save(update_fields=['status'])
        self.stopped(pending, proposal)
        self.stale(sheet)
        self.assertFalse(ReportInput.objects.exists())

    def test_role_revoked_before_worker_claim_holds_request_and_hides_history(self):
        proposal = self.proposal()
        pending = self.pending_save()
        role = StaffMembership.objects.get(case=self.case, user=self.lead, active=True)
        teams.revoke(self.admin, self.case.pk, role.pk, 'End the synthetic Finance Lead appointment')
        turn = assistant.claim_turn(pending['id'], operational_only=True)
        self.assertTrue(assistant.answer_claim(turn, 'mock/flash'))
        turn.refresh_from_db()
        self.assertEqual(turn.status, 'held')
        self.assertEqual(self.client.get(self.route + '?compact=1').status_code, 404)
        self.assertEqual(self.client.get(f"{TURNS}/{proposal['id']}").status_code, 404)
        self.assertFalse(ReportInput.objects.exists())
        self.assertFalse(ReportLedgerSource.objects.exists())

    def test_shared_sales_also_check_the_sibling_report_and_submitted_copy(self):
        self.finances()
        proposal = self.proposal()
        pending = self.pending_save()
        units = self.generate('units')
        self.stopped(pending, proposal)
        sheet = self.ask(UNITS, stage='sheet')
        path = self.base + '/edition/' + str(units['id'])
        submitted = self.post(path, pin=units['pin'], action='submitted', note='Submit the unit breakdown')
        self.assertEqual(submitted.status_code, 200, submitted.content[:180])
        self.stale(sheet)
        held = self.ask(UNITS, stage='sheet')
        self.assertEqual(held['result']['status'], 'Submitted for review')
        self.assertFalse(held['result']['upload_case_id'])
        self.assertEqual(ReportInput.objects.get(source='sales').version, 1)

    def test_approved_edition_needs_exact_correction_and_signed_bytes_stay_unchanged(self):
        origin, path = self.approved_report()
        signed = self.client.get(path + '/file').content
        original = ReportInput.objects.get(source='sales')
        proposal = self.proposal()
        correction = SAVE + ' for correction of management accounts v1'
        self.assertTrue(proposal['result']['suggestions'][0].startswith(correction + ' [review '))
        self.assertNotIn(SAVE, proposal['result']['suggestions'])
        self.ask(SAVE, stage='confirm')
        self.ask(correction.replace('v1', 'v2'), stage='confirm')
        self.assertFalse(ReportLedgerSource.objects.exists())
        saved = self.finish(self.pending_save(correction))
        self.assertEqual(self.operation(saved)['state']['stage'], 'saved')
        decision = ReportLedgerSource.objects.get()
        self.assertEqual((decision.reading_id, decision.batch.version), (self.read.pk, 2))
        self.assertEqual(ReportInput.objects.filter(source='sales').count(), 2)
        self.assertEqual(ReportInput.objects.get(pk=original.pk).records, original.records)
        audit = Audit.objects.get(action='finance.ledger_schedule_confirmed')
        self.assertEqual(audit.data['corrects'], str(origin['id']))
        self.assertEqual(ReportEdition.objects.count(), 1)
        self.assertEqual(ReportAction.objects.filter(action='approved').count(), 1)
        self.assertEqual(self.client.get(path + '/file').content, signed)
        self.assertEqual(self.get_json(path)['state'], 'approved')
