"""Put the client signature rule in force on every operational project that has none (9 Dec 2026, D-243).

Demo value: PSL to confirm. The client signer is whoever the project's PM records on Costing's client response; the signature
arrives by email or as a signed PDF. Without --apply it only lists what it would do. A project's own contract is never replaced.
Running it again changes nothing.

    manage.py apply_client_signature_rules --tenant psl [--apply]
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.policy import client_signature, organisation_rules


class Command(BaseCommand):
    help = 'Put the company-wide client signature rule (signer recorded by the PM; email or signed PDF) in force on projects.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Short organisation key, e.g. psl')
        parser.add_argument('--apply', action='store_true', help='Make the changes (without it, only list them)')

    def handle(self, *args, **o):
        tenant = o['tenant'].strip().lower()
        if organisation_rules.current_set(tenant, False) is None:
            raise CommandError(f'"{tenant}" is not an operational organisation with a home workspace; nothing was changed.')
        planned = client_signature.plan(tenant)
        new = [case for case, state in planned if state == 'set']
        self.stdout.write(f'Client signature rule: {len(planned) - len(new)} projects already have one, {len(new)} to set.')
        if not o['apply']:
            for case in new:
                self.stdout.write(f'  would set: {case.title}')
            self.stdout.write('Nothing was changed. Run again with --apply to make these changes.')
            return
        try:
            results = client_signature.apply_to_existing(tenant)
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None
        for case, refusal in results:
            self.stdout.write(f'{case.title}: ' + (f'not applied ({refusal}).' if refusal else 'client signature rule put in force.'))
