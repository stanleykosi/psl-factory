"""Cross-worker QuickBooks read budget. No credentials or ledger identifiers are retained."""
from datetime import timedelta
from math import ceil

from django.db import transaction
from django.utils import timezone

from .intuit_models import QuickBooksReadBudget

# Local operational ceiling per company, independent of provider cooldowns.
REQUESTS_PER_MINUTE = 300


def locked(company):
    environment, realm = company
    row, _ = QuickBooksReadBudget.objects.select_for_update().get_or_create(
        company=f'{environment}:{realm}', defaults={'window_start': timezone.now()})
    return row


@transaction.atomic
def acquire(company):
    row = locked(company)
    now = timezone.now()
    if row.blocked_until and row.blocked_until > now:
        return ceil((row.blocked_until - now).total_seconds())
    end = row.window_start + timedelta(minutes=1)
    if end <= now:
        row.window_start, row.requests = now, 0
    if row.requests >= REQUESTS_PER_MINUTE:
        return ceil((end - now).total_seconds())
    row.requests += 1
    row.save(update_fields=['window_start', 'requests'])
    return 0


@transaction.atomic
def defer(company, seconds):
    row = locked(company)
    until = timezone.now() + timedelta(seconds=seconds or 60)
    if not row.blocked_until or row.blocked_until < until:
        row.blocked_until = until
        row.save(update_fields=['blocked_until'])
