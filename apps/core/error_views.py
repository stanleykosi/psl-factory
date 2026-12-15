"""API and private file errors never expose HTML or a server traceback."""
from django.core.exceptions import RequestDataTooBig

from .factory_api.http import error, missing as missing_record


def bad_request(request, exception):
    if isinstance(exception, RequestDataTooBig):
        return error(413, 'request_too_large', 'The request exceeds the application size limit.')
    return error(400, 'bad_request', 'Check the request and try again.')


def forbidden(request, exception):
    return error(403, 'forbidden', 'You do not have permission for this action.')


def missing(request, exception):
    return missing_record()


def failed(request):
    return error(500, 'internal_error', 'The request could not be completed. Check the current work before retrying.')


def csrf_failure(request, reason=''):
    return error(403, 'csrf_failed', 'Refresh your session and try again.')
