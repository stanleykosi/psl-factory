"""Workspace navigation and operational access derived from current staff roles."""
from django.db.models import Exists, OuterRef, Q

from apps.core.models import Case

from .team_models import StaffMembership


DEPARTMENT_LEADS = ('pmo-lead', 'finance-lead')

# Preparation and source discovery. Decisions, publishing, private source
# access and external effects continue to require their native authority.
LEAD_ACTIONS = {
    'pmo-lead': frozenset({
        'case.read', 'factory.read', 'factory.start', 'agent.extract', 'evidence.add',
        'engagement.read', 'engagement.capture', 'planning.read', 'delivery.read', 'delivery.planning_decide',
        'issue.read', 'change.read', 'report.read', 'emergency.read', 'rfp.read', 'milestone.complete',
        # D-212: the PMO Lead reviews weekly client reports and assigns the accountable PM (approved design F-36).
        'document.read', 'document.review_controlled', 'rfp.assign', 'engagement.assign',
        # 1 Dec 2026: the PMO Lead logs received bids. A bid opens a new workspace whose grants a staff member does not
        # hold through grants alone, so the lead holds the intake action through the role.
        'rfp.intake',
        # Leads run their department: the line's own read action still has to be one of the department's reads.
        'factory.execute',
        # 1 Dec 2026: the agent steps a PMO or delivery run requires of whoever runs it, from the run path of each line:
        # issues and escalation (agent.issues), minutes (agent.meetings), delivery release (agent.delivery),
        # engagement (agent.engagement). Decisions, approvals, publishing and sending stay with their own authority.
        'agent.issues', 'agent.meetings', 'agent.delivery', 'agent.engagement',
    }),
    'finance-lead': frozenset({
        'case.read', 'factory.read', 'factory.start', 'agent.extract', 'evidence.add',
        'finance.read', 'finance.calculate', 'finance.import', 'finance.validate', 'finance.source',
        'schedules.read', 'ppe.read', 'costing.read', 'costing.source.read', 'costing.calculate', 'costing.bind',
        'factory.execute',
        # 1 Dec 2026: ledger investigation (agent.ledger) and invoice preparation (finance.billing.prepare). BU totals and
        # payroll agent steps stay closed.
        'agent.ledger', 'finance.billing.prepare',
        # The ledger line records its source reference (capture) before the investigation; verification and review stay
        # with their own authority (migration 0106 lets the database guard accept the role for these two).
        'ledger.read', 'ledger.capture',
        # 1 Dec 2026: the asset (PPE) and schedule lines' agent and preparation steps, which the database guards accept
        # through the role (migration 0105). Reviews, policy, publishing and approvals stay with their own authority.
        'agent.ppe', 'agent.schedules', 'ppe.prepare', 'ppe.capture', 'ppe.report', 'schedules.prepare', 'schedules.report',
        # 2 Dec 2026: the management-accounts agent step (agent.finance) and drafting a milestone invoice
        # (finance.invoice.draft; migration 0107 lets the database guard accept the role for it). Invoice review, issue
        # and delivery, Finance review and publishing stay with their own authority.
        'agent.finance', 'finance.invoice.draft',
    }),
    'hr': frozenset({'case.read', 'agent.extract', 'evidence.add', 'hrfinance.read'}),
}

# The CEO's standalone role may start and run every line on every project in the organisation. It carries the lines' intake
# grants and their read actions, and not the BU totals, payroll or HR actions, nor any decision or publishing authority.
CEO_ACTIONS = frozenset({
    'case.read', 'factory.read', 'factory.start', 'factory.execute', 'evidence.add', 'agent.extract',
    'change.read', 'commercial.prepare', 'costing.read', 'costing.source.read', 'delivery.read', 'emergency.read',
    'engagement.read', 'engagement.capture', 'finance.read', 'finance.calculate', 'issue.read', 'ledger.read',
    'ledger.private.read', 'meeting.read', 'planning.read', 'ppe.read', 'report.read', 'rfp.read', 'schedules.read',
})

PERSONA_ROLES = {'tola': 'pmo-lead', 'chidi': 'finance-lead', 'zainab': 'hr'}
DEPARTMENT_READS = {
    'pmo-lead': frozenset({'case.read', 'factory.read', 'engagement.read', 'planning.read', 'costing.read',
                           'commercial.read', 'delivery.read', 'meeting.read', 'issue.read', 'change.read',
                           'report.read', 'emergency.read', 'rfp.read', 'costing.source.read', 'commercial.proof.read',
                           'client_uat.proof.read', 'delivery.progress.read', 'issue.message.read', 'rfp.estimate.read',
                           'issue.reference.change.read', 'issue.reference.incident.read', 'issue.reference.risk.read'}),
    'finance-lead': frozenset({'case.read', 'factory.read', 'finance.read', 'schedules.read', 'ppe.read',
                               'ledger.read', 'ledger.private.read', 'bu.read', 'bu.report.read', 'payroll.read',
                               'finance.handoff.read', 'finance.receipt_followup.read', 'finance.reminder.read',
                               'finance.short_payment.read', 'payment.read', 'recognition.read', 'coverage.read'}),
    'hr': frozenset({'case.read', 'hrfinance.read', 'hrfinance.snapshot.read'}),
}


def department_memberships(actor, role):
    return StaffMembership.objects.filter(user=actor, user__is_active=True, active=True, role=role,
                                          case__kind='project')


