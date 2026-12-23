"""Private QuickBooks read projections for a currently authorised company Finance Lead.

Only fixed read operations cross the adapter. A cache hit still needs the current role,
company and consent generation. Project or employee details never enter an LLM prompt.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
from random import uniform
from threading import Event
from time import monotonic, sleep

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
_STATUSES = frozenset({
    'configuration', 'currency_missing', 'file_access', 'file_changed', 'not_permitted', 'period_mismatch',
    'rate_limit', 'reconnect', 'retry_after', 'timeout', 'too_large', 'transient', 'unavailable',
    'unexpected_reply', 'unsupported',
})
_TEMPORARY_BATCH = frozenset({'http_500', 'temporary_dns'})
_PAUSE_RETRIES = frozenset({'rate_limit', 'retry_after', 'reconnect', 'not_permitted'})
_DIAGNOSTICS = _STATUSES | _TEMPORARY_BATCH | {
    'batch_correlation', 'batch_fault', 'conflicting_count', 'invalid_batch', 'invalid_count',
    'invalid_json', 'missing_count', 'provider_fault',
}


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


def _failure(exc):
    status = str(exc)
    packet = {'error': status if status in _STATUSES else 'unavailable'}
    if exc.reason != status:
        packet['reason'] = exc.reason if exc.reason in _DIAGNOSTICS else 'other'
    return packet


def _codes(packets):
    """Count affected reads only, without fields, queries or provider details."""
    codes = (item.get('reason', item['error']) for item in packets.values() if 'error' in item)
    return Counter(code if code in _DIAGNOSTICS else 'other' for code in codes)


def _request(company, token, request):
    kind, *arguments = request
    try:
        if kind == 'company_close':
            from adapters.quickbooks_close import capture
            from datetime import date
            period, today = arguments
            return {'data': capture(company, token, period, 'company', date.fromisoformat(today))}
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
        return _failure(exc)


def _count_group(company, token, names):
    issues = {}
    try:
        valid = qb.batch_counts(company, token, names, issues=issues)
    except qb.Unavailable as exc:
        return {key: _failure(exc) for key in names}
    return {key: {'data': valid[key]} if key in valid else
            {'error': 'unexpected_reply', 'reason': issues.get(key, 'missing_count')} for key in names}


def _read_group(company, token, names, single, *, retry_errors=None, pause=None, deadline=None):
    """One retry of a fixed, read-only operation after a transient transport failure."""
    interactive = single is None or single[0] not in ('files', 'company_close')

    def attempt():
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError('QuickBooks read deadline expired')
        scope = qb.read_timeout.set(2 if interactive else qb.read_timeout.get())
        budget = qb.read_deadline.set(deadline)
        try:
            return fetch()
        finally:
            qb.read_deadline.reset(budget)
            qb.read_timeout.reset(scope)

    def fetch():
        if single is not None:
            packets = {names[0]: _request(company, token, single)}
        else:
            packets = _count_group(company, token, names)
        if pause is not None and any(packet.get('error') in _PAUSE_RETRIES for packet in packets.values()):
            pause.set()
        return packets

    def temporary(packet):
        return packet.get('error') in ('transient', 'timeout') or (
            single is None and packet.get('error') == 'unavailable' and packet.get('reason') in _TEMPORARY_BATCH)

    result = attempt()
    # A partially returned batch has independent answers. Never repeat successes or guess a missing count.
    if ((single is not None and single[0] in ('files', 'company_close')) or not result or len(result) != len(names)
            or not all(temporary(packet) for packet in result.values()) or (pause is not None and pause.is_set())):
        return result, False
    delay = uniform(0.15, 0.35)
    if deadline is not None and monotonic() + delay >= deadline:
        return result, False
    sleep(delay)
    # A peer read may have reported a hold during backoff. Never wait for other requests here.
    if pause is not None and pause.is_set():
        return result, False
    if retry_errors is not None:
        retry_errors.update(_codes(result))
    return attempt(), True


def _groups(missing, requests):
    # Date-filtered and paginated requests keep their own parameters. Only the
    # company inventory has the exact unfiltered keys used by the adapter.
    inventory = []
    for name in missing:
        if ((name in qb.ENTITIES and requests[name] == ('count', name)) or
                (name == 'all_accounts' and requests[name] == ('all_accounts',))):
            inventory.append(name)
        else:
            yield [name], requests[name]
    for start in range(0, len(inventory), qb.COUNT_BATCH):
        group = inventory[start:start + qb.COUNT_BATCH]
        yield group, requests[group[0]] if len(group) == 1 else None


class ReadRequired(Exception):
    """A complete answer requires the worker to contact Intuit."""


def observe(conversation, requests, *, fresh=False, cache_only=False, deadline=None):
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
    if missing and cache_only:
        # The caller can hold the conversation lock. Never renew a token, contact
        # the provider or audit an incomplete attempt on that connection.
        raise ReadRequired
    retried = []
    retry_errors = Counter()
    if missing:
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError('QuickBooks read deadline expired')
        token = connection.access_token(home, config, str(grant.generation), deadline=deadline)
        company = config['environment'], config['realm']
        pause = Event()
        with ThreadPoolExecutor(max_workers=4) as pool:
            tasks = []
            for names, single in _groups(missing, requests):
                codes = Counter()
                task = pool.submit(_read_group, company, token, names, single, retry_errors=codes, pause=pause, deadline=deadline)
                tasks.append((task, codes))
            for task, codes in tasks:
                packets, repeated = task.result()
                if repeated:
                    retried.extend(packets)
                    retry_errors.update(codes)
                for name, packet in packets.items():
                    results[name] = dict(packet, key=keys[name], at=timezone.now().isoformat())
    if deadline is not None and monotonic() >= deadline:
        raise TimeoutError('QuickBooks read deadline expired')
    if access(conversation)[3] != pin:
        raise PermissionDenied
    writes = []
    for name in missing:
        packet = results[name]
        if requests[name][0] == 'company_close' and packet.get('data', {}).get('issues'):
            # An incomplete optional group must be eligible for a later fresh comparison.
            continue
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
          retried=retried, unavailable=[name for name, item in results.items() if 'error' in item],
          retry_errors=dict(retry_errors), error_counts=dict(_codes(results)))
    return dict(pin=pin, as_of=min(packet['at'] for packet in results.values()),
                cached=len(results) - len(missing), sample=config['environment'] == 'sandbox',
                data={name: results[name]['data'] for name in requests if 'data' in results[name]},
                errors={name: results[name]['error'] for name in requests if 'error' in results[name]})
