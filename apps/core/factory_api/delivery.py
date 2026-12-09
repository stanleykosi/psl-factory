"""Exact Planning exit, client sign-off and Support receipt actions."""
import json
from time import monotonic

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404

from apps.core.evidence_access import public_evidence
from apps.core.design_views import discoverable_work
from apps.core.read_budget import limit_queries
from apps.core.read_observation import read_observation
from apps.core.services import add_evidence, lock_case
from apps.identity.services import active_case_grants, require
from apps.identity.factory_access import project_actions
from apps.pmo import delivery, delivery_ui, gates, go_live_attestations, phase_evidence
from apps.pmo.models import DeliveryDossier, DeliverySource, GateRecord, MeetingVersion
from apps.pmo.services import GO_LIVE_PDF
from apps.workflows import factory_delivery, factory_go_live, factory_handover
from apps.workflows.factory_progress import wake_waiting
from apps.workflows.factory_execution import can_control
from apps.workflows.factory_definitions import DEFINITIONS

from .commands import require_line
from .http import BOOLEAN, DATETIME, ID, TEXT, array, choice, endpoint, nullable, obj
from .reviews import VERDICT, VERSIONS
from .work import STATE, WORK_RESULT, result, state
from .work_proofs import owned_pdf


PIN = {'type': 'string', 'pattern': '^[a-f0-9]{64}$'}
PROOF = obj({'id': ID, 'version': ID, 'kind': TEXT})
NOTE = {**TEXT, 'maxLength': 4000}
RESPONSE = obj({**WORK_RESULT['properties'], 'record_id': ID})
WORKAROUND = {'return_id': ID, 'issue_state_id': ID, 'response_id': ID, 'review_id': ID}
DELIVERY_LINES = ('delivery-release/v1', 'delivery-go-live/v1', 'delivery-hypercare/v1',
                  'delivery-handover/v1', 'delivery-archive/v1', 'delivery-closure/v1')
DELIVERY_PANELS = ('release-register', 'go-live-signoff', 'stability', 'support-publication', 'archive-files', 'tracking')


@endpoint(response=obj({'as_of': DATETIME, 'lines': array(obj({
    'key': choice(*DELIVERY_LINES), 'title': TEXT, 'work_id': nullable(ID), 'state': nullable(STATE),
    'reference': nullable(TEXT), 'updated_at': nullable(DATETIME), 'work_url': nullable(TEXT),
    'gate_state': choice(*STATE['enum'], 'not_started'), 'gate_url': nullable(TEXT),
})), 'support_dossiers': array(obj({'id':ID,'reference':TEXT}))}, optional=('support_dossiers',)), summary='Read the six Delivery lines and their latest visible work in this project')
def overview(request, case_id):
    from django.utils import timezone
    from .workspaces import project_for

    actor = request.user
    case = project_for(actor, case_id)
    if 'delivery.read' not in project_actions(actor, case):
        raise PermissionDenied
    latest = {work.definition: work for work in discoverable_work(actor, case_id=case.pk).filter(
        definition__in=DELIVERY_LINES).order_by('definition', '-updated_at', '-pk').distinct('definition')}
    lines = []
    for key, panel in zip(DELIVERY_LINES, DELIVERY_PANELS):
        work = latest.get(key)
        gate_url = f'/api/v1/work/{work.pk}/{panel}' if work else None
        title = DEFINITIONS[key]['title']
        if work and key == 'delivery-handover/v1':
            from apps.pmo.support_handover import selected
            d = DeliveryDossier.objects.filter(case=case, pk=work.request.get('dossier')).first()
            if d and (d.contract_handover or selected(d)):
                gate_url = f'/api/v1/projects/{case.pk}/delivery/{d.pk}/support-contract'
                title = 'Contract and Support handover'
        lines.append({'key': key, 'title': title, 'work_id': work.pk if work else None,
                      'state': state(work) if work else None,
                      'reference': (work.request.get('reference') or None) if work else None,
                      'updated_at': work.updated_at if work else None,
                      'gate_state': state(work) if work else 'not_started',
                      'gate_url': gate_url,
                      'work_url': f'/api/v1/work/{work.pk}' if work else None})
    dossiers = DeliveryDossier.objects.filter(case=case).order_by('-pk').values_list('pk','candidate__reference')
    return {'as_of': timezone.now(), 'lines': lines, 'support_dossiers': [{'id':pk, 'reference':ref} for pk, ref in dossiers]}


