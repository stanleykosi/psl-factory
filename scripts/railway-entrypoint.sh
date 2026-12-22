#!/bin/sh
set -eu

if [ "$(id -u)" = 0 ]; then
    # A Railway volume hides the image's directory and may contain root-owned artifacts.
    mkdir -p /app/.runtime
    chown -hR 10001:10001 /app/.runtime
    exec setpriv --reuid=10001 --regid=10001 --init-groups sh "$0" "$@"
fi

if [ "${1:-}" = migrate ]; then
    exec python scripts/run_migrations.py
fi
if [ "${PSL_SERVICE_ROLE:-}" = worker ]; then
    exec sh /app/railway-worker.sh
fi

case "${PSL_MIGRATION_MODE:-startup}" in
    startup) python scripts/run_migrations.py ;;
    predeploy) python manage.py migrate --check ;;
    *) echo 'PSL_MIGRATION_MODE must be startup or predeploy' >&2; exit 1 ;;
esac
exec gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-8080}" \
    --workers "${PSL_GUNICORN_WORKERS:-2}" --threads "${PSL_GUNICORN_THREADS:-4}" \
    --timeout "${PSL_GUNICORN_TIMEOUT:-120}" --graceful-timeout "${PSL_GUNICORN_GRACEFUL_TIMEOUT:-30}" \
    --error-logfile -
