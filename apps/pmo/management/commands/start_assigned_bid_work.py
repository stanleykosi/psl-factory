from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.pmo import rfp, rfp_assignment_queue as queue
from apps.pmo.models import RFPCase
from apps.workflows.models import FactoryWork


class Command(BaseCommand):
    help = ('List received bids that have a current PM assignment but no costing work, and with --apply start that work '
            'as the person who assigned the bid, through the same service the Assign PM screen uses.')

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True)
        parser.add_argument('--apply', action='store_true', help='Start the work. Without it nothing is changed.')

    def handle(self, *, tenant, apply, **options):
        bids = RFPCase.objects.filter(tenant=tenant, current_intake__isnull=False).select_related(
            'case', 'current_intake').order_by('pk')
        if not bids.exists():
            raise CommandError(f'No received bids for tenant {tenant}.')
        waiting = started = 0
        for bid in bids:
            if FactoryWork.objects.filter(case=bid.case, definition='commercial/v1').exists():
                continue
            try:
                assignment = rfp.current_assignment(bid, metadata_only=True)
            except (ValidationError, PermissionDenied):
                continue
            waiting += 1
            line = f'{bid.case.title} ({bid.reference}): PM {assignment.pm.get_full_name() or assignment.pm.username}, assigned by {assignment.actor.get_full_name() or assignment.actor.username}'
            if not apply:
                self.stdout.write(f'Would start costing work: {line}')
                continue
            try:
                with transaction.atomic():
                    work = queue.start_bid_work(assignment.actor, assignment.pm, bid.case, bid)
            except (ValidationError, PermissionDenied) as exc:
                self.stdout.write(f'NOT started: {line}: {"; ".join(getattr(exc, "messages", [str(exc)]))}')
                continue
            if work is None:
                self.stdout.write(f'NOT started (the PM may not start it; see the case audit): {line}')
                continue
            started += 1
            self.stdout.write(f'Started costing work: {line}')
        self.stdout.write(f'{"Started" if apply else "Bids needing costing work"}: {started if apply else waiting}'
                          + ('' if apply else ' (run again with --apply to start them)'))
