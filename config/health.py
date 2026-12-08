from time import monotonic

from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.http import HttpResponse
from django.views.decorators.http import require_safe

_MIGRATIONS_OK_UNTIL = 0.0
_CACHE_SECONDS = 30.0


@require_safe
def health(request):
    global _MIGRATIONS_OK_UNTIL
    now = monotonic()
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            ready = cursor.fetchone() is not None
        if ready and now >= _MIGRATIONS_OK_UNTIL:
            executor = MigrationExecutor(connection)
            ready = not executor.migration_plan(executor.loader.graph.leaf_nodes())
            if ready:
                _MIGRATIONS_OK_UNTIL = now + _CACHE_SECONDS
    except DatabaseError:
        _MIGRATIONS_OK_UNTIL = 0.0
        ready = False
    return HttpResponse('ok' if ready else 'unavailable', status=200 if ready else 503, content_type='text/plain')
