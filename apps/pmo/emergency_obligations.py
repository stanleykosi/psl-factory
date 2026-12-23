import hashlib
import json
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from apps.core.services import lock_case, event
from .models import EmergencyOutcome,EmergencyDeadlineSignal,EmergencyScanCursor
from .emergencies import outcome_for,timing,aware


@transaction.atomic
def scan_outcome(actor,case_id,outcome_id):
    case=lock_case(actor,case_id,'emergency.manage');outcome=outcome_for(case,outcome_id)
    clock=timing(case,outcome);kinds=[]
    if not outcome.authorization_id or outcome.authorization.created_at>outcome.implemented_at:kinds.append('missing_preauthorization')
    if clock['log_late']:kinds.append('late_emergency_log')
    review=outcome.reviews.order_by('-pk').first()
    decisions=[]
    for role in ['Product','Engineering Lead']:
        decision=review.decisions.filter(role=role).order_by('-pk').first() if review else None
        decisions.append(decision)
    due=aware(clock['retrospective_due_at']) if clock['retrospective_due_at'] else None
    if due and timezone.now()>due and any(not d or d.verdict!='approve' or d.created_at>due for d in decisions):
        kinds.append('retrospective_deadline_exception')
    source={'policies':clock['policies'],'review_id':review.pk if review else None,
        'decision_ids':[d.pk if d else None for d in decisions]}
    key=hashlib.sha256(json.dumps(source,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    created=[]
    for kind in kinds:
        signal,new=EmergencyDeadlineSignal.objects.get_or_create(outcome=outcome,kind=kind,source_key=key,
            defaults={'snapshot':{'source':source,'timing':clock}})
        if new:
            event(actor,case,'emergency.obligation_signal',signal=signal.pk,outcome=outcome.pk,kind=kind)
            created.append(signal)
    return created


def scan_due(limit=100):
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValidationError('Emergency scan limit must be 1-1000')
    with transaction.atomic():
        cursor, _ = EmergencyScanCursor.objects.select_for_update().get_or_create(name='emergency-obligations-v1')
        query = EmergencyOutcome.objects.order_by('pk')
        ids = list(query.filter(pk__gt=cursor.last_outcome_id).values_list('pk', flat=True)[:limit])
        if not ids and cursor.last_outcome_id:
            ids = list(query.values_list('pk', flat=True)[:limit])
        cursor.last_outcome_id = ids[-1] if ids else 0
        cursor.save(update_fields=['last_outcome_id'])

    total = 0
    for row in query.filter(pk__in=ids).select_related('profile__version__change', 'profile__actor'):
        actor, case = row.profile.actor, row.profile.version.change.case
        try:
            total += len(scan_outcome(actor, case.pk, row.pk))
        except (ValidationError, PermissionDenied) as exc:
            # The per-record transaction rolled back. Retain a safe, case-scoped
            # failure for the responsible manager. The next cursor cycle retries it.
            event(actor, case, 'emergency.obligation_check_failed', outcome=row.pk,
                  recovery_permission='emergency.manage', error=type(exc).__name__)
    return total
