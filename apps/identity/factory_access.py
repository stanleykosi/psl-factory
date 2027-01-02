"""Workspace navigation and operational access derived from current staff roles."""
from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef, Q

from apps.core.models import Case
from apps.core.read_observation import observed_value

from .team_models import StaffMembership


DEPARTMENT_LEADS = ('pmo-lead', 'finance-lead')

# 19 Dec 2026: the Finance review and approval actions the Finance Lead holds through her role (ledger check, ledger
# resolution, schedules, fixed assets, management accounts, cash forecast and its actuals, business-unit totals).
FINANCE_LEAD_REVIEWS = ('ledger.review', 'ledger.resolve', 'ledger.resolve_review', 'schedules.review', 'ppe.review',
                        'finance.review', 'finance.forecast.review', 'finance.forecast.actual_verify', 'bu.review')

# Preparation and source discovery. Decisions, publishing, private source
# access and external effects continue to require their native authority.
LEAD_ACTIONS = {
    'pmo-lead': frozenset({
        'case.read', 'factory.read', 'factory.start', 'agent.extract', 'evidence.add',
        'engagement.read', 'engagement.capture', 'planning.read', 'delivery.read', 'delivery.planning_decide',
        'issue.read', 'change.read', 'report.read', 'emergency.read', 'rfp.read', 'milestone.complete',
        # 9 Dec 2026 (Line 9, company-wide rule): any PMO Lead raises and decides a client escalation on every project; the
        # project's Who does what (D05) still has to name her, and she never decides one she raised.
        'issue.escalate', 'issue.escalation_decide',
        # D-212: the PMO Lead reviews weekly client reports and assigns the accountable PM (approved design F-36).
        'document.read', 'document.review_controlled', 'rfp.assign', 'engagement.assign',
        # 1 Dec 2026: the PMO Lead logs received bids. A bid opens a new workspace whose grants a staff member does not
        # hold through grants alone, so the lead holds the intake action through the role.
        'rfp.intake', 'rfp.review', 'rfp.submit',
        # 4 Dec 2026 (PSL): the PMO Lead may stand in as PM on any bid and records a bid's outcome as well as the PM.
        # Preparing still needs the bid's current assignment naming them and a Who does what PM entry; recording an
        # outcome still needs the matrix's outcome role and their Who does what entry. Independence checks are unchanged.
        'rfp.prepare', 'rfp.outcome',
        # 3 Dec 2026: the PMO Lead is PSL's Head of PMO and decides project closure on the report the PMO reviewed. A
        # project still names its Head of PMO in its role assignments (D05) before anyone can decide.
        'delivery.closure_decide',
        # Leads run their department: the line's own read action still has to be one of the department's reads.
        'factory.execute',
        # D-217 (2 Dec 2026): the PMO Lead starts costing (commercial/v1). Its intake read (`costing.read`,
        # `costing.source.read`) is already one of the department's reads; the commercial intake action is added here.
        # Commercial decisions, submission and publishing stay with their own authority.
        'commercial.prepare',
        # 1 Dec 2026: the agent steps a PMO or delivery run requires of whoever runs it, from the run path of each line:
        # issues and escalation (agent.issues), minutes (agent.meetings), delivery release (agent.delivery),
        # engagement (agent.engagement). Decisions, approvals, publishing and sending stay with their own authority.
        'agent.issues', 'agent.meetings', 'agent.delivery', 'agent.engagement',
        # 2 Dec 2026: the PMO Lead starts the invoice from a completed milestone (pmo-finance/v1), whose intake reads its
        # Finance source. Read only: Finance still prepares, reviews, issues and decides.
        'finance.read',
        # 3 Dec 2026: the PMO Lead approves commercial proposals (5 Dec: PM, PMO Lead, Finance, then CEO) and confirms the costing
        # rule, as her role. Each still needs her D05 role assignment on the project, the rule's named owner and the
        # independence checks; she never approves her own preparation.
        'commercial.decide', 'costing.rule.review',
        # 4 Dec 2026: department leads read the organisation's rules in Setup (read-only; never configure or activate).
        'policy.read',
        # 9 Dec 2026 (Lines 11–18): PMO Lead runs leadership reports, emergency fixes and delivery readiness/verification
        # on the projects in her department. Native D05 role, independence and decision authority checks stay enforced.
        'report.draft', 'document.draft', 'document.request_review', 'document.publish',
        # 9 Dec 2026: the PMO Lead decides changes on every project (company-wide rule, apps/pmo/change_deciders.py).
        'change.decide',
        'document.receive:internal', 'document.receive:management', 'meeting.participate',
        'change.manage', 'emergency.manage', 'emergency.decide', 'emergency.authorize',
        'emergency.record_outcome', 'emergency.review', 'emergency.retrospective_decide', 'emergency.followup',
        'delivery.source', 'delivery.verify',
    }),
    'finance-lead': frozenset({
        'case.read', 'factory.read', 'factory.start', 'agent.extract', 'evidence.add',
        'finance.read', 'finance.calculate', 'finance.import', 'finance.validate', 'finance.source',
        'schedules.read', 'ppe.read', 'costing.read', 'costing.source.read', 'costing.calculate', 'costing.bind',
        'factory.execute',
        # 1 Dec 2026: ledger investigation (agent.ledger) and invoice preparation (finance.billing.prepare). BU totals and
        # payroll agent steps stay closed.
        'agent.ledger', 'finance.billing.prepare',
        # The ledger line records its source reference (capture) before the investigation; review stays with its own
        # authority (migration 0106 lets the database guard accept the role for read and capture).
        'ledger.read', 'ledger.capture',
        # 19 Dec 2026 (design engineer): the Finance Lead confirms ledger checks (verify). Migration 0143 lets the database
        # guard accept the role for it.
        'ledger.verify',
        # PSL standard: the Finance Lead is the accountable approval authority for Finance (just as PMO Lead is for PMO).
        # A Finance Lead reviews and approves every Finance step, including work prepared, confirmed or verified by
        # themselves (`finance_lead_self_review`) as well as work prepared by Finance team members below them; a Finance
        # team member never holds Lead approval authority through a role. Each review still uses the line's named
        # reviewer setting and Who does what; migration 0144 lets the database guards accept the role. Payroll review
        # stays with the payroll access rule (D-217, private payroll data).
        *FINANCE_LEAD_REVIEWS,
        # 1 Dec 2026: the asset (PPE) and schedule lines' agent and preparation steps, which the database guards accept
        # through the role (migration 0105). Reviews, policy, publishing and approvals stay with their own authority.
        'agent.ppe', 'agent.schedules', 'ppe.prepare', 'ppe.capture', 'ppe.report', 'schedules.prepare', 'schedules.report',
        # Dec 2026 (design engineer): the cash forecast's stations. She saves its inputs, opening cash and roll (capture), it is
        # calculated in her name (calculate), and she records the actuals and matches them (actual, match). Migration 0147 lets
        # the database guards accept the role. Releasing a forecast keeps its own publish grant and PSL's approver rule.
        'finance.forecast.capture', 'finance.forecast.calculate', 'finance.forecast.actual', 'finance.forecast.match',
        # Finance Leads can explicitly approve and then send their own and team invoices.
        # Usage acceptance, payment confirmation and the recipient are separate controls.
        'agent.finance', 'agent.billing', 'finance.invoice.draft',
        'finance.invoice.review', 'finance.invoice.issue', 'finance.invoice.deliver', 'finance.invoice.receive',
        # Capturing a payment, checking the bank evidence and applying it to a bill
        # remain separate events. D14 can require a different verifier or allocator.
        'finance.cash.record', 'finance.cash.verify', 'finance.cash.assign', 'finance.cash.allocate',
        # 3 Dec 2026: the Finance Lead confirms the costing price check (oracle) as her role, still only as the rule's
        # named oracle owner and independent of its preparer and owner.
        'costing.oracle.review',
        # 4 Dec 2026: the Finance Lead enters the costing price-check examples she then confirms (as its named owner).
        'costing.oracle.capture',
        # 5 Dec 2026: Finance gives the third commercial approval (PM, then PMO Lead, then Finance, then CEO) and reads the
        # proposal and its costing figures to do so, still only as the project's assigned Finance (D05), in its turn and
        # never on a proposal or costing she prepared.
        'commercial.read', 'commercial.decide',
        # 4 Dec 2026: department leads read the organisation's rules in Setup (read-only; never configure or activate).
        'policy.read',
        # 9 Dec 2026 (Line 18): Finance Lead reads delivery closure work and records financial confirmation of closure.
        'delivery.read', 'delivery.finance_confirm',
    }),
    'hr': frozenset({'case.read', 'agent.extract', 'evidence.add', 'hrfinance.read'}),
    # 3 Dec 2026: the Administration lead writes, reviews and switches on the organisation's rules on the home workspace
    # (their team's workspace only; admin is not a department lead, so this never reaches a project). New projects copy
    # the active organisation rules (apps/policy/organisation_rules.py).
    # They also enter the rate card of the organisation's costing rule (Setup, costing rule): `costing.capture` and the
    # costing reads that the capture needs. Confirming the rule and its price check stays with the named owners.
    # 5 Dec 2026: they also open the organisation's templates on the home workspace (Setup, Templates).
    # 6 Dec 2026 (design engineer): the Admin may also load and replace the organisation's templates
    # (`document.template`); a replacement on the home reaches every project through the organisation set-up account.
    'admin': frozenset({'case.read', 'evidence.add', 'policy.read', 'policy.configure', 'policy.activate',
                        'costing.read', 'costing.source.read', 'costing.capture', 'document.read',
                        'document.template'}),
}

