"""The cheap question about finished work never says no where the full row says "needs me".

Each line's own end-to-end test takes its work to verified on real services and PostgreSQL. Then, for every account, the
full row is compared with what "needs me" leaves out (apps/workflows/finished_needs), and the list with and without it.
"""
from contextlib import contextmanager
from time import monotonic
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.test import TestCase

from apps.core.design_views import discoverable_work
from apps.core.factory_api.work import queue_observations
from apps.documents.models import PublicationJob
from apps.identity.models import Grant
from apps.workflows import factory_views, finished_needs
from apps.workflows.factory_definitions import DEFINITIONS
from apps.workflows.models import FactoryActivity, FactoryAttempt, FactoryWork, HumanTask
from tests import (
    test_factory_accounting,
    test_factory_archive,
    test_factory_bu,
    test_factory_change,
    test_factory_closure,
    test_factory_commercial,
    test_factory_delivery,
    test_factory_emergency,
    test_factory_engagement,
    test_factory_escalation,
    test_factory_forecast,
    test_factory_go_live,
    test_factory_handover,
    test_factory_hypercare,
    test_factory_issues,
    test_factory_leadership,
    test_factory_ledger,
    test_factory_minutes,
    test_factory_payroll,
    test_factory_planning,
    test_factory_ppe,
    test_factory_reporting,
    test_factory_rfp,
    test_factory_schedules,
    test_psl_sow,
)
from tests.test_my_work_reads import no_read_limit


def borrowed(case):
    """The line's own set-up and steps, without running its tests again here."""
    return type('Borrowed' + case.__name__, (case,), {name: None for name in dir(case) if name.startswith('test')})


@contextmanager
def every_row_prepared():
    with patch.object(finished_needs, 'candidates', lambda query: query.exclude(status='verified', definition='pmo-finance/v1')), \
            patch.object(finished_needs, 'nothing_asked', lambda *args, **kwargs: set()):
        yield


class Compare:
    def compare(self):
        """Who the full rows of the verified work ask, by (work, user); fails where the cheap question would lose one."""
        works = list(FactoryWork.objects.filter(status='verified').exclude(definition='pmo-finance/v1'))
        self.assertTrue(works, 'the line never reached verified')
        asked = set()
        for user in get_user_model().objects.filter(is_active=True).order_by('pk'):
            scope = self.found_by(user).filter(pk__in=[work.pk for work in works])
            for item in queue_observations(scope, user):
                cache.clear()
                row = factory_views.listed_presentation(user, item)
                kept = (finished_needs.candidates(scope.filter(pk=item.pk)).exists()
                        and item.pk not in finished_needs.nothing_asked(user, [item], deadline=monotonic() + 600))
                if row['needs_me']:
                    self.assertTrue(kept, f'{item.definition} asks {user.username}: {row["state"]} / {row["next_action"]}')
                    asked.add((item.pk, user.pk))
            cache.clear()
            with no_read_limit():
                listed, counted = self.listed(user), self.counted(user)
                with every_row_prepared():
                    self.assertEqual(listed, self.listed(user), user.username)
                    self.assertEqual(counted, self.counted(user), user.username)
        return asked

    def counted(self, user):
        cache.clear()
        self.client.force_login(user)
        response = self.client.get('/api/v1/work/counts')
        value = response.json()
        value.pop('as_of', None)
        value.pop('request_id', None)
        return response.status_code, value

    def found_by(self, user):
        return discoverable_work(user)

    def listed(self, user):
        cache.clear()
        context = factory_views.queue_context(user, {'queue': 'needs_me'}, page_size=50)
        return [(row['work'].pk, row['state'], row.get('next_action')) for row in context['rows']]

    def kept(self):
        """The accounts whose "needs me" still prepares a verified row."""
        users = get_user_model().objects.filter(is_active=True)
        return {user.pk for user in users for item in queue_observations(discoverable_work(user).filter(status='verified'), user)
                if item.pk not in finished_needs.nothing_asked(user, [item], deadline=monotonic() + 600)}

    def check(self, *steps):
        """Verified work as the line left it, then with each permission its finished work asks for taken away."""
        asked = self.compare()
        everyone = set(get_user_model().objects.filter(is_active=True).values_list('pk', flat=True))
        self.assertLess(self.kept(), everyone, 'somebody is spared the full row')
        for actions in steps:
            self.without_grants(*actions)
        return asked

    def without_grants(self, *actions):
        """Compare again with these permissions taken away from everyone, then give them back."""
        with transaction.atomic():
            Grant.objects.filter(action__in=actions).update(active=False)
            asked = self.compare()
            transaction.set_rollback(True)
        return asked


