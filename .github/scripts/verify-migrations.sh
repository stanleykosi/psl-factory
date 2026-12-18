#!/usr/bin/env bash
# Use independent databases alongside the workflow tests. Always exercise a clean install.
set -euo pipefail
pg() { docker exec -i "$PG_CONTAINER" "$@"; }
prepare() {
  if [[ "$1" == test_fresh ]]; then
    PGDATABASE=$1 python .github/scripts/fresh_install.py migrate --noinput --verbosity 0
  else
    PGDATABASE=$1 python manage.py migrate --noinput --verbosity 0
  fi
  PGDATABASE=$1 python manage.py migrate --check
}
snapshot() {
  # Compare all DDL (including database triggers and functions). PostgreSQL
  # randomizes the psql restrict key on every dump.
  pg pg_dump -U psl --schema-only "$1" | sed -E '/^\\(un)?restrict /d'
  pg psql -XAt -U psl -v ON_ERROR_STOP=1 -d "$1" <<'SQL'
SELECT app, name FROM django_migrations ORDER BY 1, 2;
SELECT app_label, model FROM django_content_type ORDER BY 1, 2;
SELECT c.app_label, c.model, p.codename, p.name
FROM auth_permission p JOIN django_content_type c ON c.id = p.content_type_id ORDER BY 1, 2, 3;
SQL
}
upgrade_snapshot() {
  pg createdb -U psl test_upgrade
  pg pg_restore --exit-on-error -U psl -d test_upgrade < "$RUNNER_TEMP/clean.dump"
  prepare test_upgrade
  pg createdb -U psl test_upgrade_copy
  pg pg_dump -U psl -Fc -Z0 test_upgrade | pg pg_restore --exit-on-error -U psl -d test_upgrade_copy
  snapshot test_upgrade_copy > "$RUNNER_TEMP/upgrade.sql"
}
# No dependency between histories. Start both and require both exit codes.
if [[ "$HIT" == true ]]; then
  upgrade_snapshot &
  upgrade_pid=$!
fi
pg createdb -U psl test_fresh
prepare test_fresh
echo "Fresh migration complete after ${SECONDS}s."
# Only the clean installation may become the next reusable baseline.
pg pg_dump -U psl -Fc test_fresh > "$RUNNER_TEMP/fresh.dump"
if [[ "$HIT" == true ]]; then
  # PostgreSQL rewrites casts in array predicates and groups of AND terms
  # on restore. Compare the same round trip without filtering any constraints.
  pg createdb -U psl test_clean_copy
  pg pg_restore --exit-on-error -U psl -d test_clean_copy < "$RUNNER_TEMP/fresh.dump"
  snapshot test_clean_copy > "$RUNNER_TEMP/fresh.sql"
  wait "$upgrade_pid"
  diff -u "$RUNNER_TEMP/fresh.sql" "$RUNNER_TEMP/upgrade.sql"
  echo 'Clean installation and upgrade agree.'
else
  echo '::notice::No compatible parent cache. All test jobs must migrate from scratch.'
fi
