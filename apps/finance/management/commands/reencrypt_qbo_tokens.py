"""Rotate connected and pending-revocation grants without exposing their contents."""
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError
from apps.finance.intuit_connection import reencrypt_connection
from apps.finance.intuit_models import IntuitConnection


class Command(BaseCommand):
    help = 'Re-encrypt QuickBooks grants with PSL_QBO_TOKEN_KEY before retiring old keys.'

    def handle(self, **options):
        count = 0
        for pk in IntuitConnection.objects.exclude(sealed_tokens='').order_by('pk').values_list('pk', flat=True):
            try:
                count += reencrypt_connection(pk)
            except ValidationError as exc:
                raise CommandError(f'Could not rotate grant {pk}. Keep all prior keys and retry.') from exc
        self.stdout.write(f'Re-encrypted {count} QuickBooks grants.')