class Schedules(Compare, borrowed(test_factory_schedules.FactorySchedulesTests)):
    def verified(self):
        from tests import schedule_helpers

        self.start()
        self.advance()
        schedule_helpers.review(self.f, test_factory_schedules.flow.schedule(self.work))
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)

    def test_verified_and_with_changed_access(self):
        self.verified()
        self.assertEqual(self.compare(), set())
        self.assertEqual(self.without_grants('finance.read'), set())
        self.assertEqual(self.without_grants('schedules.review', 'factory.manage'), set())

    def test_an_unanswered_planning_request_keeps_the_row_on_any_line(self):
        self.verified()
        done = FactoryAttempt.objects.filter(activity__work=self.work, activity__kind='ACT03').order_by('pk').first()
        activity = done.activity if done else FactoryActivity.objects.filter(work=self.work).first()
        FactoryActivity.objects.filter(pk=activity.pk).update(kind='ACT03')
        FactoryAttempt.objects.create(activity=activity, number=99, phase='started', fence=0, observation={},
                                      result={'schema': 'factory-provider-request/v1', 'operation_key': 'unanswered'})
        self.assertTrue(finished_needs.candidates(FactoryWork.objects.filter(pk=self.work.pk)).exists())
        self.assertIn((self.work.pk, self.f['actor'].pk), self.compare())


class Ledger(Compare, borrowed(test_factory_ledger.FactoryLedgerTests)):
    def test_verified_and_with_changed_access(self):
        self.accepted()
        self.assertEqual(self.compare(), set())
        self.assertEqual(self.without_grants('ledger.private.read'), set())
        self.assertEqual(self.without_grants('ledger.verify', 'ledger.review'), set())


class Assets(Compare, borrowed(test_factory_ppe.FactoryPPETests)):
    def test_verified_and_with_changed_access(self):
        test_factory_ppe.FactoryPPETests.test_native_chain_exact_reviews_note_and_read_only_console(self)
        self.assertEqual(self.compare(), set())
        self.assertEqual(self.without_grants('ppe.review', 'ppe.capture'), set())


class Issues(Compare, borrowed(test_factory_issues.FactoryIssueTests)):
    def test_verified_and_changed_later(self):
        test_factory_issues.FactoryIssueTests.test_a_verified_line_stays_verified_when_related_records_change_later(self)
        self.assertEqual(self.compare(), set())
        self.assertEqual(self.without_grants('issue.work', 'issue.manage'), set())


class Planning(Compare, borrowed(test_factory_planning.FactoryPlanningTests)):
    def test_verified_handoff(self):
        test_factory_planning.FactoryPlanningTests.test_connected_owner_wait_then_current_readiness_and_delivery_handoff(self)
        self.assertEqual(self.compare(), set())
        self.assertEqual(self.without_grants('planning.coordinate', 'planning.read'), set())


class Emergency(Compare, borrowed(test_factory_emergency.FactoryEmergencyTests)):
    def test_verified_report(self):
        auth = self.authorized('coexist')
        actual = self.outcome(auth)
        self.clocks()
        self.reviewed(actual)
        test_factory_emergency.native.reconcile_retrospective(self.actor, self.case.pk, actual.pk, test_factory_emergency.rev(self.case))
        self.start_work(auth, actual)
        self.finish_report()
        self.assertEqual(self.compare(), set())
        self.assertEqual(self.without_grants('emergency.review', 'emergency.record_outcome'), set())


class Change(Compare, borrowed(test_factory_change.FactoryChangeTests)):
    def test_verified_change(self):
        test_factory_change.FactoryChangeTests.test_complete_native_flow_requires_human_assessment_review_execution_signatures_and_receipts(self)
        self.assertEqual(self.compare(), set())
        self.assertEqual(self.without_grants('change.manage'), set())


