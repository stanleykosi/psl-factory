import json
from types import SimpleNamespace

from django.test import TestCase

from apps.agents import chat_allocations as chat
from apps.agents import chat_finance_stations
from apps.finance import analysis
from apps.finance.models import FinanceRun
from apps.identity.models import Grant
from apps.policy.services import transition
from apps.workflows import factory, factory_bu
from apps.workflows.models import FactoryWork

from . import test_factory_bu as shared
from .bu_helpers import review, rule
from .finance_analysis_helpers import fixture
from .helpers import rev


def conversation(actor, case):
    return SimpleNamespace(pk=91, actor=actor, case=case, case_id=case.pk, persona='chidi', scope='project')


def propose(test, c, text):
    test.assertTrue(chat.matches(text, {}))
    proposal = chat.handle(c, text, {}, 'start')
    test.assertIn(chat.CONFIRM, proposal.suggestions, proposal.answer)
    test.assertTrue(chat.current(c, proposal.state))
    test.assertTrue(chat.matches(chat.CONFIRM, proposal.state))
    return proposal


class HeadcountChat(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor, cls.case, _, _, cls.configs, cls.source, _, _ = fixture()

    def setUp(self):
        self.c = conversation(self.actor, self.case)
        self.mapping = analysis.map_source(self.actor, self.case.pk, self.source.pk, [], rev(self.case))

    def test_confirm_adjusts_no_ledger_and_balances_the_staff_pool(self):
        proposal = propose(self, self.c, 'Share the other staff costs by headcount')
        runs = FinanceRun.objects.filter(parent=self.mapping, kind='allocation')
        self.assertFalse(runs.exists())
        reply = chat.handle(self.c, chat.CONFIRM, proposal.state, 'yes')
        self.assertEqual(reply.status, 'Preview ready', reply.answer)
        self.assertIn('90.00', reply.answer)
        run = runs.get()
        self.assertEqual(run.request['metrics'], ['staff_cost'])
        self.assertTrue(run.result['conservation']['staff_cost']['conserved'])
        self.assertFalse(run.result['ledger_posted'])
        self.assertTrue(chat.current(self.c, reply.state))

    def test_missing_headcount_means_held_even_when_conserved(self):
        transition(self.actor, self.configs['D07.effective_membership_ref'].pk, 'revoked')
        proposal = propose(self, self.c, 'Start F19')
        reply = chat.handle(self.c, chat.CONFIRM, proposal.state, 'yes')
        self.assertEqual(reply.status, 'On hold', reply.answer)
        self.assertIn('unallocated', reply.answer)
        self.assertIn('90.00', reply.answer)

    def test_revoked_calculation_permission_blocks_confirmation(self):
        proposal = propose(self, self.c, chat.HEADCOUNT)
        Grant.objects.filter(user=self.actor, case=self.case, action='finance.calculate').update(active=False)
        self.assertFalse(chat.current(self.c, proposal.state))
        reply = chat.handle(self.c, chat.CONFIRM, proposal.state, 'yes')
        self.assertEqual(reply.status, 'Access required')
        self.assertFalse(FinanceRun.objects.filter(parent=self.mapping).exists())


class SharedServiceChat(TestCase):
    setUpTestData = classmethod(shared.FactoryBUTests.setUpTestData.__func__)

    def test_exception_inventory_is_preserved_and_handed_to_bu_stations(self):
        f = self.f
        c = conversation(f['preparer'], f['case'])
        exception = rule(f)
        review(f, exception)
        proposal = propose(self, c, 'Prepare the shared-service allocation')
        self.assertNotIn('E900', proposal.answer + json.dumps(proposal.state))
        self.assertFalse(FactoryWork.objects.filter(case=f['case'], definition=factory_bu.DEFINITION).exists())
        reply = chat.handle(c, chat.CONFIRM, proposal.state, 'yes')
        self.assertIsNotNone(reply.work_id, reply.answer)
        self.assertTrue(chat_finance_stations.matches(reply.suggestions[0], {}))
        factory.run_until_wait(reply.work_id)
        work = FactoryWork.objects.get(pk=reply.work_id)
        result = factory_bu.result(work)
        self.assertIsNotNone(result, work.finding)
        self.assertEqual(result.metadata['rule_ids'], [exception.pk])
        self.assertEqual(factory_bu.report(work)['stage'], 'result_review')
        station = chat_finance_stations.handle(c, reply.suggestions[0], {}, 'progress')
        self.assertEqual(station.status, 'Checked', station.answer)
        self.assertNotIn('E900', station.answer)

    def test_new_exception_requires_an_updated_proposal(self):
        f = self.f
        c = conversation(f['preparer'], f['case'])
        first = propose(self, c, 'Start F20')
        rule(f)
        changed = chat.handle(c, chat.CONFIRM, first.state, 'changed')
        self.assertIn(chat.CONFIRM, changed.suggestions, changed.answer)
        self.assertIn('pending', changed.answer)
        self.assertFalse(FactoryWork.objects.filter(case=f['case'], definition=factory_bu.DEFINITION).exists())
