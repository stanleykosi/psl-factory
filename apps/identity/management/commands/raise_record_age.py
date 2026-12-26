"""Let every line work from a record for 31 days instead of 24 hours on an existing organisation (24 Dec 2026).

Design engineer decision (finding P69): the record age limit was an engineering default (D-218), not PSL business policy,
and it becomes 31 days. The set-up account puts a new organisation-wide version of each line's setting in force, copies it
to every project that follows the organisation's setting (a project's own version is kept) and moves the work already
started on the old setting to the new one (apps/workflows/record_age). Finished and cancelled work is never touched.
Without --apply it only lists the settings, the projects and each started work. Running it again changes nothing that is
already there, and picks up work that could not move the time before.

    manage.py raise_record_age --tenant psl [--apply]
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import CommandError

from ._rollout import RolloutCommand

from apps.policy import organisation_rules
from apps.workflows import record_age


class Command(RolloutCommand):
    help = 'Raise every line’s record age limit to 31 days, and move started work to the new settings.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Short organisation key, e.g. psl')
        parser.add_argument('--apply', action='store_true', help='Make the changes (without it, only list them)')

    def handle(self, *args, **o):
        tenant = o['tenant'].strip().lower()
        rule_set = organisation_rules.current_set(tenant, False)
        if rule_set is None:
            raise CommandError(f'"{tenant}" is not an operational organisation with a home workspace; nothing was changed.')
        try:
            if o['apply']:
                self.run(rule_set)
            else:
                self.show(rule_set)
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None

    def show(self, rule_set):
        below, projects, works = record_age.preview(rule_set)
        self.report(f'Organisation settings below 31 days: {len(below)}.')
        for name in below:
            self.report(f'  {name}')
        self.report(f'Projects behind: {len(projects)}.')
        for case, changing, kept in projects:
            self.report(f'  {case.title}: {len(changing)} setting(s) would be raised.')
            for name in kept:
                self.report(f'    {name} kept for now: work on it cannot move yet.')
        self.works(works, 'Would move')
        self.report('Nothing was changed. Run again with --apply to make these changes.')

    def run(self, rule_set):
        raised, results, rows = record_age.apply(rule_set)
        changed = refused = 0
        for case, applied, _, refusal in results:
            if refusal is not None:
                refused += 1
                self.report(f'{case.title}: not applied ({refusal or "no reason given"}).')
                continue
            changed += bool(applied)
            if applied:
                self.report(f'{case.title}: {len(applied)} setting(s) raised.')
        self.report(f'Raised on the home: {len(raised)}. Projects changed: {changed}; refused: {refused}.')
        self.works([row for case_rows in rows.values() for row in case_rows], 'Moved')
        self.check_refusals(refused)

    def works(self, rows, verb):
        moved = sum(not reason for _, reason in rows)
        self.report(f'Started work: {verb.lower()} {moved}; skipped {len(rows) - moved}.')
        for work, reason in rows:
            name = f'work {work.pk} ({record_age.line_title(work)}, {work.case.title})'
            self.report(f'  Skipped {name}: {reason}.' if reason else f'  {verb} {name}.')
