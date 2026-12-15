"""Start a native Emergency request from an exact project incident."""
from urllib.parse import urlencode
from uuid import UUID

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models.functions import Left
from django.http import Http404

from apps.core.evidence_access import public_evidence
from apps.core.services import add_evidence, event, lock_case
from apps.documents.contracts import digest
from apps.identity.services import require
from apps.pmo import changes, emergencies
from apps.pmo.models import ChangeRequest, EmergencyProfile
from apps.policy.services import role_policy

from . import factory_emergency
from .models import FactoryWork


REQUESTED = 'factory.emergency_incident_requested'
PROFILE_INPUTS = {'template_id': None, 'authorization_id': None, 'outcome_id': None, 'audience': None}
REQUEST_GRANTS = ('emergency.read', 'change.manage', 'evidence.add', 'factory.start', 'factory.read')


def _sources(case, kind):
    return public_evidence(case.evidence.filter(kind=kind)).annotate(summary=Left('body', 100)).defer('body').order_by('-pk')


def _request_authority(actor, case):
    for action in ('case.read', *REQUEST_GRANTS):
        require(actor, case, action)
    role_policy(actor, case, 'PM')


def _request_scope(actor, case, version_id):
    _request_authority(actor, case)
    if not case.audit.filter(action=REQUESTED, actor=actor, data__version=version_id).exists():
        raise Http404('Choose your recorded Emergency request.')
    version = changes.current_change(case, version_id)
    if (version.actor_id != actor.pk or version.category != 'Emergency'
            or not _sources(case, 'incident').filter(pk=version.incident_id).exists()):
        raise ValidationError('Review the current linked incident before continuing.')
    return version


@transaction.atomic
def request_change(actor, case_id, expected, key, incident_id, module, plan):
    case = lock_case(actor, case_id, 'change.manage')
    _request_authority(actor, case)
    if (case.kind != 'project' or type(expected) is not int or expected < 1 or not isinstance(key, UUID)
            or type(incident_id) is not int or not isinstance(module, str) or not 0 < len(module.strip()) <= 160
            or not isinstance(plan, str) or not 0 < len(plan.strip()) <= 4000):
        raise ValidationError('Provide a project, exact incident, affected service and plan.')
    incident = _sources(case, 'incident').filter(pk=incident_id).first()
    if incident is None:
        raise ValidationError('Choose available incident evidence for this project.')
    reference = f'EMG-{key.hex}'
    intent = {'incident': incident.pk, 'incident_hash': incident.sha256, 'module': module.strip(), 'plan': plan.strip()}
    saved = case.audit.filter(actor=actor, action=REQUESTED, data__key=str(key)).first()
    if saved:
        if saved.data['intent'] != digest(intent):
            raise ValidationError('This request already recorded another plan. Start a new request to change it.')
        return _request_scope(actor, case, saved.data['version'])
    if case.revision != expected:
        raise ValidationError('The project changed. Reopen this form before submitting your request.')
    if ChangeRequest.objects.filter(case=case, reference=reference).exists():
        raise ValidationError('This request reference is already in use. Reopen the form to start a new request.')
    evidence = add_evidence(actor, case.pk, 'change_request', intent['plan'], f'psl:emergency-incident/{key.hex}', expected)
    case.refresh_from_db(fields=['revision'])
    request = changes.log_change(actor, case.pk, reference, 'Emergency', intent['module'], intent['plan'],
                                 'Request for preauthorisation of this incident plan.', evidence.pk,
                                 case.revision, incident.pk)
    event(actor, case, REQUESTED, key=str(key), version=request.pk, incident=incident.pk,
          evidence=evidence.pk, intent=digest(intent))
    return request


def _work_for(case, version):
    key = digest([str(case.pk), factory_emergency.DEFINITION, version.change_id])
    return FactoryWork.objects.filter(case=case, definition=factory_emergency.DEFINITION, business_key=key).first()


@transaction.atomic
def classify_request(actor, case_id, version_id, expected, values):
    case = lock_case(actor, case_id, 'emergency.manage')
    version = _request_scope(actor, case, version_id)
    profile = EmergencyProfile.objects.filter(version=version).order_by('-pk').first()
    selected = values['profile']
    if selected:
        if not profile or profile.pk != selected:
            raise ValidationError('The classification changed. Review its current source before continuing.')
    elif profile and (profile.candidate_id, profile.evidence_id, profile.critical_production, profile.p1, profile.note) != (
            values['candidate'].pk, values['evidence'].pk, values['critical_production'], values['p1'], values['note']):
        raise ValidationError('An exact classification is already recorded. Review it before continuing.')
    existing = _work_for(case, version)
    if existing:
        factory_emergency.source(existing, actor)
        return existing
    if case.revision != expected:
        raise ValidationError('The project changed. Reopen the classification before saving.')
    if not profile:
        candidate, classification = values['candidate'], values['evidence']
        if not _sources(case, 'incident_classification').filter(pk=classification.pk).exists():
            raise ValidationError('Choose available classification evidence for this project.')
        profile = emergencies.capture_profile(actor, case.pk, version.pk, candidate.pk, values['critical_production'],
                                              values['p1'], classification.pk, values['note'], expected)
        case.refresh_from_db(fields=['revision'])
    return factory_emergency.start(actor, case.pk, f'EMERGENCY-INCIDENT-{version.pk}', profile.pk,
                                   PROFILE_INPUTS, f'Emergency change · {version.module}'[:160], case.revision)