# The CEO's standalone role may start and run every line on every project in the organisation. It carries the lines' intake
# grants and their read actions, and not the BU totals, payroll or HR actions (D-217: those open only where the project's
# reader rule names her), nor any decision or publishing authority.
CEO_ACTIONS = frozenset({
    'case.read', 'factory.read', 'factory.start', 'factory.execute', 'evidence.add', 'agent.extract',
    'change.read', 'commercial.prepare', 'costing.read', 'costing.source.read', 'delivery.read', 'emergency.read',
    'engagement.read', 'engagement.capture', 'finance.read', 'finance.calculate', 'issue.read', 'ledger.read',
    'ledger.private.read', 'meeting.read', 'planning.read', 'ppe.read', 'report.read', 'rfp.read', 'schedules.read',
    # D-217: the CEO logs received bids. As for the PMO Lead, a bid opens a new workspace whose grants a staff member
    # does not hold through grants alone; recording still needs the organisation's create-cases authority. Recording
    # and reading back the bid's original document needs `document.read` (as the PMO Lead holds it).
    'rfp.intake', 'document.read',
    # 3 Dec 2026: the CEO gives the last commercial approval (5 Dec: PM, PMO Lead, Finance, CEO), still only as the project's
    # assigned CEO (D05) and never on a proposal she prepared.
    'commercial.read', 'commercial.decide',
    # 3 Dec 2026: the CEO decides closure where a project names her Head of PMO (D05), as on the older demo projects.
    'delivery.closure_decide',
    # 9 Dec 2026 (Lines 11–12): the CEO receives leadership reports and records emergency exception decisions where D05 names her CEO.
    'document.receive:internal', 'document.receive:management', 'emergency.decide',
})

