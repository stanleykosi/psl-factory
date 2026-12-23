"""Run once per deployment, using the same PostgreSQL session for DDL and locking."""
import os
from pathlib import Path
import sys

import django
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

# Fixed across releases and replicas. PostgreSQL scopes this key to the database.
MIGRATION_LOCK = 0x50534C4D494752


def run_migrations():
    if os.getenv('PSL_SERVICE_ROLE', 'api') != 'api':
        raise CommandError('Only the api role may migrate. Refusing worker or unknown role.')
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '15s'")
            cursor.execute("SET statement_timeout = '120s'")
            cursor.execute('SELECT pg_advisory_lock(%s)', [MIGRATION_LOCK])
            try:
                # A session lock spans Django's per-migration commits and non-atomic DDL.
                call_command('migrate', interactive=False, skip_checks=False)
            finally:
                cursor.execute('SELECT pg_advisory_unlock(%s)', [MIGRATION_LOCK])
    finally:
        # Also drops the lock if the unlock failed, and discards session timeouts.
        connection.close()


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
    django.setup()
    run_migrations()
