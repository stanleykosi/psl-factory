"""Natural PMO reads and exports stay on the selected, authorised work."""
from types import SimpleNamespace

from django.test import SimpleTestCase, TestCase

from apps.agents import chat_line_actions as actions, chat_lines as lines
from apps.agents.chat_line_inputs import LEADERSHIP, WEEKLY
from apps.agents.chat_line_tools import normal
from apps.documents.models import Publication
from apps.pmo.models import RFPSubmission
from tests import test_chat_line_bid_delivery as bids, test_chat_line_reports as reports, test_chat_line_sow as sow
from tests import test_factory_reporting as weekly
from tests.test_chat_lines import ask


class Commands(SimpleTestCase):
    def test_read_requests_and_real_starts_are_distinct(self):
        room = SimpleNamespace(persona='tola')
        for phrase, intent in (
                ('What’s the status of the handover?', 'status'), ('Show my handover', 'action'),
                ('What’s the status of the archive?', 'status'), ('Where is the archive?', 'status'),
                ('Show bid progress', 'project'), ('Review my bids', 'project'),
                ('Show bid team inputs', 'project'), ('Show bid submission', 'action'),
                ('Log a received bid', 'start'), ('Read this bid document', 'start'),
                ('Archive project records', 'start'), ('Please hand over to support', 'start'),
                ('Start a weekly client report', 'start'), ('Prepare a leadership report', 'start')):
            with self.subTest(phrase=phrase):
                self.assertEqual(lines.intent(room, phrase, {}), intent)
        for phrase, line, step in (
                ('Start a bid follow-up', actions.RFP, 'follow_draft'),
                ('Create an RFP response', actions.RFP, 'answers'),
                ('Show me the weekly report', WEEKLY, 'preview'),
                ('Show leadership report', LEADERSHIP, 'preview'),
                ('Download the PowerPoint', WEEKLY, 'preview'),
                ('Download my weekly report', WEEKLY, 'preview'),
                ('Download exact bid PDF', actions.RFP, 'submission'),
                ('Download approved bid PDF', actions.RFP, 'submission'),
                ('Export SOW', actions.COMMERCIAL, 'preview'),
                ('Download the signed SOW', actions.COMMERCIAL, 'sow_status')):
            with self.subTest(phrase=phrase):
                self.assertEqual(lines.intent(room, phrase, {}), 'action')
                self.assertEqual(actions.transition(normal(phrase)), (line, step))
        for line in (WEEKLY, LEADERSHIP):
            previous = {'flow': 'track', 'work_id': 91, 'line': line}
            self.assertEqual(lines.intent(room, 'Download this report', previous), 'action')
            self.assertEqual(actions.transition('download this report', 'tola', previous), (line, 'preview'))


class Reports(TestCase):
    def test_weekly_deck_needs_a_real_review_then_exports_the_same_version(self):
        fixture = weekly.FactoryReportingTests()
        fixture.setUp()
        work = fixture.start_work()
        fixture.advance()
        room = reports.chat(fixture)
        draft = ask(room, f'Show me the weekly report for work #{work.pk}')
        self.assertEqual(draft.work_id, work.pk, draft.answer)
        pending = ask(room, 'Download this report', draft)
        self.assertIn('no approved PowerPoint', pending.answer)
        self.assertFalse(any(item['download'] for item in pending.links))
        approved = fixture.review()
        exported = ask(room, f'Export weekly report for work #{work.pk}')
        self.assertTrue(lines.current(room, exported.state), exported.answer)
        self.client.force_login(fixture.actor)
        url = f'/api/v1/work/{work.pk}/weekly-report/deck/{approved.pk}'
        for request in ('Download this report', 'Download the PowerPoint', 'Download my weekly report'):
            result = ask(room, request, exported)
            self.assertEqual([item['url'] for item in result.links if item['download']], [url], result.answer)
            self.assertEqual(result.work_id, work.pk)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())

    def test_leadership_followup_copies_existing_review_text_without_fabricating_a_deck(self):
        fixture = reports.internal.FactoryLeadershipTests()
        fixture.setUp()
        work, _, room = reports.returned(fixture)
        draft = ask(room, f'Show leadership report for work #{work.pk}')
        exported = ask(room, 'Download this report', draft)
        self.assertEqual(exported.work_id, work.pk, exported.answer)
        self.assertIn('copy the review text', exported.answer)
        self.assertFalse(any(item['download'] for item in exported.links))


class BidFiles(TestCase):
    setUp = bids.BidDelivery.setUp

    def test_open_exact_pdf_without_submitting_an_existing_bid(self):
        for phrase in ('Download approved bid PDF', 'Download exact bid PDF'):
            panel = ask(self.room, f'{phrase} for work #{self.work.pk}')
            self.assertEqual(panel.work_id, self.work.pk, panel.answer)
            self.assertEqual(panel.status, 'Bid submission')
            self.assertNotIn('confirmation', panel.state)
            self.assertTrue(any(item['download'] for item in panel.links)
                            or 'no retained client PDF' in panel.answer, panel.answer)
            for item in panel.links:
                if item['download']:
                    self.assertIn(f'/work/{self.work.pk}/bid-submission/pdf/', item['url'])
        self.assertFalse(RFPSubmission.objects.filter(response=self.response).exists())


class SowFiles(TestCase):
    setUp = sow.DeliveredSow.setUp

    def test_unsigned_project_pdf_does_not_masquerade_as_client_evidence(self):
        panel = ask(self.room, f'Export SOW for work #{self.work.pk}')
        self.assertTrue(any(item['download'] and item['url'].endswith('/sow/pdf') for item in panel.links), panel.answer)
        signed = ask(self.room, 'Download the signed SOW', panel)
        self.assertIn('separate from the client', signed.answer)
        self.assertFalse(self.revision.responses.exists())
        self.assertNotIn('confirmation', signed.state)
