from django.core.management.base import BaseCommand

from apps.agents.assistant import worker_once
from apps.agents import weekly_writer


class Command(BaseCommand):
    help = 'Process a bounded batch of saved department assistant and weekly writing requests.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=10)

    def handle(self, *args, **options):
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
