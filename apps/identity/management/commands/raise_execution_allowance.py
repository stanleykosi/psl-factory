"""Raise every line's AI work allowance to the platform maximum on an existing organisation (11 Dec 2026).

Design engineer decision: "Remove the token limitation completely." Every line's `max_tokens` is now 1,000,000, the highest
value the settings allow (the cap stays as a runaway guard); an engineering default, not PSL business policy. Existing
organisations keep the settings they already have in force, so the set-up account drafts, validates and activates a new
organisation-wide version of each setting below that (history is kept, nothing else changes), records the decision, then
copies the new version to every project that follows the organisation's setting (a project's own version is kept). Work
already started keeps its own allowance; new work gets the new one. Running it again changes nothing.

    manage.py raise_execution_allowance --tenant psl [--apply]
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.policy import execution_settings, organisation_rules
from apps.policy.services import reference_values


class Command(BaseCommand):
    help = "Raise every line's AI work allowance to the platform maximum on an existing organisation."

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Short organisation key, e.g. psl')
        parser.add_argument('--apply', action='store_true', help='Make the changes (without it, only list them)')

    def handle(self, *args, **o):
        tenant = o['tenant'].strip().lower()
        if organisation_rules.current_set(tenant, False) is None:
            raise CommandError(f'"{tenant}" is not an operational organisation with a home workspace; nothing was changed.')
        below = [name for name, source in sorted(execution_settings.organisation_sources(tenant).items())
                 if reference_values(source.configuration)[0].get('max_tokens', execution_settings.MAX_TOKENS)
                 < execution_settings.MAX_TOKENS]
        self.stdout.write(f'Settings below {execution_settings.MAX_TOKENS:,} tokens: {len(below)}.')
        for name in below:
            self.stdout.write(f'  {name}')
        if not o['apply']:
            self.stdout.write('Nothing was changed. Run again with --apply to make these changes.')
            return
        try:
            raised = execution_settings.raise_allowance(tenant)
            results = execution_settings.apply_raised_to_existing_projects(tenant)
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None
        changed = refused = 0
        for case, applied, _, refusal in results:
            if refusal:
                refused += 1
                self.stdout.write(f'{case.title}: not applied ({refusal}).')
                continue
            changed += 1
            self.stdout.write(f'{case.title}: {len(applied)} setting(s) raised.')
        self.stdout.write(f'Raised on the home: {len(raised)}. Projects changed: {changed}; refused: {refused}.')
