"""Keep large workflow classes from pinning a single Django test worker."""
from unittest import TestSuite

from django.test.runner import DiscoverRunner, ParallelTestSuite


class WorkflowSuite(ParallelTestSuite):
    def __init__(self, subsuites, processes, *args, **kwargs):
        # Django gives each process its own PostgreSQL clone. Keep method order
        # within each batch and let unittest run its class fixtures as usual.
        batches = []
        for suite in subsuites:
            cases = list(suite)
            size = max(2, (len(cases) + processes - 1) // processes)
            batches.extend(TestSuite(cases[i:i + size]) for i in range(0, len(cases), size))
        super().__init__(batches, processes, *args, **kwargs)


class FactoryRunner(DiscoverRunner):
    parallel_test_suite = WorkflowSuite
