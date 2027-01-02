"""My work asks the database each question once in one page read, and answers exactly what it answered before.

For each kind of work that made the live list slow: an upper limit on the database calls for its one row, and the same
JSON from the list, the counts and the work itself with the once-per-read memory switched off. Real services, PostgreSQL.
"""
from contextlib import contextmanager, nullcontext
from unittest.mock import patch

from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext

from apps.core import read_observation
from apps.core.factory_api.work import queue_observations
from apps.core.read_budget import ReadLimit
from apps.identity.models import Grant
from apps.identity.services import subject_actions
from apps.workflows import factory, factory_views


class _NoFrame:
    def get(self):
        return None

    def set(self, value):
        return None

    def reset(self, token):
        pass


@contextmanager
def nothing_remembered():
    with patch.object(read_observation, '_frame', _NoFrame()):
        yield


@contextmanager
def no_read_limit():
    """Without the memory a long row can pass the live read limit, and the two answers would differ for that alone."""
    unlimited = lambda *args, **kwargs: nullcontext()
    with patch('apps.core.read_budget.limit_queries', unlimited), patch('apps.core.factory_api.work.limit_queries', unlimited):
        yield


def without_times(value):
    if isinstance(value, dict):
        return {key: without_times(item) for key, item in value.items() if key != 'as_of'}
    return [without_times(item) for item in value] if isinstance(value, list) else value


class Reads:
    def answers(self, actor, work):
        cache.clear()
        self.client.force_login(actor)
        paths = [f'/api/v1/work?queue={queue}' for queue in ('needs_me', 'mine', 'active', 'verified', 'exceptions')]
        found = {}
        for path in [*paths, '/api/v1/work/counts', f'/api/v1/work/{work.pk}']:
            cache.clear()
            response = self.client.get(path)
            found[path] = (response.status_code, without_times(response.json()))
        return found

    def assert_same_answers(self, actor, work):
        with no_read_limit():
            once = self.answers(actor, work)
            with nothing_remembered():
                every_time = self.answers(actor, work)
        for path, answer in once.items():
            self.assertEqual(answer, every_time[path], path)
        self.assertEqual(once['/api/v1/work/counts'][0], 200)
        return once

    def check(self, actor, work, *, at_most, revoke, needs_at_most=None):
        cache.clear()
        item = queue_observations(factory_views.visible(actor, work_id=work.pk), actor).get()
        reader = type(actor).objects.get(pk=actor.pk)
        with CaptureQueriesContext(connection) as calls, read_observation.observation_scope():
            factory_views.listed_presentation(reader, item)
        self.assertLessEqual(len(calls), at_most)
        if needs_at_most is not None:
            # The whole "needs me" list where this row is finished work that asks the reader nothing.
            with CaptureQueriesContext(connection) as needs, read_observation.observation_scope():
                context = factory_views.queue_context(type(actor).objects.get(pk=actor.pk), {'queue': 'needs_me'})
            self.assertEqual(context['rows'], [])
            self.assertLessEqual(len(needs), needs_at_most)
        before = self.assert_same_answers(actor, work)
        # Nothing is kept for the next read: lost access shows at once, and refuses the same way.
        self.assertTrue(Grant.objects.filter(case=work.case, user=actor, action=revoke).update(active=False))
        self.assertNotEqual(self.assert_same_answers(actor, work), before)


class ContractWorkReads(Reads, TestCase):
    def test_verified_contract_work(self):
        from apps.documents.controlled import reserve_publication
        from apps.documents.delivery import run_publication_once
        from apps.pmo import commercial
        from apps.workflows import factory_commercial
        from tests import test_factory_commercial as source
        from tests.helpers import rev

        f = source.setup()
        work = f['work']
        factory.run_until_wait(work.pk)
        for role in commercial.ROLES:
            work.refresh_from_db()
            factory_commercial.decide(f['actor'], work.pk, work.revision, 'commercial', role, 'approve', 0, 'Reviewed')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        version = factory_commercial.document(work)
        factory_commercial.decide(f['actor'], work.pk, work.revision, 'document', str(version.pk), 'approve', 0, 'Reviewed')
        reserve_publication(f['actor'], f['case'].pk, version.pk, rev(f['case']))
        run_publication_once()
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        # 208 before.
        # The contract's PM is asked about the client's step in full (the row stays unprepared); anyone else is not.
        self.check(f['actor'], work, at_most=125, needs_at_most=75, revoke='costing.source.read')


