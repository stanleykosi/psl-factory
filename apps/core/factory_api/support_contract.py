"""Project PMO decisions about post-handover Support."""
from django.core.exceptions import ValidationError, PermissionDenied
from django.shortcuts import get_object_or_404
from django.db import transaction

from apps.core.read_observation import read_observation
from apps.identity.services import require
from apps.pmo import support_handover as support
from apps.pmo.activity_feeds import support_sources
from apps.pmo.delivery_closure import received_handover
from apps.pmo.models import DeliveryDossier
from apps.workflows.models import FactoryWork
from apps.workflows.factory_progress import wake_waiting
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, UUID, array, choice, endpoint, nullable, obj
from .workspaces import project_for

DATE = {'type': 'string', 'format': 'date'}
WORDS = {'type': 'string', 'maxLength': 1000}
CONTRACT = {'sow_id': ID, 'signed_id': ID}
RULE = {'required': BOOLEAN, 'timing': WORDS, 'duration': WORDS, 'starts_on': nullable(DATE)}
ISSUE = obj({'reference': TEXT, 'description': {'type': 'string'}, 'status': {'type': 'string'},
             'title': {'type': 'string'}, 'module': {'type': 'string'}, 'issue_type': {'type': 'string'},
             'engineer_assigned': {'type': 'string'}, 'date_opened': nullable(DATE),
             'date_opened_text': {'type': 'string'}, 'date_closed': nullable(DATE),
             'date_closed_text': {'type': 'string'}, 'has_screenshot': BOOLEAN,
             'jira': obj({'key': TEXT, 'url': nullable(TEXT)})},
            optional=('title', 'module', 'issue_type', 'engineer_assigned', 'date_opened',
                      'date_opened_text', 'date_closed', 'date_closed_text', 'has_screenshot', 'jira'))
FORM = obj({'case_id': UUID, 'dossier_id': ID, 'revision': REVISION,
            'state': choice('historical', 'undecided', 'review_contract', 'direct', 'awaiting_receipt', 'received'),
            'can_edit': BOOLEAN, 'can_confirm': BOOLEAN, 'hold': nullable(TEXT), 'contract': nullable(obj(CONTRACT)),
            'terms': nullable(obj({'id': ID, **RULE})), 'receipt': nullable(obj({'by': TEXT, 'at': DATETIME})),
            'support_issues_active': BOOLEAN,
            'trackers': array(obj({'state': TEXT, 'count': nullable({'type':'integer','minimum':0}), 'last_success': nullable(DATETIME),
                                   'items': array(ISSUE, limit=25)}))})
COMMAND = {'oneOf': [obj({'action': choice('terms'), 'revision': REVISION, **CONTRACT, **RULE}, optional=('timing','duration','starts_on')),
                     obj({'action': choice('receive'), 'revision': REVISION, 'terms_id': ID})]}


def dossier_for(actor, case_id, dossier_id):
    case = project_for(actor, case_id)
    require(actor, case, 'delivery.read')
    return get_object_or_404(DeliveryDossier.objects.select_related('case'), case=case, pk=dossier_id)


@read_observation
def form(actor, d):
    terms = support.selected(d)
    state = 'historical' if not d.contract_handover and not terms else support.status(d)
    contract = receipt = hold = None
    can_edit = support.can_manage(actor, d.case)
    can_confirm = False
    try:
        contract = support.signed_contract(d)
        support.delivery.dossier_for(d.case, d.pk)
        support.delivery.ensure_open(d)
        if FactoryWork.objects.filter(case=d.case, definition='delivery-handover/v1', request__dossier=d.pk, status='verified').exists():
            raise ValidationError('This handover has already been verified.')
    except ValidationError as exc:
        can_edit = False
        hold = exc.messages[0]
    if state == 'awaiting_receipt' and not hold:
        try:
            support.confirmable(d, terms)
            can_confirm = can_edit
        except (ValidationError, PermissionDenied) as exc:
            hold = exc.messages[0] if isinstance(exc, ValidationError) else 'Review the current go-live and archive records.'
    if state == 'received':
        r = support.completion(d)
        receipt = {'by': r.actor.get_full_name() or r.actor.get_username(), 'at': r.created_at}
    active = state == 'received'
    if state == 'historical' and d.records.filter(kind='handover').exists():
        try:
            active = bool(received_handover(d))
        except (PermissionDenied, ValidationError):
            pass
    return {'case_id': str(d.case_id), 'dossier_id': d.pk, 'revision': d.case.revision,
            'state': state, 'can_edit': can_edit, 'can_confirm': can_confirm, 'hold': hold, 'contract': contract,
            'terms': {'id':terms.pk, **terms.data} if terms else None, 'receipt': receipt,
            'support_issues_active': active,
            'trackers': [{k: row[k] for k in ('state','last_success','count','items')}
                         for row in support_sources(actor, d.case)] if active else []}


@endpoint(response=FORM, summary='Read the project contract handover decision and PM receipt')
def read(http, case_id, dossier_id):
    return form(http.user, dossier_for(http.user, case_id, dossier_id))


@endpoint(method='POST', request=COMMAND, response=FORM, summary='Choose the contractual Support route or confirm receipt as PMO')
@transaction.atomic
def change(http, case_id, dossier_id, *, body):
    d = dossier_for(http.user, case_id, dossier_id)
    support.save(http.user, d.case, d.pk, body)
    d.case.refresh_from_db()
    # Auto-start Support handover work for this dossier when contract terms are saved and no handover work exists.
    if not FactoryWork.objects.filter(case=d.case, definition='delivery-handover/v1', request__dossier=d.pk).exists():
        from apps.workflows import factory_handover, factory_progress
        try:
            hw = factory_handover.start(
                http.user, d.case_id, f'HANDOVER-AUTO-{d.pk}', d.pk,
                {'template_id': None, 'support_document': None, 'escalation_document': None},
                f'Handover · {d.candidate.reference}'[:160], d.case.revision,
            )
            factory_progress.set_progress(http.user, hw.pk, hw.revision, True, initial=True)
        except (PermissionDenied, ValidationError):
            pass
    for pk in FactoryWork.objects.filter(case=d.case, definition__in=('delivery-closure/v1','delivery-handover/v1'),
                                         request__dossier=d.pk).values_list('pk', flat=True):
        wake_waiting(pk)
    d.case.refresh_from_db()
    return form(http.user, d)
