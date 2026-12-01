#!/bin/bash
# usage: lane-pr.sh <worktree> "<PR title>" "<PR body>"
# merges origin/main, unions the three shared append-only files, checks, pushes, opens PR, prints PR number
set -e
WT=$1; TITLE=$2; BODY=$3
cd "$WT"
git fetch -q origin
if ! git merge -q origin/main --no-edit >/dev/null 2>&1; then
  for f in $(git diff --name-only --diff-filter=U); do
    case "$f" in
      frontend/src/features/workspace/lines/index.ts|frontend/tests/next-config.test.ts|frontend/mock/server.mjs|frontend/tests/rfp-submission.test.tsx|frontend/src/api/types.ts)
        python3 /Users/Hunchoo/psl-factory-main/delivery/connect/union.py "$f"; git add "$f";;
      *) echo "UNRESOLVED $f"; exit 3;;
    esac
  done
  git commit -qm "Merge main"
fi
cd frontend
node --check mock/server.mjs || { echo 'SERVER.MJS SYNTAX BROKEN after merge'; exit 4; }
npx tsc --noEmit
npx eslint src tests mock --max-warnings 0 >/dev/null
npx vitest run tests/next-config.test.ts tests/mock-contract* 2>&1 | grep -E "Tests " 
cd ..
git push -q origin HEAD
printf '%s\n' "$BODY" > /tmp/prbody.$$
gh pr create --title "$TITLE" --body-file /tmp/prbody.$$ | tail -1
git rev-parse HEAD
