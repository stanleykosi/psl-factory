"""Fill in Who does what (D05) from staff roles on every project of an organisation (4 Dec 2026 backfill).

The same sync that runs on each staff membership change and new project (apps/policy/role_sync.py), for the projects
that existed before. Safe to run again: a project already in line is left unchanged. ``--dry-run`` reports only.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core.models import Audit, Case
from apps.policy import organisation_rules, role_sync


class Command(BaseCommand):
    help = 'Fill in Who does what (D05) from staff roles on every project of an organisation.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Organisation key, e.g. psl')
        parser.add_argument('--synthetic', action='store_true', help='The test-data organisation of that key')
        parser.add_argument('--dry-run', action='store_true', help='Report what would change and change nothing')

    def handle(self, *args, **o):
        tenant, synthetic = o['tenant'].strip().lower(), o['synthetic']
        if organisation_rules.current_set(tenant, synthetic) is None:
            raise CommandError(f'Organisation "{tenant}" has no set-up account for organisation rules '
                               '(start_organisation); nothing was changed.')
        cases = Case.objects.filter(tenant=tenant, synthetic=synthetic, kind='project').order_by('pk')
        changed = failed = 0
        with transaction.atomic():
            for case in cases:
                before = Audit.objects.filter(case=case, action=role_sync.FAILED).count()
                config = role_sync.sync_safely(case)
                if config:
                    changed += 1
                    label = f'version {config.revision} in force'
                elif Audit.objects.filter(case=case, action=role_sync.FAILED).count() > before:
                    failed += 1
                    label = 'NOT SYNCED (see the policy.staff_roles_sync_failed audit on this project)'
                else:
                    label = 'already in line'
                self.stdout.write(f'{case.title or case.pk}: {label}')
            if o['dry_run']:
                transaction.set_rollback(True)
        self.stdout.write(f'{changed} updated, {failed} not synced, of {cases.count()} projects'
                          + (' (dry run: rolled back).' if o['dry_run'] else '.'))
