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