def proof_rows(rows):
    return [{'id': row.pk, 'version': row.version, 'kind': row.kind} for row in rows]


def recorded(work, row):
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return {**result(work), 'record_id': row.pk}


@endpoint(response=obj({
    **VERSIONS, 'packet': nullable(PIN), 'verdicts': array(VERDICT), 'proofs': array(PROOF, limit=50),
    'blockers': array(obj({'id': ID, 'reference': TEXT})), 'checklist': array(obj({'name': TEXT, 'status': TEXT})),
    'workaround': nullable(obj(WORKAROUND)), 'can_approve_directly': BOOLEAN,
    'latest_decision': nullable(obj({'id': ID, 'verdict': VERDICT, 'role': TEXT, 'by': TEXT, 'at': DATETIME,
                                     'direct': BOOLEAN})),
}), summary='Read current Planning exit checks, decision fingerprint and allowed outcomes')
@read_observation
def planning_exit(http, work_id):
    work = require_line(http.user, work_id, factory_delivery.DEFINITION)
    with limit_queries(900, deadline=monotonic() + 8):
        panel = factory_delivery.projection(http.user, work, decision_evidence_limit=50, decision_only=True)
        prior = panel['last_decision']
        decision = {'id': prior.pk, 'verdict': prior.data['verdict'], 'role': 'PMO Lead',
                    'by': prior.actor.get_full_name() or prior.actor.get_username(), 'at': prior.created_at,
                    'direct': bool(prior.data.get('direct_pmo_approval'))} if prior else None
    return {'expected_revision': work.revision, 'case_revision': work.case.revision, 'packet': panel['decision_packet'],
            'verdicts': panel['allowed_verdicts'], 'proofs': proof_rows(panel['decision_evidence']),
            'latest_decision': decision,
            'can_approve_directly': 'approve' in panel['allowed_verdicts'] and delivery.can_approve_planning_directly(http.user, work.case),
            'workaround': panel['workaround_option'],
            'blockers': [{'id': issue.pk, 'reference': issue.reference} for issue in panel['return_issues']],
            'checklist': [{'name': key, 'status': value['status']} for key, value in panel['checks'].items()]}


@endpoint(method='POST', request=obj({**VERSIONS, 'packet': PIN, 'verdict': VERDICT,
                                     'evidence_id': nullable(ID), 'note': {'type': 'string', 'maxLength': 4000},
                                     'issue_id': nullable(ID)}, optional=('issue_id','evidence_id','note')),
          response=RESPONSE, summary='Record a Planning exit decision against the current reviewed delivery packet')
def decide_planning_exit(http, work_id, *, body):
    work = require_line(http.user, work_id, factory_delivery.DEFINITION)
    record = factory_delivery.decide(http.user, work.pk, body['expected_revision'], body['verdict'],
                                     body.get('evidence_id'), body.get('note', ''), body['case_revision'], body['packet'],
                                     issue_id=body.get('issue_id'))
    return recorded(work, record)


@endpoint(method='POST', request=obj({**VERSIONS, **WORKAROUND, 'note': NOTE}), response=RESPONSE, status=201,
          summary='Link the exact independently reviewed client workaround to a returned Planning decision')
def link_workaround(request, work_id, *, body):
    work = require_line(request.user, work_id, factory_delivery.DEFINITION)
    source = factory_delivery.link_client_workaround(request.user, work.pk, body['expected_revision'], body['case_revision'],
        **{key: body[key] for key in (*WORKAROUND, 'note')})
    return recorded(work, source)


SOURCE_PAYLOADS = {
    'ui_applicability': obj({'requires_ui': nullable(BOOLEAN), 'client_signoff_required': nullable(BOOLEAN)}),
    'ui_target': delivery_ui.TARGET, 'ui_design': delivery_ui.APPROVAL, 'ui_client': delivery_ui.APPROVAL,
}
SOURCE_KINDS = tuple(kind for kind in delivery.SOURCE_OWNERS if kind not in (
    'uat_client_target', 'uat_client_response', 'planning_issue_workaround', 'hypercare_engineering', 'hypercare_infrastructure',
))
GATE_KINDS = (*delivery.UPSTREAM_GATES, *delivery.GLPI_GATES)
REFERENCE = {**TEXT, 'maxLength': 240}
PHASE_CHECK = obj({'key': TEXT, 'title': TEXT, 'authority': TEXT, 'status': TEXT,
                   'records': array(obj({'id': ID, 'type': TEXT}))})
