#!/usr/bin/env bash
# Export the exact inputs of a compatible previous GitHub schema key.
set -euo pipefail
base=$1
if [[ -z "$base" ]]; then
  base=$(git rev-parse --verify HEAD^ 2>/dev/null) || exit 0
fi
[[ "$base" =~ ^[a-f0-9]{40}$ && "$base" != 0000000000000000000000000000000000000000 ]] || exit 0
git cat-file -e "$base^{commit}" 2>/dev/null || git fetch --quiet --no-tags --depth=1 origin "$base"
inputs=('apps/*/migrations/*.py' requirements.lock requirements.deploy.txt config/settings.py)
changes=$(git diff --no-renames --name-status "$base" HEAD -- "${inputs[@]}")
[[ -n "$changes" ]] || exit 0
# Edits, deletions, replacements and changes to dependency inputs always go cold.
while IFS=$'\t' read -r status file; do
  [[ "$status" == A && "$file" =~ ^apps/[a-zA-Z0-9_]+/migrations/[0-9]+_[a-zA-Z0-9_]+\.py$ ]] || exit 0
done <<< "$changes"
mkdir .previous-schema
git archive "$base" -- "${inputs[@]}" | tar -x -C .previous-schema
echo 'append=true' >> "$GITHUB_OUTPUT"
