"""Exercise allocation and coverage invariants on the real suite manifest."""
import os
import unittest

from runner_plan import allocation, demand, distribute


class PlannerTests(unittest.TestCase):
    def test_event_pairs_and_concurrent_branches(self):
        run = dict(id=1, name="backend-checks", event="push", status="in_progress",
                   head_branch="main", head_sha="a")
        pair = [run, dict(run, id=2, name="frontend-checks")]
        self.assertEqual(demand(pair, "1"), 1)
        pair.append(dict(run, id=3, status="queued", head_branch="feature"))
        self.assertEqual(demand(pair, "1"), 2)
        pair.append(dict(run, id=4, status="completed", head_branch="done"))
        self.assertEqual(demand(pair, "1"), 2)
        self.assertEqual(demand([], "1"), 2)

    def test_sizes_and_coverage(self):
        labels = os.environ["SUITES"].split()
        for count, size in [(1, 16), (2, 9), (3, 5), (4, 4), (10, 2)]:
            slots, tasks = allocation(count)
            self.assertEqual(slots, size)
            self.assertEqual(tasks, ["build", "1/2", "2/2"] if count == 1 else ["all"])
            for upgrade in (True, False):
                rows = distribute(labels, {}, slots, upgrade)
                self.assertEqual(len(rows), slots)
                self.assertEqual(sum(row["verify"] for row in rows), 1)
                self.assertCountEqual(labels, [name for row in rows for name in row["suites"].split()])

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
