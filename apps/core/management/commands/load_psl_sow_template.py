"""Load PSL's SOW template (PSL's Scope of Work layout, version 1) on an organisation's existing projects.

New projects get it when they are created (apps/policy/organisation_rules.load_sow_template). This command is for the
projects that already exist, for example on psl_fresh after its organisation set-up. It lists what it would do and
changes nothing unless --apply is given. Safe to re-run: a project that already has the template is skipped.

Sending a client SOW also needs the project's document storage rule (D11) to list the template; that is a governed
policy change and stays with the person who owns that rule.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.core.models import Case
from apps.documents.models import Template
from apps.pmo.sow_document import LAYOUT
from apps.policy.organisation_rules import current_set, load_sow_template


class Command(BaseCommand):
    help = "Load PSL's SOW template on an organisation's existing projects (lists only, unless --apply)"

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True)
        parser.add_argument('--synthetic', action='store_true', help='The synthetic (test) classification of the tenant')
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, tenant, synthetic, apply, **options):
        if current_set(tenant, synthetic) is None:
            raise CommandError('This organisation has no set-up account; run start_organisation first.')
        for case in Case.objects.filter(tenant=tenant, synthetic=synthetic, kind='project').order_by('title'):
            if Template.objects.filter(case=case, definition__layout=LAYOUT).exists():
                self.stdout.write(f'{case.title}: already has the template')
                continue
            if not apply:
                self.stdout.write(f'{case.title}: would load the template')
                continue
            try:
                template = load_sow_template(case)
            except (ValidationError, PermissionDenied) as exc:
                self.stdout.write(f'{case.title}: not loaded ({exc})')
                continue
            self.stdout.write(f'{case.title}: ' + ('loaded' if template else 'skipped (organisation home workspace)'))
