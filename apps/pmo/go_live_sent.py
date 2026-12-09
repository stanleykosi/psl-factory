"""Sending the Go-live acceptance pack to the client: factory delivery when configured, else PM records send (D-238)."""
from datetime import date

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.agents.models import CaseUpload
from apps.core.services import bump, event, lock_case
from apps.documents.controlled import current_version, validate_review
from apps.documents.models import PublicationReceipt
from apps.identity.services import require
from apps.policy.services import decision_authority, reference_values, resolve
from .delivery import dossier_for, ensure_open
from .delivery_models import DeliveryDocumentBinding, GoLiveSentRecord


RECIPIENTS = 'D11.recipient_grant_refs'
STORAGE = 'D11.template_storage_retention_rules'
HOW = dict(GoLiveSentRecord.HOW)


def sending_set_up(case):
    """True when the project has the factory's own client sending configured."""
    for component in (RECIPIENTS, STORAGE):
        if resolve(component, case).status != 'ACTIVE':
            return False
    try:
        rows = reference_values(resolve(RECIPIENTS, case).configuration)
    except (ValidationError, PermissionDenied):
        return False
    return any(row.get('audience') == 'client' for row in rows)


def for_version(version):
    return GoLiveSentRecord.objects.filter(version=version).select_related('actor').first() if version else None


def factory_receipt(version):
    return (PublicationReceipt.objects.filter(publication__version=version).select_related('recipient').order_by('pk').first()
            if version else None)


def delivered(version):
    receipt = factory_receipt(version)
    if receipt is not None:
        return 'factory', receipt
    record = for_version(version)
    return ('pm', record) if record is not None else None


def _clean(value, label, limit, required=True):
    if value is None or not str(value).strip():
        if required:
            raise ValidationError(f'{label} is needed.')
        return ''
    text = str(value).strip()
    if len(text) > limit:
        raise ValidationError(f'{label} can be at most {limit} characters.')
    return text


@transaction.atomic
def record(actor, case_id, dossier_id, version_id, sent_to, how, where, sent_on, proof_id, operation_key, expected):
    case = lock_case(actor, case_id, 'delivery.manage', expected)
    require(actor, case, 'evidence.add')
    authority = decision_authority(actor, case, 'PM')
    dossier = dossier_for(case, dossier_id)
    ensure_open(dossier)
    binding = DeliveryDocumentBinding.objects.select_related('version__document').filter(
        dossier=dossier, version_id=version_id, purpose='go_live', version__audience='client'
    ).first()
    if binding is None:
        raise ValidationError('Record the send of the current Go-live document for this project.')
    version = current_version(case, binding.version_id)
    validate_review(case, version)
    if sending_set_up(case):
        raise ValidationError('Sending is set up for this project: the factory sends the Go-live document.')
    sent_to = _clean(sent_to, 'Who it was sent to', 160)
    where = _clean(where, 'Where it was sent', 300, required=False)
    if how not in HOW:
        raise ValidationError('Choose how the Go-live document was sent.')
    if not isinstance(sent_on, date) or sent_on > timezone.localdate():
        raise ValidationError('The date sent cannot be in the future.')
    existing = GoLiveSentRecord.objects.filter(operation_key=operation_key).first()
    if existing:
        if (existing.version_id, existing.sent_to, existing.how, existing.where, existing.sent_on, existing.actor_id) != (
                version.pk, sent_to, how, where, sent_on, actor.pk):
            raise ValidationError('This send reference already identifies different details.')
        return existing
    if delivered(version) is not None:
        raise ValidationError('The send of this Go-live document version is already recorded.')
    proof = None
    if proof_id is not None:
        proof = CaseUpload.objects.filter(case=case, actor=actor, pk=proof_id).first()
        if proof is None:
            raise PermissionDenied('Only your own file on this project can be the proof.')
    row = GoLiveSentRecord.objects.create(
        case=case, dossier=dossier, version=version, sent_to=sent_to, how=how, where=where,
        sent_on=sent_on, proof=proof, proof_sha256=proof.sha256 if proof else '',
        operation_key=operation_key, actor=actor,
    )
    event(actor, case, 'delivery.go_live_sent_recorded', record=row.pk, dossier=dossier.pk,
          version=version.pk, how=how, authority=authority, proof=proof.pk if proof else None)
    bump(case)
    from apps.workflows.factory_progress import wake_waiting
    from apps.workflows.models import FactoryWork
    for wid in FactoryWork.objects.filter(
        case=case, definition='delivery-go-live/v1', request__dossier=dossier.pk
    ).values_list('pk', flat=True):
        wake_waiting(wid)
    return row
