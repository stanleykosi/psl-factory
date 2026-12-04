"""The project's contract decides the Support route. PMO records the actual transfer."""
from datetime import date
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.read_observation import observed_fact
from apps.core.services import lock_case
from apps.documents.controlled import baseline_manifest
from apps.documents.models import PublicationJob
from apps.identity.factory_access import department_cases
from apps.policy.services import role_policy
from . import delivery
from .models import DeliveryRecord

TERMS = 'support_terms'
RECEIVED = 'pm_support_receipt'


def can_manage(actor, case):
    if not actor.is_active:
        return False
    if department_cases(actor, 'pmo-lead', heads_only=True).filter(pk=case.pk).exists():
        return True
    try:
        role_policy(actor, case, 'PM')
    except (ValidationError, PermissionDenied):
        return False
    return True


@observed_fact
def selected(dossier):
    return dossier.records.filter(kind=TERMS).order_by('-pk').first()


@observed_fact
def signed_contract(dossier):
    base = baseline_manifest(dossier.case)
    if not base.get('signed_id') or dossier.baseline.get('sow_id') != base.get('sow_id'):
        raise ValidationError('Record the signed project contract before choosing the Support route.')
    return {'sow_id': base['sow_id'], 'signed_id': base['signed_id']}


@observed_fact
def current(dossier):
    terms = selected(dossier)
    if not terms:
        raise ValidationError('PMO must check the contract and choose whether Support is needed.')
    if terms.snapshot != signed_contract(dossier):
        raise ValidationError('The signed contract changed. Check the current terms and save the Support route again.')
    return terms


def confirmable(dossier, terms):
    from .delivery_closure import accepted_go_live, current_archive
    if not terms.data['required']:
        raise ValidationError('The contract calls for direct handover to the client.')
    start = terms.data.get('starts_on')
    if start and date.fromisoformat(start) > timezone.localdate():
        raise ValidationError('The contractual Support start date has not arrived.')
    return {'terms_id': terms.pk, 'go_live_id': accepted_go_live(dossier).pk,
            'archive_id': current_archive(dossier).pk}


@observed_fact
def completion(dossier):
    terms = current(dossier)
    if not terms.data['required']:
        return terms
    receipt = dossier.records.filter(kind=RECEIVED, parent=terms).order_by('-pk').first()
    if not receipt or receipt.snapshot != confirmable(dossier, terms):
        raise ValidationError('The project manager must confirm that Support received this handover.')
    return receipt


@observed_fact
def verified_outcome(dossier):
    outcome = completion(dossier)
    if outcome.kind == TERMS:
        # PMO may select the route during planning. Delivery itself can only be verified after go-live.
        from .delivery_closure import accepted_go_live
        accepted_go_live(dossier)
    return outcome


@observed_fact
def status(dossier):
    terms = selected(dossier)
    if not terms:
        return 'undecided'
    try:
        current(dossier)
    except ValidationError:
        return 'review_contract'
    if not terms.data['required']:
        return 'direct'
    try:
        completion(dossier)
    except (ValidationError, PermissionDenied):
        return 'awaiting_receipt'
    return 'received'


@transaction.atomic
def save(actor, case, dossier_id, body):
    case = lock_case(actor, case.pk, 'delivery.read', body['revision'])
    if not can_manage(actor, case):
        raise PermissionDenied('The assigned project manager or PMO lead records the contract and handover.')
    dossier = delivery.dossier_for(case, dossier_id)
    delivery.ensure_open(dossier)
    contract = signed_contract(dossier)
    terms = selected(dossier)
    if body['action'] == 'receive':
        terms = current(dossier)
        if terms.pk != body['terms_id']:
            raise ValidationError('The contract decision changed. Refresh the project before confirming.')
        pin = confirmable(dossier, terms)
        existing = dossier.records.filter(kind=RECEIVED, parent=terms, snapshot=pin).first()
        if existing:
            return existing
        return delivery.record(actor, case, dossier, RECEIVED, terms.evidence,
                               {'received': True}, pin, parent=terms)
    if body['sow_id'] != contract['sow_id'] or body['signed_id'] != contract['signed_id']:
        raise ValidationError('The signed contract changed. Refresh the project before saving.')
    required = body['required']
    timing = body.get('timing', '').strip()
    duration = body.get('duration', '').strip()
    start = body.get('starts_on')
    if start:
        try:
            date.fromisoformat(start)
        except (TypeError, ValueError):
            raise ValidationError('Enter a valid Support start date.') from None
    if required and (not (timing or start) or not duration):
        raise ValidationError('Enter when Support starts and how long the contract provides for it.')
    if not required and (timing or duration or start):
        raise ValidationError('Timing and duration apply only when the contract includes Support.')
    data = {'required': required, 'timing': timing, 'duration': duration, 'starts_on': start}
    if terms and terms.data == data and terms.snapshot == contract:
        return terms
    jobs = PublicationJob.objects.filter(publication__version__deliverydocumentbinding__dossier=dossier,
        publication__version__deliverydocumentbinding__purpose='handover', status__in=('pending','leased','unknown','held'))
    if jobs.exists():
        raise ValidationError('Resolve the outstanding handover delivery before changing its route.')
    from apps.workflows.models import FactoryWork
    if FactoryWork.objects.filter(case=case, definition='delivery-handover/v1', request__dossier=dossier.pk, status='verified').exists():
        raise ValidationError('This handover has already been verified. Record changed terms on the next delivery.')
    return delivery.record(actor, case, dossier, TERMS, delivery.subject(case, contract['sow_id'], 'sow'),
                           data, contract, parent=terms)
