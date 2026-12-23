#!/usr/bin/env bash
# Exercise comparison selection in a tiny throwaway Git repository on the runner.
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
expected=$(printf "required=true\nparent=%s" "$base")
check append "$expected"
echo changed > "$old"
check modified "$expected"
git restore --source="$base" "$old"
echo changed > requirements.lock
check dependency "$expected"
echo changed > config/settings.py
check settings "$expected"
git mv "$old" apps/example/migrations/0001_renamed.py
check renamed "$expected"
git restore --source="$base" --staged --worktree apps
check dependency-only required=false
if bash "$selector" invalid; then exit 1; fi
