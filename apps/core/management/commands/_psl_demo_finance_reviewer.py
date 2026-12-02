"""Synthetic demo data (D-216): name the Finance Lead's own team members as demo Finance reviewers (psl-demo tenant only).

Decision of 2 December 2026: Ada (Finance Lead) invites a Finance team member through the product's own team invitation,
and assigns Finance reviews to that member. The member's account and membership come only from that invitation; this
step never creates a person, a password or a membership.

What a Finance review checks is the project's configured decision route, which names people. For every current, active
member of a current Finance Lead's team in the demo tenant, this step adds that member, as a DEMO value, to:

* the Finance role in the project's role assignments (D05.role_principal_assignments);
* the schedule and fixed asset review authorities (SCHEDULES.review_authority, F07.review_authority) where they are active,
  with the purposes those rules already use.

It does this only on the projects where the four assignable Finance reviews happen: Lagoon (milestone invoice) and the
"PSL Finance ·" projects that hold a schedule, fixed asset or accounting review rule. The independence settings are kept
as they are, so the preparer still cannot review. The four review lines (and the fixed asset source rule) also accept
demo evidence up to a month old there, as the PMO lines already do.

Run it after the member has accepted the invitation and BEFORE starting the Finance lines: a changed review route makes an
already-read start form refuse ("rebuild the exact Finance preview"). Repeatable: a member already named is left alone, and
nothing is added while the team has no members. Nothing here changes a rule for a real workspace.
"""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import add_evidence

TENANT = 'psl-demo'
SETUP = 'psl-demo-setup'
LAGOON = 'Lagoon Health · patient app'
LABEL = 'Synthetic demo data (D-216)'
ROLES = 'D05.role_principal_assignments'


REVIEW_LINES = ('finance-schedules/v1', 'finance-ppe/v1', 'finance-accounts/v1', 'pmo-finance/v1')
# A project takes part when one of the four review lines can run on it and none of them is running there yet.
REVIEW_RULES = ('SCHEDULES.review_authority', 'F07.review_authority', 'OPS.factory_accounting_execution')


def review_projects():
    """Lagoon (milestone invoice) and the "PSL Finance ·" projects where a schedule, fixed asset or accounting review runs."""
    from apps.workflows.models import FactoryWork

    cases = Case.objects.filter(Q(title__startswith='PSL Finance ·') | Q(title=LAGOON), tenant=TENANT, synthetic=True,
                                kind='project').order_by('title')
    # Work of these lines already running holds the rules and approvals it started on: changing them would stop it.
    running = set(FactoryWork.objects.filter(case__in=cases, definition__in=REVIEW_LINES).exclude(
        status__in=('verified', 'cancelled')).values_list('case_id', flat=True))
    return [case for case in cases if case.pk not in running and (
        case.title == LAGOON or any(active_value(key, case) is not None for key in REVIEW_RULES))]


def team_members():
    """Current members of a current Finance Lead's team in the demo tenant (the lead herself excluded)."""
    from apps.identity.team_models import StaffMembership

    leads = StaffMembership.objects.filter(case__tenant=TENANT, case__synthetic=True, role='finance-lead', mode='lead',
                                           active=True, user__is_active=True)
    return list(StaffMembership.objects.filter(team_id__in=leads.values('team_id'), role='finance-lead', mode='member',
                                               active=True, user__is_active=True).select_related('user').order_by('user_id'))


def active_value(component, case):
    from apps.policy.services import resolve, reference_values

    result = resolve(component, case)
    return reference_values(result.configuration) if result.status == 'ACTIVE' else None


def name_reviewer(log, setup, case, people):
    from apps.policy import role_assignments
    from apps.policy.ppe_drafts import draft_ppe_policy
    from apps.policy.schedule_drafts import draft_schedule_policy
    from apps.policy.services import transition

    owner = None

    def evidence():
        nonlocal owner
        owner = owner or add_evidence(setup, case.pk, 'policy_decision',
            f'{LABEL}: the Finance Lead\'s team members review Finance work on this demo project. Not PSL policy.',
            'synthetic:psl-demo')
        return owner

    def activate(config):
        transition(setup, config.pk, 'validated')
        transition(setup, config.pk, 'active')

    changed = []
    roles = active_value(ROLES, case)
    if roles is not None:
        missing = [person for person in people if not any(v['role'] == 'Finance' and v['user_id'] == person.pk for v in roles)]
        if missing:
            activate(role_assignments.draft(setup, case.pk, [*roles, *({'role': 'Finance', 'user_id': p.pk} for p in missing)],
                                            evidence().pk, timezone.now()))
            changed.append(ROLES)
    for component, draft in (('SCHEDULES.review_authority', draft_schedule_policy), ('F07.review_authority', draft_ppe_policy)):
        value = active_value(component, case)
        if value is None:
            continue
        value = value[0]
        purposes = sorted({purpose for row in value['assignments'] for purpose in row['purposes']})
        missing = [person for person in people if not any(row['user_id'] == person.pk for row in value['assignments'])]
        if not missing or not purposes:
            continue
        rows = [*value['assignments'], *({'user_id': p.pk, 'role': 'Finance', 'purposes': purposes} for p in missing)]
        activate(draft(setup, case.pk, component, dict(value, assignments=rows), evidence().pk, timezone.now()))
        changed.append(component)
    if changed:
        log(f'finance reviewer: {case.title}: {", ".join(changed)} name {len(people)} team member(s) ({LABEL})')
        reconfirm(log, case)


