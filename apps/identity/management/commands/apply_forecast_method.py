"""Put the standard cash forecast calculation method in force (24 Dec 2026, P77).

Without --apply this only lists what it would do. With --apply the organisation's set-up account puts the method in force on the home
workspace and as the organisation's rule (a recorded policy decision, with generated check cases as its evidence), and gives it to every
existing project that never had a method of its own. New projects get it when they are created. Running it again changes nothing.

    manage.py apply_forecast_method --tenant psl [--apply]
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.policy import forecast_method


class Command(BaseCommand):
    help = 'Put the standard cash forecast calculation method in force for the organisation and its projects.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Short organisation key, e.g. psl')
        parser.add_argument('--apply', action='store_true', help='Make the changes (without it, only list them)')

    def handle(self, *args, **o):
        tenant = o['tenant'].strip().lower()
        try:
            present, rows = forecast_method.plan(tenant)
        except ValidationError as exc:
            raise CommandError('; '.join(exc.messages)) from None
        self.stdout.write('Organisation: ' + ('a calculation method is already in force.' if present
                                              else 'no calculation method; the standard one would be put in force.'))
        for case, outcome in rows:
            self.stdout.write(f'  {case.title}: {outcome}')
        if not o['apply']:
            self.stdout.write('Nothing was changed. Run again with --apply to make these changes.')
            return
        try:
            created = forecast_method.put_in_force(tenant)
            results = forecast_method.apply_to_existing_projects(tenant)
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None
        changed = 0
        for case, applied, _, refusal in results:
            changed += bool(applied)
            self.stdout.write(f'{case.title}: ' + (f'not applied ({refusal}).' if refusal else 'method put in force.'))
        self.stdout.write(f'Organisation method {"put in force" if created else "was already in force"}. Projects changed: {changed}.')
