"""Historical Finance downloads must be proven signed, authorized and byte-for-byte immutable."""
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import SimpleTestCase, TestCase, override_settings

from apps.agents import assistant, chat_operations, chat_report_history as history, chat_reports as chat
from apps.agents.assistant_models import AssistantConversation
from apps.core.models import Audit
from apps.finance import generation, report_export, reports
from apps.finance.report_models import ReportAction, ReportEdition
from apps.identity import teams
from apps.identity.team_models import StaffMembership
from . import test_chat_ledger_freshness as freshness
from .test_chat_report_ledger import account
from .test_intuit_connection import ORIGIN


class SignedCopyIntentTests(SimpleTestCase):
    def test_only_an_explicit_historical_request_can_retrieve_a_copy(self):
        for q in ('Download signed copy v1', 'Show the sealed workbook', 'Can I get my signed cash forecast?'):
            self.assertTrue(history.matches(q, {}), q)
        for q in ('Approve this report', 'Sign the report', 'Show my approved reports', 'Download signed invoice',
                  'Get the signed SOW', 'Do not download a signed copy', 'Download the draft'):
            self.assertFalse(history.matches(q, {}), q)
        self.assertEqual(history.version('Download signed copy version 3', {}, {}), 3)
        for q in ('Download signed copy v1 and v2', 'Download signed copy v0'):
            with self.assertRaises(ValidationError):
                history.version(q, {}, {})

    def test_missing_or_malformed_publication_never_qualifies(self):
        for publication in (None, {}, {'key': '0' * 64, 'size': 200, 'sha256': 'f' * 64}):
            action = SimpleNamespace(edition_id=17, payload={'pin': '1' * 64, 'publication': publication})
            with self.assertRaises(ValidationError):
                history._receipt(action, 'case')


