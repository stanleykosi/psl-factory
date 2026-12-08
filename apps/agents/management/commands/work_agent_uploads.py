from django.core.management.base import BaseCommand

from apps.agents.upload_jobs import run_once
from apps.finance.document_review import run_once as read_finance_document


class Command(BaseCommand):
    help = 'Process a bounded batch of scoped Finance and general document reading tasks.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=10)

    def handle(self, *args, **options):
        limit = min(max(options.get('limit', 10), 1), 100)
        processed = 0
        for _ in range(limit):
            finance = read_finance_document()
            general = run_once()
            if not (finance or general):
                break
            processed += int(bool(finance)) + int(bool(general))
        self.stdout.write(f'Source reading processed ({processed})' if processed else 'Reading queue idle')
