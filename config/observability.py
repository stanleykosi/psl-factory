"""Request correlation and allowlisted structured logs, including Django error paths."""
from contextvars import ContextVar
import json
import logging
import re
from time import monotonic
from uuid import uuid4

from django.conf import settings

_current_request = ContextVar('current_request', default=None)
_access = logging.getLogger('psl.access')
_request_id = re.compile(r'[A-Za-z0-9._-]{1,64}')


class RequestIDMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        supplied = request.headers.get('X-Request-ID', '')
        request.request_id = supplied if _request_id.fullmatch(supplied) else uuid4().hex
        token = _current_request.set(request)
        started = monotonic()
        try:
            response = self.get_response(request)
            response['X-Request-ID'] = request.request_id
            _access.info('request', extra={'status_code': response.status_code,
                                           'duration_ms': round((monotonic() - started) * 1000)})
            return response
        finally:
            _current_request.reset(token)


class RequestFilter(logging.Filter):
    def filter(self, record):
        # Django can log a response after the middleware has returned.
        request = getattr(record, 'request', None) or _current_request.get()
        record.request_id = getattr(request, 'request_id', None)
        record.revision = settings.DEPLOYMENT_REVISION
        record.route = getattr(getattr(request, 'resolver_match', None), 'route', None)
        method = getattr(request, 'method', None)
        record.method = method if method in ('GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS') else None
        return True


class SafeFormatter(logging.Formatter):
    def format(self, record):
        # Never interpolate message arguments, raw URLs, headers, bodies or tracebacks.
        data = {
            'time': record.created, 'level': record.levelname, 'logger': record.name,
            'request_id': record.request_id, 'revision': record.revision,
            'method': record.method, 'route': record.route, 'status': getattr(record, 'status_code', None),
        }
        for key, pattern in (
            ('event_type', r'staff_role_sync_failed|staff_role_sync_deferred'),
            ('operation_ref', r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'),
            ('failure_category', r'database|validation|permission|missing_record|contention'),
            ('retry_status', r'pending|manual_review|record_failed'),
        ):
            value = getattr(record, key, None)
            if isinstance(value, str) and re.fullmatch(pattern, value):
                data[key] = value
        if hasattr(record, 'duration_ms'):
            data['duration_ms'] = record.duration_ms
        else:
            data['source'] = f'{record.module}.{record.funcName}:{record.lineno}'
        if record.exc_info and record.exc_info[0]:
            data['exception'] = record.exc_info[0].__name__
        return json.dumps(data, separators=(',', ':'))