DELIVERY_ACTIONS = {
    'capture_source': 'delivery.source', 'verify_source': 'delivery.verify',
    'capture_gate': 'pmo.gate_record', 'verify_gate': 'pmo.gate_verify',
    'record_progress': 'delivery.manage', 'record_glpi_request': 'delivery.release_request',
    'prepare_readiness': 'delivery.manage', 'observe_release': 'delivery.release_record',
}


@endpoint(response=obj({**VERSIONS, 'dossier_id': ID, 'candidate_id': ID, 'as_of': DATETIME,
    'current_scope': BOOLEAN, 'synthetic': BOOLEAN, 'actions': array(choice(*DELIVERY_ACTIONS)),
    'phases': array(obj({'name': TEXT, 'checks': array(PHASE_CHECK)})),
    'proofs': array(PROOF, limit=50), 'readiness_ids': array(ID, limit=25),
    'release': nullable(obj({'reference': TEXT, 'released_at': DATETIME, 'environment': nullable(TEXT), 'evidence_id': ID})),
}), summary='Read the current delivery phase checks, exact record choices and observed release facts')
def release_register(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, factory_delivery.DEFINITION)
    with limit_queries(650, deadline=monotonic() + 8):
        dossier = factory_delivery.subject(work, actor, current=False)
        panel = phase_evidence.projection(actor, work.case_id, dossier.pk)
        grants = project_actions(actor, work.case)
        release = delivery.release_observations(work.case, [dossier.pk]).get(dossier.pk)
        actions = [action for action, grant in DELIVERY_ACTIONS.items() if grant in grants and not work.cancel_requested
                   and (panel['scope_current'] or action == 'observe_release')]
        proofs = proof_rows(public_evidence(work.case.evidence.all()).only('kind', 'version').order_by('-pk')[:50])
        readiness = list(dossier.records.filter(kind='release_ready',
            evidence_id__in=public_evidence(work.case.evidence.all()).values('pk')).order_by('-pk').values_list('pk', flat=True)[:25])
    registry = panel['evidence_registry']
    return {'expected_revision': work.revision, 'case_revision': work.case.revision, 'dossier_id': dossier.pk,
            'candidate_id': dossier.candidate_id, 'as_of': panel['as_of'], 'current_scope': panel['scope_current'],
            'synthetic': work.case.synthetic, 'actions': actions, 'proofs': proofs, 'readiness_ids': readiness,
            'release': {key: release[key] for key in ('reference', 'released_at', 'environment', 'evidence_id')} if release else None,
            'phases': [{'name': phase['name'], 'checks': [
                {**{key: check[key] for key in ('key', 'title', 'authority', 'status')}, 'records': [
                    {'id': registry[ref]['id'], 'type': registry[ref]['type']} for ref in check['references']]}
                for check in phase['checks']]} for phase in panel['phases']]}


def release_command_schema(action, fields):
    return obj({'action': {'const': action}, **VERSIONS, **fields})


RELEASE_COMMAND = {'oneOf': [
    *(release_command_schema('capture_source', {'kind': {'const': kind}, 'evidence_id': ID,
        'reference': REFERENCE, 'payload': SOURCE_PAYLOADS.get(kind, obj({}))}) for kind in SOURCE_KINDS),
    release_command_schema('verify_source', {'source_id': ID}),
    release_command_schema('capture_gate', {'kind': choice(*GATE_KINDS), 'reference': REFERENCE, 'evidence_id': ID}),
    release_command_schema('verify_gate', {'gate_id': ID}),
    release_command_schema('record_progress', {'kind': choice('kickoff', 'progress'), 'evidence_id': ID, 'note': NOTE,
                                               'meeting_version_id': nullable(ID)}),
    release_command_schema('record_glpi_request', {'reference': REFERENCE, 'evidence_id': ID, 'note': NOTE}),
    release_command_schema('prepare_readiness', {}),
    *(release_command_schema('observe_release', {'readiness_id': nullable(ID), 'released_at': DATETIME,
        'reference': REFERENCE, **proof, 'note': NOTE, 'environment': nullable({**TEXT, 'maxLength': 160}),
        'private_log_id': nullable(ID)}) for proof in ({'evidence_id': ID}, {'upload_id': ID, 'checked': {'const': True}})),
]}


