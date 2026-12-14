"""Put PSL's invoice rules (design engineer, 14 Dec 2026, on PSL's behalf) in force for an organisation.

Applies the rules in apps/finance/psl_invoice_rules.py through the versioned, audited policy services the Setup screens use
(draft, validated, active), by the organisation's set-up account: as the organisation's rule (new projects copy it), on the
home workspace and on every existing project. A value already in force with the same content is left alone, so running it
again changes nothing. A different value already in force is refused and listed unless --replace is given. Roles only:
no person is named.

    manage.py apply_psl_invoice_rules --tenant psl --dry-run      # validate everything, then roll it back
    manage.py apply_psl_invoice_rules --tenant psl                # apply
    manage.py apply_psl_invoice_rules --tenant psl --replace      # also replace different values in force
    manage.py apply_psl_invoice_rules --tenant psl-demo --synthetic --dry-run   # a demo organisation
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.finance import psl_invoice_rules

WORDS = {'set': 'put in force', 'same': 'already in force (unchanged)', 'replaced': 'replaced (was different)',
         'refused': 'NOT CHANGED: a different value is in force (use --replace to change it)'}
DRY = {'set': 'would put in force', 'same': 'already in force (unchanged)', 'replaced': 'would replace (is different)',
       'refused': 'would NOT change: a different value is in force (use --replace to change it)'}


class Command(BaseCommand):
    help = "Put PSL's invoice rules in force for an organisation (dry run, idempotent, refuses different values)."

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Short organisation key, e.g. psl')
        parser.add_argument('--synthetic', action='store_true', help='The organisation is a demo (synthetic) organisation')
        parser.add_argument('--dry-run', action='store_true', help='Validate everything inside a transaction and roll it back')
        parser.add_argument('--replace', action='store_true', help='Also replace values already in force with different ones')

    def handle(self, *args, **o):
        tenant = o['tenant'].strip().lower()
        try:
            rows = psl_invoice_rules.apply_rules(tenant, o['synthetic'], replace=o['replace'], dry_run=o['dry_run'])
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None
        words = DRY if o['dry_run'] else WORDS
        self.stdout.write(f'{psl_invoice_rules.DECIDED}, for "{tenant}"' + (' (dry run: nothing was saved)' if o['dry_run'] else '') + '.')
        place = None
        counts = {}
        for where, component, outcome, summary in rows:
            if where != place:
                self.stdout.write(f'{where}:')
                place = where
            counts[outcome] = counts.get(outcome, 0) + 1
            line = f'  {component}: {words[outcome]}'
            if outcome != 'same':
                line += f' -> {summary}'
            self.stdout.write(line)
        self.stdout.write('Total: ' + ', '.join(f'{words[k]} {v}' for k, v in sorted(counts.items())) + '.')
        if counts.get('refused'):
            self.stdout.write('Some values were not changed because a different value is in force; review them, then run again '
                              'with --replace to change them.')
