"""Let Tola read meeting notes and transcripts for the minutes line (D-250, 9 Dec 2026).

PSL approved it (relayed by the design engineer, 9 Dec 2026): Tola reads the notes and suggests the summary, decisions and
actions; the PM confirms or changes them. Without --apply this only lists what it would do. With --apply the organisation's
set-up account puts the minutes setting in force with the reading allowed (a recorded policy decision citing the approval) and
gives it to every existing project that follows the organisation's rule. A project's own version is kept. Running it again
changes nothing.

    manage.py apply_minutes_reading --tenant psl [--apply]
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.policy import minutes_reading

OUTCOMES = {'follows': 'would get the setting', 'current': 'already has it', 'own': 'keeps its own minutes setting'}


class Command(BaseCommand):
    help = "Allow Tola to read meeting notes for the minutes line, for the organisation and its projects."

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Short organisation key, e.g. psl')
        parser.add_argument('--apply', action='store_true', help='Make the changes (without it, only list them)')

    def handle(self, *args, **o):
        tenant = o['tenant'].strip().lower()
        try:
            allowed, rows = minutes_reading.plan(tenant)
        except ValidationError as exc:
            raise CommandError('; '.join(exc.messages)) from None
        self.stdout.write('Organisation: ' + ('Tola may already read notes.' if allowed else 'Tola may not read notes yet; this would allow it.'))
        for case, outcome in rows:
            self.stdout.write(f'  {case.title}: {OUTCOMES[outcome]}')
        if not o['apply']:
            self.stdout.write('Nothing was changed. Run again with --apply to make these changes.')
            return
        try:
            created = minutes_reading.put_in_force(tenant)
            results = minutes_reading.apply_to_existing_projects(tenant)
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None
        for case, applied, _, refusal in results:
            self.stdout.write(f'{case.title}: ' + (f'not applied ({refusal}).' if refusal else 'Tola may now read its notes.'))
        self.stdout.write(f'Organisation setting {"put in force" if created else "was already in force"}. '
                          f'Projects changed: {sum(1 for _, _, _, refusal in results if not refusal)}.')
