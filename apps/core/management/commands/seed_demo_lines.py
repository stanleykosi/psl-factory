"""Give every production line one synthetic work item in the PSL demo (psl-demo tenant only).

Run after `seed_psl_demo`; `seed_psl_demo` calls it. Repeatable: a line whose project exists is left alone.
"""
from django.core.management.base import BaseCommand, CommandError

from ._psl_demo_complete import complete
from ._psl_demo_lines import LINES, TENANT, seed_lines
from apps.core.models import Case


class Command(BaseCommand):
    help = 'Add one synthetic work item per production line to the psl-demo tenant.'

    def add_arguments(self, parser):
        parser.add_argument('--only', nargs='*', default=None, choices=[slug for slug, _, _ in LINES] + ['issues'])

    def handle(self, *args, **options):
        if not Case.objects.filter(tenant=TENANT, synthetic=True).exists():
            raise CommandError('The synthetic psl-demo projects are required; run seed_psl_demo first')
        built, kept, failed = seed_lines(lambda text: self.stdout.write(text), options['only'])
        self.stdout.write(f'{len(built)} line projects built, {len(kept)} already there, {len(failed)} failed')
        if failed:
            raise CommandError('These lines could not be seeded: ' + ', '.join(failed))
        if not options['only']:
            complete(lambda text: self.stdout.write(text))
