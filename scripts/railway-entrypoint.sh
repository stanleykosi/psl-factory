#!/bin/sh
set -eu

case "${PSL_SERVICE_ROLE-api}" in
    api|worker) ;;
    *) echo 'PSL_SERVICE_ROLE must be api or worker' >&2; exit 64 ;;
esac
if [ "$(id -u)" != 10001 ] || [ "$(id -g)" != 10001 ]; then
    echo 'Run as psl (10001:10001). Initialize volume ownership separately.' >&2
    exit 77
fi
if [ "${PSL_SERVICE_ROLE-api}" = worker ]; then
    [ "$#" = 0 ] || { echo 'Worker cannot run API commands' >&2; exit 64; }
    exec sh /app/railway-worker.sh
fi

if [ "${PSL_RUN_MIGRATIONS-1}" = "" ] || [ "${PSL_MIGRATION_MODE-startup}" = "" ]; then
    echo 'Migration settings cannot be empty' >&2
    exit 64
fi
case "${PSL_RUN_MIGRATIONS-}:${PSL_MIGRATION_MODE-}" in
    :|1:|:startup|1:startup) mode=startup ;;
    0:|:predeploy|0:predeploy) mode=predeploy ;;
    *) echo 'Use PSL_RUN_MIGRATIONS=0 (predeploy) or 1 (startup) without conflicting modes' >&2; exit 64 ;;
esac
if [ "$#" = 1 ] && [ "$1" = migrate ]; then
    exec python scripts/run_migrations.py
fi
[ "$#" = 0 ] || { echo 'Unexpected API startup argument' >&2; exit 64; }
if [ ! -d /app/.runtime ] || [ ! -w /app/.runtime ] || [ ! -x /app/.runtime ]; then
    echo 'Mount a writable /app/.runtime owned by 10001:10001' >&2
    exit 77
fi

# Forward shutdown during startup too. Never launch Gunicorn after a cancelled check.
child=
stop() {
    if [ -n "$child" ]; then
        kill -TERM "$child" 2>/dev/null || true
        wait "$child" || true
    fi
    exit 0
}
trap stop TERM INT
if [ "$mode" = startup ]; then
    python scripts/run_migrations.py &
else
    python manage.py migrate --check &
fi
child=$!
wait "$child"
child=
exec gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-8080}" \
    --workers "${PSL_GUNICORN_WORKERS:-2}" --threads "${PSL_GUNICORN_THREADS:-4}" \
    --timeout "${PSL_GUNICORN_TIMEOUT:-120}" --graceful-timeout "${PSL_GUNICORN_GRACEFUL_TIMEOUT:-120}" \
    --error-logfile -
