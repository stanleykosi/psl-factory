"""Compare the same delivery work in My work, briefing and full native checks."""
from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from apps.core.factory_api.work import queue_observations, queue_summary
from apps.identity.models import Grant
from apps.pmo import delivery, gates, issues
from apps.workflows import factory, factory_delivery, factory_views
from tests.helpers import rev
from tests.test_factory_delivery import release_sources, return_fixture, setup


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
                                       'LOCATION': 'delivery-queue-parity'}})
class DeliveryQueueReads(TestCase):
    def setUp(self):
        cache.clear()

    def work(self, f):
        return queue_observations(factory_views.visible(f.actor, work_id=f.work.pk), f.actor).get()

    def check_row(self, f, *, measure=False):
        work = self.work(f)
        with CaptureQueriesContext(connection) as reads:
            row = factory_views.listed_presentation(f.actor, work)
        self.assertFalse(any(q['sql'].lstrip().startswith(('INSERT', 'UPDATE', 'DELETE')) for q in reads))
        same_work = self.work(f)
        with CaptureQueriesContext(connection) as complete_reads:
            full = factory_views.settled(factory_views.presentation(f.actor, same_work, queue=True))
        if measure:
            # The old queue already omitted the progress and phase panels. Compare
            # against that read, not the more expensive full-page projection.
            self.assertLess(len(reads) * 4, len(complete_reads) * 3, (len(reads), len(complete_reads)))
        for key in ('needs_me', 'state', 'owner', 'blocker', 'next_action', 'can_advance',
                    'source_instruction_needed', 'execution_owner_needed', 'can_reassess'):
            self.assertEqual(row.get(key), full.get(key), key)
        for key in ('intake_current', 'intake_authority_current', 'can_reaffirm', 'can_decide', 'allowed_verdicts',
                    'decision_packet', 'returned', 'return_issue', 'remedy_finding', 'planning_owner_names',
                    'readiness_changed', 'released', 'can_record'):
            self.assertEqual(row['delivery'][key], full['delivery'][key], key)
        checks = row['delivery']['checks']
        self.assertTrue({'planning_sources', 'planning_decision'}.issubset(checks))
        for key, value in checks.items():
            self.assertEqual(value, full['delivery']['checks'][key], key)
        for queue in ('decisions', 'exceptions', 'verified'):
            self.assertEqual(queue_summary(row, queue), queue_summary(full, queue), queue)
        return row

    def test_waiting_to_decision_to_lost_authority_without_a_new_work_revision(self):
        f = setup()
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        self.assertEqual(f.work.status, 'waiting', f.work.finding)
        revision = f.work.revision
        waiting = self.check_row(f, measure=True)
        self.assertFalse(waiting['needs_me'])
        self.assertEqual(list(waiting['delivery']['checks']), ['planning_sources', 'planning_decision'])
        self.assertEqual(waiting['delivery']['public_sources'], [])

        for kind in delivery.PLANNING:
            payload = {'requires_ui': False, 'client_signoff_required': False} if kind == 'ui_applicability' else {}
            f.source(kind, payload)
        decision = self.check_row(f)
        self.assertTrue(decision['needs_me'])
        self.assertTrue(factory_views.decision_inbox_row(decision))
        self.assertIn('approve', decision['delivery']['allowed_verdicts'])
        self.assertEqual(decision['delivery']['decision_evidence'], [])
        detail = factory_delivery.projection(f.actor, self.work(f), decision_only=True)
        self.assertEqual(decision['delivery']['decision_packet'], detail['decision_packet'])
        self.assertIn(f.e['plan'].pk, [proof.pk for proof in detail['decision_evidence']])

        Grant.objects.filter(case=f.case, user=f.actor, action='delivery.planning_decide').update(active=False)
        revoked = self.check_row(f)
        self.assertFalse(revoked['delivery']['can_decide'])
        self.assertIsNone(revoked['delivery']['decision_packet'])
        Grant.objects.filter(case=f.case, user=f.actor, action='factory.start').update(active=False)
        lost = self.check_row(f)
        self.assertTrue(lost['source_instruction_needed'])
        self.assertFalse(lost['can_advance'])
        self.assertEqual(self.work(f).revision, revision)

    def test_returned_issue_keeps_the_exact_blocker_until_resolved(self):
        f, opened, fix = return_fixture()
        panel = self.check_row(f)['delivery']
        self.assertIn('return', panel['allowed_verdicts'])
        returned = factory_delivery.decide(f.actor, f.work.pk, f.work.revision, 'return', f.e['plan'].pk,
            'Check the exact issue first', rev(f.case), panel['decision_packet'], issue_id=opened.issue_id)
        blocked = self.check_row(f)
        self.assertEqual(blocked['delivery']['returned'], returned)
        self.assertEqual(blocked['delivery']['return_issue'].pk, opened.issue_id)
        self.assertFalse(blocked['delivery']['can_decide'])
        ack = issues.update_issue(f.actor, f.case.pk, opened.issue_id, opened.pk, 'acknowledge',
            f.e['requirements'].pk, 'Owner confirmed the issue', rev(f.case))
        issues.update_issue(f.actor, f.case.pk, opened.issue_id, ack.pk, 'resolve',
            f.e['requirements'].pk, 'Owner recorded the fix', rev(f.case), fix_id=fix.pk)
        current = self.check_row(f)
        self.assertIn('approve', current['delivery']['allowed_verdicts'])
        self.assertNotEqual(current['delivery']['decision_packet'], panel['decision_packet'])

    def test_ready_and_verified_work_rechecks_gates_and_preserves_the_historical_note(self):
        f = setup()
        release_sources(f)
        ready = self.check_row(f)['delivery']
        self.assertEqual(ready['checks']['release_evidence']['status'], 'ready')
        self.assertIsNotNone(ready['source_coverage'])
        factory.run_until_wait(f.work.pk)
        self.assertEqual(self.work(f).status, 'verified')
        self.assertFalse(self.check_row(f)['delivery']['readiness_changed'])
        gate = gates.record_gate(f.actor, f.case.pk, f.candidate.pk, 'qa_exit', 'SYNTHETIC-QA-NEW',
                                 f.e['requirements'].pk, rev(f.case))
        changed = self.check_row(f)
        self.assertTrue(changed['delivery']['readiness_changed'])
        self.assertIn('Related records changed', changed['state'])
        self.assertEqual(changed['delivery']['checks']['kickoff_and_upstream']['status'], 'held')
        gates.verify_gate(f.actor, f.case.pk, gate.pk, rev(f.case))
        held = self.check_row(f)['delivery']['checks']
        self.assertEqual(held['kickoff_and_upstream']['status'], 'ready')
        self.assertEqual(held['release_evidence']['status'], 'held')
