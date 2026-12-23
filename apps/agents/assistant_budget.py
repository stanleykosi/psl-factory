"""Assistant capacity policy. All PSL_ASSISTANT_* values are deployment settings.

ACTOR_PENDING (16) and ORG_PENDING (128) count queued plus running turns.
ACTOR_DAILY_TOKENS (8M) and ORG_DAILY_TOKENS (80M) include outstanding
reservations, reset at UTC midnight and cover all steps, including input history.
Optional ACTOR_DAILY_COST and ORG_DAILY_COST use provider-reported cost units.
Either cap requires COST_RESERVE_PER_CALL, an operator-supplied upper allowance,
not a price. Unknown usage leaves the reservation charged to that day's budget.
Actor limits span organisations. Organisation limits separate sample and real data.
"""
from contextlib import contextmanager
from datetime import UTC
from decimal import Decimal, InvalidOperation
import json
import os

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import F, OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from .assistant_models import AssistantReservation, AssistantSettlement, AssistantTurn


class BudgetExceeded(ValidationError):
    pass


def _setting(name, default=None):
    key = 'PSL_ASSISTANT_' + name
    return getattr(settings, key, os.environ.get(key, default))


def _cost(value):
    try:
        amount = Decimal(str(value))
        if amount.is_finite() and 0 <= amount < 10 ** 18 and amount == amount.quantize(Decimal('1e-12')):
            return amount
    except (InvalidOperation, ValueError):
        pass
    return None


def _policy_cost(name):
    value = _setting(name)
    amount = _cost(value)
    if value is not None and amount is None:
        raise BudgetExceeded('Check the configured assistant cost limit.')
    return amount


def _lock(key):
    # All workers take the same PostgreSQL transaction locks in the same order.
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', ['assistant:' + key])


def _scopes(conversation):
    case = conversation.case
    _lock(f'actor:{conversation.actor_id}')
    _lock(f'org:{case.tenant}:{case.synthetic}')
    return [('ACTOR', {'actor_id': conversation.actor_id}), ('ORG', {'tenant': case.tenant, 'synthetic': case.synthetic})]


def admit(conversation):
    """Called inside reserve, after replay checks and before a queued turn commits."""
    turns = AssistantTurn.objects.filter(status__in=['queued', 'running'])
    for scope, where in _scopes(conversation):
        prefix = 'conversation__' if scope == 'ACTOR' else 'conversation__case__'
        rows = turns.filter(**{prefix + k: v for k, v in where.items()})
        if rows.count() > int(_setting(scope + '_PENDING', 16 if scope == 'ACTOR' else 128)):
            raise BudgetExceeded('Assistant queue limit reached. Wait for an active request to finish.')


def fair_queue(turns):
    # Serialize only selection and claim, never execution. Least recently served
    # organisation, then actor, then FIFO. Include finished claims across workers.
    _lock('scheduler')
    served = AssistantTurn.objects.filter(started_at__isnull=False).order_by('-started_at')
    org = served.filter(conversation__case__tenant=OuterRef('conversation__case__tenant'),
                        conversation__case__synthetic=OuterRef('conversation__case__synthetic'))
    actor = org.filter(conversation__actor_id=OuterRef('conversation__actor_id'))
    return turns.alias(org_last=Subquery(org.values('started_at')[:1]),
                       actor_last=Subquery(actor.values('started_at')[:1])).order_by(
        F('org_last').asc(nulls_first=True), F('actor_last').asc(nulls_first=True), 'created_at', 'pk')


@transaction.atomic
def _reserve(turn, body):
    conversation = turn.conversation
    scopes = _scopes(conversation)
    if not AssistantTurn.objects.filter(pk=turn.pk, started_at=turn.started_at, status='running').exists():
        raise BudgetExceeded('The assistant request is no longer active.')
    day = timezone.now().astimezone(UTC).date()
    # Conservative input allowance in UTF-8 bytes, plus the entire output ceiling.
    tokens = len(json.dumps(body, ensure_ascii=False).encode()) + body['max_tokens']
    cost = _policy_cost('COST_RESERVE_PER_CALL')
    for scope, where in scopes:
        cap = int(_setting(scope + '_DAILY_TOKENS', 8000000 if scope == 'ACTOR' else 80000000))
        money_cap = _policy_cost(scope + '_DAILY_COST')
        ledger = AssistantReservation.objects.filter(day=day, **where)
        used = ledger.aggregate(tokens=Sum(Coalesce('settlement__total_tokens', 'tokens')),
                                cost=Sum(Coalesce('settlement__cost', 'cost')))
        if tokens + (used['tokens'] or 0) > cap:
            raise BudgetExceeded('Daily assistant token allowance reached.')
        if money_cap is not None and (not cost or ledger.filter(cost=None, settlement__cost=None).exists()
                                      or cost + (used['cost'] or 0) > money_cap):
            raise BudgetExceeded('Daily assistant cost allowance unavailable.')
    return AssistantReservation.objects.create(turn=turn, day=day, model=body['model'], tokens=tokens,
                                                cost=cost, **scopes[0][1], **scopes[1][1])


def _identifier(value):
    return value if isinstance(value, str) and 0 < len(value) <= 240 and value.isprintable() else None


def _tokens(value):
    return value if type(value) is int and 0 <= value < 2 ** 63 else None


@contextmanager
def generation(turn, body, details):
    reservation = _reserve(turn, body)
    try:
        yield
    finally:
        usage = details.get('usage')
        usage = usage if isinstance(usage, dict) else {}
        prompt, completion = _tokens(usage.get('prompt_tokens')), _tokens(usage.get('completion_tokens'))
        total = _tokens(usage.get('total_tokens'))
        if prompt is not None and completion is not None:
            total = _tokens(max(prompt + completion, total or 0))
        with transaction.atomic():
            _scopes(turn.conversation)
            AssistantSettlement.objects.create(
                reservation=reservation, generation=_identifier(details.get('id')),
                model=_identifier(details.get('model')) or reservation.model,
                prompt_tokens=prompt, completion_tokens=completion, total_tokens=total, cost=_cost(usage.get('cost')))


def usage(turn):
    rows = list(AssistantSettlement.objects.filter(reservation__turn=turn).order_by('reservation_id'))
    result = dict(generation_id=rows[-1].generation if rows else None,
                  generation_ids=[r.generation for r in rows if r.generation],
                  model=rows[-1].model if rows else None)
    for key in ('prompt_tokens', 'completion_tokens', 'total_tokens', 'cost'):
        values = [getattr(row, key) for row in rows]
        value = sum(values) if values and None not in values else None
        result[key] = str(value) if key == 'cost' and value is not None else value
    return result