@endpoint(method='POST', request=RELEASE_COMMAND, response=RESPONSE,
          summary='Capture exact release sources, gate records, readiness and actual release observations')
@transaction.atomic
def release_action(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, factory_delivery.DEFINITION)
    work = type(work).objects.select_for_update(of=('self',)).select_related('case', 'source_head', 'actor').get(pk=work.pk)
    action = body['action']
    if work.revision != body['expected_revision'] or work.cancel_requested:
        raise ValidationError('STALE_VERSION: Review the current delivery work before recording new evidence.')
    require(actor, work.case, DELIVERY_ACTIONS[action])
    dossier = factory_delivery.subject(work, actor, current=action != 'observe_release')
    expected = body['case_revision']
    public = public_evidence(work.case.evidence.all())
    if body.get('evidence_id'):
        get_object_or_404(public, pk=body['evidence_id'])
    if action == 'capture_source':
        row = delivery.capture_source(actor, work.case_id, dossier.pk, body['kind'], body['reference'], body['evidence_id'],
                                      body['payload'], expected)
    elif action == 'verify_source':
        source = get_object_or_404(DeliverySource.objects.filter(dossier=dossier, kind__in=SOURCE_KINDS,
            evidence_id__in=public.values('pk')), pk=body['source_id'])
        row = delivery.verify_source(actor, work.case_id, source.pk, expected)
    elif action == 'capture_gate':
        row = gates.record_gate(actor, work.case_id, dossier.candidate_id, body['kind'], body['reference'], body['evidence_id'], expected)
    elif action == 'verify_gate':
        gate = get_object_or_404(GateRecord.objects.filter(candidate_id=dossier.candidate_id, kind__in=GATE_KINDS,
            evidence_id__in=public.values('pk')), pk=body['gate_id'])
        row = gates.verify_gate(actor, work.case_id, gate.pk, expected)
    elif action == 'record_progress':
        if body['meeting_version_id'] is not None:
            get_object_or_404(MeetingVersion.objects.filter(meeting__case=work.case, evidence_id__in=public.values('pk')),
                              pk=body['meeting_version_id'])
        row = delivery.record_progress(actor, work.case_id, dossier.pk, body['kind'], body['evidence_id'], body['note'],
                                       expected, body['meeting_version_id'])
    elif action == 'record_glpi_request':
        row = delivery.record_release_request(actor, work.case_id, dossier.pk, body['reference'], body['evidence_id'], body['note'], expected)
    elif action == 'prepare_readiness':
        row = delivery.prepare_readiness(actor, work.case_id, dossier.pk, expected)
    else:
        evidence_id = body.get('evidence_id')
        if 'upload_id' in body:
            proof = owned_pdf(actor, work.case, body['upload_id'])
            secured = add_evidence(actor, work.case_id, 'release_log',
                json.dumps({**proof, 'dossier_id': dossier.pk, 'reference': body['reference']}, sort_keys=True),
                f'release-log-copy/v1:{dossier.pk}', expected)
            evidence_id, expected = secured.pk, expected + 1
        row = delivery.capture_release(actor, work.case_id, dossier.pk, body['readiness_id'], body['released_at'],
            body['reference'], evidence_id, body['note'], expected, deployment_environment=body['environment'],
            private_log_id=body['private_log_id'])
        # Auto-handoff: wake waiting Go-live / Hypercare work and start Go-live acceptance if not yet started.
        from apps.workflows.models import FactoryWork
        for sibling_id in FactoryWork.objects.filter(
            case_id=work.case_id, definition__in=('delivery-go-live/v1', 'delivery-hypercare/v1'),
            request__dossier=dossier.pk,
        ).values_list('pk', flat=True):
            wake_waiting(sibling_id)
        try:
            if not FactoryWork.objects.filter(
                case_id=work.case_id, definition=factory_go_live.DEFINITION, request__dossier=dossier.pk
            ).exists():
                work.case.refresh_from_db(fields=['revision'])
                from apps.documents.models import Template
                tpl = Template.objects.filter(
                    case=work.case, definition__document_type='project_artifact',
                    definition__audience_fields__has_key='client',
                ).order_by('-pk').first()
                auto_inputs = {
                    'template_id': tpl.pk if tpl else None,
                    'checklist': public_evidence(work.case.evidence.filter(kind='deployment_checklist')).order_by('-pk').values_list('pk', flat=True).first(),
                    'incident_reporting': public_evidence(work.case.evidence.filter(kind='incident_reporting')).order_by('-pk').values_list('pk', flat=True).first(),
                    'rollback': public_evidence(work.case.evidence.filter(kind='rollback_plan')).order_by('-pk').values_list('pk', flat=True).first(),
                }
                gl_work = factory_go_live.start(
                    actor, work.case_id, f'GO-LIVE-AUTO-{dossier.pk}', dossier.pk, auto_inputs,
                    f'Go-live · {dossier.candidate.reference}'[:160], work.case.revision,
                )
                from apps.workflows import factory_progress
                factory_progress.set_progress(actor, gl_work.pk, gl_work.revision, True, initial=True)
        except (PermissionDenied, ValidationError):
            pass
    wake_waiting(work.pk)
    return recorded(work, row)


