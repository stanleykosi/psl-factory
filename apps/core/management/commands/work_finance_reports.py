import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from config.worker import watch_progress
from apps.finance.preparation import process


class Command(BaseCommand):
    help = 'Prepare requested Finance reports and resume work after source changes.'

    def add_arguments(self, parser):
        parser.add_argument('--watch',action='store_true')
        parser.add_argument('--limit',type=int,default=20)

    def handle(self, *args, **options):
        completed = 0
        while options['watch'] or completed < options['limit']:
            close_old_connections()
            processed = process()
            if options['watch']:
                watch_progress()
            if processed:
                completed += 1
            elif options['watch']:
                time.sleep(3)
            else:
                break
        self.stdout.write(f'Processed {completed} Finance requests.')
