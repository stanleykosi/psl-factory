"""Replace the bid document (6 Dec 2026): the received bid was logged with the wrong file, so the PMO Lead or the bid's PM
records the right one as a new version of the bid. The old file and intake stay in history, never edited. The PM
assignment, the deadline, the team inputs and the customer's stated instructions move to the new version, so the bid does
not reappear in Unassigned and the costing work (keyed on the bid, not on the intake) carries on. Only before the bid
response has been prepared."""
import hashlib
import json
from datetime import timezone as datetime_timezone
from secrets import token_hex

from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from adapters import case_uploads
from apps.agents.models import CaseUpload
from apps.core.models import Audit
from apps.core.services import add_evidence, bump, event, lock_case

from . import bid_sharing, rfp, rfp_assignment_queue as queue, rfp_intake_upload as upload
from .clocks import aware
from .models import RFPAssignment, RFPCase, RFPContribution, RFPIntake, RFPIntakeSourceContext, RFPResponse

ACTION = 'rfp.document_replaced'
DEADLINE_SOURCE = 'psl:rfp-upload-deadline-observation'
TOO_LATE = 'The bid response has already been started, so the bid document can no longer be replaced here.'


def may_replace(actor, case, bid):
    """The bid's current PM, or the PMO Lead who may assign this bid (the shared permission checks)."""
    if not actor.is_active:
        return False
    if bid_sharing.owns(actor, bid):
        return True
    try:
        queue.assignment_scope(actor, case)
    except (PermissionDenied, ValidationError):
        return False
    return True


def started(bid):
    return RFPResponse.objects.filter(rfp=bid).exists()


def state(actor, case):
    """What the page needs: who may replace, whether it is still allowed, and the deadline to prefill."""
    bid = RFPCase.objects.select_related('current_intake').filter(case=case, current_intake__isnull=False).first()
    if bid is None or not may_replace(actor, case, bid):
        return None
    intake = bid.current_intake
    return {'case_id': case.pk, 'intake_id': intake.pk, 'deadline_status': intake.deadline_status,
            'deadline_at': intake.deadline_at, 'allowed': not started(bid),
            'reason': TOO_LATE if started(bid) else None}


def replacements(bid):
    """Each replacement of this bid's document, oldest first, for the bid's history."""
    rows = Audit.objects.filter(case_id=bid.case_id, action=ACTION).select_related('actor').order_by('pk')
    return [{'intake_id': row.data['new_intake'], 'replaced_at': row.created_at, 'reason': row.data['reason'],
             'by': row.actor.get_full_name() or row.actor.get_username()} for row in rows]


def reason_text(reason):
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 4000:
        raise ValidationError('Say why the bid document is being replaced, in at most 4000 characters.')
    return reason.strip()


def replace(actor, case_id, intake_id, file, reason, deadline_at=None):
    """Record `file` as the bid's current document. `intake_id` is the version the person was looking at."""
    reason = reason_text(reason)
    data = upload.read_file(file)
    upload.validate_file(file.name, data)
    if deadline_at is not None:
        deadline_at = aware(deadline_at, 'Deadline').astimezone(datetime_timezone.utc)
    with transaction.atomic():
        case = lock_case(actor, case_id, 'evidence.add')
        bid = RFPCase.objects.select_for_update(of=('self',)).select_related('current_intake').filter(case=case).first()
        if bid is None or bid.current_intake_id is None:
            raise ValidationError('This project has no received bid.')
        if not may_replace(actor, case, bid):
            raise PermissionDenied('Only the PMO Lead who assigns this bid or its project manager can replace its document.')
        rfp.ensure_open(bid)
        if bid.current_intake_id != intake_id:
            raise ValidationError('STALE_VERSION: The bid document changed. Open the bid again.')
        if started(bid):
            raise ValidationError(TOO_LATE)
        old = bid.current_intake
        old_file = upload.bound_attachment(case, old, check_uploader=False)
        status, deadline, deadline_evidence = old.deadline_status, old.deadline_at, old.deadline_evidence
        digest = hashlib.sha256(data).hexdigest()
        changed = False
        if deadline_at is not None and deadline_at != old.deadline_at:
            status, deadline, changed = 'stated', deadline_at, True
            deadline_evidence = add_evidence(actor, case.pk, 'rfp_deadline', json.dumps({
                'schema': 'psl.rfp-upload-deadline-observation/v1', 'deadline': deadline.isoformat(),
                'attachment_sha256': digest}, sort_keys=True), DEADLINE_SOURCE, case.revision)
            case.refresh_from_db(fields=['revision'])
        evidence = add_evidence(actor, case.pk, 'rfp_intake',
                                'A private copy of the received bid document was retained with this intake.',
                                upload.SOURCE, case.revision)
        case.refresh_from_db(fields=['revision'])
        number = (bid.intakes.order_by('-number').values_list('number', flat=True).first() or 0) + 1
        new = RFPIntake.objects.create(rfp=bid, number=number, received_at=old.received_at, deadline_status=status,
                                       deadline_at=deadline, deadline_evidence=deadline_evidence, evidence=evidence,
                                       note=old.note, actor=actor)
        bid.current_intake = new
        bid.save(update_fields=['current_intake'])
        context = RFPIntakeSourceContext.objects.filter(intake=old).first()
        if context:
            RFPIntakeSourceContext.objects.create(intake=new, prospect_name=context.prospect_name,
                submission_method=context.submission_method, submission_target=context.submission_target)
        for row in RFPContribution.objects.filter(intake=old).order_by('pk'):
            RFPContribution.objects.create(intake=new, team=row.team, received_at=row.received_at,
                source_party=row.source_party, summary=row.summary, person_days=row.person_days,
                evidence=row.evidence, actor=row.actor)
        carried = None
        previous = old.assignments.order_by('-pk').first()
        if previous:
            # Not a new assignment decision: the same PM, role, authority, evidence and assigner, moved to the new version.
            who = actor.get_full_name() or actor.get_username()
            carried = RFPAssignment.objects.create(intake=new, pm=previous.pm, role=previous.role,
                authority=previous.authority, evidence=previous.evidence, actor=previous.actor,
                note=f'Carried forward when {who} replaced the bid document: {reason}'[:4000])
        key = 'rfp-intake-' + token_hex(32)
        stored = CaseUpload.objects.create(case=case, actor=actor, name=file.name[:160], key=key, sha256=digest,
                                           size=len(data))
        event(actor, case, upload.ADMISSION, intake=new.pk, evidence=evidence.pk, evidence_sha256=evidence.sha256,
              upload=stored.pk, file_sha256=digest, replaces=old.pk)
        try:
            case_uploads.put(key, data)
        except OSError as exc:
            raise ValidationError('Private storage is unavailable. Nothing was changed; try again.') from exc
        event(actor, case, ACTION, old_intake=old.pk, new_intake=new.pk, reason=reason,
              carried_assignment=carried.pk if carried else None, pm=previous.pm_id if previous else None,
              deadline_changed=changed)
        bump(case)
        if old_file:
            cache.delete(f'bid-original-text:{old_file.pk}:{old_file.sha256}')
        return new