class Archive(Compare, borrowed(test_factory_archive.FactoryArchiveTests)):
    def test_verified_index(self):
        test_factory_archive.FactoryArchiveTests.test_current_engineering_finalization_must_match_the_exact_declared_technical_document(self)
        self.assertEqual(self.compare(), set())
        self.assertEqual(self.without_grants('evidence.add'), set())


class Closure(Compare, borrowed(test_factory_closure.FactoryClosureTests)):
    def test_verified_closure(self):
        test_factory_closure.FactoryClosureTests.test_agent_prepares_waits_for_actual_head_decision_then_finalises_and_verifies_native_closure(self)
        self.assertEqual(self.compare(), set())
        self.assertEqual(self.without_grants('delivery.closure_decide'), set())


class Commercial(Compare, borrowed(test_psl_sow.PslLineTests)):
    def answer(self, f, revision, sent, *args, **kwargs):
        work = FactoryWork.objects.get(pk=f['work'].pk)
        if work.status == 'verified':
            self.assertIn((work.pk, f['actor'].pk), self.compare(), 'the PM has the client’s answer to record')
            self.assertEqual(self.without_grants('commercial.response'), set())
        return test_psl_sow.PslLineTests.answer(self, f, revision, sent, *args, **kwargs)

    def test_client_signs_station_until_the_client_has_signed(self):
        test_psl_sow.PslLineTests.test_without_sending_set_up_the_work_waits_for_the_pms_send_record_and_the_clients_answer_then_moves_the_line_on(self)
        self.assertEqual(self.compare(), set())


class Engagement(Compare, TestCase):
    def test_verified_then_changed_evidence_asks_only_a_manager(self):
        f = test_factory_engagement.setup()
        test_factory_engagement.complete(f)
        self.assertEqual(self.compare(), set())
        self.assertTrue(self.without_grants('engagement.assign'), 'changed evidence asks the manager to look')
        self.assertEqual(self.without_grants('engagement.assign', 'factory.manage'), set())


class Accounting(Compare, borrowed(test_factory_accounting.FactoryAccountingTests)):
    def test_verified_report_and_with_a_review_or_delivery_still_open(self):
        test_factory_accounting.FactoryAccountingTests.test_controlled_trial_balance_reaches_reviewed_report_and_native_recipient_receipt(self)
        self.assertEqual(self.compare(), set())
        self.assertEqual(self.kept(), set())
        with transaction.atomic():
            HumanTask.objects.filter(kind='factory_accounting_review').update(status='open', claimed_by=None)
            self.assertTrue(self.kept(), 'an open review is prepared in full')
            self.compare()
            transaction.set_rollback(True)
        with transaction.atomic():
            PublicationJob.objects.filter(publication__factory_work__isnull=False).update(status='unknown')
            self.assertTrue(self.kept(), 'an uncertain delivery is prepared in full')
            self.compare()
            transaction.set_rollback(True)


class Bids(Compare, borrowed(test_factory_rfp.FactoryRFPTests)):
    def test_verified_bid_and_with_a_held_delivery(self):
        test_factory_rfp.FactoryRFPTests.test_intake_useful_agent_human_reviews_receipt_and_won_route_a(self)
        self.assertEqual(self.compare(), set())
        self.assertEqual(self.kept(), set())
        with transaction.atomic():
            PublicationJob.objects.filter(publication__factory_work__isnull=False).update(status='held')
            self.assertTrue(self.kept(), 'a held delivery is prepared in full')
            self.compare()
            transaction.set_rollback(True)


class Payroll(Compare, borrowed(test_factory_payroll.FactoryPayrollTests)):
    def found_by(self, user):
        # Lists find payroll only for readers the payroll access rule names; the row itself is the same for anyone who can open it.
        return factory_views.visible(user)

    def test_published_payroll_asks_the_reviewer_and_no_one_else_once_received(self):
        test_factory_payroll.FactoryPayrollTests.test_complete_native_path_requires_reviews_human_publication_and_actual_recipient_receipt(self)
        self.assertTrue(self.compare(), 'a reviewer still has a turn on verified payroll')
        self.assertEqual(self.without_grants('payroll.review'), set())
        self.without_grants('payroll.private.read')
        self.without_grants('payroll.private.read', 'payroll.review')


