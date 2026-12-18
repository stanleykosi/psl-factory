"""Keep large workflow classes from pinning a single Django test worker."""
import gc
import json
import os
from pathlib import Path
from unittest import TestSuite

from django.conf import settings
from django.test import override_settings
from django.test.runner import DiscoverRunner, ParallelTestSuite


class WorkflowSuite(ParallelTestSuite):
    def __init__(self, subsuites, processes, *args, **kwargs):
        # Django gives each process its own PostgreSQL clone. Keep method order
        # within each batch and let unittest run its class fixtures as usual.
        weights = json.loads((Path(settings.BASE_DIR) / '.github/scripts/suite-seconds.json').read_text())
        batches = []
        for suite in subsuites:
            cases = list(suite)
            if not cases:
                continue
            cls = type(cases[0])
            # Small classes are often dominated by database fixture creation.
            # Django still isolates each test and deep-copies its test data.
            limit = processes * 2
            if 'setUpTestData' in vars(cls):
                seconds = weights.get(cls.__module__, 60)
                limit = min(processes * 2, 1 + seconds // 40)
            size = max(1, (len(cases) + limit - 1) // limit)
            batches.extend(TestSuite(cases[i:i + size]) for i in range(0, len(cases), size))
        super().__init__(batches, processes, *args, **kwargs)


class FactoryRunner(DiscoverRunner):
    parallel_test_suite = WorkflowSuite

    def run_suite(self, suite, **kwargs):
        # Keep the imported model graph out of cyclic scans in forked
        # PostgreSQL test workers. Test-created objects are collected normally.
        gc.collect()
        gc.freeze()
        try:
            return super().run_suite(suite, **kwargs)
        finally:
            gc.unfreeze()

    def run_tests(self, *args, **kwargs):
        db = settings.DATABASES['default']
        if (os.environ.get('GITHUB_ACTIONS') != 'true' or os.environ.get('PSL_ENV') != 'development'
                or db['HOST'] != '/tmp/psl-pg' or db['NAME'] != 'psl'):
            raise RuntimeError('This runner requires an isolated GitHub test database')
        # Synthetic passwords only. Spawned management commands use the real settings.
        thresholds = gc.get_threshold()
        try:
            # Reduce repeated scans of Django's model graph during fixture creation.
            gc.set_threshold(10000)
            with override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher']):
                return super().run_tests(*args, **kwargs)
        finally:
            gc.set_threshold(*thresholds)
