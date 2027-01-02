"""My work asks the database each question once in one page read, and answers exactly what it answered before.

For each kind of work that made the live list slow: an upper limit on the database calls for its one row, and the same
JSON from the list, the counts and the work itself with the once-per-read memory switched off. Real services, PostgreSQL.
"""
from contextlib import contextmanager, nullcontext
from unittest.mock import patch

from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.core import read_observation
from apps.core.factory_api.work import queue_observations
from apps.identity.models import Grant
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

    def check(self, actor, work, *, at_most, revoke):
        cache.clear()
        item = queue_observations(factory_views.visible(actor, work_id=work.pk), actor).get()
        reader = type(actor).objects.get(pk=actor.pk)
        with CaptureQueriesContext(connection) as calls, read_observation.observation_scope():
            factory_views.listed_presentation(reader, item)
        self.assertLessEqual(len(calls), at_most)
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
        self.check(f['actor'], work, at_most=126, revoke='costing.source.read')


class CashForecastReads(Reads, TestCase):
    def setUp(self):
        from tests.test_factory_forecast import ForecastFactoryTests

        ForecastFactoryTests.setUp(self)
        ForecastFactoryTests.start(self)
        ForecastFactoryTests.advance(self)

    def test_forecast_waiting_for_review(self):
        # 145 before.
        self.check(self.actor, self.work, at_most=99, revoke='finance.forecast.calculate')

    def test_verified_forecast(self):
        from tests import test_factory_forecast as source

        source.review(self.actor, self.case, source.service.calculation(self.work, self.actor))
        source.ForecastFactoryTests.advance(self)
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        # 503 before.
        self.check(self.actor, self.work, at_most=156, revoke='finance.read')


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
        self.check(self.f['actor'], self.work, at_most=86, revoke='finance.read')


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
        self.check(self.f['actor'], self.work, at_most=71, revoke='ledger.private.read')


class InvoiceReads(Reads, TestCase):
    def test_completion_invoice_waiting_for_review(self):
        from tests.factory_helpers import fixture

        f = fixture()
        factory.run_until_wait(f['work'].pk)
        # 94 before.
        self.check(f['actor'], f['work'], at_most=68, revoke='finance.read')
