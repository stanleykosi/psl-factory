"""The assistant should return the same human decisions as the underlying PMO queue."""
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.agents import chat_briefing
from apps.core.project_list import _counts
from apps.pmo import delivery, sow_sent
from apps.workflows import factory, factory_views
from tests import test_factory_delivery, test_factory_engagement, test_factory_planning
from tests.planning_helpers import observe
from tests.test_invoicing_flow import SignedSow


class PmoBriefing(SignedSow, TestCase):
    def test_release_queue_keeps_authority_and_holds_without_rendering_evidence_panels(self):
        f = test_factory_delivery.setup()
        work = f.work
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'waiting', work.finding)
        revision = work.revision
        for with_decision in (False, True):
            if with_decision:
                for kind in delivery.PLANNING:
                    payload = {'requires_ui': False, 'client_signoff_required': False} if kind == 'ui_applicability' else {}
                    f.source(kind, payload)
                work.refresh_from_db()
            with CaptureQueriesContext(connection) as full_reads:
                full = factory_views.presentation(f.actor, work)
            with CaptureQueriesContext(connection) as brief_reads:
                brief = factory_views.presentation(f.actor, work, queue=True)
            self.assertLess(len(brief_reads), len(full_reads))
            self.assertIsNone(brief['delivery']['phase_evidence'])
            self.assertIsNotNone(full['delivery']['phase_evidence'])
            for key in ('state', 'needs_me', 'blocker', 'source_instruction_needed', 'next_action'):
                self.assertEqual(brief[key], full[key], key)
            for key in ('checks', 'can_decide', 'allowed_verdicts', 'decision_packet', 'intake_current'):
                self.assertEqual(brief['delivery'][key], full['delivery'][key], key)
            self.assertEqual(brief['delivery']['can_decide'], with_decision)
            self.assertEqual(factory_views.decision_inbox_row(brief), factory_views.decision_inbox_row(full))
            self.assertEqual(factory_views.exception_inbox_row(brief, work.status),
                             factory_views.exception_inbox_row(full, work.status))
            self.assertFalse(any(q['sql'].lstrip().startswith(('INSERT', 'UPDATE', 'DELETE')) for q in brief_reads))
            with CaptureQueriesContext(connection) as counted_reads:
                counts = _counts(f.actor, [work], with_decision)
            self.assertEqual(counts, (int(bool(factory_views.decision_inbox_row(full))),
                                      int(bool(factory_views.exception_inbox_row(full, work.status)))))
            self.assertLess(len(counted_reads), len(full_reads))
        work.refresh_from_db()
        self.assertEqual(work.revision, revision)

    def assert_settled(self, actor, work):
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        with CaptureQueriesContext(connection) as full_reads:
            full = factory_views.settled(factory_views.presentation(actor, work))
        self.assertFalse(full['needs_me'])
        self.assertFalse(factory_views.exception_inbox_row(full, work.status))
        with CaptureQueriesContext(connection) as brief_reads:
            self.assertTrue(chat_briefing._settled_pmo_line(actor, work))
        self.assertLess(len(brief_reads), len(full_reads))
        with self.assertNumQueries(0):
            self.assertEqual(_counts(actor, [work], False), (0, 0))

    def test_accepted_planning_outputs_are_quiet_only_after_verification(self):
        f = test_factory_planning.setup()
        work = f['work']
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertFalse(chat_briefing._settled_pmo_line(f['a'], work))
        observe(f)
        factory.run_until_wait(work.pk)
        self.assert_settled(f['a'], work)

    def test_engagement_handoff_uses_the_current_project_identity(self):
        f = test_factory_engagement.setup()
        test_factory_engagement.complete(f)
        self.assert_settled(f['a'], f['w'])

    def test_sow_waiting_on_the_pm_stays_visible_until_the_client_answer(self):
        f = self.make(sending=False)
        revision, version = self.reviewed_sow(f)
        work = f['work']
        self.assertFalse(chat_briefing._settled_pmo_line(f['actor'], work))
        sent = self.record_send(f, version)
        work.refresh_from_db()
        self.assertFalse(chat_briefing._settled_pmo_line(f['actor'], work))
        self.answer(f, revision, sent)
        self.run_line(f)
        self.assert_settled(f['actor'], work)
        with CaptureQueriesContext(connection) as reads:
            self.assertIsNone(sow_sent.client_step(f['actor'], work))
        self.assertLessEqual(len(reads), 4, 'A signed revision must not load the full commercial station evidence')