SIGNER = obj({
    **dict.fromkeys(('source_system', 'source_reference', 'decision_id', 'decision_version', 'signer_reference'),
                    {**TEXT, 'maxLength': 160}),
    'signed_at': DATETIME,
})
GO_LIVE_SIGNER = obj({
    **dict.fromkeys(('source_system', 'source_reference', 'decision_id', 'decision_version', 'signer_reference'),
                    {**TEXT, 'maxLength': 160}),
    'signed_at': DATETIME,
}, optional=('source_system', 'source_reference', 'decision_id', 'decision_version', 'signer_reference', 'signed_at'))


def _filled_signer(actor, role, evidence, supplied, now):
    supplied = supplied or {}
    default_signer = (actor.get_full_name() or actor.username) if role == 'PM' else 'Client representative'
    signer_ref = (supplied.get('signer_reference') or default_signer).strip()
    # Keep alphanumeric start for IDENTITY regex.
    if not signer_ref or not signer_ref[0].isalnum():
        signer_ref = f'{role} {signer_ref}'.strip()
    return {
        'source_system': (supplied.get('source_system') or 'PSL Factory').strip()[:160],
        'source_reference': (supplied.get('source_reference') or f'EV-{evidence.pk}-v{evidence.version}').strip()[:160],
        'decision_id': (supplied.get('decision_id') or f'GL-{role}-{evidence.pk}').strip()[:160],
        'decision_version': (supplied.get('decision_version') or f'v{evidence.version}').strip()[:160],
        'signer_reference': signer_ref[:160],
        'signed_at': supplied.get('signed_at') or now.isoformat(),
    }


def signer_attestation(actor, dossier, receipt, ids, signers, *, sent_record=None):
    from django.utils import timezone
    release = delivery.latest(dossier, 'release_outcome', False)
    evidence = public_evidence(dossier.case.evidence.filter(kind='signature', pk__in=ids.values())).in_bulk()
    if not release or len(evidence) != 2:
        raise ValidationError('Choose the actual release and two distinct signature sources.')
    purpose = go_live_attestations.PURPOSE
    now = timezone.now()
    return {**go_live_attestations.subject_pins(dossier, receipt, release, sent_record=sent_record),
            'protocol': go_live_attestations.PROTOCOL, 'purpose': purpose, 'attesting_actor_id': actor.pk,
            'signatures': {role: {**_filled_signer(actor, role, evidence[key], (signers or {}).get(role), now),
                                  'evidence': go_live_attestations.pin(evidence[key]),
                                  'purpose': purpose} for role, key in ids.items()}}


def current_signoff(actor, work):
    require(actor, work.case, 'delivery.manage')
    dossier, _, version, _, receipts, sent_record = factory_go_live.delivered(work, actor)
    if actor.pk not in {owner.pk for owner in factory_go_live.attestation_owners(work, dossier)}:
        raise PermissionDenied()
    return dossier, version, receipts, sent_record


SENT_INFO = obj({
    'id': ID, 'version_id': ID, 'sent_to': TEXT, 'how': TEXT, 'where': {'type': 'string'},
    'sent_on': {'type': 'string', 'format': 'date'}, 'by': TEXT, 'at': DATETIME,
})


