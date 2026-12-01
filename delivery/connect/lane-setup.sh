#!/bin/bash
# usage: lane-setup.sh F-xx short-name
set -e
F=$1; SHORT=$2
[ "$(python3 -c "import json;print(json.load(open(\"/Users/Hunchoo/psl-factory-main/delivery/features/$F/feature.json\"))[\"state\"])" 2>/dev/null)" = DONE ] && { echo "REFUSED: $F is DONE"; exit 2; }
REC=/Users/Hunchoo/psl-factory-main
TASK=$(python3 -c "import json;print(json.load(open('$REC/delivery/features/$F/feature.json'))['task_ids'][0])")
BR=$(echo "$TASK" | tr 'A-Z' 'a-z')-$SHORT
LOW=$(echo "$F" | tr 'A-Z' 'a-z' | tr -d '-')
WT=/Users/Hunchoo/psl-factory-worktrees/lane-$LOW
cd /Users/Hunchoo/psl-factory
git fetch -q origin
git worktree add -q --no-checkout -b "$BR" "$WT" origin/main
cd "$WT"
git sparse-checkout set --no-cone '/*' '!/docs/' '!/delivery/'
git checkout -q
cp -cR /Users/Hunchoo/psl-factory/frontend/node_modules frontend/node_modules
BASE=$(git rev-parse HEAD)
cd $REC
FT="python3 /Users/Hunchoo/software-factory/packages/delivery/feature.py --project $REC"
$FT set $F "git.task_branch=\"$BR\"" >/dev/null
$FT set $F "git.worktree=\"$WT\"" >/dev/null
$FT set $F "git.base_sha=\"$BASE\"" >/dev/null
echo "$F $BR $WT $BASE"
