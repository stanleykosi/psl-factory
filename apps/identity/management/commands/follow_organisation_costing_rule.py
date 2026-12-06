"""Move existing projects onto the organisation's current costing rule (6 Dec 2026).

Setup's "Use for the organisation" does this when a new costing rule version is put in use. This command does the same
for data from before that, through the same copy by the organisation's set-up account: a project that has priced nothing
yet follows the organisation's version; a project that has priced work keeps its rule and figures
(apps/pmo/costing_studio.priced); a project's own rule is never replaced. Lists only, unless --apply; running it again
changes nothing.

    manage.py follow_organisation_costing_rule --tenant psl [--apply] [--synthetic]
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.policy import organisation_rules
from apps.policy.costing_validators import COMPONENT

OUTCOMES = {'follows': 'moves to the organisation’s current costing rule',
            'keeps': 'keeps its earlier costing rule (it has priced work)',
            'own': 'keeps its own costing rule',
            'current': 'already uses the organisation’s current costing rule'}


class Command(BaseCommand):
    help = "Move projects that have not priced work onto the organisation's current costing rule."

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Short organisation key, e.g. psl')
        parser.add_argument('--apply', action='store_true', help='Make the change; without it the projects are listed')
        parser.add_argument('--synthetic', action='store_true', help='The organisation is test data')

    def handle(self, *args, **o):
        tenant = o['tenant'].strip().lower()
        try:
            plan = organisation_rules.costing_plan(tenant, o['synthetic'])
        except ValidationError as exc:
            raise CommandError('; '.join(exc.messages)) from None
        if not plan:
            self.stdout.write(f'"{tenant}" has no costing rule in use for the organisation, or no projects.')
            return
        for case, outcome in plan:
            self.stdout.write(f'{case.title}: {OUTCOMES[outcome]}.')
        moving = sum(1 for _, outcome in plan if outcome == 'follows')
        if not o['apply']:
            self.stdout.write(f'{moving} project(s) would move. Nothing was changed; run again with --apply.')
            return
        if not moving:
            self.stdout.write('Nothing to change.')
            return
        try:
            results = organisation_rules.apply_to_existing_projects(tenant, o['synthetic'], [COMPONENT],
                                                                    refresh=[COMPONENT])
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None
        moved = [case for case, applied, _, refused in results if refused is None and applied]
        for case, _, _, refused in results:
            if refused:
                self.stdout.write(f'{case.title}: not moved ({refused}).')
        self.stdout.write(f'{len(moved)} project(s) moved to the organisation’s current costing rule.')
