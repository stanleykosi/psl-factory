"""Record the organisation's permanent office address (design engineer, 5 Dec 2026).

PSL's office address is an organisation fact, not something typed in Setup: it is PSL's organisation constant
(apps/pmo/sow_document.OFFICE_ADDRESSES) and every SOW prints it under "Prepared by". A new PSL organisation records it
when it is started; this is for one that already exists. It lists what it would record and changes nothing unless --apply
is given. Safe to re-run: an address already recorded is left alone.

    manage.py record_organisation_address --tenant psl [--apply] [--synthetic]
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.pmo.sow_document import OFFICE_ADDRESSES, office_address
from apps.policy import organisation_rules


class Command(BaseCommand):
    help = "Record the organisation's permanent office address on its home workspace (lists only, unless --apply)"

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Short organisation key, e.g. psl')
        parser.add_argument('--synthetic', action='store_true', help='The organisation is test data')
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **o):
        tenant = o['tenant'].strip().lower()
        rule_set = organisation_rules.current_set(tenant, o['synthetic'])
        if rule_set is None:
            raise CommandError('This organisation has no set-up account; run start_organisation first.')
        address = OFFICE_ADDRESSES.get(tenant)
        if address is None:
            raise CommandError(f'No permanent office address is defined for "{tenant}".')
        if office_address(rule_set.home) == address:
            self.stdout.write(f'{rule_set.home.title}: the office address is already "{address}"; nothing was changed.')
        elif not o['apply']:
            self.stdout.write(f'{rule_set.home.title}: would record the office address "{address}".')
        else:
            try:
                organisation_rules.record_address(tenant, o['synthetic'])
            except (ValidationError, PermissionDenied) as exc:
                raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None
            self.stdout.write(f'{rule_set.home.title}: recorded the office address "{address}".')
