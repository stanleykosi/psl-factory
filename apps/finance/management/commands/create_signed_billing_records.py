from django.core.management.base import BaseCommand

from apps.finance import signed_billing


class Command(BaseCommand):
    help = ('One-time backfill (13 Dec 2026): make the billing record for each project whose client already signed its SOW and '
            'which has none. Lists them only, unless --apply. Running it again makes nothing new.')

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Make the records (default: list what would be made).')

    def handle(self, **options):
        rows = signed_billing.backfill(options['apply'])
        verb = 'Made' if options['apply'] else 'Would make'
        for case, response in rows:
            self.stdout.write(f'{verb} the billing record for {case.title} ({case.pk}) from signature response {response.pk}.')
        self.stdout.write(f'{verb} {len(rows)} billing record(s).')
