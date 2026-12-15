from django.db import connection
from django.test import TestCase

from apps.core.services import add_evidence
from apps.policy.services import resolve, save_draft, transition
from tests.helpers import activate, envelope, setup_case


class PolicyResolutionLoadingTests(TestCase):
    component = 'D04.iana_timezone'

    def setUp(self):
        self.actor, self.case = setup_case()
        self.evidence = add_evidence(self.actor, self.case.pk, 'policy_decision',
                                     'Synthetic timezone choice', 'synthetic:resolver')

    def resolution_queries(self):
        queries = []

        def capture(execute, sql, params, many, context):
            if sql.lstrip().startswith('SELECT') and 'FROM "policy_configuration"' in sql:
                queries.append((sql, params))
            return execute(sql, params, many, context)

        with connection.execute_wrapper(capture):
            result = resolve(self.component, self.case)
        self.assertTrue(queries)
        return result, queries

    def test_one_read_observes_all_revisions_together_then_rechecks_revocation(self):
        from apps.core.read_observation import observation_scope
        from django.test.utils import CaptureQueriesContext

        active = activate(self.actor, self.case, self.component, 'UTC', self.evidence)
        for i in range(4):
            save_draft(self.actor, self.case.pk, envelope(self.case, self.component, 'Africa/Lagos', self.evidence))
        with observation_scope(), CaptureQueriesContext(connection) as captured:
            result, queries = self.resolution_queries()
            self.assertEqual(result.configuration.pk, active.pk)
            self.assertEqual(len([sql for sql, _ in queries if '"envelope"' in sql]), 1)
            with self.assertNumQueries(0):
                self.assertEqual(resolve(self.component, self.case).status, 'ACTIVE')
        self.assertEqual(sum('policy_policystate' in row['sql'] for row in captured), 1)
        transition(self.actor, active.pk, 'revoked')
        with observation_scope():
            result, queries = self.resolution_queries()
            self.assertEqual(result.status, 'REVOKED')
            self.assertTrue(all('"envelope"' not in sql for sql, _ in queries))

    def test_only_the_selected_envelope_is_loaded(self):
        draft = envelope(self.case, self.component, 'UTC', self.evidence)
        draft['unvalidated_note'] = 'x' * 200000
        save_draft(self.actor, self.case.pk, draft)
        selected = activate(self.actor, self.case, self.component, 'UTC', self.evidence)
        save_draft(self.actor, self.case.pk, draft)

        result, queries = self.resolution_queries()
        self.assertEqual((result.status, result.configuration.pk), ('ACTIVE', selected.pk))
        envelope_loads = [params for sql, params in queries if '"envelope"' in sql]
        self.assertEqual(envelope_loads, [(selected.pk,)])

    def test_unactivated_and_revoked_versions_leave_payloads_unloaded(self):
        draft = save_draft(self.actor, self.case.pk,
                           envelope(self.case, self.component, 'UTC', self.evidence))
        transition(self.actor, draft.pk, 'validated')
        result, queries = self.resolution_queries()
        self.assertEqual(result.status, 'MISSING')
        self.assertTrue(all('"envelope"' not in sql for sql, _ in queries))

        activate(self.actor, self.case, self.component, 'UTC', self.evidence)
        latest = activate(self.actor, self.case, self.component, 'Africa/Lagos', self.evidence)
        transition(self.actor, latest.pk, 'revoked')
        result, queries = self.resolution_queries()
        self.assertEqual(result.status, 'REVOKED')
        self.assertTrue(all('"envelope"' not in sql for sql, _ in queries))
