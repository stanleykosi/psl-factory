from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.finance import intuit_connection as connection
from .http import BOOLEAN, TEXT, array, choice, endpoint, nullable, obj

STATUS = obj({'configured': BOOLEAN, 'status': choice('connected', 'disconnected', 'reconnect_required', 'revocation_pending'),
              'organisation': TEXT, 'environment': nullable(TEXT), 'company_ending': nullable(TEXT),
              'redirect_uri': nullable(TEXT), 'missing': array(TEXT), 'invoice_read_binding': TEXT})


@endpoint(response=STATUS, summary='Read the organisation Admin’s QuickBooks connection status')
def status(request):
    return connection.describe(request.user)


@endpoint(method='POST', request=obj({}), response=obj({'authorize_url': TEXT}),
          summary='Begin an Admin-authorized QuickBooks accounting connection')
def start(request, *, body):
    return {'authorize_url': connection.start(request)}


@endpoint(method='POST', request=obj({}), response=STATUS, summary='Pause accounting reads and revoke the Intuit grant')
def disconnect(request, *, body):
    connection.disconnect(request.user)
    return connection.describe(request.user)


@require_GET
@never_cache
def callback(request):
    try:
        result = connection.complete(request)
    except PermissionDenied:
        result = 'invalid'
    response = HttpResponseRedirect(connection.SETUP + '?result=' + result)
    response['Referrer-Policy'] = 'no-referrer'
    return response


# This provider return is a browser redirect, independent of the JSON endpoints.
callback.operation = {'method': 'GET'}
