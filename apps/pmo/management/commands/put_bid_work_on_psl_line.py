from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core.services import event
from apps.pmo import commercial_intake, rfp
from apps.pmo.models import RFPCase
from apps.workflows.models import FactoryWork


class Command(BaseCommand):
    help = ('List received bids whose commercial inputs do not select PSL\'s SOW template although the project has it, and '
            'with --apply record a new version of the inputs that adds only that template, as the bid\'s PM, so the work '
            'opens at the Costing line\'s Scope station. Run again: bids already on the line change nothing.')

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True)
        parser.add_argument('--apply', action='store_true', help='Record the inputs. Without it nothing is changed.')

    def handle(self, *, tenant, apply, **options):
        bids = RFPCase.objects.filter(tenant=tenant, current_intake__isnull=False).select_related(
            'case', 'current_intake').order_by('pk')
        if not bids.exists():
            raise CommandError(f'No received bids for tenant {tenant}.')
        found = changed = 0
        for bid in bids:
            case = bid.case
            work = FactoryWork.objects.filter(case=case, definition='commercial/v1').first()
            template = commercial_intake.psl_template(case)
            head = commercial_intake.latest(case)
            if work is None or template is None or head is None:
                continue
            try:
                assignment = rfp.current_assignment(bid, metadata_only=True)
                pm = assignment.pm
                data = commercial_intake.read(pm, case, head)
            except (ValidationError, PermissionDenied):
                continue
            if data.get('template_id'):
                continue
            found += 1
            line = f'{case.title} ({bid.reference}): PM {pm.get_full_name() or pm.username}'
            if not apply:
                self.stdout.write(f'Would put on the PSL line: {line}')
                continue
            try:
                with transaction.atomic():
                    row = commercial_intake.capture(pm, case.pk, {**data, 'template_id': template.pk}, head.pk)
                    event(pm, case, 'rfp.bid_work_put_on_psl_line', intake=row.pk, template=template.pk,
                          reason='PSL uses its own way of working on every project: the commercial inputs now select PSL\'s SOW template, so the work opens at Scope.')
            except (ValidationError, PermissionDenied) as exc:
                self.stdout.write(f'NOT changed: {line}: {"; ".join(getattr(exc, "messages", [str(exc)]))}')
                continue
            changed += 1
            self.stdout.write(f'Put on the PSL line: {line}')
        self.stdout.write(f'{"Changed" if apply else "Bids to put on the PSL line"}: {changed if apply else found}'
                          + ('' if apply else ' (run again with --apply)'))
