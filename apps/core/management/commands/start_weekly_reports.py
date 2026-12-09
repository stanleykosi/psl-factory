"""Start each active project's weekly client report for the week that just ended (9 Dec 2026).

Design engineer decision, PSL to confirm. Run weekly (for example Monday morning, Lagos time) by the scheduler of the deployment:

  python manage.py start_weekly_reports            # starts the reports
  python manage.py start_weekly_reports --dry-run  # says which it would start

A project is active when its SOW is signed (a signed baseline or a finished Costing line), a named project manager and no verified closure. The report is started as that
PM, for the last whole Monday-to-Sunday week, exactly as Start work does it; running twice in a week starts nothing new (the week
is the work's own identity). Tola writes the report from the project's records and the PMO Lead reviews it as for any report.
"""
from datetime import datetime, timezone

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.core.models import Case
from apps.identity import pm_projects
from apps.identity.team_models import StaffMembership
from apps.pmo.models import Baseline
from apps.workflows import factory_progress, factory_reporting as reporting
from apps.workflows.models import FactoryWork


def active_projects():
    """[(project, its PM)]: signed baseline, a named PM, not closed."""
    from apps.policy import return_rule  # noqa: F401  (the company-wide return rule is put in force when the first report starts)
    signed = set(Baseline.objects.filter(signed__isnull=False).values_list('case_id', flat=True))
    signed |= set(FactoryWork.objects.filter(definition='commercial/v1', status='verified').values_list('case_id', flat=True))
    closed = set(FactoryWork.objects.filter(definition='delivery-closure/v1', status='verified').values_list('case_id', flat=True))
    users = get_user_model().objects.filter(is_active=True, pk__in=StaffMembership.objects.filter(
        active=True, role='pmo-lead', mode='member').values('user_id'))
    rows, seen = [], set()
    for user in users.order_by('pk'):
        for case in Case.objects.filter(pk__in=pm_projects.managed_cases(user), kind='project').order_by('title'):
            if case.pk in signed and case.pk not in closed and case.pk not in seen:
                seen.add(case.pk)
                rows.append((case, user))
    return rows


class Command(BaseCommand):
    help = 'Start the weekly client report of every active project for the week that just ended.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Say which reports would be started; start nothing.')

    def handle(self, *args, dry_run=False, **options):
        started = 0
        _, end_at = reporting.default_week()
        stored = datetime.fromisoformat(end_at).astimezone(timezone.utc).isoformat()   # as the work records it
        for case, pm in active_projects():
            start_at, _ = reporting.week_for(case)   # a new project's first report starts at its planned start date
            label = reporting.week_label(start_at, end_at)
            if FactoryWork.objects.filter(case=case, definition=reporting.DEFINITION, request__end_at=stored).exists():
                self.stdout.write(f'{case.title}: the report for {label} is already started.')
                continue
            if dry_run:
                self.stdout.write(f'{case.title}: would start the report for {label} as {pm.get_full_name() or pm.username}.')
                continue
            try:
                with transaction.atomic():
                    from apps.policy import return_rule
                    return_rule.ensure(case)
                    case.refresh_from_db()
                    inputs = reporting.derive_start(case, {})
                    from apps.pmo import change_documents
                    change_documents.ensure_report_delivery(case, pm, inputs['template_id'])
                    case.refresh_from_db()
                    work = reporting.start(pm, case.pk, f'weekly-{case.pk.hex}-{start_at[:10]}', inputs, f'Weekly report, {label}', case.revision)
                    try:
                        factory_progress.set_progress(pm, work.pk, work.revision, True, initial=True)
                    except (PermissionDenied, ValidationError):
                        pass
            except (PermissionDenied, ValidationError) as exc:
                self.stderr.write(f'{case.title}: not started. ' + ' '.join(getattr(exc, 'messages', [str(exc)])))
                continue
            started += 1
            self.stdout.write(f'{case.title}: started the report for {label}.')
        self.stdout.write(f'{started} weekly report(s) started.')