def reconfirm(log, case):
    """A changed role assignment makes every earlier decision pinned to the old one out of date, by design. On a demo
    project whose role assignment this step just changed, the same synthetic reviewer records each still-wanted earlier
    approval again, and the same synthetic preparer prepares again each mapping that read the old approvals. Nothing is
    re-approved that was not approved before, and nothing older is removed."""
    from apps.finance import analysis, ppe
    from apps.finance.analysis_models import FinanceReview, FinanceRun
    from apps.finance.schedule_models import ScheduleWork

    def proof(actor):
        return add_evidence(actor, case.pk, 'finance_review', f'{LABEL}: the earlier synthetic approval recorded again '
                            'under the demo role assignment.', 'synthetic:psl-demo')

    def rev():
        case.refresh_from_db(fields=['revision'])
        return case.revision

    counts = {'finance': 0, 'assets': 0, 'mapping': 0}
    latest = {}
    for review in FinanceReview.objects.filter(case=case).exclude(purpose='output').order_by('pk'):
        latest[(review.purpose, review.source_id, review.configuration_id, review.adjustment_id, review.run_id)] = review
    for (purpose, source, configuration, adjustment, run), review in latest.items():
        target = {'source_id': source, 'configuration_id': configuration, 'adjustment_id': adjustment, 'run_id': run}
        target = {key: value for key, value in target.items() if value is not None}
        if review.verdict != 'approve' or analysis.current_review(case, purpose, **target)['valid']:
            continue
        try:
            analysis.review(review.actor, case.pk, purpose, next(iter(target.values())), review.role, 'approve',
                            proof(review.actor).pk, 'Synthetic demo approval recorded again (D-216)', rev())
            counts['finance'] += 1
        except (ValidationError, PermissionDenied):
            continue
    for register in ScheduleWork.objects.filter(case=case, kind='ppe_register').order_by('pk'):
        for purpose in ('register', 'basis'):
            review = ppe.latest(register, purpose)
            if review is None or review.verdict != 'approve':
                continue
            try:
                ppe.approved(register, purpose)
                continue
            except (ValidationError, PermissionDenied):
                pass
            try:
                ppe.review(review.actor, case.pk, register.pk, purpose, 'approve', proof(review.actor).pk if purpose != 'basis'
                           else review.evidence_id, 'Synthetic demo approval recorded again (D-216)', rev())
                counts['assets'] += 1
            except (ValidationError, PermissionDenied):
                continue
    seen = set()
    for run in FinanceRun.objects.filter(case=case, kind='mapping').order_by('-pk'):
        if run.source_id in seen:
            continue
        seen.add(run.source_id)
        try:
            analysis.ensure_current(run)
        except (ValidationError, PermissionDenied):
            try:
                analysis.map_source(run.actor, case.pk, run.source_id, run.request.get('adjustment_ids', []), rev())
                counts['mapping'] += 1
            except (ValidationError, PermissionDenied):
                continue
    if any(counts.values()):
        log(f"finance reviewer: {case.title}: {counts['finance']} Finance and {counts['assets']} asset approvals recorded "
            f"again, {counts['mapping']} mappings prepared again ({LABEL})")


def accept_older_evidence(log):
    """The four review lines accept demo evidence up to a month old on the review projects, as the PMO lines already do."""
    from apps.workflows.factory_definitions import DEFINITIONS

    from ._psl_demo_pmo_values import DEMO_MAX_AGE, reissue
    changed = 0
    for case in review_projects():
        for definition in REVIEW_LINES:
            value = active_value(DEFINITIONS[definition]['component'], case)
            value = value[0] if value else None
            if value is not None and value.get('max_age_seconds', DEMO_MAX_AGE) < DEMO_MAX_AGE:
                with transaction.atomic():
                    reissue(case, definition, max_age_seconds=DEMO_MAX_AGE)
                changed += 1
    for case in review_projects():
        # The fixed asset source rule reads the register's own extraction time: the same demo allowance.
        value = active_value('F07.source_rules', case)
        value = value[0] if value else None
        if value is not None and value['max_age_seconds'] < DEMO_MAX_AGE:
            from apps.policy.ppe_drafts import draft_ppe_policy
            from apps.policy.services import transition
            from ._psl_demo_pmo_values import admin, configurable
            from apps.core.models import Evidence

            with transaction.atomic():
                configurable(case)
                owner = Evidence.objects.filter(case=case, kind='policy_decision').order_by('pk').first()
                config = draft_ppe_policy(admin(), case.pk, 'F07.source_rules', dict(value, max_age_seconds=DEMO_MAX_AGE),
                                          owner.pk, timezone.now())
                transition(admin(), config.pk, 'validated')
                transition(admin(), config.pk, 'active')
            changed += 1
    log(f'finance reviewer: {changed} Finance review line rules now accept demo evidence up to a month old ({LABEL})')


def finance_reviewer(log):
    accept_older_evidence(log)
    setup = get_user_model().objects.filter(username=SETUP, is_active=True).first()
    people = [member.user for member in team_members()]
    if setup is None or not people:
        log('finance reviewer: no Finance team member has joined yet; nothing to name')
        return
    from ._psl_demo_finance_values import setup_holds

    for case in review_projects():
        # Each project is all or nothing, so a project that stops part-way leaves nothing half made for the next run.
        try:
            with transaction.atomic():
                name_reviewer(log, setup, setup_holds(setup, case), people)
        except ValidationError as exc:
            log(f'finance reviewer: {case.title}: not changed ({"; ".join(exc.messages)[:200]})')
