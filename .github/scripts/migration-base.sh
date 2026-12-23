#!/usr/bin/env bash
# The diff determines whether an upgrade is mandatory. Cache availability never does.
set -euo pipefail
base=$1
if [[ -z "$base" || "$base" == 0000000000000000000000000000000000000000 ]]; then
  base=$(git rev-parse --verify HEAD^) || { echo '::error::Missing migration comparison parent'; exit 1; }
fi
[[ "$base" =~ ^[a-f0-9]{40}$ ]] || { echo '::error::Invalid migration base'; exit 1; }
git cat-file -e "$base^{commit}" 2>/dev/null || git fetch --quiet --no-tags --depth=1 origin "$base"
changes=$(git diff --no-renames --name-only "$base" HEAD -- 'apps/*/migrations/*.py')
if [[ -z "$changes" ]]; then
  echo "No migration changes from $base."
  echo "required=false" >> "$GITHUB_OUTPUT"
  exit 0
fi
echo "Required migration comparison from $base:"
echo "$changes"
printf "required=true\nparent=%s\n" "$base" >> "$GITHUB_OUTPUT"
