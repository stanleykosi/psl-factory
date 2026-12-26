"""Choose a matrix once per workflow. Load information can change sizing only."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def position(runs, run_id):
    # Count the two halves of the same push once. PR and branch checks have
    # different inputs, even when both were triggered by one developer.
    active = [run for run in runs if run["name"] in {"backend-checks", "frontend-checks"}
              and run["status"] != "completed"]
    # Stable order gives spare runners to distinct changes even if each
    # workflow sees a different API ordering.
    def change(run):
        return run["event"], run["head_branch"], run["head_sha"]

    current = next((run for run in active if str(run["id"]) == run_id), None)
    if current is None:
        return 2, 0
    changes = sorted({change(run) for run in active})
    return len(changes), changes.index(change(current))


def contenders():
    try:
        data = subprocess.check_output([
            "gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/runs?per_page=100",
        ], timeout=10)
        return position(json.loads(data)["workflow_runs"], os.environ["GITHUB_RUN_ID"])
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
        print("::warning::Runner demand unavailable. Using shared capacity.", file=sys.stderr)
        return 2, 0


def allocation(count, rank=0):
    if count == 1:
        return 16, ["build", "1/2", "2/2"]
    share, spare = divmod(20, count)
    return max(2, share + (rank < spare) - 1), ["all"]


def suite_weights():
    return json.loads(Path(__file__).with_name("suite-seconds.json").read_text())


def check_required_suites(labels):
    # Read the index, including paths outside the scope job's sparse checkout.
    files = subprocess.check_output([
        "git", "ls-files", "-z", "--", "tests/test_*concurrency*.py", "tests/test_*audit*.py",
    ]).decode().split("\0")
    required = {"tests.test_client_workspace_link", "tests.test_rescan_ops", "tests.test_screen_map_coverage",
                "tests.test_factory_group_forecast", "tests.test_forecast_receipt_recovery", "tests.test_finance_month_forecast",
                "tests.test_finance_schedules_finish"}
    required.update(path[:-3].replace("/", ".") for path in files if path)
    if missing := required.difference(labels):
        raise ValueError(f"Missing mandatory full CI modules: {sorted(missing)}")


def distribute(labels, weights, slots, upgrade):
    if not labels or len(labels) != len(set(labels)) or not all(
        re.fullmatch(r"tests\.test_\w+(?:\.\w+)*", label) for label in labels
    ):
        raise ValueError("Empty, repeated or invalid Django selector")
    bins = [[] for _ in range(slots)]
    load = [0] * slots
    # The upgrade comparison uses two cores. Leave it a shorter test queue.
    if upgrade:
        reserve = 0.66 if slots == 4 else 0.58
        load[0] = sum(weights.get(label, 20) for label in labels) * reserve / slots
    for label in sorted(labels, key=lambda name: -weights.get(name, 20)):
        # Keep explicit class/method checks separate from whole-module checks.
        candidates = [i for i, group in enumerate(bins) if not any(
            label.startswith(other + ".") or other.startswith(label + ".") for other in group)]
        target = min(candidates, key=load.__getitem__)
        bins[target].append(label)
        # Django schedules TransactionTestCase last. The two migration
        # histories occupy two workers and leave two idle at the tail.
        cost = weights.get(label, 20)
        if label == "tests.test_pmo_schema_upgrade":
            cost *= 2
        # The long closure test cannot be split. Reserve its measured
        # single-worker time to avoid a late backlog on shared runners.
        if label == "tests.test_chat_line_stations":
            cost += 161
        load[target] += cost
    # Django caps parallelism by class count before it creates our suite.
    # A single very heavy module can otherwise run serially. Move only the
    # cheapest independent modules, without duplicating tests or fixtures.
    for group in bins:
        while len(group) < 4:
            occupied = {name.split(".")[1] for name in group}
            options = [(weights.get(name, 20), name, donor) for donor in bins if len(donor) > 4
                       for name in donor if name.split(".")[1] not in occupied]
            if not options:
                break
            _, name, donor = min(options)
            donor.remove(name)
            group.append(name)
    if any(not group for group in bins) or sorted(sum(bins, [])) != sorted(labels):
        raise ValueError("Incomplete CI matrix")
    return [{"group": f"{i+1} of {slots}", "verify": i == 0, "suites": " ".join(group)}
            for i, group in enumerate(bins)]


if __name__ == "__main__":
    count, rank = contenders()
    slots, tasks = allocation(count, rank)
    if sys.argv[1] == "backend":
        weights = suite_weights()
        labels = os.environ["SUITES"].split()
        check_required_suites(labels)
        rows = distribute(labels, weights, slots, bool(os.environ.get("PARENT")))
        if not rows[0]["verify"] or sum(row["verify"] for row in rows) != 1:
            raise ValueError("Expected one migration verifier in group one")
        matrix = {"include": rows}
    else:
        matrix = {"task": tasks}
    print(f"Detected {count} active changes. {slots} backend groups and {len(tasks)} frontend jobs.")
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        print("matrix=" + json.dumps(matrix), file=output)
