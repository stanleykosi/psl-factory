from time import monotonic

from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_safe

_MIGRATIONS_OK_UNTIL = 0.0
_CACHE_SECONDS = 30.0


@require_safe
def health(request):
    global _MIGRATIONS_OK_UNTIL
    now = monotonic()
    reason = 'database_unavailable'
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            ready = cursor.fetchone() is not None
        if ready and now >= _MIGRATIONS_OK_UNTIL:
            executor = MigrationExecutor(connection)
            ready = not executor.migration_plan(executor.loader.graph.leaf_nodes())
            if ready:
                _MIGRATIONS_OK_UNTIL = now + _CACHE_SECONDS
            else:
                reason = 'pending_migrations'
    except DatabaseError:
        ready = False
    if not ready:
        _MIGRATIONS_OK_UNTIL = 0.0
        return JsonResponse({'status': 'unavailable', 'reason': reason}, status=503)
    return HttpResponse('ok', content_type='text/plain')
