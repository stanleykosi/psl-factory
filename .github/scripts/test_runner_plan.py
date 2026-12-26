"""Exercise allocation and coverage invariants on the real suite manifest."""
import os
import unittest

from runner_plan import check_required_suites, allocation, position, distribute, suite_weights


class PlannerTests(unittest.TestCase):
    def test_event_pairs_and_concurrent_branches(self):
        run = dict(id=1, name="backend-checks", event="push", status="in_progress",
                   head_branch="main", head_sha="a")
        pair = [run, dict(run, id=2, name="frontend-checks")]
        self.assertEqual(position(pair, "1")[0], 1)
        pair.append(dict(run, id=3, status="queued", head_branch="feature"))
        self.assertEqual(position(pair, "1")[0], 2)
        pair.append(dict(run, id=4, status="completed", head_branch="done"))
        self.assertEqual(position(pair, "1")[0], 2)
        self.assertEqual(position([], "1")[0], 2)

    def test_spare_capacity_is_assigned_once_across_paired_events(self):
        for count, expected in [(2, [9, 9]), (3, [6, 6, 5]), (4, [4] * 4)]:
            runs = [dict(id=f"{i}-{side}", name=f"{side}-checks", event="push", status="queued",
                         head_branch=f"branch-{i}", head_sha="same")
                    for i in range(count) for side in ("backend", "frontend")]
            for side in ("backend", "frontend"):
                runs.reverse()
                sizes = [allocation(*position(runs, f"{i}-{side}"))[0] for i in range(count)]
                self.assertEqual(sizes, expected)
                self.assertEqual(sum(sizes) + count, 20)

    def test_sizes_and_coverage(self):
        labels = os.environ["SUITES"].split()
        for count, size in [(1, 16), (2, 9), (3, 6), (4, 4), (10, 2)]:
            slots, tasks = allocation(count)
            self.assertEqual(slots, size)
            self.assertEqual(tasks, ["build", "1/2", "2/2"] if count == 1 else ["all"])
            for upgrade in (True, False):
                rows = distribute(labels, {}, slots, upgrade)
                self.assertEqual(len(rows), slots)
                self.assertEqual(sum(row["verify"] for row in rows), 1)
                self.assertCountEqual(labels, [name for row in rows for name in row["suites"].split()])

    def test_critical_modules_in_weighted_matrix(self):
        labels = os.environ["SUITES"].split()
        weights = suite_weights()
        for module in ("payments", "payment_concurrency", "settlement_workers", "payroll_concurrency",
                       "ledger_concurrency", "approvals", "factory_receipt_recovery_concurrency",
                       "billing_concurrency", "finance_rules_setup"):
            self.assertIn("tests.test_" + module, labels)
        for slots in (2, 3, 4, 5, 6, 9, 16):
            for upgrade in (True, False):
                rows = distribute(labels, weights, slots, upgrade)
                groups = [row["suites"].split() for row in rows]
                self.assertTrue(all(len(group) >= 4 for group in groups))
                self.assertCountEqual(labels, sum(groups, []))

    def test_mandatory_modules_cannot_be_replaced_by_partial_selectors(self):
        labels = os.environ["SUITES"].split()
        check_required_suites(labels)
        self.assertIn("tests.test_factory_forecast", labels)
        self.assertFalse(any(label.startswith("tests.test_factory_forecast.") for label in labels))
        for name in ("client_workspace_link", "audit_p1b", "identity_policy_audit",
                     "private_file_concurrency", "migration_concurrency", "factory_execution_concurrency",
                     "finance_acceptance_concurrency", "forecast_receipt_recovery",
                     "factory_group_forecast", "finance_month_forecast", "finance_schedules_finish"):
            module = "tests.test_" + name
            with self.subTest(module=module), self.assertRaisesRegex(ValueError, module):
                check_required_suites([label for label in labels if label != module] + [module + ".SomeClass"])

    def test_reject_invalid_selectors(self):
        for labels in ([], ["tests.test_a"] * 2, ["tests.test_a", "--failfast"]):
            with self.assertRaises(ValueError):
                distribute(labels, {}, 2, False)

    def test_heavy_single_class_can_use_parallel_workers(self):
        labels = [f"tests.test_{i}" for i in range(14)]
        rows = distribute(labels, {labels[0]: 1000}, 3, False)
        self.assertTrue(all(len(row["suites"].split()) >= 4 for row in rows))
        self.assertCountEqual(labels, [name for row in rows for name in row["suites"].split()])


if __name__ == "__main__":
    unittest.main()
