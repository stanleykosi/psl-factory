"""Give existing projects the stand-in delivery for weekly reports and minutes (9 Dec 2026).

Design engineer decision, PSL to confirm. The project manager receives weekly reports and minutes in the project's internal
inbox, stored internally for 30 days, until PSL names the client recipients. This is what change notices already have. Nothing
a project already has is replaced.

  python manage.py apply_report_delivery_defaults --tenant psl                      # lists what it would add
  python manage.py apply_report_delivery_defaults --tenant psl --apply              # adds it
  python manage.py apply_report_delivery_defaults --tenant psl --apply --resume-work 11   # and runs blocked work 11 on

--resume-work takes a weekly report or minutes work that stopped because its template was not enabled by the document policy.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core.models import Case
from apps.core.services import event
from apps.documents.models import Template
from apps.pmo import change_documents
from apps.workflows import factory_minutes, factory_progress, factory_reporting
from apps.workflows.models import FactoryWork

LINES = (factory_minutes.DEFINITION, factory_reporting.DEFINITION)
STOPPED = 'not enabled by current document policy'


def templates(case):
    """The project's newest minutes and weekly report templates."""
    latest = {}
    for template in Template.objects.filter(case=case, definition__document_type__in=['minutes', 'status_report']).order_by('version', 'pk'):
        latest[template.name] = template
    return list(latest.values())


def project_manager(case, managers):
    """The project's PM: the PMO Lead the weekly start uses, else whoever started its latest minutes or weekly report."""
    if case.pk in managers:
        return managers[case.pk]
    work = FactoryWork.objects.filter(case=case, definition__in=LINES).select_related('actor').order_by('-pk').first()
    return work.actor if work else None


class Command(BaseCommand):
    help = 'Add the PM-inbox delivery for weekly report and minutes templates on existing projects.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True)
        parser.add_argument('--apply', action='store_true', help='Add the delivery; without it only list.')
        parser.add_argument('--resume-work', type=int, help='Run this blocked weekly report or minutes work on (needs --apply).')

    def handle(self, *args, tenant, apply=False, resume_work=None, **options):
        if resume_work and not apply:
            raise CommandError('--resume-work needs --apply.')
        from apps.core.management.commands.start_weekly_reports import active_projects
        managers = {case.pk: pm for case, pm in active_projects()}
        added = 0
        for case in Case.objects.filter(tenant=tenant, kind='project').order_by('created_at', 'pk'):
            found = templates(case)
            pm = project_manager(case, managers)
            if not found:
                continue
            if pm is None:
                self.stdout.write(f'{case.title}: no project manager found; skipped.')
                continue
            for template in found:
                label = f'{case.title}: {template.name} v{template.version} to {pm.get_full_name() or pm.username}'
                if not apply:
                    self.stdout.write(f'would check {label}')
                    continue
                try:
                    with transaction.atomic():
                        changed = change_documents.ensure_delivery(case, pm, template)
                except (PermissionDenied, ValidationError) as exc:
                    self.stderr.write(f'{label}: refused. ' + ' '.join(getattr(exc, 'messages', [str(exc)])))
                    continue
                added += changed
                self.stdout.write(('added ' if changed else 'already in place ') + label)
        if apply:
            self.stdout.write(f'{added} template(s) newly enabled.')
        if resume_work:
            self.resume(resume_work)

    def resume(self, pk):
        with transaction.atomic():
            work = FactoryWork.objects.select_for_update().select_related('case').filter(pk=pk, definition__in=LINES).first()
            if work is None:
                raise CommandError(f'Work {pk} is not a weekly report or minutes work.')
            if work.status != 'blocked' or STOPPED not in work.finding or work.cancel_requested:
                raise CommandError(f'Work {pk} is {work.status}, not stopped for its template; nothing changed.')
            work.status, work.finding, work.revision = 'ready', '', work.revision + 1
            work.save()
            event(work.execution_actor, work.case, 'factory.resume', work=work.pk)
            factory_progress.wake_waiting(work.pk)   # the background job runs on by itself; no separate Continue (9 Dec 2026)
        self.stdout.write(f'Work {pk} will run on the next time the worker picks it up.')
