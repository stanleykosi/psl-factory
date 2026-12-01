#!/bin/bash
# usage: ship.sh <worktree> "<title>" "<body>"  — lane-pr then pr-merge; stops on any failure
C=/Users/Hunchoo/psl-factory-main/delivery/connect
out=$($C/lane-pr.sh "$1" "$2" "$3" 2>&1); rc=$?
echo "$out" | tail -4
[ $rc = 0 ] || { echo "LANE-PR FAILED ($rc)"; exit $rc; }
pr=$(echo "$out" | grep -o 'pull/[0-9]*' | tail -1 | cut -d/ -f2); sha=$(echo "$out" | tail -1)
[ -n "$pr" ] && [ ${#sha} = 40 ] || { echo "NO PR/SHA"; exit 5; }
$C/pr-merge.sh $pr $sha