@endpoint(response=obj({
    **VERSIONS, 'version_id': nullable(ID), 'ready': BOOLEAN, 'sent': BOOLEAN, 'sending_set_up': BOOLEAN,
    'can_record_sent': BOOLEAN, 'can_accept': BOOLEAN, 'sent_record': nullable(SENT_INFO),
    'review_verdicts': array(VERDICT), 'receipts': array(obj({'id': ID, 'recorded_at': DATETIME})),
    'prior_acceptance_id': nullable(ID), 'proofs': array(PROOF, limit=100), 'finding': {'type': 'string'},
}, optional=('ready', 'sent', 'sending_set_up', 'can_record_sent', 'can_accept', 'sent_record', 'review_verdicts', 'finding')),
    summary='Read the exact go-live document state, send record and signature options')
def go_live(http, work_id):
    work = require_line(http.user, work_id, factory_go_live.DEFINITION)
    panel = factory_go_live.projection(http.user, work)
    dossier = panel['dossier']
    version = panel['document']
    prior = panel['previous_acceptance']
    sent_record = panel['sent_record']
    sources = ~Q(source__startswith=GO_LIVE_PDF) | Q(source__startswith=f'{GO_LIVE_PDF}{dossier.pk}:')
    proofs = public_evidence(work.case.evidence.filter(sources, kind='signature')).only('kind', 'version').order_by('-pk')[:100]
    sent_info = ({
        'id': sent_record.pk, 'version_id': sent_record.version_id, 'sent_to': sent_record.sent_to,
        'how': sent_record.how, 'where': sent_record.where, 'sent_on': sent_record.sent_on,
        'by': sent_record.actor.get_full_name() or sent_record.actor.get_username(), 'at': sent_record.created_at,
    } if sent_record else None)
    return {
        'expected_revision': work.revision, 'case_revision': work.case.revision,
        'version_id': version.pk if version else None,
        'ready': bool(panel['delivery_complete'] and panel['can_accept']),
        'sent': bool(panel['delivery_complete']),
        'sending_set_up': bool(panel['sending_set_up']),
        'can_record_sent': bool(panel['can_record_sent']),
        'can_accept': bool(panel['can_accept']),
        'sent_record': sent_info,
        'review_verdicts': panel['review_verdicts'],
        'receipts': [{'id': row.pk, 'recorded_at': row.created_at} for row in panel['receipts']],
        'prior_acceptance_id': prior.pk if prior else None,
        'proofs': proof_rows(proofs),
        'finding': panel['finding'] or '',
    }


@endpoint(method='POST', request=obj({
    'case_revision': VERSIONS['case_revision'], 'version_id': ID, 'sent_to': {**TEXT, 'maxLength': 160},
    'how': choice('email', 'portal', 'by_hand', 'whatsapp', 'other'),
    'where': {'type': 'string', 'maxLength': 300}, 'sent_on': {'type': 'string', 'format': 'date'},
    'proof_id': nullable(ID), 'operation_key': {'type': 'string', 'format': 'uuid'},
}, optional=('where', 'proof_id')),
    response=obj({**WORK_RESULT['properties'], 'sent_record': SENT_INFO}), status=201,
    summary='Record that the reviewed Go-live document was sent to the client when factory sending is not set up')
def record_go_live_sent(http, work_id, *, body):
    from datetime import date
    from uuid import UUID
    from apps.pmo import go_live_sent
    actor = http.user
    work = require_line(actor, work_id, factory_go_live.DEFINITION)
    dossier, _, _ = factory_go_live.source(work, actor, current=False)
    row = go_live_sent.record(
        actor, work.case_id, dossier.pk, body['version_id'], body['sent_to'], body['how'],
        body.get('where', ''), date.fromisoformat(body['sent_on']), body.get('proof_id'),
        UUID(body['operation_key']), body['case_revision'],
    )
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return {**result(work), 'sent_record': {
        'id': row.pk, 'version_id': row.version_id, 'sent_to': row.sent_to, 'how': row.how,
        'where': row.where, 'sent_on': row.sent_on,
        'by': row.actor.get_full_name() or row.actor.get_username(), 'at': row.created_at,
    }}


@endpoint(method='POST', request=obj({'case_revision': VERSIONS['case_revision'], 'receipt_id': nullable(ID),
    'sent_record_id': nullable(ID), 'upload_id': ID, 'role': choice('PM', 'Client'), 'checked': {'const': True}},
    optional=('receipt_id', 'sent_record_id')),
    response=obj({'evidence_id': ID, 'case_revision': VERSIONS['case_revision']}), status=201,
    summary='Retain a checked signed PDF copy for the exact go-live receipt or send record and independently attested signer')