# 9 Dec 2026 (Lines 12–15): the CTO's standalone role reads technical delivery and emergency work across the organisation
# and records technical decisions/verifications where Who does what (D05) names them CTO. Starting actions remain per-project
# grants (D-217: CTO does not gain factory.start across every project).
CTO_ACTIONS = frozenset({
    'case.read', 'factory.read', 'evidence.add', 'change.read', 'document.read',
    'emergency.read', 'emergency.decide', 'emergency.authorize', 'emergency.review', 'emergency.retrospective_decide',
    'delivery.read', 'delivery.verify', 'pmo.gate_verify',
})

# D-217 (2 Dec 2026): Start work offers lines by base role. One map, used by the Start work list, the API and Django
# start paths and the work record itself (FactoryWork.save). It only narrows: each line still needs its own actions on the
# chosen project, and BU totals and payroll still need the person named in the project's reader rule.
RECEIVED_BID = 'received-bid'
# 9 Dec 2026 (D-242, design engineer decision, PSL to confirm): "RFP response and project handoff" is no longer a Start work
# choice. Costing already does price, approvals, submission and the client's decision: Log a received bid -> Costing ->
# Engagement. The process ID, definition, models, existing works and read pages stay.
REMOVED_LINES = {'rfp-response/v1': 'RFP response now happens on the Costing line.'}
PRE_SALE_LINES = (RECEIVED_BID, 'engagement/v1', 'commercial/v1', 'planning/v1')
PMO_LINES = ('pmo-issues/v1', 'pmo-minutes/v1', 'pmo-escalation/v1', 'pmo-weekly-report/v1', 'pmo-change/v1',
             'pmo-emergency/v1')
