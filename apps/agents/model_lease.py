"""Keep the original claim during slow provider calls. Never submit another call."""
from contextlib import contextmanager
from datetime import timedelta
import logging
from threading import Event, Thread

from django.db import DatabaseError, connections
from django.db.models.functions import Now

from .specialist_models import SpecialistCoordination, SpecialistReading


LEASE = timedelta(minutes=3)


def renew(job):
    """Fence by claim and database time. Never revive a lost or expired claim."""
    if not job.claim:
        return False
    if isinstance(job, SpecialistCoordination):
        active = SpecialistCoordination.objects.filter(
            status='running', packet__superseded_by=None, packet__consumed_at=None,
            packet__work__cancel_requested=False,
            packet__work__background_progress__status__in=('queued', 'running', 'waiting'),
        )
    elif isinstance(job, SpecialistReading):
        active = SpecialistReading.objects.filter(
            status='reading', work__cancel_requested=False,
            work__background_progress__status__in=('queued', 'running', 'waiting'),
        )
    else:
        raise TypeError('Expected a coordinator or specialist claim.')
    return bool(active.filter(pk=job.pk, claim=job.claim, available_at__gt=Now()).update(
        available_at=Now() + LEASE,
    ))


@contextmanager
def during_call(job):
    """No extra DB connection on fast calls. A stopped worker still expires normally."""
    stop = Event()

    def heartbeat():
        try:
            # Protect other work from a socket kept alive indefinitely by a stalled upstream.
            for _ in range(10):
                if stop.wait(LEASE.total_seconds() / 3) or not renew(job):
                    break
        except DatabaseError:
            logging.getLogger(__name__).warning('Could not renew %s %s', type(job).__name__, job.pk)
        finally:
            connections.close_all()

    thread = Thread(target=heartbeat, name='model-lease', daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1)
