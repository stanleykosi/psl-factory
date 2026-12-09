"""Where the factory's own sending is not set up, the PM records that the escalation note was sent (9 Dec 2026, D-233 pattern).

Design engineer decision, PSL to confirm. Mirrors the SOW (apps/pmo/sow_sent), the minutes and the weekly report: the record is tied to
the exact communication version the work holds; a reworked version needs its own. The answer to the escalation is separate and
optional. Where sending is set up the factory publishes and verifies receipts exactly as before.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Audit
from apps.core.services import bump, event, lock_case
from apps.documents.controlled import current_version, validate_review
from apps.documents.models import Publication, PublicationJob
from apps.identity.services import require
from apps.pmo import sow_sent
from apps.pmo.models import EscalationSentRecord

from . import factory_escalation as escalation
from .models import FactoryWork as Work

DEFINITION = escalation.DEFINITION
ANSWER = 'factory.escalation_answer'


def by_record(case):
    """True when the factory's own sending is not set up for the project: the PM records that the note was sent."""
    return not sow_sent.sending_set_up(case)


def uses_record(work):
    """True when this work finishes on the PM's record of the send: sending is not set up and the factory has published nothing."""
    return by_record(work.case) and not Publication.objects.filter(factory_work=work).exists()


def sent_record(work, version=None):
    version = version or escalation.document(work)
    return (EscalationSentRecord.objects.filter(version=version, source_head=work.source_head, case=work.case).select_related('actor').first()
            if version else None)


def client_answers(work, version=None):
    version = version or escalation.document(work)
    if not version:
        return []
    rows = Audit.objects.filter(case=work.case, action=ANSWER, data__work=work.pk, data__version=version.pk).select_related('actor').order_by('pk')
    return [{'id': a.pk, 'text': a.data['text'], 'answered_on': a.data['answered_on'], 'by': a.actor.get_full_name() or a.actor.username,
             'recorded_at': a.created_at} for a in rows]


def recorded(work, actor=None):
    """The exact reviewed communication and the PM's record of its send, or a refusal in plain words."""
    r, decision, version = escalation.exact_document(work, actor)
    review = validate_review(work.case, version)
    row = sent_record(work, version)
    if row is None:
        raise ValidationError('Waiting for the project’s PM to record that the note was sent.')
    return r, decision, version, review, row


def why_not_record(actor, work, version=None):
    """Why this reader cannot record the send now, in plain words, or None."""
    if work.cancel_requested or work.status in ('cancelled', 'followup_needed', 'verified'):
        return 'This work is stopped or finished.'
    if not by_record(work.case):
        return 'The factory sends this note.'
    try:
        version = version or escalation.exact_document(work, actor)[2]
        current_version(work.case, version.pk)
        validate_review(work.case, version)
    except (ValidationError, PermissionDenied):
        return 'The note must be reviewed and approved before it is sent.' if (version and escalation.requires_review(version)) else 'The note is not ready to send yet.'
    if sent_record(work, version):
        return 'The send of this note is already recorded.'
    try:
        require(actor, work.case, 'document.publish')
    except PermissionDenied:
        return 'Only the project’s PM or a PMO Lead records that the note was sent.'
    return None


def _human_work(actor, work_id, expected, case_expected):
    from .factory import access
    w = Work.objects.select_for_update(of=('self',)).select_related('case', 'source_head', 'actor').get(pk=work_id, definition=DEFINITION)
    access(actor, w.case, 'factory.read', DEFINITION)
    w.case = lock_case(actor, w.case_id, 'issue.read', case_expected)
    if type(expected) is not int or w.revision != expected or w.cancel_requested or w.status in ('cancelled', 'followup_needed'):
        raise ValidationError('STALE_VERSION: refresh the escalation work')
    return w


@transaction.atomic
def record_sent(actor, work_id, expected, case_expected, sent_to, how, where, sent_on, operation_key):
    from .factory_progress import wake_waiting
    w = _human_work(actor, work_id, expected, case_expected)
    version = escalation.exact_document(w, actor)[2]
    reason = why_not_record(actor, w, version)
    if reason:
        raise ValidationError(reason)
    sent_to = sow_sent.clean(sent_to, 'Who it was sent to', 160)
    where = sow_sent.clean(where, 'Where it was sent', 300, required=False)
    if how not in dict(EscalationSentRecord.HOW):
        raise ValidationError('Choose how the note was sent.')
    if sent_on > timezone.localdate():
        raise ValidationError('The date sent cannot be in the future.')
    row = EscalationSentRecord.objects.create(case=w.case, version=version, source_head=w.source_head, sent_to=sent_to, how=how, where=where,
                                              sent_on=sent_on, operation_key=operation_key, actor=actor)
    event(actor, w.case, 'factory.escalation_sent_recorded', work=w.pk, record=row.pk, version=version.pk, how=how)
    bump(w.case)
    w.status = 'ready'
    w.finding = ''
    w.observation_hash = ''
    w.revision += 1
    w.save()
    wake_waiting(w.pk)
    return row


@transaction.atomic
def record_answer(actor, work_id, expected, case_expected, text_value, answered_on):
    w = _human_work(actor, work_id, expected, case_expected)
    require(actor, w.case, 'document.publish')
    version = escalation.document(w)
    if not (version and (sent_record(w, version) or PublicationJob.objects.filter(publication__factory_work=w, publication__version=version, status='confirmed').exists())):
        raise ValidationError('Record that the note was sent first.')
    if not isinstance(text_value, str) or not text_value.strip() or len(text_value) > 2000:
        raise ValidationError('Write the answer (up to 2000 characters).')
    if answered_on > timezone.localdate():
        raise ValidationError('The date of the answer cannot be in the future.')
    answer = event(actor, w.case, ANSWER, work=w.pk, version=version.pk, text=text_value.strip(), answered_on=answered_on.isoformat())
    bump(w.case)
    w.revision += 1
    w.save(update_fields=['revision', 'updated_at'])
    return answer


def sending(actor, work, version):
    """How the note is sent and what is recorded (9 Dec 2026): by the factory, or by the PM's record where sending is not set up."""
    from apps.identity.services import can
    out = {'mode': 'none', 'waiting_for_record': False, 'can_record_sent': False, 'record_reason': None, 'sent': None,
           'can_record_answer': False, 'answers': []}
    if not version or not can(actor, work.case, 'issue.read'):
        return out
    record = sent_record(work, version)
    record_mode = uses_record(work)
    reason = why_not_record(actor, work, version) if record_mode else None
    live = not work.cancel_requested and work.status not in ('cancelled', 'followup_needed', 'verified')
    ready = False
    if record_mode and record is None and live:
        try:
            current_version(work.case, version.pk)
            validate_review(work.case, version)
            ready = True
        except (ValidationError, PermissionDenied):
            ready = False
    out.update(mode='record' if record_mode else 'factory', waiting_for_record=ready, can_record_sent=record_mode and reason is None,
               record_reason=reason if record_mode else None, answers=client_answers(work, version),
               can_record_answer=bool(record or Publication.objects.filter(factory_work=work).exists()) and can(actor, work.case, 'document.publish')
               and work.status != 'cancelled')
    if record:
        out['sent'] = {'to': record.sent_to, 'how': record.get_how_display(), 'where': record.where or None, 'sent_on': record.sent_on.isoformat(),
                       'by': record.actor.get_full_name() or record.actor.username, 'recorded_at': record.created_at}
    return out
