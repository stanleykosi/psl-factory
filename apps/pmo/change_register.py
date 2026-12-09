"""One row per change for the project's Changes tab: what it does, who asked, and which station it is at (8 Dec 2026)."""
from django.core.exceptions import PermissionDenied, ValidationError

from . import changes
from .models import ChangeAuthorization, ChangeClosure, ChangeDocumentBinding

KINDS = {'add': 'Add a module', 'change': 'Change a module'}
# The station names are the ones the factory work shows (workflows.line_stations).
IMPACT, DECIDE, AUTHORISE, NOTICE, EXECUTION, GO_LIVE, CLOSE, VERIFY = (
    'Assess impact', 'Decide', 'Authorise', 'Change notice', 'Execution evidence', 'Go-live note', 'Close with signatures', 'Verify closure')


def station(version, work):
    """The change's current station, from the records alone (no agent or document read)."""
    if work is not None and work.status == 'verified':
        return 'Closed and verified'
    if work is not None and work.status == 'cancelled':
        return 'Stopped'
    auth = ChangeAuthorization.objects.filter(version=version).order_by('-pk').first()
    if auth is None:
        if version.assessments.values('contributor').distinct().count() < len(changes.CONTRIBUTORS):
            return IMPACT
        try:
            rows = changes.normal_decision_status(version)
        except (PermissionDenied, ValidationError):
            return DECIDE
        return AUTHORISE if rows and all(row['status'] == 'Approved' for row in rows) else DECIDE
    if ChangeClosure.objects.filter(authorization=auth).exists():
        return VERIFY
    purposes = set(ChangeDocumentBinding.objects.filter(authorization=auth).values_list('purpose', flat=True))
    if 'go_live' in purposes:
        return CLOSE
    if len(set(auth.execution.values_list('kind', flat=True))) >= 4:
        return GO_LIVE
    return EXECUTION if 'notice' in purposes else NOTICE


ROLE_WORDS = {'pmo-lead': 'PMO Lead', 'finance-lead': 'Finance Lead', 'cto': 'CTO', 'ceo': 'CEO', 'hr': 'HR', 'admin': 'Admin'}


def logged_by(version):
    """"Logged by Kosisochukwu Alimba · PMO Lead": who logged the change and the role they hold (9 Dec 2026)."""
    from apps.identity.models import StaffMembership
    actor = version.actor
    name = actor.get_full_name() or actor.username
    case = version.change.case
    from . import change_deciders
    # The role is the one held on this project: the project's PM is shown as PM even when the same person is also a PMO Lead.
    if change_deciders.is_project_pm(actor, case):
        role = 'PM'
    else:
        held = StaffMembership.objects.filter(user=actor, active=True).order_by('pk').first()
        role = ROLE_WORDS.get(held.role) if held else None
    return f'Logged by {name} · {role}' if role else f'Logged by {name}'