class SharedCalculatorContractReads(Reads, TestCase):
    """Contract work priced with the organisation's calculator: the path the live list repeated most."""

    @classmethod
    def setUpTestData(cls):
        from tests.test_costing_studio import StudioCostingTests

        StudioCostingTests.setUpTestData.__func__(cls)

    def test_verified_contract_work_priced_with_the_shared_calculator(self):
        from apps.documents.controlled import reserve_publication
        from apps.documents.delivery import run_publication_once
        from apps.pmo import commercial
        from apps.policy.services import register_reference
        from apps.workflows import factory_commercial
        from tests import test_factory_commercial as source
        from tests.helpers import activate, rev
        from tests.test_costing_studio import StudioCostingTests

        project, studio = self.project, self.studio
        actor, case = project['actor'], project['case']
        proof = project['sources']['policy_decision']
        roles = [register_reference(actor, case.pk, 'role:' + role.replace(' ', '-'), 'schema:psl/role-assignment/v1',
                                    {'role': role, 'user_id': actor.pk}, proof.pk).ref
                 for role in ('PM', 'Head of PMO', 'CEO', 'PMO Lead', 'Finance')]
        activate(actor, case, 'D05.role_principal_assignments', roles, proof)
        StudioCostingTests.apply(self)
        shared = {**project, **{key: studio[key] for key in ('rule', 'oracle', 'owner', 'tester')}}
        with patch.object(source, 'costing_fixture', lambda **kwargs: shared):
            f = source.setup()
        work = f['work']
        factory.run_until_wait(work.pk)
        for role in commercial.ROLES:
            work.refresh_from_db()
            factory_commercial.decide(actor, work.pk, work.revision, 'commercial', role, 'approve', 0, 'Reviewed')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        version = factory_commercial.document(work)
        factory_commercial.decide(actor, work.pk, work.revision, 'document', str(version.pk), 'approve', 0, 'Reviewed')
        reserve_publication(actor, case.pk, version.pk, rev(case))
        run_publication_once()
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        # 570 with this change's memory off.
        # The contract's PM is asked about the client's step in full (the row stays unprepared); anyone else is not.
        self.check(actor, work, at_most=155, needs_at_most=100, revoke='costing.source.read')


class OneDecisionScopeReads(TestCase):
    """A source check passed inside a one-decision scope is asked again outside it."""

    @classmethod
    def setUpTestData(cls):
        from tests.test_costing_proposals import CostingProposalTests

        CostingProposalTests.setUpTestData.__func__(cls)

    def configure(self, *args, **kwargs):
        from tests.test_costing_proposals import CostingProposalTests

        return CostingProposalTests.configure(self, *args, **kwargs)

    def test_a_pass_inside_the_scope_does_not_pass_outside_it(self):
        from apps.pmo import costing
        from tests.test_costing_proposals import CostingProposalTests

        self.configure()
        rule = CostingProposalTests.decision(self, CostingProposalTests.proposal(self)).rule
        actor, case = self.data['actor'], self.data['case']
        self.assertTrue(Grant.objects.filter(case=case, user=actor, action='costing.source.read').update(active=False))
        with read_observation.observation_scope():
            with subject_actions(actor, case, ('rfp.read', 'costing.read', 'costing.source.read')):
                costing.current_source(costing.rule_for(case, rule.pk))
            with self.assertRaises(PermissionDenied):
                costing.current_source(costing.rule_for(case, rule.pk))


class SpentReadBudget(SimpleTestCase):
    """One row running out of its read budget says nothing about the record: the next row asks again."""

    def test_a_read_limit_is_not_remembered(self):
        for ask in (read_observation.observed_value, read_observation.observed_check):
            with self.subTest(ask=ask.__name__), read_observation.observation_scope():
                calls = []

                def compute():
                    calls.append(1)
                    if len(calls) == 1:
                        raise ReadLimit('this row spent its reads')

                with self.assertRaises(ReadLimit):
                    ask(('test.read-limit', ask.__name__), compute)
                self.assertIsNone(ask(('test.read-limit', ask.__name__), compute))
                self.assertEqual(len(calls), 2)


class CashForecastReads(Reads, TestCase):
    def setUp(self):
        from tests.test_factory_forecast import ForecastFactoryTests

        ForecastFactoryTests.setUp(self)
        ForecastFactoryTests.start(self)
        ForecastFactoryTests.advance(self)

    def test_forecast_waiting_for_review(self):
        # 145 before.
        self.check(self.actor, self.work, at_most=86, revoke='finance.forecast.calculate')

    def test_verified_forecast(self):
        from tests import test_factory_forecast as source

        source.review(self.actor, self.case, source.service.calculation(self.work, self.actor))
        source.ForecastFactoryTests.advance(self)
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        # 503 before.
        self.check(self.actor, self.work, at_most=142, needs_at_most=17, revoke='finance.read')