def department_cases(actor, role, *, heads_only=False):
    memberships = department_memberships(actor, role)
    scope = organisation_scope(memberships.filter(mode='lead')) if role in DEPARTMENT_LEADS else Q(pk__in=[])
    if not heads_only:
        scope |= Q(pk__in=memberships.values('case_id'))
    return Case.objects.filter(scope, kind='project')


def organisation_scope(memberships):
    return Q(Exists(memberships.filter(case__tenant=OuterRef('tenant'), case__synthetic=OuterRef('synthetic'))))


def management_cases(actor):
    """Workspace entry for current PSL department leads and executives."""
    current = StaffMembership.objects.filter(user=actor, user__is_active=True, active=True, case__kind='project')
    positions = current.filter(Q(role__in=DEPARTMENT_LEADS, mode='lead') |
                               Q(role__in=('ceo', 'cto'), mode='standalone'))
    return Case.objects.filter(organisation_scope(positions), kind='project').distinct()


def role_managed(actor):
    # Keep a revoked account from falling back to an earlier assistant grant.
    return StaffMembership.objects.filter(user=actor).exists()


def leads(actor):
    return StaffMembership.objects.filter(user=actor, user__is_active=True, active=True,
                                          mode='lead', role__in=LEAD_ACTIONS, case__kind='project')


def authorized_leads(actor, actions):
    actions = frozenset(actions)
    # Match the complete combination to one current role before expanding its
    # workspace scope.
    roles = [name for name, allowed in LEAD_ACTIONS.items() if actions <= (allowed | DEPARTMENT_READS.get(name, frozenset()))]
    return leads(actor).filter(role__in=roles)


# What a payroll access rule (F16) gives an HR staff member it names as a restricted reader, on that project only: the
# reads, and the two actions that starting payroll work needs (`factory.start`, `evidence.add`).
PAYROLL_READ = frozenset({'case.read', 'factory.read', 'payroll.read', 'payroll.private.read', 'hrfinance.read',
                          'hrfinance.snapshot.read', 'factory.start', 'evidence.add'})


def payroll_reader_cases(actor, actions):
    """Projects whose current payroll access rule names this HR staff member in `reader_ids`.

    Policy-driven only: an HR role carries no payroll access of its own, an unnamed member gets nothing, and removing
    the name from the active rule removes the access on the next read. The answer is kept on the actor object, which a
    request loads afresh, so one request reads the rule once and the next request sees any change.
    """
    if not actions or not set(actions) <= PAYROLL_READ:
        return Case.objects.none()
    named = getattr(actor, '_payroll_reader_cases', None)
    if named is None:
        named = actor._payroll_reader_cases = _named_payroll_cases(actor)
    return Case.objects.filter(pk__in=named)


def _named_payroll_cases(actor):
    memberships = department_memberships(actor, 'hr')
    if not memberships.exists():
        return []
    from django.core.exceptions import PermissionDenied, ValidationError

    from apps.policy.payroll_validators import ACCESS
    from apps.policy.services import PolicyHold, active_component, reference_values

    named = []
    # Only projects that hold a payroll access rule at all are looked at, so this stays a handful of reads.
    candidates = Case.objects.filter(organisation_scope(memberships), kind='project', configuration__component=ACCESS)
    for case in candidates.distinct():
        try:
            rules = reference_values(active_component(ACCESS, case))[0]
        except (PolicyHold, PermissionDenied, ValidationError, IndexError):
            continue
        if actor.pk in rules.get('reader_ids', []):
            named.append(case.pk)
    return named


def ceo_memberships(actor):
    return StaffMembership.objects.filter(user=actor, user__is_active=True, active=True, role='ceo', mode='standalone',
                                          case__kind='project')


def ceo_cases(actor):
    return Case.objects.filter(organisation_scope(ceo_memberships(actor)), kind='project')


def role_cases(actor, actions):
    eligible = authorized_leads(actor, actions)
    query = Q(pk__in=eligible.values('case_id')) | (
        Q(kind='project') & organisation_scope(eligible.filter(role__in=DEPARTMENT_LEADS)))
    if actions and set(actions) <= CEO_ACTIONS:
        query |= Q(pk__in=ceo_cases(actor).values('pk'))
    if actions and set(actions) <= PAYROLL_READ:
        query |= Q(pk__in=payroll_reader_cases(actor, actions).values('pk'))
    for role, allowed in DEPARTMENT_READS.items():
        if actions and set(actions) <= allowed:
            query |= Q(pk__in=department_cases(actor, role).values('pk'))
    return Case.objects.filter(query).distinct()


def project_cases(actor):
    from .services import visible_cases

    return (visible_cases(actor) | role_cases(actor, ['case.read']) | management_cases(actor)).filter(kind='project')


def project_actions(actor, case):
    from .services import active_case_grants, legacy_projects

    actions = {action for _, action in active_case_grants(actor, [case.pk])}
    if actions and not legacy_projects(actor, Case.objects.filter(pk=case.pk)).exists():
        actions.clear()
    for role, allowed in DEPARTMENT_READS.items():
        if department_cases(actor, role).filter(pk=case.pk).exists():
            actions.update(allowed)
    lead_scope = Q(case=case) | Q(role__in=DEPARTMENT_LEADS, case__tenant=case.tenant,
                                 case__synthetic=case.synthetic, case__kind=case.kind)
    for role in leads(actor).filter(lead_scope).values_list('role', flat=True).distinct():
        actions.update(LEAD_ACTIONS[role])
    if ceo_memberships(actor).filter(case__tenant=case.tenant, case__synthetic=case.synthetic).exists():
        actions.update(CEO_ACTIONS)
    if leads(actor).filter(case=case, role='pmo-lead').exists():
        actions.add('team.actions.read')
    return actions
