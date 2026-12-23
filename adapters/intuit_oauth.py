"""Intuit's accounting authorization-code grant. Only fixed Intuit hosts receive credentials."""
import base64
import json
from datetime import timedelta
from http.client import HTTPException
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from .quickbooks_limits import CompanyBudget
from .quickbooks_online import ID, NoRedirect, ORIGINS

AUTHORIZE = 'https://appcenter.intuit.com/connect/oauth2'
TOKEN = 'https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer'
REVOKE = 'https://developer.api.intuit.com/v2/oauth2/tokens/revoke'
SCOPE = 'com.intuit.quickbooks.accounting'


class ProviderError(Exception):
    def __init__(self, code='provider_unavailable'):
        self.code = code
        super().__init__(code)


def authorize(client, redirect, state):
    return AUTHORIZE + '?' + urlencode(dict(client_id=client, redirect_uri=redirect, state=state,
                                           scope=SCOPE, response_type='code'))


def fetch(request, *, deadline=None):
    handlers = [ProxyHandler({}), NoRedirect()]
    if request.get_method() == 'GET':
        for environment, origin in ORIGINS.items():
            if request.full_url.startswith(origin+'/v3/company/'):
                realm = request.full_url.split('/')[5]
                handlers.append(CompanyBudget((environment, realm), lambda delay: ProviderError('rate_limit')))
                break
    opener = build_opener(*handlers)
    timeout = min(8, deadline - monotonic()) if deadline is not None else 8
    if timeout <= 0:
        raise TimeoutError('QuickBooks read deadline expired')
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(65537)
            if len(raw) > 65536:
                raise ProviderError()
            return json.loads(raw) if raw else {}
    except HTTPError as exc:
        with exc:
            if exc.code == 400:
                try:
                    data = json.loads(exc.read(4096))
                except (ValueError, UnicodeError):
                    data = {}
                if isinstance(data, dict) and data.get('error') == 'invalid_grant':
                    raise ProviderError('invalid_grant') from None
        raise ProviderError() from None
    except (OSError, HTTPException, ValueError, RecursionError):
        raise ProviderError() from None


def post(url, client, secret, fields, *, json_body=False, deadline=None):
    auth = base64.b64encode(f'{client}:{secret}'.encode()).decode('ascii')
    content = json.dumps(fields) if json_body else urlencode(fields)
    request = Request(url, data=content.encode(), method='POST', headers={
        'Authorization': 'Basic ' + auth, 'Accept': 'application/json',
        'Content-Type': 'application/json' if json_body else 'application/x-www-form-urlencoded',
    })
    return fetch(request) if deadline is None else fetch(request, deadline=deadline)


def tokens(client, secret, grant, *, deadline=None):
    data = post(TOKEN, client, secret, grant, deadline=deadline)
    if not isinstance(data, dict) or str(data.get('token_type')).lower() != 'bearer':
        raise ProviderError()
    for key in ('access_token', 'refresh_token'):
        token = data.get(key)
        if not isinstance(token, str) or not 0 < len(token) <= 4096 or not all(32 < ord(c) < 127 for c in token):
            raise ProviderError()
    for key in ('expires_in', 'x_refresh_token_expires_in'):
        if type(data.get(key)) is not int or not 0 < data[key] <= 366 * 86400:
            raise ProviderError()
    return (data['access_token'], data['refresh_token'], timedelta(seconds=data['expires_in']),
            timedelta(seconds=data['x_refresh_token_expires_in']))


def verify_company(environment, realm, access):
    if not ID.fullmatch(realm):
        raise ProviderError()
    data = fetch(Request(f'{ORIGINS[environment]}/v3/company/{realm}/companyinfo/{realm}',
                         headers={'Authorization': 'Bearer ' + access, 'Accept': 'application/json'}))
    company = data.get('CompanyInfo') if isinstance(data, dict) else None
    if not isinstance(company, dict) or not isinstance(company.get('CompanyName'), str) or not company['CompanyName']:
        raise ProviderError()
    return company['CompanyName'][:200]


def revoke(client, secret, refresh):
    post(REVOKE, client, secret, {'token': refresh}, json_body=True)
