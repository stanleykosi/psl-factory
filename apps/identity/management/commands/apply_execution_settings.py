"""Put the organisation's execution settings in force for every line, on the home and every project (6 Dec 2026, D-218).

Without --apply it only lists what it would do. With --apply the organisation's set-up account puts each line's setting
(and the governed coordinator's) in force on the home workspace as the organisation's rule, then copies it to every
existing project that never had a version of its own. New projects get the settings when they are created. Running it
again changes nothing. Operational organisations only: a synthetic or demo organisation keeps its seeded settings.

    manage.py apply_execution_settings --tenant psl [--apply]
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.policy import execution_settings, organisation_rules


class Command(BaseCommand):
    help = "Put the organisation's execution settings in force for every line, on the home and every project."

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Short organisation key, e.g. psl')
        parser.add_argument('--apply', action='store_true', help='Make the changes (without it, only list them)')

    def handle(self, *args, **o):
        tenant = o['tenant'].strip().lower()
        if organisation_rules.current_set(tenant, False) is None:
            raise CommandError(f'"{tenant}" is not an operational organisation with a home workspace; nothing was changed.')
        planned = execution_settings.plan(tenant)
        new = [name for name, _, state in planned if state == 'set']
        self.stdout.write(f'Organisation settings: {len(planned) - len(new)} already in force, {len(new)} to put in force.')
        for name in new:
            self.stdout.write(f'  {name}')
        if not o['apply']:
            pending = execution_settings.pending_projects(tenant)
            self.stdout.write(f'Projects that would get the settings: {len(pending)}.')
            for case, names in pending:
                self.stdout.write(f'  {case.title}: {len(names)} setting(s)')
            self.stdout.write('Nothing was changed. Run again with --apply to make these changes.')
            return
        try:
            execution_settings.put_in_force(tenant)
            results = execution_settings.apply_to_existing_projects(tenant)
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None
        changed = refused = 0
        for case, applied, needing, refusal in results:
            if refusal:
                refused += 1
                self.stdout.write(f'{case.title}: not applied ({refusal}).')
                continue
            changed += 1
            line = f'{case.title}: {len(applied)} setting(s) put in force'
            if needing:
                line += f'; needs project values for {", ".join(needing)}'
            self.stdout.write(line + '.')
        self.stdout.write(f'Put in force on the home: {len(new)}. Projects changed: {changed}; refused: {refused}.')