class Units(Compare, borrowed(test_factory_bu.FactoryBUTests)):
    def found_by(self, user):
        return factory_views.visible(user)

    def test_published_report(self):
        test_factory_bu.FactoryBUTests.test_focused_staff_reviews_publication_and_private_recipient_receipt(self)
        self.check(('bu.review',), ('bu.private.read',), ('bu.private.read', 'bu.review'))


class Forecast(Compare, borrowed(test_factory_forecast.ForecastFactoryTests)):
    def test_verified_forecast(self):
        test_factory_forecast.ForecastFactoryTests.test_complete_native_review_and_aggregate_receipt_chain(self)
        self.check(('finance.forecast.review',), ('finance.forecast.calculate',), ('factory.manage',))


class Minutes(Compare, borrowed(test_factory_minutes.FactoryMinutesTests)):
    def test_verified_minutes(self):
        test_factory_minutes.FactoryMinutesTests.test_cited_extraction_human_confirmation_internal_minutes_and_action_owner(self)
        self.check(('meeting.record',), ('document.request_review',), ('factory.manage',))


class Escalation(Compare, borrowed(test_factory_escalation.FactoryEscalationTests)):
    def test_verified_note(self):
        self.ready()
        self.finish()
        self.check(('factory.manage',), ('document.publish',))


class Weekly(Compare, borrowed(test_factory_reporting.FactoryReportingTests)):
    def test_verified_report_and_with_a_delivery_to_check(self):
        test_factory_reporting.FactoryReportingTests.test_full_chain_has_useful_investigation_exact_human_review_and_receipt(self)
        self.check(('document.review_controlled',), ('factory.manage',), ('evidence.add',))
        with transaction.atomic():
            PublicationJob.objects.filter(publication__factory_work__isnull=False).update(status='unknown')
            self.compare()
            transaction.set_rollback(True)


class Leadership(Compare, borrowed(test_factory_leadership.FactoryLeadershipTests)):
    def test_verified_report_and_with_a_delivery_to_check(self):
        test_factory_leadership.FactoryLeadershipTests.test_tuesday_no_extra_approval_and_exact_receipts(self)
        self.check(('document.review_controlled',), ('factory.manage',), ('evidence.add',))
        with transaction.atomic():
            PublicationJob.objects.filter(publication__factory_work__isnull=False).update(status='unknown')
            self.compare()
            transaction.set_rollback(True)


class Release(Compare, borrowed(test_factory_delivery.FactoryDeliveryTests)):
    def test_verified_readiness_and_with_the_instruction_author_gone(self):
        test_factory_delivery.FactoryDeliveryTests.test_agent_waits_for_native_gates_then_prepares_and_verifies_readiness(self)
        self.check(('factory.manage',), ('factory.start',), ('delivery.read',))


class Hypercare(Compare, borrowed(test_factory_hypercare.FactoryHypercareTests)):
    def test_verified_stability(self):
        test_factory_hypercare.FactoryHypercareTests.test_agent_waits_for_actual_release_then_assesses_and_verifies_qualified_observations(self)
        self.check(('factory.manage',), ('factory.start',), ('delivery.release_record', 'delivery.manage'))


class Handover(Compare, borrowed(test_factory_handover.FactoryHandoverTests)):
    def test_verified_handover(self):
        test_factory_handover.FactoryHandoverTests.test_agent_prepares_and_delivers_then_waits_for_actual_gaps_and_recipient_receipt(self)
        self.check(('delivery.support_receive',), ('document.review_controlled',), ('factory.manage',), ('evidence.add',))


class GoLive(Compare, borrowed(test_factory_go_live.FactoryGoLiveTests)):
    def test_verified_sign_off(self):
        test_factory_go_live.FactoryGoLiveTests.test_agent_drafts_reviews_and_publishes_but_only_human_attestation_establishes_native_acceptance(self)
        self.check(('delivery.manage',), ('document.review_controlled',), ('factory.manage',), ('policy.configure',))


class EveryLine(TestCase):
    def test_every_line_is_decided(self):
        lines = (finished_needs.INVOICE, *finished_needs.NEVER, *finished_needs.ASKED)
        self.assertEqual(sorted(lines), sorted(DEFINITIONS), 'say whether a new line\'s finished work can need anyone')
