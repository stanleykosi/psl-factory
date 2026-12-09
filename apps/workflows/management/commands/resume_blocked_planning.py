from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from apps.workflows import factory_planning
from apps.workflows.models import FactoryWork


class Command(BaseCommand):
    help = ('Resume one planning work blocked only because delivery was handed off before the PM agreed the project baseline. '
            'Lists by default; --apply changes it.')

    def add_arguments(self, p):
        p.add_argument('--work', type=int, required=True)
        p.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        work = FactoryWork.objects.filter(pk=options['work']).first()
        if not work:
            raise CommandError('No such work')
        reason = factory_planning.resumable_after_baseline(work)
        if reason:
            raise CommandError(f'Work {work.pk} not resumed: {reason}')
        if not options['apply']:
            self.stdout.write(f'Work {work.pk} (project {work.case_id}) would be set back to ready; run again with --apply.')
            return
        try:
            work = factory_planning.resume_after_baseline(work.pk)
        except ValidationError as exc:
            raise CommandError(f'Work {work.pk} not resumed: {exc.messages[0]}')
        self.stdout.write(f'Work {work.pk} is ready again; the worker will finish planning.')
