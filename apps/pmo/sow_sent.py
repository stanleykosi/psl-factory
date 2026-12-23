"""Sending the SOW to the client: the factory sends it where sending is set up, otherwise the project's PM records the send (8 Dec 2026).

Design engineer decision, PSL to confirm. Sending is optional per-project configuration (the recipient grants and the storage and
retention rule). Where it is not set up, the PM sends the SOW by whatever way they use and records who, how, where and when, with
an optional proof file. The record is tied to the exact SOW version the client receives; a new version after "Asked for changes"
needs its own. The client's answer is recorded separately and may rest on either the factory's delivery receipt or this record.
"""
from datetime import date

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.agents.models import CaseUpload
from apps.core.services import bump, event, lock_case
from apps.documents.models import Publication, PublicationReceipt
from apps.identity.services import require
from apps.policy.services import reference_values, resolve
from . import commercial_client_response as witness
from .commercial_models import CommercialDocumentBinding
from .sow_models import SowSentRecord

RECIPIENTS = 'D11.recipient_grant_refs'
STORAGE = 'D11.template_storage_retention_rules'
HOW = dict(SowSentRecord.HOW)
AMBER = 'Record that the SOW was sent first.'


def sending_set_up(case):
    """True when the project has the factory's own sending configured: current recipient grants for the client and a storage rule."""
    for component in (RECIPIENTS, STORAGE):
        if resolve(component, case).status != 'ACTIVE':
            return False
    try:
        rows = reference_values(resolve(RECIPIENTS, case).configuration)
    except (ValidationError, PermissionDenied):
        return False
    return any(row.get('audience') == 'client' for row in rows)


def current_version(case):
    """The SOW version the client receives: the latest controlled version of the line's current proposal, or None."""
    from .commercial_stations import _current_id
    revision_id = _current_id(case)
    binding = (CommercialDocumentBinding.objects.filter(revision_id=revision_id, version__audience='client')
               .select_related('version__document').order_by('-pk').first()) if revision_id else None
    return binding.version if binding else None


def factory_receipt(version):
    return (PublicationReceipt.objects.filter(publication__version=version).select_related('recipient').order_by('pk').first()
            if version else None)


def for_version(version):
    """The PM's sent record for exactly this version, or None. A record for an older version never counts."""
    return SowSentRecord.objects.filter(version=version).select_related('actor').first() if version else None


def reserved(version):
    return Publication.objects.filter(version=version).exclude(job__status='cancelled').exists()


def require_factory_mode(version):
    if for_version(version):
        raise ValidationError('The PM already recorded the send of this SOW version.')


def delivered(version):
    """How this exact version reached the client: ('factory', receipt), ('pm', record) or None."""
    receipt = factory_receipt(version)
    if receipt is not None:
        return 'factory', receipt
    record = for_version(version)
    return ('pm', record) if record is not None else None


def prefill(case):
    """How and where, from the RFP's own submission method and target when the bid has them ('not stated' fills nothing)."""
    from .rfp_intake_context import from_intake
    from .rfp_models import RFPIntake
    intake = RFPIntake.objects.filter(rfp__case=case).order_by('-pk').first()
    context = from_intake(intake) if intake else None
    if context is None:
        return {'how': None, 'where': None}
    how = context.submission_method if context.submission_method in HOW else None
    return {'how': how, 'where': (context.submission_target or None) if how else None}


def why_not(actor, case, version):
    """Why this reader cannot record the send now, in plain words, or None."""
    if version is None:
        return 'The SOW has not been drafted and reviewed yet.'
    if delivered(version) is not None:
        return 'The send of this SOW version is already recorded.'
    if reserved(version):
        return 'Resolve the factory reservation for this SOW version first.'
    if sending_set_up(case):
        return 'The factory sends this SOW to the client.'
    try:
        witness.witness(actor, case)
    except (PermissionDenied, ValidationError):
        return 'Only the project’s PM records that the SOW was sent.'
    from .commercial_stations import _reviewed
    if not _reviewed(case, version):
        return 'The SOW must be reviewed before it is sent.'
    return None


