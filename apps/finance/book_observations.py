"""Private QuickBooks read projections for a currently authorised company Finance Lead.

Only fixed read operations cross the adapter. A cache hit still needs the current role,
company and consent generation. Project or employee details never enter an LLM prompt.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json

from cryptography.fernet import InvalidToken
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from adapters import quickbooks_reports as qb
from apps.agents.assistant_models import AssistantBookCache
from apps.core.services import event
from apps.documents.contracts import digest
from apps.identity.factory_access import finance_lead_membership
from . import intuit_connection as connection

TTL = 120


def authority(conversation):
    actor, case = conversation.actor, conversation.case
    if (conversation.persona != 'chidi' or conversation.actor_id != actor.pk or not actor.is_active
            or not actor.is_authenticated):
        raise PermissionDenied
    membership = finance_lead_membership(actor, case)
    config = connection.options()
    if (not membership or (case.tenant, case.synthetic) != (config['tenant'], config['synthetic'])):
        raise PermissionDenied
    home = connection.home_for(config)
    if conversation.scope != 'department' and case.pk != home.pk:
        raise PermissionDenied
    return home, config, membership


def access(conversation):
    home, config, membership = authority(conversation)
    _, grant = connection.managed_row(home, config)
    pin = digest(['qbo-finance-read/1', str(home.pk), membership, conversation.actor_id,
                  str(grant.generation), grant.configuration])
    return home, config, grant, pin


def current(conversation, pin):
    cache = getattr(conversation, '_chat_read_cache', None)
    key = ('qbo_access', conversation.actor_id, str(conversation.case_id), conversation.scope)
    if cache is not None and key in cache:
        return bool(pin) and cache[key] == pin
    try:
        expected = access(conversation)[3]
    except (ValidationError, PermissionDenied):
        expected = None
    if cache is not None:
        cache[key] = expected
    return bool(pin) and expected == pin


def _request(company, token, request):
    kind, *arguments = request
    try:
        if kind == 'report':
            return {'data': qb.report(company, token, *arguments)}
        if kind == 'count':
            return {'data': qb.count(company, token, *arguments)}
        if kind == 'chart':
            return {'data': qb.account_codes(company, token)}
        if kind == 'files':
            from adapters.quickbooks_files import inspect_page
            return {'data': inspect_page(company, token, *arguments)}
        if kind == 'all_accounts':
            return {'data': qb.count(company, token, 'Account', include_inactive=True)}
        if kind == 'list':
            return {'data': qb.records(company, token, *arguments)}
        if kind == 'all_account_rows':
            return {'data': qb.records(company, token, 'Account', offset=arguments[0], include_inactive=True)}
        raise ValueError('Unknown accounting read.')
    except qb.Unavailable as exc:
        return {'error': str(exc)}


def observe(conversation, requests, *, fresh=False):
    """Fetch independent, bounded reads in parallel without passing the ORM or user input to threads."""
    if not requests or len(requests) > 36:
        raise ValueError('Choose a smaller accounting view.')
    home, config, grant, pin = access(conversation)
    now = timezone.now()
    keys = {name: digest([pin, request]) for name, request in requests.items()}
    sealed = connection.vault(grant)
    results = {}
    if not fresh:
        hits = AssistantBookCache.objects.filter(key__in=keys.values(), expires_at__gt=now).in_bulk()
        for name, key in keys.items():
            if key in hits:
                try:
                    packet = json.loads(sealed.decrypt(hits[key].sealed.encode(), ttl=TTL))
                    if packet.get('key') == key:
                        results[name] = packet
                except (InvalidToken, ValueError, TypeError, AttributeError):
                    pass
    missing = [name for name in requests if name not in results]
    if missing:
        token = connection.access_token(home, config, str(grant.generation))
        company = config['environment'], config['realm']
        with ThreadPoolExecutor(max_workers=4) as pool:
            tasks = {name: pool.submit(_request, company, token, requests[name]) for name in missing}
            for name, task in tasks.items():
                results[name] = dict(task.result(), key=keys[name], at=timezone.now().isoformat())
    if access(conversation)[3] != pin:
        raise PermissionDenied
    writes = []
    for name in missing:
        packet = results[name]
        if 'error' not in packet:
            encoded = json.dumps(packet, separators=(',', ':'), allow_nan=False).encode()
            writes.append(AssistantBookCache(key=keys[name], sealed=sealed.encrypt(encoded).decode(),
                                             expires_at=now + timedelta(seconds=TTL)))
    if writes:
        AssistantBookCache.objects.bulk_create(writes, update_conflicts=True, unique_fields=['key'],
                                                update_fields=['sealed', 'expires_at'])
        AssistantBookCache.objects.filter(expires_at__lte=now).delete()
    event(conversation.actor, home, 'finance.quickbooks_chat_read', conversation=str(conversation.pk),
          operations=[list(req) for req in requests.values()], refreshed=len(missing),
          unavailable=[name for name, item in results.items() if 'error' in item])
    return dict(pin=pin, as_of=min(packet['at'] for packet in results.values()),
                cached=len(results) - len(missing), sample=config['environment'] == 'sandbox',
                data={name: results[name]['data'] for name in requests if 'data' in results[name]},
                errors={name: results[name]['error'] for name in requests if 'error' in results[name]})
