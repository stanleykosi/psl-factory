from django.core.management.base import BaseCommand

from apps.agents.pmo_document_checks import run_once


class Command(BaseCommand):
    help = 'Compare a bounded batch of private PMO documents with their approved sources.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=5)

    def handle(self, *args, **options):
        count = 0
        for _ in range(max(1, min(20, options['limit']))):
            if not run_once():
                break
            count += 1
        if count:
            self.stdout.write(f'PMO document checks processed ({count})')
