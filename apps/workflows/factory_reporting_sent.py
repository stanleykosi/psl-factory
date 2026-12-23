"""Where the factory's own sending is not set up, the PM records that the reviewed weekly report was sent (9 Dec 2026, D-233 pattern).

Design engineer decision, PSL to confirm. Mirrors the SOW (apps/pmo/sow_sent) and the minutes (factory_minutes.record_sent): the
record is tied to the exact approved report version the work holds; a rework needs its own. The client's answer is separate and
optional. Where sending is set up the factory publishes and verifies receipts exactly as before.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Audit
from apps.core.services import bump, event, lock_case
from apps.identity.services import require
from apps.pmo import sow_sent
from apps.pmo.models import WeeklySentRecord
from apps.documents.models import PublicationJob

from . import factory_reporting as reporting
from .models import FactoryWork as Work

DEFINITION = reporting.DEFINITION
ANSWER = 'factory.weekly_client_answer'


def by_record(case):
    """True when the factory's own sending is not set up for the project: the PM records that the report was sent."""
    return not sow_sent.sending_set_up(case)


def uses_record(work):
    """A recorded send fixes the delivery mode for this version, even after setup changes."""
    if sent_record(work):
        return True
    from apps.documents.models import Publication
    return by_record(work.case) and not Publication.objects.filter(
        factory_work=work, version=reporting.document(work), factory_source_id=work.source_head_id).exists()


def sent_record(work, version=None):
    version = version or reporting.document(work)
    return WeeklySentRecord.objects.filter(version=version, source_head=work.source_head, case=work.case).select_related('actor').first() if version else None


def client_answers(work, version=None):
    version = version or reporting.document(work)
    if not version:
        return []
    rows = Audit.objects.filter(case=work.case, action=ANSWER, data__work=work.pk, data__version=version.pk).select_related('actor').order_by('pk')
    return [{'id': a.pk, 'text': a.data['text'], 'answered_on': a.data['answered_on'], 'by': a.actor.get_full_name() or a.actor.username,
             'recorded_at': a.created_at} for a in rows]


def why_not_record(actor, work, version=None):
    """Why this reader cannot record the send now, in plain words, or None."""
    from apps.documents.controlled import validate_review
    if work.cancel_requested or work.status in ('cancelled', 'followup_needed'):
        return 'This work is stopped.'
    try:
        version = version or reporting.bound_document(work, actor)[1]
        validate_review(work.case, version)
    except (ValidationError, PermissionDenied):
        return 'The report must be reviewed and approved before it is sent.'
    if sent_record(work, version):
        return 'The send of this report is already recorded.'
    if not uses_record(work):
        return 'The factory sends this report to the client.'
    try:
        require(actor, work.case, 'document.publish')
    except PermissionDenied:
        return 'Only the project’s PM records that the report was sent.'
    return None


def _human_work(actor, work_id, expected, case_expected):
    from .factory import access
    w = Work.objects.select_for_update(of=('self',)).select_related('case', 'source_head', 'actor').get(pk=work_id, definition=DEFINITION)
    access(actor, w.case, 'factory.read', DEFINITION)
    w.case = lock_case(actor, w.case_id, 'report.read', case_expected)
    if type(expected) is not int or w.revision != expected or w.cancel_requested or w.status in ('cancelled', 'followup_needed'):
        raise ValidationError('STALE_VERSION: refresh the weekly report work')
    return w


@transaction.atomic
def record_sent(actor, work_id, expected, case_expected, sent_to, how, where, sent_on, operation_key):
    from .factory_progress import wake_waiting
    w = _human_work(actor, work_id, expected, case_expected)
    version = reporting.bound_document(w, actor)[1]
    reason = why_not_record(actor, w, version)
    if reason:
        raise ValidationError(reason)
    sent_to = sow_sent.clean(sent_to, 'Who it was sent to', 160)
    where = sow_sent.clean(where, 'Where it was sent', 300, required=False)
    if how not in dict(WeeklySentRecord.HOW):
        raise ValidationError('Choose how the report was sent.')
    if sent_on > timezone.localdate():
        raise ValidationError('The date sent cannot be in the future.')
    row = WeeklySentRecord.objects.create(case=w.case, version=version, source_head=w.source_head, sent_to=sent_to, how=how, where=where,
                                          sent_on=sent_on, operation_key=operation_key, actor=actor)
    event(actor, w.case, 'factory.weekly_sent_recorded', work=w.pk, record=row.pk, version=version.pk, how=how)
    bump(w.case)
    w.status = 'ready'
    w.finding = ''
    w.observation_hash = ''
    w.revision += 1
    w.save()
    wake_waiting(w.pk)
    return row


@transaction.atomic
def record_client_answer(actor, work_id, expected, case_expected, text_value, answered_on):
    w = _human_work(actor, work_id, expected, case_expected)
    require(actor, w.case, 'document.publish')
    version = reporting.document(w)
    if not (version and (sent_record(w, version) or PublicationJob.objects.filter(publication__factory_work=w, publication__version=version, status='confirmed').exists())):
        raise ValidationError('Record that the report was sent first.')
    if not isinstance(text_value, str) or not text_value.strip() or len(text_value) > 2000:
        raise ValidationError('Write the client’s answer (up to 2000 characters).')
    if answered_on > timezone.localdate():
        raise ValidationError('The date of the answer cannot be in the future.')
    answer = event(actor, w.case, ANSWER, work=w.pk, version=version.pk, text=text_value.strip(), answered_on=answered_on.isoformat())
    bump(w.case)
    w.revision += 1
    w.save(update_fields=['revision', 'updated_at'])
    return answer
