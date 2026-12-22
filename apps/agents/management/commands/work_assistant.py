import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from time import monotonic, sleep

from django.core.management.base import BaseCommand
from django.db import close_old_connections, connections
from django.utils import timezone

from config.worker import watch_progress
from apps.agents.assistant import worker_once
from apps.agents import weekly_writer
from apps.agents.assistant_models import AssistantTurn, AssistantBookCache


def run_job(fn):
    close_old_connections()
    try:
        return fn()
    except Exception as error:
        logging.getLogger(__name__).error('Assistant worker interrupted (%s)', type(error).__name__)
        connections.close_all()
        return False
    finally:
        close_old_connections()


def watch():
    """Keep Django warm. A slow model or weekly draft must not block the next staff member."""
    with ThreadPoolExecutor(max_workers=3) as workers:
        active, weekly, next_weekly, next_cleanup = [], None, 0, 0
        while True:
            close_old_connections()
            active = [future for future in active if not future.done()]
            if weekly is not None and weekly.done():
                next_weekly = monotonic() + (0 if weekly.result() else 3)
                weekly = None
            if weekly is None and monotonic() >= next_weekly:
                weekly = workers.submit(run_job, weekly_writer.worker_once)
            if monotonic() >= next_cleanup:
                now = timezone.now()
                AssistantTurn.objects.filter(status='running', started_at__lt=now - timedelta(minutes=5)).update(
                    status='held', finished_at=now)
                AssistantBookCache.objects.filter(expires_at__lte=now).delete()
                next_cleanup = monotonic() + 60
            free = 2 - len(active)
            if free:
                queue = AssistantTurn.objects.filter(status='queued').values_list('pk', flat=True)[:free]
                active.extend(workers.submit(run_job, worker_once) for _ in queue)
                watch_progress()
            sleep(0.3)


class Command(BaseCommand):
    help = 'Process a bounded batch of saved department assistant and weekly writing requests.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=10)
        parser.add_argument('--watch', action='store_true')

    def handle(self, *args, **options):
        if options.get('watch'):
            return watch()
        limit = min(max(options.get('limit', 10), 1), 100)
        weekly_count = 0
        assistant_count = 0
        for _ in range(limit):
            if not weekly_writer.worker_once():
                break
            weekly_count += 1
        for _ in range(limit):
            if not worker_once():
                break
            assistant_count += 1
        if weekly_count:
            self.stdout.write(f'Weekly report writing request processed ({weekly_count})')
        if assistant_count:
            self.stdout.write(f'Assistant request processed ({assistant_count})')
