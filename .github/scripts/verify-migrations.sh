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
  local previous="$RUNNER_TEMP/previous-release"
  local data="$PWD/.github/scripts/upgrade_data.py"
  test "$(git -C "$previous" rev-parse HEAD)" = "${PARENT:?Missing comparison SHA}"
  (
    cd "$previous"
    export PGDATABASE=test_upgrade
    python -m venv "$RUNNER_TEMP/parent-env"
    local_python="$RUNNER_TEMP/parent-env/bin/python"
    "$local_python" -m pip install -q -r requirements.lock -r requirements.deploy.txt
    "$local_python" manage.py migrate --noinput --verbosity 0
    "$local_python" manage.py migrate --check
    "$local_python" "$data" seed
  )
  prepare test_upgrade
  PGDATABASE=test_upgrade python "$data" verify
  pg createdb -U psl test_upgrade_copy
  pg pg_dump -U psl -Fc -Z0 test_upgrade | pg pg_restore --exit-on-error -U psl -d test_upgrade_copy
  snapshot test_upgrade_copy > "$RUNNER_TEMP/upgrade.sql"
}
# No dependency between histories. Start both and require both exit codes.
upgrade_snapshot &
upgrade_pid=$!
pg createdb -U psl test_fresh
prepare test_fresh
echo "Fresh migration complete after ${SECONDS}s."
pg pg_dump -U psl -Fc test_fresh > "$RUNNER_TEMP/fresh.dump"
# Compare both databases after the same pg_dump/restore normalization.
pg createdb -U psl test_clean_copy
pg pg_restore --exit-on-error -U psl -d test_clean_copy < "$RUNNER_TEMP/fresh.dump"
snapshot test_clean_copy > "$RUNNER_TEMP/fresh.sql"
wait "$upgrade_pid"
diff -u "$RUNNER_TEMP/fresh.sql" "$RUNNER_TEMP/upgrade.sql"
echo "$PARENT" > "$RUNNER_TEMP/verified-parent"
echo "Verified populated upgrade from $PARENT against a clean installation."