@transaction.atomic
def go_live_proof(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, factory_go_live.DEFINITION)
    case = lock_case(actor, work.case_id, 'evidence.add')
    work.case = case
    dossier, version, receipts, sent_record = current_signoff(actor, work)
    sent_record_id = body.get('sent_record_id')
    receipt_id = body.get('receipt_id')
    if sent_record_id is not None:
        if not sent_record or sent_record.pk != sent_record_id:
            raise ValidationError('Choose the exact sent go-live document record.')
        scope_key = f'sent:{sent_record.pk}'
    else:
        if receipt_id not in {receipt.pk for receipt in receipts}:
            raise ValidationError('Choose the exact delivered go-live report and receipt.')
        scope_key = str(receipt_id)
    proof = owned_pdf(actor, case, body['upload_id'])
    source = f"{GO_LIVE_PDF}{dossier.pk}:{scope_key}:{body['role']}"
    text = json.dumps({**proof, 'version_id': version.pk}, sort_keys=True)
    row = case.evidence.filter(kind='signature', source=source, created_by=actor, body=text).first()
    if not row:
        row = add_evidence(actor, case.pk, 'signature', text, source, body['case_revision'])
        case.refresh_from_db(fields=['revision'])
    return {'evidence_id': row.pk, 'case_revision': case.revision}


@endpoint(method='POST', request=obj({
    **VERSIONS, 'version_id': ID, 'receipt_id': nullable(ID), 'sent_record_id': nullable(ID),
    'pm_signature_id': nullable(ID), 'client_signature_id': nullable(ID),
    'signers': obj({'PM': GO_LIVE_SIGNER, 'Client': GO_LIVE_SIGNER}, optional=('PM', 'Client')),
    'mode': choice('fresh_signatures', 'metadata_binding'),
    'prior_acceptance_id': nullable(ID), 'note': NOTE,
}, optional=('receipt_id', 'sent_record_id', 'pm_signature_id', 'client_signature_id', 'signers', 'mode', 'prior_acceptance_id')),
    response=RESPONSE, summary='Record distinct real PM and client signatures for the exact delivered or sent go-live report')
@transaction.atomic
def record_go_live(http, work_id, *, body):
    actor = http.user
    work = require_line(actor, work_id, factory_go_live.DEFINITION)
    dossier, version, receipts, sent_record = current_signoff(actor, work)
    sent_record_id = body.get('sent_record_id')
    receipt_id = body.get('receipt_id')
    receipt = None
    active_sent = None
    if sent_record_id is not None:
        if not sent_record or sent_record.pk != sent_record_id or version.pk != body['version_id']:
            raise ValidationError('Choose the exact sent go-live document.')
        active_sent = sent_record
    else:
        receipt = next((row for row in receipts if row.pk == receipt_id), None)
        if not receipt or version.pk != body['version_id']:
            raise ValidationError('Choose the exact delivered report and current receipt.')
    case_revision = body['case_revision']
    pm_sig_id = body.get('pm_signature_id')
    client_sig_id = body.get('client_signature_id')
    if pm_sig_id is None:
        ev = add_evidence(actor, work.case_id, 'signature', f'PM go-live sign-off: {body["note"]}',
                          f'psl:go-live-pm-signoff:{dossier.pk}:{version.pk}', case_revision)
        pm_sig_id = ev.pk
        work.case.refresh_from_db(fields=['revision'])
        case_revision = work.case.revision
    if client_sig_id is None:
        ev = add_evidence(actor, work.case_id, 'signature', f'Client go-live sign-off: {body["note"]}',
                          f'psl:go-live-client-signoff:{dossier.pk}:{version.pk}', case_revision)
        client_sig_id = ev.pk
        work.case.refresh_from_db(fields=['revision'])
        case_revision = work.case.revision
    ids = {'PM': pm_sig_id, 'Client': client_sig_id}
    attestation = signer_attestation(actor, dossier, receipt, ids, body.get('signers'), sent_record=active_sent)
    record = factory_go_live.accept(actor, work.pk, body['expected_revision'], case_revision, version.pk,
                                    receipt.pk if receipt else None, ids['PM'], ids['Client'], body['note'],
                                    body.get('prior_acceptance_id'), attestation=attestation,
                                    mode=body.get('mode', 'fresh_signatures'),
                                    sent_record_id=active_sent.pk if active_sent else None)
    return recorded(work, record)


