"""Put the company-wide engagement rules in force: the PMO Lead confirms the PM, the PM registers (8 Dec 2026, D-236).

Without --apply it only lists what it would do. With --apply the organisation's set-up account puts the two rules in force
on the home workspace as the organisation's rules, then copies them to every existing project that never had a version of
its own. New projects get them when they are created. Running it again changes nothing. Operational organisations only.

    manage.py apply_engagement_roles --tenant psl [--apply]
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.policy import engagement_roles, organisation_rules


class Command(BaseCommand):
    help = 'Put the company-wide engagement rules (who confirms the PM, who registers) in force for every project.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Short organisation key, e.g. psl')
        parser.add_argument('--apply', action='store_true', help='Make the changes (without it, only list them)')

    def handle(self, *args, **o):
        tenant = o['tenant'].strip().lower()
        if organisation_rules.current_set(tenant, False) is None:
            raise CommandError(f'"{tenant}" is not an operational organisation with a home workspace; nothing was changed.')
        planned = engagement_roles.plan(tenant)
        new = [name for name, state in planned if state == 'set']
        self.stdout.write(f'Engagement rules: {len(planned) - len(new)} already in force, {len(new)} to put in force.')
        if not o['apply']:
            self.stdout.write('Nothing was changed. Run again with --apply to make these changes.')
            return
        try:
            engagement_roles.put_in_force(tenant)
            results = engagement_roles.apply_to_existing_projects(tenant)
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None
        changed = refused = 0
        for case, applied, needing, refusal in results:
            if refusal:
                refused += 1
                self.stdout.write(f'{case.title}: not applied ({refusal}).')
            else:
                changed += 1
                self.stdout.write(f'{case.title}: {len(applied)} rule(s) put in force.')
        self.stdout.write(f'Put in force on the home: {len(new)}. Projects changed: {changed}; refused: {refused}.')
