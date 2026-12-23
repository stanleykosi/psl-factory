from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.finance import intuit_connection as connection
from .http import BOOLEAN, DATETIME, TEXT, array, choice, endpoint, nullable, obj

READ = obj({'at': DATETIME, 'through': nullable(TEXT)})
STATUS = obj({'configured': BOOLEAN, 'status': choice('connected', 'disconnected', 'reconnect_required', 'revocation_pending'),
              'organisation': TEXT, 'environment': nullable(TEXT), 'company_ending': nullable(TEXT),
              'redirect_uri': nullable(TEXT), 'missing': array(TEXT), 'invoice_read_binding': TEXT,
              'can_manage': BOOLEAN, 'sample': BOOLEAN, 'company_name': nullable(TEXT), 'connected_by': nullable(TEXT),
              'connected_at': nullable(DATETIME), 'access_until': nullable(DATETIME), 'refresh_until': nullable(DATETIME), 'waiting_at_intuit': BOOLEAN,
              'disconnected_by': nullable(TEXT), 'disconnected_at': nullable(DATETIME),
              'reads': nullable(obj({name: nullable(READ) for name in ('invoices', 'company', 'receivables')}))})


@endpoint(response=STATUS, summary='Read the QuickBooks connection status (read only unless the person is an organisation Admin)')
def status(request):
    return connection.describe(request.user, include_refresh=True)


@endpoint(method='POST', request=obj({}), response=obj({'authorize_url': TEXT}),
          summary='Begin an Admin-authorized QuickBooks accounting connection')
def start(request, *, body):
    return {'authorize_url': connection.start(request)}


@endpoint(method='POST', request=obj({}), response=STATUS, summary='Pause accounting reads and revoke the Intuit grant')
def disconnect(request, *, body):
    connection.disconnect(request.user)
    return connection.describe(request.user, include_refresh=True)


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