DELIVERY_LINES = ('delivery-release/v1', 'delivery-hypercare/v1', 'delivery-go-live/v1', 'delivery-archive/v1',
                  'delivery-handover/v1', 'delivery-closure/v1')
# pmo-finance/v1 is the invoice from a completed milestone: PMO starts it, Finance still prepares and decides.
FINANCE_LINES = ('finance-ledger/v1', 'finance-schedules/v1', 'finance-ppe/v1', 'finance-forecast/v1',
                 'finance-accounts/v1', 'pmo-finance/v1', 'finance-bu/v1')
LEADERSHIP_LINE = 'pmo-leadership-report/v1'
PAYROLL_LINE = 'finance-payroll/v1'
PMO_MEMBER_LINES = frozenset(PRE_SALE_LINES + PMO_LINES + DELIVERY_LINES + ('pmo-finance/v1',))
CTO_LINES = frozenset({'pmo-change/v1', 'pmo-emergency/v1', 'delivery-release/v1', 'delivery-hypercare/v1',
                       'delivery-go-live/v1'})
ALL_LINES = PMO_MEMBER_LINES | frozenset(FINANCE_LINES) | {LEADERSHIP_LINE, PAYROLL_LINE}
ROLE_LINES = {
    ('pmo-lead', 'member'): PMO_MEMBER_LINES,
    ('pmo-lead', 'lead'): PMO_MEMBER_LINES | {LEADERSHIP_LINE},
    ('finance-lead', 'member'): frozenset(FINANCE_LINES),
    ('finance-lead', 'lead'): frozenset(FINANCE_LINES),
    ('hr', 'member'): frozenset({PAYROLL_LINE}),
    ('hr', 'lead'): frozenset({PAYROLL_LINE}),
    ('admin', 'member'): frozenset(),
    ('admin', 'lead'): frozenset(),
    ('cto', 'standalone'): CTO_LINES,
    ('ceo', 'standalone'): ALL_LINES,
}
LINE_REFUSAL = 'Your role doesn’t let you start this line. Ask your Lead if you need it.'


class LineNotInRole(PermissionDenied):
    """Starting a line outside the person's current base roles (D-217)."""


def startable_lines(actor):
    """The lines the person's current base roles let them start, or None when no staff role applies.

    None means grants alone decide, as before D-217: a superuser, or an account that never held a staff membership (the
    set-up account, synthetic helper preparers, accounts admitted on project grants before staff roles). Such accounts
    still need every action of the line on the project. A person who held a staff membership and holds none now gets
    no lines, as their old grants no longer count either (`role_managed`).
    """
    if not getattr(actor, 'is_authenticated', False) or not actor.is_active:
        return frozenset()
    if actor.is_superuser or not role_managed(actor):
        return None
    positions = (StaffMembership.objects.filter(user=actor, active=True, case__kind='project')
                 .values_list('role', 'mode').distinct())
    return frozenset().union(*(ROLE_LINES.get(position, frozenset()) for position in positions))


def may_start(actor, line):
    lines = startable_lines(actor)
    return lines is None or line in lines


def refuse_removed_line(line):
    """Starting a removed line is refused for everyone, including accounts that have no staff role."""
    if line in REMOVED_LINES:
        raise LineNotInRole(REMOVED_LINES[line])


def require_line(actor, line):
    if line in ALL_LINES and not may_start(actor, line):
        raise LineNotInRole(LINE_REFUSAL)


PERSONA_ROLES = {'tola': 'pmo-lead', 'chidi': 'finance-lead', 'zainab': 'hr', 'ops': 'admin'}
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


def finance_lead_membership(actor, case):
    """Pin an active Finance Lead to its organisation and data boundary for financial decisions."""
    if case.kind != 'project' or not actor.is_active:
        return None
    return observed_value(('finance-lead', actor.pk, case.tenant, bool(case.synthetic)), lambda: department_memberships(
        actor, 'finance-lead').filter(mode='lead', case__tenant=case.tenant, case__synthetic=case.synthetic,
                                      ).order_by('pk').values_list('pk', flat=True).first())


