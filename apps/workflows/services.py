from datetime import timedelta
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Coalesce
from django.utils import timezone
from apps.core.services import event
from .models import Outbox


@transaction.atomic
def claim(case_id=None, *, seen_jobs=None):
    now = timezone.now()
    query = Outbox.objects.select_for_update(skip_locked=True).filter(
        Q(status__in=['pending', 'unknown']) | Q(status='leased', lease_until__lte=now))
    if case_id is not None:query=query.filter(case_id=case_id)
    if seen_jobs:query=query.exclude(pk__in=seen_jobs)
    job=query.order_by(Coalesce('lease_until', 'created_at'), 'pk').first()
    if not job:
        return None
    job.status = 'leased'
    job.fence += 1
    job.attempts += 1
    job.lease_until = now + timedelta(seconds=30)
    job.save()
    return job.pk, job.fence


def check_fence(job, fence):
    if job.fence != fence or job.status != 'leased' or not job.lease_until or job.lease_until <= timezone.now():
        raise ValidationError('Expired worker fence')


@transaction.atomic
def finish(job_id, fence, status, receipt='', error=''):
    job = Outbox.objects.select_for_update().get(pk=job_id)
    check_fence(job, fence)
    job.status, job.receipt, job.error = status, receipt, error
    job.save(update_fields=['status', 'receipt', 'error'])
    event(job.actor, job.case, 'handoff.' + status, operation_key=job.operation_key, fence=fence, receipt=receipt)


def _safe_finish(job_id, fence, status, receipt='', error=''):
    try:
        finish(job_id, fence, status, receipt, error)
    except ValidationError:
        return False
    return True


def run_once(adapter=None,case_id=None,*,seen_jobs=None):
    from adapters.finance import InternalFinanceAdapter
    from .factory_go_live_milestone import authorize_dispatch
    adapter = adapter or InternalFinanceAdapter()
    lease = claim(case_id, seen_jobs=seen_jobs)
    if not lease:
        return False
    job_id, fence = lease
    if seen_jobs is not None:
        seen_jobs.add(job_id)
    job = Outbox.objects.select_related('case', 'actor', 'milestone').get(pk=job_id)
    # Always reconcile before dispatch, including a crash with an expired lease.
    try:
        existing = adapter.lookup(job.operation_key, job.payload)
    except (ValueError,ValidationError,PermissionDenied) as exc:
        _safe_finish(job_id, fence, 'held', error=str(exc))
        return True
    except (TimeoutError, ConnectionError):
        if job.attempts > 5:
            _safe_finish(job_id, fence, 'held', error='Receipt lookup retry budget exhausted; reconcile with operator')
        else:
            _safe_finish(job_id, fence, 'unknown', error='Receipt lookup unavailable; no dispatch attempted')
        return True
    if existing:
        _safe_finish(job_id, fence, 'confirmed', existing)
        return True
    try:
        authorize_dispatch(job, job.case)
    except PermissionDenied:
        _safe_finish(job_id, fence, 'held', error='Dispatch authority revoked; operator review required')
        return True
    if job.attempts > 5:
        _safe_finish(job_id, fence, 'held', error='Retry budget exhausted; reconcile with operator')
        return True
    try:
        if type(adapter) is InternalFinanceAdapter:
            # The local inbox and outbox commit together. Fault adapters model a lost reply.
            with transaction.atomic():
                receipt = adapter.deliver(job, fence=fence)
                finish(job_id, fence, 'confirmed', receipt)
            return True
        if job.fence != fence:
            return True
        receipt = adapter.deliver(job)
    except (TimeoutError, ConnectionError):
        _safe_finish(job_id, fence, 'unknown', error='Outcome unknown; lookup required before any retry')
    except (ValueError,ValidationError,PermissionDenied) as exc:
        _safe_finish(job_id, fence, 'held', error=str(exc))
    else:
        _safe_finish(job_id, fence, 'confirmed', receipt)
    return True
