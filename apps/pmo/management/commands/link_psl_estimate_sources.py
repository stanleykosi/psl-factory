from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.pmo import commercial_stations as stations
from apps.workflows.factory_progress import wake_waiting
from apps.workflows.models import FactoryWork


class Command(BaseCommand):
    help = ('7 Dec 2026: for a Costing line (commercial/v1) on PSL\'s line whose estimate was confirmed before confirming linked it, '
            'show what is missing and with --apply link the confirmed estimate as the plan, engineering and security estimate its '
            'commercial inputs do not name, as the PM who confirmed it, and for a received bid also link the bid\'s current document as the '
            'requirements (never replacing requirements a person linked) and the confirmed scope as the SOW source, then wake the work so '
            'the calculation and the proposal run. Run again: '
            'a line with nothing missing changes nothing.')

    def add_arguments(self, parser):
        parser.add_argument('--work', type=int, required=True, help='The work item id (for example 3).')
        parser.add_argument('--apply', action='store_true', help='Link the sources. Without it nothing is changed.')

    def handle(self, *, work, apply, **options):
        row = FactoryWork.objects.select_related('case').filter(pk=work, definition='commercial/v1').first()
        if row is None:
            raise CommandError(f'No Costing line work item {work}.')
        estimates = stations.current_estimates(row.case)
        if estimates is None:
            raise CommandError('No confirmed estimate on this project yet; nothing to link.')
        pm = estimates.actor
        line = f'work {row.pk} ({row.case.title}): estimate {estimates.pk} confirmed by {pm.get_full_name() or pm.username}'
        if not apply:
            self.stdout.write(f'Would link the confirmed estimate where the commercial inputs name no plan or estimate, and a received bid\'s document as the requirements where none is linked: {line} (run again with --apply)')
            return
        try:
            head = stations.link_estimate_sources(pm, row.case_id)
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError(f'NOT changed: {line}: {"; ".join(getattr(exc, "messages", [str(exc)]))}') from None
        if head is None:
            self.stdout.write(f'Nothing to link: {line}')
            return
        wake_waiting(row.pk)
        self.stdout.write(f'Linked as commercial inputs {head.pk}: {line}. The work picks it up: it calculates the cost and prepares the proposal.')