def finance_lead_self_review(actor, case, preparers, independent=True, refusal='A different Finance reviewer is required'):
    """PSL standard: a Finance Lead is the accountable approval authority for Finance and may review
    and approve Finance work they prepared, confirmed or verified themselves, as well as work prepared
    by Finance team members below them.

    `preparers` are the people the line's different-person rule keeps out of the review and `independent` is whether that rule
    is on (a policy setting, or True where the line fixes it). Returns {} when the rule does not apply to this actor, and
    {'self_review': True} when it would and the actor is a current Finance Lead for the case's organisation
    (`finance_lead_membership`): the caller records it with the decision for audit history. Anyone else
    is refused with `refusal`, so Finance team members and non-Lead roles cannot self-approve.
    """
    if not independent or actor.pk not in {pk for pk in preparers if pk is not None}:
        return {}
    if finance_lead_membership(actor, case) is None:
        raise PermissionDenied(refusal)
    return {'self_review': True}


def finance_review_candidates(case, action):
    """Active people who may review this Finance case's work: stored grants of `action`, and the current Finance Leads of its
    organisation (who hold the Finance reviews through their role). Each one still passes the line's own authority check."""
    from django.contrib.auth import get_user_model

    leads = StaffMembership.objects.filter(active=True, role='finance-lead', mode='lead', case__kind='project',
                                           case__tenant=case.tenant, case__synthetic=case.synthetic).values('user_id')
    stored = Q(grant__case=case, grant__action=action, grant__active=True)
    return get_user_model().objects.filter(stored | Q(pk__in=leads) if case.kind == 'project' else stored,
                                           is_active=True).distinct()


def department_cases(actor, role, *, heads_only=False):
    memberships = department_memberships(actor, role)
    scope = organisation_scope(memberships.filter(mode='lead')) if role in DEPARTMENT_LEADS else Q(pk__in=[])
    if not heads_only:
        scope |= Q(pk__in=memberships.values('case_id'))
    return Case.objects.filter(scope, kind='project')


def assistant_cases(actor, persona):
    """The projects a staff member may ask a department assistant about: their department role's projects and, for the
    project management assistant, the projects whose current role assignment names them PM (`pm_projects`)."""
    if persona == 'ops':
        from apps.agents.chat_ops import admin_cases
        return admin_cases(actor)
    cases = department_cases(actor, PERSONA_ROLES[persona])
    if persona == 'tola':
        from .pm_projects import managed_cases

        cases = cases | Case.objects.filter(pk__in=managed_cases(actor), kind='project')
    return cases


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


# 3 Dec 2026: an HR staff member the payroll access rule names also prepares the run there (the run step, its agent step,
# combine, match and aggregate) and may review it. The CEO keeps the reads and the start only. Publication stays with the
# configured publisher; every review keeps the configured review authority and refuses the preparer.
PAYROLL_HR = PAYROLL_READ | frozenset({'factory.execute', 'agent.payroll', 'payroll.combine', 'payroll.match',
                                       'payroll.aggregate', 'payroll.review'})


def payroll_preparer_cases(actor, actions):
    """Projects whose current payroll access rule names this HR staff member (not the CEO) in `reader_ids`."""
    if not actions or not set(actions) <= PAYROLL_HR:
        return Case.objects.none()
    named = getattr(actor, '_payroll_hr_cases', None)
    if named is None:
        from apps.policy.payroll_validators import ACCESS

        named = actor._payroll_hr_cases = _named_reader_cases(actor, ('hr',), ACCESS)
    return Case.objects.filter(pk__in=named)


def _named_payroll_cases(actor):
    from apps.policy.payroll_validators import ACCESS

    # D-217: the CEO starts payroll like HR, only where the payroll access rule names her as a reader.
    return _named_reader_cases(actor, ('hr', 'ceo'), ACCESS)


def _named_reader_cases(actor, roles, component):
    """Projects in the person's organisation whose current `component` rule lists them in `reader_ids`."""
    # A page read holds the same person as several objects, so the answer on the object alone is asked again.
    return list(observed_value(('named-readers', actor.pk, roles, component),
                               lambda: _find_named_reader_cases(actor, roles, component)))


