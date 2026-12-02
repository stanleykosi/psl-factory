#!/bin/bash
# usage: pr-merge.sh <pr> <head sha>  — waits for checks, re-runs failed once, merges with match-head
PR=$1; SHA=$2
# Never merge before CI has reported: wait up to 15 minutes for a checks row.
for i in $(seq 1 45); do gh pr checks $PR 2>/dev/null | grep -q '^checks' && break; sleep 20; done
gh pr checks $PR 2>/dev/null | grep -q '^checks' || { echo "NO CHECKS REPORTED; not merging"; exit 1; }
for attempt in 1 2; do
  sleep 30
  until ! gh pr checks $PR 2>/dev/null | grep '^checks' | grep -q pending; do sleep 20; done
  if gh pr checks $PR | grep '^checks' | grep -q fail; then
    if [ $attempt = 1 ]; then
      RUN=$(gh pr checks $PR | grep '^checks' | grep fail | head -1 | sed -E 's#.*/runs/([0-9]+)/.*#\1#')
      echo "re-running failed run $RUN"; gh run view $RUN --log-failed 2>/dev/null | grep -E "FAIL " | head -5
      gh run rerun $RUN --failed; continue
    fi
    echo "CHECKS FAILED twice"; exit 1
  fi
  gh pr merge $PR --squash --match-head-commit $SHA && gh pr view $PR --json state,mergeCommit -q '.state+" "+.mergeCommit.oid'; exit 0
done
