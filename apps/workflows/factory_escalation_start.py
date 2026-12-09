"""Raise an escalation from one of the project's issues in one step (9 Dec 2026, design engineer decision, PSL to confirm).

The person picks the issue and where it goes (inside PSL, or to the client). Everything else the project already knows: the issue's own
record is the proof, the classification follows from where it goes, the template is the project's, and the work's reference is the
project's. Tola suggests the reason from the issue's record; the person confirms or changes it. Recording the request and starting the
line are one action. The client decision and the review still belong to people.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.services import lock_case
from apps.identity.services import can, require
from apps.pmo import escalation_template, escalations as native
from apps.pmo.issue_access import public_current_issues
from apps.pmo.models import EscalationProfile, EscalationRequest

from . import factory_escalation as escalation
from .models import FactoryWork as Work

DESTINATIONS = {'internal': 'PMO', 'client': 'Client'}
OPEN = ('Open', 'In Progress')
ENDED = ('cancelled', 'verified', 'followup_needed')


def _days_open(row):
    opened = row.date_opened or row.issue.states.order_by('number').first().created_at.date()
    return max((timezone.localdate() - opened).days, 0)


def active_work(case, issue_id, target=None):
    """The escalation of this issue that is still running (optionally to one destination), or None."""
    rows = Work.objects.filter(case=case, definition=escalation.DEFINITION, request__issue=issue_id).exclude(status__in=ENDED).order_by('-pk')
    for work in rows:
        if target is not None and work.request.get('target') != target:
            continue
        try:
            if escalation.report(work).get('stage') in ('not_escalated', 'returned'):
                continue
        except (ValidationError, PermissionDenied):
            pass
        return work
    return None


def options(actor, case):
    """The project's open issues an escalation can start from, each with why it cannot when it cannot."""
    require(actor, case, 'issue.read')
    rows = []
    for issue in public_current_issues(case).select_related('current__owner').order_by('-pk')[:100]:
        row = issue.current
        busy = active_work(case, issue.pk)
        reason = None
        if row.status not in OPEN:
            reason = 'This issue is already closed.'
        elif busy is not None:
            reason = 'This issue is already being escalated.'
        rows.append({'id': issue.pk, 'reference': issue.reference, 'title': row.title, 'severity': row.severity, 'status': row.status,
                     'owner': row.owner.get_full_name() or row.owner.username, 'days_open': _days_open(row),
                     'can_escalate': reason is None, 'reason': reason, 'work_id': busy.pk if busy else None})
    return rows


def suggestion(actor, case, issue_id, destination):
    """Tola's suggested reason, written from the issue's own record, and the records it read. Never the decision."""
    from apps.core.factory_api.issues import milestone_block
    require(actor, case, 'issue.read')
    issue = public_current_issues(case).select_related('current__owner').filter(pk=issue_id).first()
    if issue is None or destination not in DESTINATIONS:
        raise ValidationError('Choose one of the project’s issues and where it goes.')
    row = issue.current
    days = _days_open(row)
    owner = row.owner.get_full_name() or row.owner.username
    block = milestone_block(case, issue)
    why = [f'The issue {issue.reference}: its status, severity, owner and next step.']
    since = 'was opened today' if days == 0 else f'has been open for {days} day{"" if days == 1 else "s"}'
    text = (f'{issue.reference} “{row.title}” is {row.status.lower()}'
            + (f' with {row.severity.lower()} severity' if row.severity else '')
            + f' and {since}. {owner} owns it.')
    if block:
        text += f' It is holding up the milestone “{block["name"]}”.'
        why.append(f'The milestone it is linked to: {block["name"]}.')
    if row.next_action:
        text += f' The next step recorded on the issue is: {row.next_action}'
        text = text if text.endswith('.') else text + '.'
    text += (' We are raising it with the client so they can act on it.' if destination == 'client'
             else ' We are raising it inside PSL so the PMO Lead can help clear it.')
    return {'reason': text[:2000], 'why': why, 'written_by': 'Tola, from the issue’s record (no outside model used)'}


def _plain(exc):
    return ' '.join(getattr(exc, 'messages', None) or [str(exc)])


@transaction.atomic
def raise_escalation(actor, case_id, key, issue_id, destination, reason, expected):
    """Record the request on the issue and start the line. Returns the factory work."""
    from apps.identity import pm_projects
    from apps.pmo.project_reference import project_reference

    if destination not in DESTINATIONS:
        raise ValidationError('Choose whether this goes inside PSL or to the client.')
    reason = (reason or '').strip()
    if not reason:
        raise ValidationError('Say why this is being escalated. Tola’s suggestion is a start.')
    if len(reason) > 2000:
        raise ValidationError('The reason can be at most 2000 characters.')
    case = lock_case(actor, case_id, 'issue.escalate', expected)
    pm_projects.store_missing_grants(case, actor)
    for action in ('issue.read', 'issue.escalate', 'factory.start', 'evidence.add'):
        require(actor, case, action)
    issue = public_current_issues(case).select_related('current').filter(pk=issue_id).first()
    if issue is None:
        raise ValidationError('Choose one of the project’s issues.')
    state = issue.current
    if state.status not in OPEN:
        raise ValidationError(f'{issue.reference} is already closed, so there is nothing to escalate.')
    target = DESTINATIONS[destination]
    busy = active_work(case, issue.pk, target)
    if busy is not None:
        raise ValidationError(f'{issue.reference} is already being escalated {"to the client" if target == "Client" else "inside PSL"}. Open that escalation instead.')
    classification = 'client_dependent' if target == 'Client' else 'internal'
    latest = EscalationProfile.objects.filter(state__issue=issue).order_by('-pk').first()
    reusable = (latest is not None and latest.state_id == state.pk and latest.classification == classification
                and not EscalationRequest.objects.filter(profile=latest, direction='escalate', target=target, evidence_id=state.evidence_id).exists())
    if reusable:
        profile = latest
    else:
        profile = native.capture_profile(actor, case.pk, issue.pk, state.pk, classification, None, None, state.evidence_id, reason, case.revision)
        case.refresh_from_db(fields=['revision'])
    from apps.policy import return_rule
    return_rule.ensure(case)   # the PMO Lead may send the note back for rework (company-wide rule)
    case.refresh_from_db(fields=['revision'])
    request = native.request_escalation(actor, case.pk, profile.pk, 'escalate', target, state.evidence_id, reason, case.revision)
    case.refresh_from_db(fields=['revision'])
    try:
        template = escalation_template.ensure(case)
    except ValidationError as exc:
        raise ValidationError(_plain(exc)) from exc
    case.refresh_from_db(fields=['revision'])
    return escalation.start(actor, case.pk, key, request.pk, template.pk, project_reference(case), case.revision)