def _find_named_reader_cases(actor, roles, component):
    memberships = StaffMembership.objects.filter(user=actor, user__is_active=True, active=True, role__in=roles,
                                                 case__kind='project')
    if not memberships.exists():
        return []
    from django.core.exceptions import ValidationError

    from apps.policy.services import PolicyHold, active_component, reference_values

    named = []
    # Only projects that hold the rule at all are looked at, so this stays a handful of reads.
    candidates = Case.objects.filter(organisation_scope(memberships), kind='project', configuration__component=component)
    for case in candidates.distinct():
        try:
            rules = reference_values(active_component(component, case))[0]
        except (PolicyHold, PermissionDenied, ValidationError, IndexError):
            continue
        if actor.pk in rules.get('reader_ids', []):
            named.append(case.pk)
    return named


# D-217: what a BU event-source rule (F44) gives a Finance Lead, a Finance member or the CEO it names as a reader, on that
# project only: the reads, starting the BU totals line and its preparation steps (investigation and the calculation run).
# Reviews, publication and recipient receipts keep their own authority; the independent reviewer is still required.
BU_READ = frozenset({'case.read', 'factory.read', 'bu.read', 'bu.private.read', 'factory.start', 'factory.execute',
                     'evidence.add', 'agent.bu'})


def bu_reader_cases(actor, actions):
    """Projects whose current BU event-source rule names this Finance or CEO staff member in `reader_ids`.

    Policy-driven only, as for payroll: a role carries no private BU source access of its own.
    """
    if not actions or not set(actions) <= BU_READ:
        return Case.objects.none()
    named = getattr(actor, '_bu_reader_cases', None)
    if named is None:
        from apps.policy.bu_validators import SOURCE

        named = actor._bu_reader_cases = _named_reader_cases(actor, ('finance-lead', 'ceo'), SOURCE)
    return Case.objects.filter(pk__in=named)


def ceo_memberships(actor):
    return StaffMembership.objects.filter(user=actor, user__is_active=True, active=True, role='ceo', mode='standalone',
                                          case__kind='project')


def ceo_cases(actor):
    return Case.objects.filter(organisation_scope(ceo_memberships(actor)), kind='project')


def cto_memberships(actor):
    return StaffMembership.objects.filter(user=actor, user__is_active=True, active=True, role='cto', mode='standalone',
                                          case__kind='project')


def cto_cases(actor):
    return Case.objects.filter(organisation_scope(cto_memberships(actor)), kind='project')


def role_cases(actor, actions):
    from .finance_projects import FINANCE_PROJECT_ACTIONS

    eligible = authorized_leads(actor, actions)
    # The lead's own workspace supports the role directly. On a separate
    # project, who is named Finance and the active project grant must agree.
    # services.require and counted_grants check that pair for this line.
    across = eligible.filter(role__in=DEPARTMENT_LEADS)
    if FINANCE_PROJECT_ACTIONS.intersection(actions):
        across = across.exclude(role='finance-lead')
    query = Q(pk__in=eligible.values('case_id')) | (
        Q(kind='project') & organisation_scope(across))
    if actions and set(actions) <= CEO_ACTIONS:
        query |= Q(pk__in=ceo_cases(actor).values('pk'))
    if actions and set(actions) <= CTO_ACTIONS:
        query |= Q(pk__in=cto_cases(actor).values('pk'))
    if actions and set(actions) <= PAYROLL_READ:
        query |= Q(pk__in=payroll_reader_cases(actor, actions).values('pk'))
    elif actions and set(actions) <= PAYROLL_HR:
        query |= Q(pk__in=payroll_preparer_cases(actor, actions).values('pk'))
    if actions and set(actions) <= BU_READ:
        query |= Q(pk__in=bu_reader_cases(actor, actions).values('pk'))
    for role, allowed in DEPARTMENT_READS.items():
        if actions and set(actions) <= allowed:
            query |= Q(pk__in=department_cases(actor, role).values('pk'))
    return Case.objects.filter(query).distinct()


def project_cases(actor):
    from .services import visible_cases

    return (visible_cases(actor) | role_cases(actor, ['case.read']) | management_cases(actor)).filter(kind='project')


def readable_cases(actor):
    """The cases a screen may look a record up in: stored grants that still count, and the projects a staff role opens
    (`project_cases`). Each read and action still checks its own authority (`require`)."""
    from .services import visible_cases

    return visible_cases(actor) | project_cases(actor)


