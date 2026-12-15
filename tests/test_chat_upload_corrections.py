"""Signed Finance corrections via Chidi. Real Finance services, synthetic private bucket."""
from copy import deepcopy
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from adapters import case_uploads
from apps.agents import chat_reports as chat
from apps.agents.models import CaseUpload
from apps.agents.upload_views import upload_file
from apps.core.models import Audit
from apps.finance import report_inputs
from apps.finance.report_models import ReportAction, ReportEdition, ReportInput, ReportPreparation
from apps.identity import teams
from apps.identity.team_models import StaffMembership
from . import test_chat_reports as base
from . import test_report_editions as history

COVER = 'Confirm complete coverage'
SOURCE = COVER + ' for correction of January 2026 management accounts v1'
IMPORT = 'Confirm workbook import'
WORKBOOK = IMPORT + ' as a new draft correcting September 2026 cash forecast v1'


@patch.dict('os.environ', {'PSL_OPENROUTER_COORDINATION': '0'})
class UploadCorrectionTests(TestCase):
    examples = base.ReportChatTests.examples
    setUpTestData = classmethod(examples.setUpTestData.__func__)
    setUp = base.ReportChatTests.setUp
    ask = base.ReportChatTests.ask
    post = examples.post
    supply = examples.supply
    operating = examples.operating
    finances = examples.finances
    url = examples.url
    generate = examples.generate
    review = examples.review
    prepare = history.ReportFlowTests.prepare

    def lead_asks(self, question, prior=None, file=None):
        return self.ask(question, prior, conversation=self.supervisor, attachments=[file.pk] if file else None)

    def source_offer(self):
        step = self.lead_asks('Upload sales for the January 2026 management accounts report')
        text = ','.join(report_inputs.columns('sales')) + '\n2026-01-03,S,Example,baas,verification,BaaS,1,650,,'
        upload = upload_file(self.lead, self.case, SimpleUploadedFile('sales.csv', text.encode()))
        return self.lead_asks('Attached', step, upload)

    def workbook_offer(self):
        prompt = self.lead_asks('Import a completed workbook')
        kind = self.lead_asks('Cash forecast', prompt)
        step = self.lead_asks('September 2026', kind)
        self.assertEqual(step.state['stage'], 'workbook')
        data = history.workbook('forecast', {('Sheet1', 'B35'): 150})
        upload = upload_file(self.lead, self.case, SimpleUploadedFile('forecast.xlsx', data))
        return self.lead_asks('Attached', step, upload)

    def signed(self, report):
        result = self.client.get(f"{self.base}/edition/{report['id']}/file")
        self.assertEqual(result.status_code, 200)
        return result.content

    def submit(self, report):
        path = f"{self.base}/edition/{report['id']}"
        result = self.post(path, action='submitted', pin=report['pin'], note='Review this version')
        self.assertEqual(result.status_code, 200, result.content[:200])

    def test_signed_source_requires_dated_target_and_separate_request_for_new_draft(self):
        self.finances()
        report = self.generate('accounts')
        self.review(report)
        original = self.signed(report)
        offer = self.source_offer()
        self.assertIn(SOURCE, offer.suggestions)
        self.assertNotIn(COVER, offer.suggestions)
        self.assertIn('replaces v1', offer.answer)
        self.assertTrue(chat.needs_worker(self.supervisor, SOURCE, offer.state))
        for reply in ('Yes', COVER, SOURCE.replace('January', 'February'), SOURCE.replace('v1', 'v2'),
                      SOURCE + '?', SOURCE + ' and approve it', WORKBOOK):
            with self.subTest(reply=reply):
                self.assertEqual(self.lead_asks(reply, offer).state['stage'], 'coverage')
        self.assertEqual(ReportInput.objects.filter(source='sales').count(), 1)
        self.assertFalse(Audit.objects.filter(action='finance.report_input_coverage_confirmed').exists())
        saved = self.lead_asks(SOURCE, offer)
        self.assertEqual(saved.state['stage'], 'uploaded')
        self.assertEqual((saved.state['corrects'], saved.state['version']), (str(report['id']), 1))
        self.assertIn('Prepare a corrected draft', saved.suggestions)
        self.assertNotIn('Generate it', saved.suggestions)
        self.assertFalse(chat.current(self.supervisor, offer.state))
        self.assertTrue(chat.current(self.supervisor, saved.state))
        self.assertFalse(chat.current(self.chat, saved.state))
        self.assertEqual(ReportInput.objects.get(source='sales', version=2).records[0]['rate'], '650')
        event = Audit.objects.get(action='finance.report_input_coverage_confirmed')
        self.assertEqual(event.actor_id, self.lead.pk)
        self.assertEqual(event.data['corrects'], str(report['id']))
        self.assertEqual(event.data['review'], offer.state['upload_guard']['seal'])
        self.assertEqual(self.signed(report), original)
        self.assertEqual(ReportEdition.objects.count(), 1)
        self.assertEqual(ReportAction.objects.count(), 2)
        self.assertFalse(ReportPreparation.objects.filter(state__in=('queued', 'running', 'waiting')).exists())
        replay = self.lead_asks(SOURCE, offer)
        self.assertIn('No report input was replaced', replay.answer)
        self.assertEqual(ReportInput.objects.filter(source='sales').count(), 2)

    def test_completed_workbook_creates_only_a_new_draft_and_preserves_published_file(self):
        report = self.prepare('forecast', '2026-09')
        self.review(report)
        original = self.signed(report)
        offer = self.workbook_offer()
        self.assertIn(WORKBOOK, offer.suggestions)
        self.assertNotIn(IMPORT, offer.suggestions)
        self.assertIn('supersede v1 (approved)', offer.answer)
        for reply in ('Yes', IMPORT, WORKBOOK.replace('v1', 'v2'), WORKBOOK.replace('September', 'October'),
                      WORKBOOK + '?', SOURCE):
            with self.subTest(reply=reply):
                self.assertEqual(self.lead_asks(reply, offer).state['stage'], 'workbook_offer')
        self.assertEqual(ReportEdition.objects.count(), 1)
        saved = self.lead_asks(WORKBOOK, offer)
        self.assertEqual(saved.state['status'], 'draft')
        self.assertFalse(chat.current(self.supervisor, offer.state))
        version = ReportEdition.objects.get(version=2)
        self.assertEqual(version.actor_id, self.lead.pk)
        self.assertFalse(version.actions.exists())
        self.assertEqual(ReportAction.objects.count(), 2)
        self.assertEqual(self.signed(report), original)
        event = Audit.objects.get(action='finance.report_workbook_confirmed')
        self.assertEqual(event.data['corrects'], str(report['id']))
        self.assertEqual(event.data['edition'], version.pk)
        self.assertIn('changed', self.lead_asks(WORKBOOK, offer).answer)
        self.assertEqual(ReportEdition.objects.count(), 2)

    def test_submitted_target_blocks_source_and_workbook_previews(self):
        self.finances()
        self.submit(self.generate('accounts'))
        self.submit(self.prepare('forecast', '2026-09'))
        for preview in (self.source_offer, self.workbook_offer):
            with self.subTest(preview=preview.__name__):
                held = preview()
                self.assertIn('Return the submitted report', held.answer)
                self.assertNotIn('upload_guard', held.state)
                self.assertIn('No report input was replaced', held.answer)
        self.assertEqual(ReportEdition.objects.count(), 2)
        self.assertEqual(ReportInput.objects.filter(source='sales').count(), 1)

    def test_draft_confirmation_cannot_be_reused_after_signing_or_upgraded_without_a_new_preview(self):
        self.finances()
        report = self.generate('accounts')
        offer = self.source_offer()
        self.assertIn(COVER, offer.suggestions)
        old = deepcopy(offer)
        old.state.pop('upload_guard')
        self.review(report)
        for previous in (offer, old):
            self.assertFalse(chat.current(self.supervisor, previous.state))
            for phrase in (COVER, SOURCE):
                held = self.lead_asks(phrase, previous)
                self.assertIn('No report input was replaced', held.answer)
        self.assertEqual(ReportInput.objects.filter(source='sales').count(), 1)
        self.assertFalse(Audit.objects.filter(action='finance.report_input_coverage_confirmed').exists())

    def test_shared_records_pin_both_decisions_but_attest_only_the_target(self):
        self.finances()
        self.review(self.generate('accounts'))
        units = self.generate('units')
        offer = self.source_offer()
        self.assertIn('Management accounts v1 (approved)', offer.answer)
        self.assertIn('Business-unit financials v1 (draft)', offer.answer)
        self.assertIn(SOURCE, offer.suggestions)
        self.review(units)
        self.assertFalse(chat.current(self.supervisor, offer.state))
        self.assertIn('changed', self.lead_asks(SOURCE, offer).answer)
        self.assertEqual(ReportInput.objects.filter(source='sales').count(), 1)
        refreshed = self.source_offer()
        self.assertIn('Business-unit financials v1 (approved)', refreshed.answer)
        self.assertIn(SOURCE, refreshed.suggestions)
        self.assertEqual(self.lead_asks(SOURCE, refreshed).state['stage'], 'uploaded')
        self.assertEqual(ReportEdition.objects.count(), 2)
        self.assertEqual(ReportAction.objects.filter(action='approved').count(), 2)

    def test_pending_confirmation_expires_on_role_revocation(self):
        self.finances()
        self.review(self.generate('accounts'))
        offer = self.source_offer()
        role = StaffMembership.objects.get(case=self.case, user=self.lead, active=True)
        teams.revoke(self.admin, self.case.pk, role.pk, 'End the synthetic Finance Lead appointment')
        self.assertFalse(chat.current(self.supervisor, offer.state))
        with self.assertRaises(PermissionDenied):
            chat.handle(self.supervisor, SOURCE, offer.state, str(uuid4()))
        self.assertEqual(ReportInput.objects.filter(source='sales').count(), 1)

    def test_private_bytes_are_verified_again_even_when_upload_metadata_is_unchanged(self):
        self.finances()
        self.review(self.generate('accounts'))
        offer = self.source_offer()
        file = CaseUpload.objects.get(pk=offer.state['attachments'][0])
        case_uploads.put(file.key, b'changed')
        self.assertIn('uploaded file changed', self.lead_asks(SOURCE, offer).answer)
        self.assertEqual(ReportInput.objects.filter(source='sales').count(), 1)
        self.assertFalse(Audit.objects.filter(action='finance.report_input_coverage_confirmed').exists())
