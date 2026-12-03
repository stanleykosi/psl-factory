"""Synthetic demo data (D-216): HR prepares and reviews the demo payroll runs (decision of 3 Dec 2026, psl-demo only).

HR members prepare the payroll run where its access rule (F16) names them, and a different HR person or the HR Lead
reviews it. On the demo payroll projects whose access rule names HR staff and where no payroll work is running yet
("PSL HR · payroll run, December" and "January"), this step adds, as DEMO values:

* each named HR staff member to the payroll review authority (F18.review_authority) for the input, combine, match and
  aggregate reviews. Publishing stays with the configured publisher, and `independent_reviewer` stays on, so the
  preparer can never review their own run;
* the payroll execution rules accept demo evidence up to a month old, as every other demo line's rules already do (the
  request and source records are seeded days before a demo).

Repeatable; `_psl_demo_complete.complete` calls `preparers` after the stop values. A project with payroll work already
running keeps the rules its work started on. Nothing here changes a rule for a real workspace.
"""
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Case, Evidence
from apps.workflows.models import FactoryWork

from ._psl_demo_complete import TENANT
from ._psl_demo_pmo_values import DEMO_MAX_AGE, FINISHED

LABEL = 'Synthetic demo data (D-216)'
PAYROLL = 'finance-payroll/v1'
EXECUTION = 'OPS.factory_payroll_execution'
REVIEWS = ['input', 'combine', 'match', 'aggregate']


def preparers(log):
    for case in Case.objects.filter(tenant=TENANT, synthetic=True, kind='project', title__startswith='PSL HR ·').order_by('title'):
        if FactoryWork.objects.filter(case=case, definition=PAYROLL).exclude(status__in=FINISHED).exists():
            continue
        try:
            with transaction.atomic():
                payroll_reviewers(log, case)
        except (PermissionDenied, ValidationError) as exc:
            log(f'payroll preparers: {case.title} kept: {type(exc).__name__}: {str(exc)[:120]}')


def payroll_reviewers(log, case):
    from apps.identity.team_models import StaffMembership
    from apps.policy.operator_drafts import draft_operator_policy
    from apps.policy.payroll_drafts import draft_payroll_policy
    from apps.policy.payroll_validators import ACCESS, AUTH
    from apps.policy.services import active_component, reference_values, transition

    try:
        access, authority = (reference_values(active_component(key, case))[0] for key in (ACCESS, AUTH))
        execution = active_component(EXECUTION, case)
    except (PermissionDenied, ValidationError, IndexError):
        return
    hr = set(StaffMembership.objects.filter(user_id__in=access['reader_ids'], role='hr', active=True, user__is_active=True,
                                            case__tenant=TENANT).values_list('user_id', flat=True))
    missing = sorted(pk for pk in hr if not any(row['user_id'] == pk for row in authority['assignments']))
    rules = reference_values(execution)[0]
    if not missing and rules.get('max_age_seconds', DEMO_MAX_AGE) >= DEMO_MAX_AGE:
        return
    # The project's own automated operator drafted its payroll rules; it publishes them again.
    operator = execution.created_by
    owner = Evidence.objects.filter(case=case, kind='policy_decision').order_by('pk').first()
    when = timezone.now() - timedelta(seconds=1)

    def activate(config):
        transition(operator, config.pk, 'validated')
        transition(operator, config.pk, 'active')

    if missing:
        rows = [*authority['assignments'], *({'role': 'Finance', 'user_id': pk, 'purposes': REVIEWS} for pk in missing)]
        activate(draft_payroll_policy(operator, case.pk, AUTH, dict(authority, assignments=rows), owner.pk, when))
    if rules.get('max_age_seconds', DEMO_MAX_AGE) < DEMO_MAX_AGE:
        activate(draft_operator_policy(operator, case.pk, EXECUTION, dict(rules, max_age_seconds=DEMO_MAX_AGE), owner.pk,
                                       when))
    log(f'payroll preparers: {case.title}: {len(missing)} HR reviewer(s) named, execution rules accept evidence up to a '
        f'month old ({LABEL})')