def project_actions(actor, case):
    from .finance_projects import FINANCE_PROJECT_ACTIONS
    from .services import counted_grants

    actions = {action for _, action in counted_grants(actor, [case.pk])}
    for role, allowed in DEPARTMENT_READS.items():
        if department_cases(actor, role).filter(pk=case.pk).exists():
            actions.update(allowed)
    lead_scope = Q(case=case) | Q(role__in=DEPARTMENT_LEADS, case__tenant=case.tenant,
                                 case__synthetic=case.synthetic, case__kind=case.kind)
    for role, home in leads(actor).filter(lead_scope).values_list('role', 'case_id').distinct():
        allowed = LEAD_ACTIONS[role]
        if role == 'finance-lead' and home != case.pk:
            allowed = allowed - FINANCE_PROJECT_ACTIONS
        actions.update(allowed)
    if ceo_memberships(actor).filter(case__tenant=case.tenant, case__synthetic=case.synthetic).exists():
        actions.update(CEO_ACTIONS)
    if cto_memberships(actor).filter(case__tenant=case.tenant, case__synthetic=case.synthetic).exists():
        actions.update(CTO_ACTIONS)
    if leads(actor).filter(case=case, role='pmo-lead').exists():
        actions.add('team.actions.read')
    return actions


def eligible_people(case, action, only=None):
    """Inverse permission query for the listed selectors, before ordering and pagination.

    Read each named-reader policy once for this project. A PM nomination still
    needs both the role membership and the stored project grant.
    """
    from django.contrib.auth import get_user_model
    from django.core.exceptions import ValidationError
    from apps.policy import bu_validators, payroll_validators, role_assignments
    from apps.policy.services import reference_values, resolve
    from .models import Grant
    from .pm_projects import within

    if action not in {'case.read', 'meeting.participate', 'action.own', 'issue.own', 'finance.short_payment.decide',
                      'finance.reminder.send', 'finance.reminder.confirm', 'document.receive:group'}:
        raise ValueError('Unsupported people selector')
    users = get_user_model().objects.filter(is_active=True)
    if only is not None:
        users = users.filter(pk__in=only)
    stored = Grant.objects.filter(case=case, action=action, active=True, user_id=OuterRef('pk'))
    if case.kind != 'project':
        return users.filter(Exists(stored))

    history = StaffMembership.objects.filter(user_id=OuterRef('pk'))
    current = history.filter(active=True, case__kind='project', case__tenant=case.tenant,
                             case__synthetic=case.synthetic)
    local = current.filter(case_id=case.pk)
    legacy = ~Q(Exists(history)) | Q(Exists(local.filter(role__in=('admin', 'cto', 'ceo'))))
    lead_roles = [role for role, actions in LEAD_ACTIONS.items() if action in actions]
    departments = [role for role, actions in DEPARTMENT_READS.items() if action in actions]
    across = set(DEPARTMENT_LEADS).intersection(lead_roles + departments)
    standalone = [name for name, allowed in (('ceo', CEO_ACTIONS), ('cto', CTO_ACTIONS)) if action in allowed]
    roles = (Q(role__in=across, mode='lead') | Q(role__in=standalone, mode='standalone')
             | Q(case=case, role__in=lead_roles, mode='lead') | Q(case=case, role__in=departments))

    def records(component):
        try:
            result = resolve(component, case)
            return reference_values(result.configuration) if result.status == 'ACTIVE' else []
        except (ValidationError, PermissionDenied):
            return []

    for component, readers in ((payroll_validators.ACCESS, ('hr', 'ceo')),
                               (bu_validators.SOURCE, ('finance-lead', 'ceo'))):
        values = records(component) if action == 'case.read' else []
        if values:
            roles |= Q(role__in=readers, user_id__in=values[0].get('reader_ids', []))
    assignments = records(role_assignments.COMPONENT) if within([action]) else []
    nominees = {role_assignments.principal_id(row['user_id']) for row in assignments if row['role'] == 'PM'}
    managers = [pk for pk in nominees if role_assignments.eligibility(case, assignments, pk)['eligible_role_bundle']]
    managed = current.filter(role='pmo-lead', mode='member', user_id__in=managers)
    return users.filter(Q(Exists(current.filter(roles))) | (Q(Exists(stored)) & (legacy | Q(Exists(managed)))))
