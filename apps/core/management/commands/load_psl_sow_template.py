"""Load PSL's SOW template (PSL's Scope of Work layout, version 1) for an organisation, and give it to every project.

Templates are the organisation's (5 Dec 2026): the organisation's home workspace holds them once, and every project has the
same current version. New projects copy them when they are created (apps/policy/organisation_rules.copy_templates). This
command is for an organisation that exists already, for example psl_fresh after its set-up: it loads the template on the
home workspace when that has none, then copies the organisation's current templates to each project that lacks them. It
lists what it would do and changes nothing unless --apply is given. Safe to re-run.

Sending a client SOW also needs the project's document storage rule (D11) to list the template; that is a governed
policy change and stays with the person who owns that rule.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.core.models import Case
from apps.documents.models import Template
from apps.pmo.sow_document import LAYOUT
from apps.policy import organisation_rules


class Command(BaseCommand):
    help = "Load PSL's SOW template for an organisation and copy its templates to every project (lists only, unless --apply)"

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True)
        parser.add_argument('--synthetic', action='store_true', help='The synthetic (test) classification of the tenant')
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, tenant, synthetic, apply, **options):
        rule_set = organisation_rules.current_set(tenant, synthetic)
        if rule_set is None:
            raise CommandError('This organisation has no set-up account; run start_organisation first.')
        home = rule_set.home
        try:
            if not Template.objects.filter(case=home, definition__layout=LAYOUT).exists():
                if not apply:
                    self.stdout.write(f'{home.title}: would load the template')
                else:
                    organisation_rules.load_sow_template(home)
                    self.stdout.write(f'{home.title}: loaded the template')
            else:
                self.stdout.write(f'{home.title}: already has the template')
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None
        if not apply:
            for case in Case.objects.filter(tenant=tenant, synthetic=synthetic, kind='project').exclude(pk=home.pk).order_by('title'):
                if Template.objects.filter(case=case, definition__layout=LAYOUT).exists():
                    self.stdout.write(f'{case.title}: already has the template')
                else:
                    self.stdout.write(f'{case.title}: would copy the organisation templates')
            return
        for case, outcome in organisation_rules.apply_templates(tenant, synthetic):
            self.stdout.write(f'{case.title}: ' + (f'not copied ({outcome})' if isinstance(outcome, str) else f'copied {len(outcome)} template(s)'))
