"""One page read asks who the Finance Lead is, whether a mapping was confirmed and what was read from the books only once. Nothing is
remembered outside a read or between two reads."""
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.core.read_observation import observation_scope
from apps.finance import analysis, report_ledger
from apps.identity.factory_access import finance_lead_membership
from apps.identity.services import subject_actions
from apps.identity.team_models import StaffMembership

from .helpers import admit_department, setup_case
from .test_finance_report_ledger import LedgerReportCase


class FinanceLookupMemoTests(TestCase):
    def setUp(self):
        owner, self.case = setup_case(username='page-owner')
        self.actor, _ = admit_department(owner, self.case, 'finance-lead')
        self.membership = StaffMembership.objects.get(user=self.actor, active=True)

    def queries(self, call):
        with CaptureQueriesContext(connection) as captured:
            value = call()
        return value, len(captured)

    def test_the_finance_lead_is_looked_up_once_in_a_read_and_again_in_the_next(self):
        ask = lambda: finance_lead_membership(self.actor, self.case)
        with observation_scope():
            self.assertEqual(self.queries(ask), (self.membership.pk, 1))
            self.assertEqual(self.queries(ask), (self.membership.pk, 0))
        for _ in range(2):   # a command is outside the memo and always asks
            self.assertEqual(self.queries(ask), (self.membership.pk, 1))
        StaffMembership.objects.filter(pk=self.membership.pk).update(active=False)
        with observation_scope():
            self.assertIsNone(ask())

    def test_another_person_is_never_answered_from_someone_elses_lookup(self):
        other, _ = setup_case(username='not-the-lead')
        with observation_scope():
            self.assertEqual(finance_lead_membership(self.actor, self.case), self.membership.pk)
            self.assertIsNone(finance_lead_membership(other, self.case))

    def test_a_recorded_review_is_read_once_for_each_scope_and_each_caller_gets_its_own_copy(self):
        ask = lambda: analysis.current_review(self.case, 'source', source_id=999999)
        with observation_scope():
            first, count = self.queries(ask)
            self.assertEqual((first['verdict'], count), ('missing', 1))
            first['verdict'] = 'changed by a caller'
            self.assertEqual(self.queries(ask), ({'id': None, 'verdict': 'missing', 'valid': False}, 0))
            with subject_actions(self.actor, self.case, {'finance.review'}):
                self.assertEqual(self.queries(ask)[1], 1)
        self.assertEqual(self.queries(ask)[1], 1)


class ConnectedBooksMemoTests(LedgerReportCase):
    def test_the_books_are_looked_up_once_in_a_read_and_never_answered_for_another_person(self):
        read = self.reading('company')
        ask = lambda: report_ledger.inspect_current(self.lead, self.case, read.period, 'accounts')
        with observation_scope():
            with CaptureQueriesContext(connection) as looked_up:
                first = ask()
            self.assertEqual((first[1], first[2]), (self.tag, read))
            self.assertGreater(len(looked_up), 0)
            with CaptureQueriesContext(connection) as remembered:
                self.assertEqual(ask(), first)
            self.assertEqual(len(remembered), 0)
            self.assertIsNone(report_ledger.inspect_current(self.member, self.case, read.period, 'accounts'))
