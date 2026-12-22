"""The projects a PMO member manages (2 Dec 2026): their own project grants keep counting there, for PMO work only.

A staff membership switches off a person's stored per-project grants (`role_managed`). A PMO member works on their
assignments, and a project manager's assignments are the projects whose current role assignment (D05) names them PM.
On those projects, and only for the PMO and delivery actions below, the grants the project already gave them keep
counting, as the database guards already count them. The role assignment never grants an action by itself, finance,
HR, payroll and BU actions stay closed, and every decision keeps its own policy and independence checks.
"""
from apps.core.models import Case

from .team_models import StaffMembership

PM_ROLE = 'PM'
PM_PROJECT_ACTIONS = frozenset({
    'case.read', 'evidence.add', 'factory.read', 'factory.start', 'factory.execute', 'factory.information',
    'factory.manage', 'policy.read', 'workflow.read', 'project.view',
    # Pre-sale: the bid, costing, commercial response, engagement and planning on their own project.
    'rfp.read', 'rfp.prepare', 'rfp.review', 'rfp.submit', 'rfp.outcome', 'rfp.dispose', 'rfp.contribute:Engineering',
    'rfp.contribute:QA', 'rfp.contribute:Security', 'rfp.contribute:Product', 'rfp.estimate.read', 'rfp.estimate.prepare',
    'rfp.estimate.send', 'commercial.read', 'commercial.prepare', 'commercial.decide', 'commercial.submit',
    'commercial.response', 'commercial.proof.read', 'costing.read', 'costing.source.read', 'costing.calculate',
    'costing.bind', 'engagement.read', 'engagement.capture', 'engagement.assign', 'engagement.register',
    'planning.read', 'planning.prepare', 'planning.coordinate', 'planning.route', 'planning.participate',
    'planning.compare', 'delivery.planning_decide', 'baseline.prepare', 'baseline.sign', 'decision.record',
    'approval.read', 'approval.request', 'approval.route',
    # PMO: issues, minutes, escalation, weekly client report, change and emergency.
    'issue.read', 'issue.manage', 'issue.own', 'issue.work', 'issue.escalate', 'issue.escalation_decide', 'issue.close_log', 'issue.reopen',
    'issue.reference.observe', 'issue.reference.risk.read', 'issue.reference.incident.read',
    'issue.reference.change.read', 'issue.message.read', 'issue.message.prepare', 'issue.message.review',
    'issue.message.release', 'issue.message.recover', 'action.own', 'action.work', 'action.manage', 'meeting.read', 'meeting.record',
    'meeting.participate', 'minutes.draft', 'report.read', 'report.draft', 'document.read', 'document.draft',
    'document.request_review', 'document.publish', 'document.operate', 'document.receive:client',
    'document.receive:internal', 'change.read', 'change.manage',
    'change.preapprove', 'change.assess:Engineering', 'change.assess:QA', 'change.assess:Infra',
    'change.assess:Security', 'change.decide', 'change.authorize', 'change.progress:Engineering', 'change.progress:QA',
    'emergency.read', 'emergency.manage', 'emergency.decide', 'emergency.authorize', 'emergency.record_outcome',
    'emergency.review', 'emergency.followup', 'emergency.retrospective_decide',
    # Delivery: release, client testing, hypercare, go-live, handover, archive and closure preparation.
    'delivery.read', 'delivery.manage', 'delivery.source', 'delivery.verify', 'delivery.release_request',
    'delivery.release_record', 'delivery.support_receive', 'delivery.record_support_reply', 'delivery.archive_files',
    'delivery.progress.read', 'delivery.progress.observe', 'pmo.candidate', 'pmo.gate_record', 'pmo.gate_verify',
    'pmo.gate_packet', 'client_uat.record', 'client_uat.inspect', 'client_uat.review', 'client_uat.export',
    'client_uat.proof.read',
    # Starting the invoice from a completed milestone reads its Finance source; Finance still prepares and decides.
    'finance.read',
    # 12 Dec 2026 (design engineer): the project's PM marks a milestone complete, with proof. Finance still prepares and
    # decides the invoice; production had no one who could complete a milestone (finding 66).
    'milestone.complete',
    # The agent steps of these lines (1 Dec 2026: agent and preparation steps on their own projects).
    'agent.extract', 'agent.rfp', 'agent.commercial', 'agent.costing', 'agent.engagement', 'agent.planning',
    'agent.issues', 'agent.meetings', 'agent.changes', 'agent.emergencies', 'agent.delivery', 'agent.gates',
    'agent.document',
})


# Reading a planning approval's named source (`approval.source.read:<source>`).
PM_PROJECT_PREFIXES = ('approval.source.read:',)


def within(actions):
    return all(action in PM_PROJECT_ACTIONS or action.startswith(PM_PROJECT_PREFIXES) for action in actions)


def managed_cases(actor, case_id=None):
    """Only one read-only observation may reuse a project access decision."""
    return role_named(actor, 'pmo-lead', 'member', PM_ROLE, case_id)


def role_named(actor, staff_role, mode, role, case_id):
    from apps.core.read_observation import is_observing, observed_value
    from apps.policy.role_assignments import assigned_projects
    from .factory_access import organisation_scope

    if not getattr(actor, 'pk', None):
        return []

    # List and detail checks share the batch for this observation only.
    if is_observing():
        case_id = None

    def read():
        memberships = StaffMembership.objects.filter(user=actor, user__is_active=True, active=True,
                                                     role=staff_role, mode=mode, case__kind='project')
        if not memberships.exists():
            return []
        projects = Case.objects.filter(organisation_scope(memberships), kind='project')
        if case_id is not None:
            projects = projects.filter(pk=case_id)
        return assigned_projects(actor, projects, role)

    return observed_value(('assigned-projects', actor.pk, role, case_id), read)


def store_missing_grants(case, actor):
    """A project's current PM holds the PM project grants on it (9 Dec 2026, company-wide rule).

    The role assignment names the PM; the stored grants the checks read follow from it. A project whose PM was named before
    a grant joined `PM_PROJECT_ACTIONS` (for example `action.manage`, which confirming minutes needs) gets it on the PM's
    next start of PMO work there. Nothing is stored for a person who is not the project's PM.
    """
    from .models import Grant

    if case.pk not in managed_cases(actor, case.pk):
        return []
    # The organisation's staff workspace can itself carry a PM designation.
    # Its exact assignments (including revoked membership history) must never
    # be converted into general grants, even during a project grant backfill.
    if StaffMembership.objects.filter(case=case, user=actor).exists():
        return []
    held = dict(Grant.objects.filter(case=case, user=actor, action__in=PM_PROJECT_ACTIONS).values_list('action', 'active'))
    missing = sorted(PM_PROJECT_ACTIONS - set(held))
    revive = sorted(action for action, on in held.items() if not on)
    if missing:
        Grant.objects.bulk_create([Grant(case=case, user=actor, action=action) for action in missing])
    if revive:
        Grant.objects.filter(case=case, user=actor, action__in=revive).update(active=True)
    if missing or revive:
        from apps.core.services import event
        event(actor, case, 'identity.pm_access_completed', actions=[*missing, *revive],
              reason='The project’s current role assignment names this person as project manager.')
    return [*missing, *revive]