class ScheduleReads(Reads, TestCase):
    def test_verified_schedule(self):
        from tests import test_factory_schedules as source

        source.FactorySchedulesTests.setUp(self)
        source.FactorySchedulesTests.start(self)
        source.FactorySchedulesTests.advance(self)
        source.review(self.f, source.flow.schedule(self.work))
        source.FactorySchedulesTests.advance(self)
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        # 96 before.
        self.check(self.f['actor'], self.work, at_most=85, needs_at_most=12, revoke='finance.read')


class LedgerReads(Reads, TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.ledger_factory_provisional import install

        super().setUpClass()
        install()

    def test_verified_ledger_check(self):
        from tests.test_factory_ledger import FactoryLedgerTests as source

        self.fixture_factory = source.fixture_factory
        source.setUp(self)
        self.start = lambda: source.start(self)
        self.advance = lambda: source.advance(self)
        source.accepted(self)
        # 75 before.
        self.check(self.f['actor'], self.work, at_most=62, needs_at_most=12, revoke='ledger.private.read')


class InvoiceReads(Reads, TestCase):
    def test_completion_invoice_waiting_for_review(self):
        from tests.factory_helpers import fixture

        f = fixture()
        factory.run_until_wait(f['work'].pk)
        # 94 before.
        self.check(f['actor'], f['work'], at_most=56, revoke='finance.read')


class LiveMixReads(TestCase):
    """The live Finance Lead's "needs me" of 2 January 2027: six rows, five of them finished work, one shown.

    The finished rows here are bare records (put past the database guards that keep verified honest), so the test shows
    only that they are left out without being prepared. tests/test_finished_needs.py proves that on real finished work."""

    def test_only_the_one_row_that_asks_is_prepared(self):
        from django.contrib.auth import get_user_model

        from apps.core.design_views import discoverable_work
        from apps.workflows.models import FactoryWork
        from tests.factory_helpers import fixture

        f = fixture()
        factory.run_until_wait(f['work'].pk)
        actor = get_user_model().objects.get(pk=f['actor'].pk)
        for action in ('commercial.read', 'schedules.read', 'ledger.read', 'ledger.private.read'):
            Grant.objects.get_or_create(case=f['case'], user=actor, action=action)
        invoice = FactoryWork.objects.get(pk=f['work'].pk)
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL session_replication_role = 'replica'")
        for number, line in enumerate(('commercial/v1', 'commercial/v1', 'finance-schedules/v1', 'finance-ledger/v1',
                                       'pmo-finance/v1')):
            invoice.pk, invoice._state.adding = None, True
            invoice.definition, invoice.status, invoice.key = line, 'verified', f'finished-{number}'
            invoice.business_key, invoice.invoice = f'finished-{number}', None
            invoice.save()
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL session_replication_role = 'origin'")
        cache.clear()
        self.assertEqual(discoverable_work(actor).count(), 6)
        with patch.object(factory_views, 'listed_presentation', wraps=factory_views.listed_presentation) as prepared, \
                CaptureQueriesContext(connection) as calls, read_observation.observation_scope():
            context = factory_views.queue_context(actor, {'queue': 'needs_me'})
        self.assertEqual([row['work'].pk for row in context['rows']], [f['work'].pk])
        self.assertEqual((prepared.call_count, context['limited'], context['candidates'].paginator.num_pages), (1, False, 1))
        # The one row shown (56 above) and the list around it.
        self.assertLessEqual(len(calls), 70)
        # The counts prepare the row that asks, and the finished schedule: its row also says whether it needs correction.
        # (These bare records cannot be prepared, so the schedule's row is stood in for.)
        real, asked = factory_views.listed_presentation, []

        def listed(reader, work):
            asked.append(work.definition)
            return {'work': work, 'needs_me': False} if work.status == 'verified' else real(reader, work)

        cache.clear()
        self.client.force_login(actor)
        with patch.object(factory_views, 'listed_presentation', listed):
            response = self.client.get('/api/v1/work/counts')
        self.assertEqual(response.status_code, 200, response.content)
        value = response.json()
        self.assertEqual(sorted(asked), ['finance-schedules/v1', 'pmo-finance/v1'])
        self.assertEqual((value['evaluated'], value['limited']), (6, False))
        observed = {row['key']: row['observed'] for row in value['queues']}
        self.assertEqual((observed['needs_me'], observed['verified']), (1, 5))
