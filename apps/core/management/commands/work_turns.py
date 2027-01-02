import logging
import signal

from django.core.management.base import BaseCommand, CommandError

from apps.core.work_turns import run_pass

log = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Work out whose turn each piece of PM-line work is, for the alerts. Safe to stop and to run again.'

    def add_arguments(self, parser):
        parser.add_argument('--seconds', type=int, default=60)

    def handle(self, *args, **options):
        seconds = options['seconds']
        if not 1 <= seconds <= 150:   # inside the worker's 180 second limit for one command
            raise CommandError('A pass takes between 1 and 150 seconds.')
        stop = []
        previous = {sig: signal.signal(sig, lambda *_: stop.append(True)) for sig in (signal.SIGTERM, signal.SIGINT)}
        try:
            done = run_pass(seconds, lambda: bool(stop))
        except Exception:
            # Ten failed passes in any group stop the whole worker, invoice sending included. A late alert is the smaller harm.
            log.exception('The turns pass could not run')
            return
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
        if done.checked or done.left:
            self.stdout.write(f'Turns: {done.checked} works checked, {done.failed} failed, {done.left} left for the next pass; '
                              f'{done.raised} raised, {done.cleared} cleared')