HANDOVER_STATUS = choice('received', 'gaps')


@endpoint(response=obj({**VERSIONS, 'can_publish': BOOLEAN, 'version_id': nullable(ID)}),
          summary='Check whether this person can publish the approved document to Support')
def support_publication(request, work_id):
    work = require_line(request.user, work_id, factory_handover.DEFINITION)
    version_id = None
    if can_control(request.user, work):
        try:
            version, _ = factory_handover.publication_candidate(work)
            version_id = version.pk
        except (ValidationError, PermissionDenied):
            pass
    return {'expected_revision': work.revision, 'case_revision': work.case.revision,
            'can_publish': version_id is not None, 'version_id': version_id}


@endpoint(method='POST', request=obj({**VERSIONS, 'version_id': ID}), response=RESPONSE, status=202,
          summary='Queue publication of the exact approved handover to the configured Support audience')
def publish_support(request, work_id, *, body):
    work = require_line(request.user, work_id, factory_handover.DEFINITION)
    publication = factory_handover.publish(request.user, work.pk, body['expected_revision'], body['case_revision'],
                                           body['version_id'])
    return recorded(work, publication)


@endpoint(response=obj({
    **VERSIONS, 'receipts': array(obj({'id': ID, 'can_acknowledge': BOOLEAN, 'status': nullable(HANDOVER_STATUS)})),
    'document': nullable(obj({'id': ID, 'title': TEXT, 'version': ID, 'sections': array(
        obj({'heading': TEXT, 'text': {'type': 'string'}})), 'supporting_records': array(PROOF, limit=2)})),
    'proofs': array(PROOF, limit=50),
}), summary='Read your exact Support handover receipts and acknowledgement controls')
def support_receipt(http, work_id):
    actor = http.user
    work = require_line(actor, work_id, factory_handover.DEFINITION)
    with limit_queries(350, deadline=monotonic() + 8):
        factory_handover.source(work, actor, current=False)
        version = factory_handover.document(work)
        _, own = factory_handover.receipt_state(work, version, recipient=actor)
        can_ack = bool(own and factory_handover.can_acknowledge(actor, work, version))
    document = None
    if own:
        require(actor, work.case, 'document.receive:internal')
        grants = {action for _, action in active_case_grants(actor, [work.case_id])}
        supporting = []
        if {'case.read', 'document.read'} <= grants:
            binding = version.deliverydocumentbinding
            supporting = proof_rows(public_evidence(work.case.evidence.filter(pk__in=[
                binding.data.get('support_document'), binding.data.get('escalation_document')
            ])).only('kind', 'version').order_by('pk'))
        document = {'id': version.pk, 'title': version.document.title, 'version': version.number,
                    'supporting_records': supporting,
                    'sections': [{'heading': part['heading'], 'text': part['text']}
                                 for part in own[0]['receipt'].payload['sections']]}
    records = public_evidence(work.case.evidence.all()).only('kind', 'version').order_by('-pk')[:50]
    return {'expected_revision': work.revision, 'case_revision': work.case.revision,
            'receipts': [{'id': row['receipt'].pk, 'can_acknowledge': can_ack,
                          'status': row['ack'].data['status'] if row['ack'] else None} for row in own],
            'document': document, 'proofs': proof_rows(records) if can_ack else []}


@endpoint(method='POST', request=obj({**VERSIONS, 'receipt_id': ID, 'evidence_id': ID, 'status': HANDOVER_STATUS, 'note': NOTE}),
          response=RESPONSE, summary='Let the actual Support recipient acknowledge the exact handover or record gaps')
def acknowledge_support(http, work_id, *, body):
    work = require_line(http.user, work_id, factory_handover.DEFINITION)
    require(http.user, work.case, 'delivery.support_receive')
    get_object_or_404(public_evidence(work.case.evidence.all()), pk=body['evidence_id'])
    record = factory_handover.acknowledge(http.user, work.pk, body['expected_revision'], body['case_revision'],
                                         body['receipt_id'], body['status'], body['evidence_id'], body['note'])
    return recorded(work, record)
