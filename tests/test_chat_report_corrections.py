"""Actual signed editions, bound Chidi requests and the real Finance coordinator on synthetic data."""
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from adapters.quickbooks_reports import Unavailable
from apps.agents import assistant, chat_operations, chat_reports
from apps.agents.assistant_models import AssistantConversation
from apps.agents.chat_report_corrections import DRAFT, PENDING, PROMPT, RECHECK
from apps.core.models import Audit
from apps.finance import preparation, report_ledger, reports
from apps.finance.report_models import ReportAction, ReportEdition, ReportInput, ReportPreparation
from . import test_ledger_sales as native
from .test_intuit_connection import ORIGIN


MONTH = 'January 2026'
OPEN = RECHECK + ' for ' + MONTH + ' management accounts'
VERIFY = 'Confirm recheck of management accounts January 2026 v1'
PREPARE = 'Confirm new draft after management accounts January 2026 v1'


@override_settings(CSRF_TRUSTED_ORIGINS=[ORIGIN])
@patch.dict('os.environ', {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': ''})
class SignedCorrections(TestCase):
    sample = native.PostedSales
    fixtures_class = sample.fixtures_class
    setUpTestData = classmethod(fixtures_class.setUpTestData.__func__)
    post, url, supply = sample.post, sample.url, sample.supply
    finances, operating, generate = sample.finances, sample.operating, sample.generate
    snapshot, preview, approved_report = sample.snapshot, sample.preview, sample.approved_report
    reviewed, confirm = sample.reviewed, sample.confirm

    def setUp(self):
        self.sample.setUp(self)
        self.room = AssistantConversation.objects.create(case=self.case, actor=self.lead, persona='chidi')
        self.signed, self.path = self.approved_report()
        self.file = self.client.get(self.path + '/file').content
        self.assertTrue(self.file.startswith(b'PK'))

    def say(self, question, *, key=None):
        turn = assistant.reserve(self.lead, self.room.pk, key or uuid4(), question)
        self.assertEqual((turn.operation or {}).get('tool'), 'reports', question)
        self.assertEqual(turn.status, 'answered', question)
        self.assertTrue(chat_operations.verified(turn), turn.answer)
        return turn

    def unchanged(self):
        self.assertEqual(ReportAction.objects.filter(action='approved').count(), 1)
        self.assertEqual(self.client.get(self.path + '/file').content, self.file)
        self.assertEqual(self.client.get(self.path).json()['state'], 'approved')

    def recheck(self):
        proposal = self.say(OPEN)
        self.assertEqual(proposal.operation['state']['stage'], PROMPT)
        self.assertEqual(proposal.operation['result']['suggestions'], [VERIFY, 'Cancel'])
        key = uuid4()
        turn = self.say(chat_operations.review_command(proposal), key=key)
        self.assertEqual(turn.operation['state']['stage'], PENDING)
        self.assertEqual(self.say(chat_operations.review_command(proposal), key=key).pk, turn.pk)
        self.assertEqual(Audit.objects.filter(action='finance.preparation_correction_requested').count(), 1)
        return turn.operation['state']

    def run_read(self, failure=False):
        with patch.object(report_ledger.conn, 'access_token', return_value='test'), patch.object(
                report_ledger.adapter, 'capture', return_value=self.read.payload,
                side_effect=Unavailable('unavailable') if failure else None) as capture:
            self.assertTrue(preparation.process())
            capture.assert_called_once()

    def new_sales(self):
        old = str(ReportInput.objects.get(source='sales').pk)
        self.pin = self.preview()['pin']
        data = self.confirm(self.reviewed(), prior=old, corrects=str(self.signed['id']))
        self.assertEqual(data.status_code, 201, data.content[:130])

    def test_explicit_recheck_one_fresh_read_and_no_draft_or_approval(self):
        state = self.recheck()
        self.assertTrue(chat_reports.refresh(self.room, state).refresh)
        self.run_read()
        result = chat_reports.refresh(self.room, state)
        self.assertFalse(result.refresh)
        self.assertIn('verified a fresh QuickBooks reading', result.answer)
        self.assertIn('Review ledger proposals', result.suggestions)
        self.assertIn('fresh QuickBooks reading', self.say('Check report status').answer)
        self.assertEqual(ReportEdition.objects.count(), 1)
        self.unchanged()

    def test_unavailable_or_later_read_cannot_satisfy_the_receipt(self):
        state = self.recheck()
        self.run_read(failure=True)
        self.assertEqual(ReportPreparation.objects.get().state, 'approved')
        self.assertIn('couldn’t verify', chat_reports.refresh(self.room, state).answer)
        self.snapshot()
        self.assertIn('couldn’t verify', chat_reports.refresh(self.room, state).answer)
        self.unchanged()

    def test_replaced_job_and_lost_consent_withhold_the_result(self):
        state = self.recheck()
        self.run_read()
        preparation.request_run(self.lead, self.case.pk, '2026-01', 'accounts',
                                corrects=str(self.signed['id']), refresh_books=True)
        self.assertEqual(chat_reports.refresh(self.room, state).status, 'Needs attention')
        self.consent.generation = uuid4()
        self.consent.save(update_fields=['generation'])
        self.assertFalse(chat_reports.current(self.room, state))
        self.unchanged()

    def test_generic_assent_wrong_version_interim_and_changed_read_do_not_authorise(self):
        turn = self.say(OPEN)
        for q in ('Yes', 'Confirm', 'Go ahead', VERIFY.replace('v1', 'v2'), VERIFY + '?'):
            with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
                self.say(q)
        self.assertFalse(ReportPreparation.objects.filter(state='queued').exists())
        self.snapshot(changed=True)
        self.assertFalse(chat_operations.verified(turn))
        self.say(chat_operations.review_command(turn))
        self.assertFalse(ReportPreparation.objects.filter(state='queued').exists())
        self.say('Recheck signed sources for management accounts as of 15 January 2026')
        self.assertFalse(ReportPreparation.objects.filter(state='queued').exists())
        self.unchanged()

    def test_changed_evidence_yields_a_separate_unsigned_version(self):
        first = self.say(DRAFT + ' for January 2026 management accounts')
        self.assertIn('already uses these records', first.answer)
        self.new_sales()
        choice = self.say(DRAFT + ' for January 2026 management accounts')
        self.assertIn(PREPARE, choice.operation['result']['suggestions'])
        with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            self.say('Yes')
        self.assertFalse(ReportPreparation.objects.filter(state='queued').exists())
        job = self.say(chat_operations.review_command(choice))
        self.assertEqual(job.operation['state']['stage'], PENDING)
        self.assertTrue(preparation.process())
        updated = self.say('Check report status')
        self.assertIn('separate draft', updated.answer)
        self.assertIn('Submit for review', updated.operation['result']['suggestions'])
        current = reports.active(self.case, '2026-01')['accounts']
        self.assertEqual((current.version, reports.status(current)), (2, 'draft'))
        self.assertFalse(chat_operations.verified(choice))
        self.unchanged()

    def test_choose_month_and_cancel_and_member_cannot_update_signed_reports(self):
        ask = self.say(RECHECK)
        self.assertEqual(ask.operation['state']['stage'], 'kind')
        self.assertEqual(self.say('Management accounts').operation['state']['stage'], 'period')
        self.assertIn(VERIFY, self.say('January 2026').operation['result']['suggestions'])
        self.say('Cancel')
        self.assertFalse(ReportPreparation.objects.filter(state='queued').exists())
        room = AssistantConversation.objects.create(case=self.case, actor=self.member, persona='chidi')
        answer = chat_reports.handle(room, OPEN, {}, str(uuid4()))
        self.assertFalse(answer.state.get('selection'))
        self.assertNotIn(VERIFY, answer.suggestions)
        self.assertFalse(ReportPreparation.objects.filter(state='queued').exists())
        self.unchanged()
