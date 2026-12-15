#!/usr/bin/env bash
# Exercise cache selection in a tiny throwaway Git repository on the runner.
set -euo pipefail
selector="$PWD/.github/scripts/migration-base.sh"
cd "$(mktemp -d)"
git init --quiet
git config user.name CI
git config user.email ci@example.invalid
mkdir -p apps/example/migrations config
old=apps/example/migrations/0001_initial.py
new=apps/example/migrations/0002_new.py
echo original > "$old"
touch requirements.lock requirements.deploy.txt config/settings.py
git add .
git commit -qm base
base=$(git rev-parse HEAD)
export GITHUB_OUTPUT="$PWD/result"
check() {
  git add -u
  git commit -qm "$1"
  : > "$GITHUB_OUTPUT"
  bash "$selector" "$base"
  test "$(cat "$GITHUB_OUTPUT")" = "$2"
}
touch "$new"
git add "$new"
check append append=true
test "$(cat ".previous-schema/$old")" = original
test -f .previous-schema/config/settings.py
test -f .previous-schema/requirements.lock
test -f .previous-schema/requirements.deploy.txt
test ! -e ".previous-schema/$new"
mv .previous-schema exported
echo changed > "$old"
check modified ''
git restore --source="$base" "$old"
echo changed > requirements.lock
check dependency ''
git restore --source="$base" requirements.lock
echo changed > config/settings.py
check settings ''
git restore --source="$base" config/settings.py
git mv "$old" apps/example/migrations/0001_renamed.py
check renamed ''
