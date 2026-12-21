"""Signed Finance schedules through the real Chidi and ledger services, with synthetic books."""
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings

from apps.agents import assistant, chat_operations, chat_report_ledger as ledger, chat_reports as chat
from apps.agents.assistant_models import AssistantConversation
from apps.core.models import Audit
from apps.finance.report_models import ReportAction, ReportEdition, ReportInput, ReportPreparation
from . import test_chat_report_ledger as review, test_ledger_sales as sales


OPEN = 'Review ledger proposals for January 2026 management accounts'
CHOICES = 'Map account 501 to baas_cost for BaaS; map account 502 to rent for SaaS; map account 503 to payroll'
CONFIRM = 'Confirm ledger correction for v1'
NOTE = 'Checked with the January payroll and cost schedules'


@override_settings(CSRF_TRUSTED_ORIGINS=[review.ORIGIN])
class LedgerCorrections(TestCase):
    fixtures_class = sales.PostedSales.fixtures_class
    setUpTestData = classmethod(fixtures_class.setUpTestData.__func__)
    post = fixtures_class.post
    url = fixtures_class.url
    supply = fixtures_class.supply
    operating = fixtures_class.operating
    finances = fixtures_class.finances
    generate = fixtures_class.generate
    snapshot = sales.PostedSales.snapshot
    preview = sales.PostedSales.preview
    approved_report = sales.PostedSales.approved_report
    ask = review.LedgerReviewTests.ask

    def setUp(self):
        sales.PostedSales.setUp(self)
        self.chat = AssistantConversation.objects.create(case=self.case, actor=self.lead, persona='chidi')
        self.staff = AssistantConversation.objects.create(case=self.case, actor=self.member, persona='chidi')

    def message(self, question, *, worker=False):
        turn = assistant.reserve(self.lead, self.chat.pk, uuid4(), question)
        self.assertEqual(turn.operation['tool'], 'reports', question)
        if worker:
            self.assertEqual(turn.status, 'queued')
            claim = assistant.claim_turn(turn.pk)
            self.assertTrue(assistant.answer_claim(claim, 'mock/flash'))
            self.assertFalse(assistant.answer_claim(claim, 'mock/flash'))
            turn.refresh_from_db()
        self.assertEqual(turn.status, 'answered', question)
        self.assertTrue(chat_operations.verified(turn), turn.answer)
        return turn

    def test_versioned_confirmation_writes_one_source_and_keeps_the_signed_workbook(self):
        report, path = self.approved_report()
        publication = self.client.get(path + '/file')
        self.assertEqual(publication.status_code, 200)
        sales_id = ReportInput.objects.get(source='sales').pk
        menu = self.message(OPEN)
        choices = menu.operation['result']['suggestions']
        for suggestion in ('Review posted sales', 'Review expense schedule', 'Recheck signed sources'):
            self.assertIn(suggestion, choices)
        self.assertNotIn(ledger.REFRESH, choices)
        self.message('Review expense schedule')
        self.message(CHOICES)
        self.message(ledger.PREVIEW)
        proposal = self.message(NOTE)
        state = proposal.operation['state']
        self.assertEqual((state['corrects'], state['version']), (str(report['id']), 1))
        self.assertIn('Signed report v1', proposal.answer)
        self.assertIn(CONFIRM, proposal.operation['result']['suggestions'])
        self.assertNotIn(ledger.CONFIRM, proposal.operation['result']['suggestions'])
        for phrase in ('Yes', ledger.CONFIRM, 'Confirm ledger correction for v2', CONFIRM + '?'):
            with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
                self.message(phrase)
        sheet = self.message('Download review sheet')
        self.assertIn(CONFIRM, sheet.operation['result']['suggestions'])
        self.assertTrue(chat.download(self.chat, sheet.operation['state'])[1])
        self.assertEqual(ReportInput.objects.filter(source='costs').count(), 1)
        saved = self.message(chat_operations.review_command(sheet), worker=True)
        self.assertIn('Prepare a corrected draft', saved.operation['result']['suggestions'])
        batch = ReportInput.objects.get(pk=saved.operation['state']['batch'])
        self.assertEqual((batch.source, batch.version, batch.actor), ('costs', 2, self.lead))
        self.assertEqual((batch.ledger_source.reason, batch.ledger_source.reading), (NOTE, self.read))
        self.assertEqual(ReportInput.objects.get(source='sales').pk, sales_id)
        audit = Audit.objects.get(action='finance.ledger_schedule_confirmed')
        self.assertEqual(audit.data['corrects'], str(report['id']))
        self.assertFalse(chat_operations.verified(proposal))
        self.assertFalse(chat.current(self.chat, dict(saved.operation['state'], version=2)))
        self.assertEqual(self.client.get(path + '/file').content, publication.content)
        self.assertEqual(self.client.get(path).json()['state'], 'approved')
        self.assertEqual(ReportEdition.objects.count(), 1)
        self.assertEqual(ReportAction.objects.count(), 2)
        self.assertFalse(ReportPreparation.objects.exists())

    def test_submitted_schedule_is_read_only_and_signed_refresh_needs_a_separate_request(self):
        self.finances()
        draft = self.generate('accounts')
        path = self.base + '/edition/' + str(draft['id'])
        submitted = self.post(path, pin=draft['pin'], action='submitted', note='Check January close')
        self.assertEqual(submitted.status_code, 200)
        page = self.ask('Review expense schedule', self.ask(OPEN))
        self.assertEqual(page.status, 'Read only')
        self.assertFalse(self.ask(CHOICES, page).state['selection'])
        self.assertNotIn('corrects', page.state)
        self.assertNotIn(ledger.CONFIRM_READ, self.ask(ledger.REFRESH, page).suggestions)
        approved = self.post(path, pin=submitted.json()['pin'], action='approved', note='January close')
        self.assertEqual(approved.status_code, 200)
        self.assertFalse(chat.current(self.chat, page.state))
        held = self.ask('Refresh ledger proposals for January 2026 management accounts')
        self.assertEqual(held.state['corrects'], str(draft['id']))
        self.assertIn('Recheck signed sources', held.suggestions)
        self.assertNotIn(ledger.CONFIRM_READ, held.suggestions)
        self.assertIn('Recheck signed sources', self.ask(ledger.CONFIRM_READ, held).suggestions)
        self.assertFalse(ReportPreparation.objects.exists())

    def test_changed_reading_edition_or_authority_invalidates_the_correction(self):
        report, _ = self.approved_report()
        page = self.ask('Review expense schedule', self.ask(OPEN))
        proposal = self.ask(NOTE, self.ask(ledger.PREVIEW, self.ask(CHOICES, page)))
        self.assertTrue(chat.needs_worker(self.chat, CONFIRM, proposal.state))
        self.assertFalse(chat.current(self.staff, proposal.state))
        self.assertEqual(self.ask(OPEN, who=self.staff).status, 'Access required')
        for change in (dict(corrects=str(report['id'] + 1)), dict(version=2)):
            altered = dict(proposal.state, **change)
            self.assertFalse(chat.current(self.chat, altered))
            with self.assertRaises(PermissionDenied):
                chat.download(self.chat, altered)
        self.snapshot(changed=True)
        self.assertFalse(chat.current(self.chat, proposal.state))
        self.assertEqual(self.ask(CONFIRM, proposal).status, 'Check current records')
        self.assertEqual(ReportInput.objects.filter(source='costs').count(), 1)
        self.assertFalse(Audit.objects.filter(action='finance.ledger_schedule_confirmed').exists())

    def test_incomplete_reading_does_not_offer_posted_sales_or_a_schedule_change(self):
        self.approved_report()
        self.snapshot(complete=False)
        menu = self.ask(OPEN)
        self.assertNotIn('Review posted sales', menu.suggestions)
        page = self.ask('Review expense schedule', menu)
        self.assertEqual(page.status, 'Read only')
        self.assertNotIn(ledger.PREVIEW, page.suggestions)
        self.assertFalse(self.ask(CHOICES, page).state['selection'])
