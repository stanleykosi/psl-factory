"""Give existing projects the organisation's current rules where they have none (4 Dec 2026).

A rule set on the organisation's home workspace is copied into each NEW project when it is created. Projects created before
the rule existed get it with this command (or Setup's "Use for every project" for the pre-sale decisions), through the same
copy by the organisation's set-up account: only where the project never had a version of that rule in force, so a project's
own rule, or the version it started with, is never replaced.

    manage.py apply_organisation_rules --tenant psl [--rule D05.decision_action_matrix] [--synthetic]
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.policy import organisation_rules


class Command(BaseCommand):
    help = "Apply the organisation's current rules to existing projects that have none of their own."

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Short organisation key, e.g. psl')
        parser.add_argument('--rule', action='append', dest='rules', metavar='COMPONENT',
                            help='Only this rule (repeatable); all organisation rules when left out')
        parser.add_argument('--synthetic', action='store_true', help='The organisation is test data')

    def handle(self, *args, **o):
        tenant = o['tenant'].strip().lower()
        try:
            results = organisation_rules.apply_to_existing_projects(tenant, o['synthetic'], o['rules'])
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None
        if not results:
            self.stdout.write(f'Every project in "{tenant}" already has the organisation\'s rules; nothing was changed.')
        for case, applied, needing, refused in results:
            if refused:
                self.stdout.write(f'{case.title}: not applied ({refused}).')
                continue
            line = f'{case.title}: applied {", ".join(applied) or "nothing"}'
            if needing:
                line += f'; needs project values for {", ".join(needing)}'
            self.stdout.write(line + '.')
        # 5 Dec 2026: and the organisation's templates (PSL's Scope of Work layout) on every project that lacks them.
        copied = organisation_rules.apply_templates(tenant, o['synthetic'])
        if copied:
            done = sum(1 for _, outcome in copied if not isinstance(outcome, str))
            self.stdout.write(f"The organisation's templates were copied to {done} project(s); not copied to {len(copied) - done}.")
