"""Keep large workflow classes from pinning a single Django test worker."""
import os
from unittest import TestSuite

from django.conf import settings
from django.test import override_settings
from django.test.runner import DiscoverRunner, ParallelTestSuite


class WorkflowSuite(ParallelTestSuite):
    def __init__(self, subsuites, processes, *args, **kwargs):
        # Django gives each process its own PostgreSQL clone. Keep method order
        # within each batch and let unittest run its class fixtures as usual.
        batches = []
        for suite in subsuites:
            cases = list(suite)
            # Share expensive class fixtures across more methods while retaining
            # a batch per worker for classes with shared test data.
            limit = processes if 'setUpTestData' in vars(type(cases[0])) else processes * 2
            size = max(1, (len(cases) + limit - 1) // limit)
            batches.extend(TestSuite(cases[i:i + size]) for i in range(0, len(cases), size))
        super().__init__(batches, processes, *args, **kwargs)


class FactoryRunner(DiscoverRunner):
    parallel_test_suite = WorkflowSuite

    def run_tests(self, *args, **kwargs):
        db = settings.DATABASES['default']
        if (os.environ.get('GITHUB_ACTIONS') != 'true' or os.environ.get('PSL_ENV') != 'development'
                or db['HOST'] != '/tmp/psl-pg' or db['NAME'] != 'psl'):
            raise RuntimeError('This runner requires an isolated GitHub test database')
        # Synthetic passwords only. Spawned management commands use the real settings.
        with override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']):
            return super().run_tests(*args, **kwargs)
