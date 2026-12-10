"""Every issue the platform holds gets its Issues-line follow-up: started once, held with a plain reason, or not needed."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.models import Case
from apps.core.services import event
from apps.workflows import factory_issues, factory_progress
from .issue_models import Issue, IssueFollowUp

WORDS = {'investigating': 'Investigating', 'waiting_owner': 'Waiting for an owner to be assigned', 'not_followed': 'Not followed up',
         'held': 'Not started'}
# Engineering default, PSL to confirm: an issue already Resolved or Closed in the workbook is recorded but not chased.
DONE = ('Resolved', 'Closed')


def reason_of(error):
    return '; '.join(getattr(error, 'messages', None) or [str(error)])[:300]


def key_for(issue):
    return f'issue-follow-up:{issue.pk}'


def start(actor, case, issue, *, owner_known=True):
    """Start the follow-up on a recorded issue. Never raises for a refusal: the issue stays recorded and the reason is kept.
    Idempotent on the issue (one workbook ID is one issue, one issue is one follow-up)."""
    existing = IssueFollowUp.objects.filter(issue=issue).select_related('work').first()
    if existing and existing.work_id:
        return existing
    if issue.current.status in DONE:
        return _keep(issue, 'not_followed', f'{issue.current.status} when it was recorded, so there is nothing to chase.')
    if not owner_known:
        return _keep(issue, 'waiting_owner', 'The workbook names someone who is not a PSL user. The project’s PM assigns an owner first.')
    try:
        with transaction.atomic():
            case = Case.objects.get(pk=case.pk)
            work = factory_issues.start(actor, case.pk, key_for(issue), issue.pk, case.revision)
            try:
                factory_progress.set_progress(actor, work.pk, work.revision, True, initial=True)
            except (PermissionDenied, ValidationError) as exc:
                event(actor, case, 'issue.follow_up_progress_held', work=work.pk, reason=reason_of(exc))
    except (PermissionDenied, ValidationError) as exc:
        return _keep(issue, 'held', reason_of(exc) or 'You may record issues here but not start their follow-up.')
    row = _keep(issue, 'investigating', '', work=work)
    event(actor, case, 'issue.follow_up_started', issue=issue.pk, work=work.pk)
    return row


def start_when_owner_named(actor, case, issue):
    """The PM named an owner for an issue whose follow-up was waiting for one: start it now."""
    row = IssueFollowUp.objects.filter(issue=issue, state='waiting_owner').first()
    if row:
        start(actor, case, Issue.objects.select_related('current').get(pk=issue.pk))


def _keep(issue, state, reason, work=None):
    row, _ = IssueFollowUp.objects.update_or_create(issue=issue, defaults={'state': state, 'reason': reason, **({'work': work} if work else {})})
    return row


def label_of(state, reason, removed=False):
    """The follow-up in plain words, for one issue's row."""
    if state is None:
        return 'No follow-up yet'
    label = WORDS[state]
    if state == 'not_followed' and reason:
        label = f'Not followed up: {reason[0].lower()}{reason[1:]}'.rstrip('.')
    if state == 'held' and reason:
        label = f'Not started: {reason}'
    return f'{label} · removed from the workbook' if removed else label


def summary(issue):
    try:
        row = issue.follow_up
    except IssueFollowUp.DoesNotExist:
        return {'state': 'none', 'label': label_of(None, ''), 'work_id': None, 'removed_from_workbook': False, 'from_workbook': False}
    return {'state': row.state, 'label': label_of(row.state, row.reason, row.removed_from_workbook), 'work_id': row.work_id,
            'removed_from_workbook': row.removed_from_workbook, 'from_workbook': row.from_workbook}