def clean(value, label, limit, required=True):
    if value is None or not str(value).strip():
        if required:
            raise ValidationError(f'{label} is needed.')
        return ''
    if len(str(value).strip()) > limit:
        raise ValidationError(f'{label} can be at most {limit} characters.')
    return str(value).strip()


@transaction.atomic
def record(actor, case_id, version_id, sent_to, how, where, sent_on, proof_id, operation_key, expected):
    case = lock_case(actor, case_id, 'commercial.response', expected)
    authority = witness.witness(actor, case)
    require(actor, case, 'evidence.add')
    version = current_version(case)
    if version is None or version.pk != version_id:
        raise ValidationError('Record the send of the SOW version the client is to receive; this one is not the current version.')
    from .commercial_stations import _reviewed
    if not _reviewed(case, version):
        raise ValidationError('The SOW must be reviewed before it is sent.')
    if sending_set_up(case):
        raise ValidationError('Sending is set up for this project: the factory sends the SOW, so a send is not recorded by hand.')
    sent_to = clean(sent_to, 'Who it was sent to', 160)
    where = clean(where, 'Where it was sent', 300, required=False)
    if how not in HOW:
        raise ValidationError('Choose how the SOW was sent.')
    if not isinstance(sent_on, date) or sent_on > timezone.localdate():
        raise ValidationError('The date sent cannot be in the future.')
    proof = None
    if proof_id is not None:
        proof = CaseUpload.objects.filter(case=case, actor=actor, pk=proof_id).first()
        if proof is None:
            raise PermissionDenied('Only your own file on this project can be the proof.')
    proof_sha256 = proof.sha256 if proof else ''
    existing = SowSentRecord.objects.filter(operation_key=operation_key).first()
    if existing:
        if (existing.version_id, existing.sent_to, existing.how, existing.where, existing.sent_on, existing.actor_id,
                existing.proof_id, existing.proof_sha256) != (
                version.pk, sent_to, how, where, sent_on, actor.pk, proof.pk if proof else None, proof_sha256):
            raise ValidationError('This send reference already identifies different details.')
        return existing
    if reserved(version):
        raise ValidationError('Resolve the factory reservation for this SOW version first.')
    if delivered(version) is not None:
        raise ValidationError('The send of this SOW version is already recorded.')
    from .commercial_stations import _current_id
    row = SowSentRecord.objects.create(case=case, revision_id=_current_id(case), version=version, sent_to=sent_to, how=how, where=where,
                                       sent_on=sent_on, proof=proof, proof_sha256=proof_sha256,
                                       operation_key=operation_key, actor=actor)
    event(actor, case, 'commercial.sow_sent_recorded', record=row.pk, version=version.pk, how=how, authority=authority,
          proof=proof.pk if proof else None)
    bump(case)
    from .commercial_stations import wake_line
    wake_line(case)   # the work waiting for this send carries on
    return row


def client_step(actor, work):
    """The PM's step when the line stands at Client signs, in plain words, or None (another reader, another station, a closed line)."""
    from apps.workflows import factory_commercial
    from . import commercial_stations as stations
    case = work.case
    revision = factory_commercial.proposal(work)
    # An already signed proposal can never be at the client-signature station.
    if revision is None or stations.client_signed(revision):
        return None
    version = factory_commercial.document(work)
    if version is None or stations.closure(case, revision) is not None:
        return None
    if stations.progress(case, stations.line_data(case), revision, version)[1] != 'signs':
        return None
    try:
        witness.witness(actor, case)
    except (PermissionDenied, ValidationError):
        return None
    if delivered(version) is not None:
        return 'Record the client’s answer to the SOW.'
    return None if sending_set_up(case) else 'Record that the SOW was sent to the client.'