@override_settings(CSRF_TRUSTED_ORIGINS=[ORIGIN])
class SignedCopyTests(TestCase):
    ledger = freshness.LedgerFreshnessTests
    examples = ledger.examples
    setUpTestData = classmethod(examples.setUpTestData.__func__)
    setUp = ledger.setUp
    reading = ledger.reading
    confirm = ledger.confirm
    supply = examples.supply
    bills = examples.bills
    cash_plan = examples.cash_plan
    post = examples.post
    url = examples.url
    generate = examples.generate
    review = examples.review

    def approved(self):
        self.bills()
        self.reading(rows=[account('001', 'Accounts Receivable', '650.00')])
        self.confirm('receivables', 'control')
        draft = self.generate('receivables')
        self.review(draft)
        report = ReportEdition.objects.get(pk=draft['id'])
        action = report.actions.get(action='approved')
        return report, action, report_export.verified_copy(action.payload['publication'])

    def ask(self, words, prior=None):
        previous = prior.state if prior else {}
        self.assertTrue(chat.matches(self.staff, words, previous), words)
        reply = chat.handle(self.staff, words, previous, str(uuid4()))
        self.assertIsNotNone(reply, words)
        self.assertTrue(chat.current(self.staff, reply.state), words)
        return reply

    def test_changed_books_keep_proof_but_cannot_feed_a_new_forecast_or_a_fresh_approval(self):
        report, approval, signed = self.approved()
        self.reading(rows=[account('001', 'Accounts Receivable', '700.00')])
        self.assertTrue(reports.read(self.member, report)['stale'])
        latest = assistant.reserve(self.member, self.staff.pk, uuid4(), 'Show January 2026 receivables')
        self.assertTrue(chat_operations.verified(latest), latest.answer)
        self.assertEqual(latest.operation['result']['metrics'], [])
        self.assertIn('Download signed copy v1', latest.operation['result']['suggestions'])
        self.assertFalse(any(x['download'] for x in latest.operation['result']['links']))
        request = assistant.reserve(self.member, self.staff.pk, uuid4(), 'Download signed copy v1')
        self.assertEqual(request.status, 'queued')
        self.assertEqual(request.operation['tool'], 'reports')
        claim = assistant.claim_turn(request.pk)
        self.assertTrue(assistant.answer_claim(claim, 'mock/flash'))
        request.refresh_from_db()
        self.assertTrue(chat_operations.verified(request), request.answer)
        self.assertEqual(request.operation['result']['status'], 'Historical signed copy')
        self.assertEqual(request.operation['state']['approval'], approval.pk)
        self.assertNotIn(approval.payload['publication']['key'], str(request.operation))
        self.assertEqual(request.operation['result']['metrics'], [])
        name, raw = chat_operations.download(request)
        self.assertEqual(name, 'receivables-2026-01-v1-signed.xlsx')
        self.assertEqual(raw, signed)
        self.assertTrue(Audit.objects.filter(actor=self.member, case=self.case,
                                             action='finance.report_signed_copy_exported').exists())
        self.cash_plan()
        plan = generation.Run(self.case, '2026-02', 'forecast', self.member).calculate()
        self.assertIsNone(plan.debt)
        self.assertTrue(plan.missing.get('plan'))
        self.assertEqual(ReportAction.objects.filter(action='approved').count(), 1)

    def test_explicit_old_edition_is_read_only_without_substituting_the_new_draft(self):
        report, _, signed = self.approved()
        self.reading(rows=[account('001', 'Accounts Receivable', '710.00')])
        self.client.force_login(self.lead)
        newest = self.generate('receivables', prior=report.pk)
        self.client.force_login(self.member)
        self.assertEqual(newest['version'], 2)
        listing = self.ask('Show me the latest approved receivables and the version before it.')
        self.assertEqual([item['edition'] for item in listing.state['options']], [report.pk])
        selected = self.ask('Report 1', listing)
        self.assertEqual(chat.download(self.staff, selected.state)[1], signed)
        active = self.ask('Download the signed copy of January 2026 receivables')
        self.assertEqual(active.status, 'Copy unavailable')
        self.assertFalse(active.links)
        wrong = self.ask('Download the signed copy of January 2026 receivables v3')
        self.assertFalse(wrong.links)
        self.assertFalse(self.ask('Download it again', wrong).links)
        old = self.ask('Download the signed copy of January 2026 receivables v1')
        self.assertEqual(old.state['edition'], report.pk)
        self.assertEqual(chat.download(self.staff, old.state)[1], signed)
        repeated = self.ask('Download it again', old)
        self.assertEqual(repeated.state['edition'], report.pk)
        blocked = self.ask('Approve this report', old)
        self.assertEqual(blocked.status, 'No decision taken')
        self.assertNotIn('review', blocked.state)
        self.assertEqual(ReportAction.objects.filter(action='approved').count(), 1)

    def test_changed_bytes_are_rejected_before_a_link_or_a_download_can_be_given(self):
        _, _, signed = self.approved()
        words = 'Download the signed copy of January 2026 receivables v1'
        available = self.ask(words)
        self.assertTrue(available.links[0]['download'])
        damaged = bytes([signed[0] ^ 1]) + signed[1:]
        with patch('adapters.case_uploads.read', return_value=damaged):
            blocked = self.ask(words)
            self.assertEqual(blocked.status, 'Copy unavailable')
            self.assertFalse(blocked.links)
            with self.assertRaises(ValidationError):
                chat.download(self.staff, available.state)
        self.assertFalse(Audit.objects.filter(action='finance.report_signed_copy_exported').exists())

    def test_download_and_turn_are_bound_to_the_owner_conversation_and_current_finance_role(self):
        self.approved()
        reply = self.ask('Download the signed copy of January 2026 receivables v1')
        other = AssistantConversation.objects.create(case=self.case, actor=self.member, persona='chidi')
        for room in (self.chat, other):
            self.assertFalse(chat.current(room, reply.state))
            with self.assertRaises(PermissionDenied):
                chat.download(room, reply.state)
        self.assertFalse(chat.current(self.staff, dict(reply.state, proof='0' * 64)))
        role = StaffMembership.objects.get(case=self.case, user=self.member, active=True)
        teams.revoke(self.admin, self.case.pk, role.pk, 'End the synthetic reporting assignment')
        self.assertFalse(chat.current(self.staff, reply.state))
        with self.assertRaises(PermissionDenied):
            chat.download(self.staff, reply.state)

    def test_interim_cutoff_requires_the_explicit_full_month_and_keeps_the_requested_version(self):
        self.approved()
        interim = self.ask('Download signed copy v1 of receivables as of 14 January 2026')
        self.assertEqual(interim.status, 'Month needed')
        self.assertFalse(interim.links)
        self.assertTrue(chat.needs_worker(self.staff, 'January 2026', interim.state))
        selected = self.ask('January 2026', interim)
        self.assertEqual(selected.status, 'Historical signed copy')
        self.assertEqual(selected.state['version'], 1)
