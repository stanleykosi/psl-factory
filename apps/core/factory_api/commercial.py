"""Exact client response witnesses and controlled signed-baseline adoption."""

from io import BytesIO

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from adapters import case_uploads
from adapters.commercial_rework import SOURCE_KINDS
from apps.agents.upload_views import upload_file
from apps.agents.pmo_document_checks import readback as document_readback
from apps.core.evidence_access import public_evidence
from apps.core.read_budget import limit_queries
from apps.core.services import event, lock_case
from apps.identity.factory_access import project_cases, readable_cases
from apps.identity.services import require
from apps.pmo import commercial as native, commercial_client_response as witness, commercial_rework, signatures, sow_sent
from apps.pmo.commercial_client_views import ResponseForm, revision_context, signature_form
from apps.pmo.commercial_models import BaselineAdoption, ClientResponse, CommercialCase
from apps.pmo.models import CommercialSignaturePacket
from apps.pmo.signature_exemptions import record_exemption
from apps.policy.signature_validators import SIGNATURES, VALUE

from .delivery import PROOF, proof_rows
from .pmo_document_checks import CHECKS
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, UUID, Problem, array, choice, endpoint, nullable, obj
from .proposal_discount import person


NOTE = {**TEXT, 'maxLength': 4000}
KEY = {**TEXT, 'maxLength': 100}
OPTION = obj({'id': ID, 'label': TEXT})
FILE = obj({'id': ID, 'name': TEXT, 'size': ID, 'sha256': TEXT})
OUTCOME = choice('signed', 'changes_requested', 'declined')
RECEIVED_VIA = choice('email', 'whatsapp', 'call', 'portal', 'in_person', 'other')
CHANNEL_EVENT = 'delivery.progress.commercial_response_channel'
RESPONSE = obj({'id': ID, 'evidence_id': ID, 'revision_id': ID, 'receipt_id': ID, 'kind': TEXT})
WITNESS = obj({'id': ID, 'response_id': ID, 'client_name': TEXT, 'client_title': nullable(TEXT), 'outcome': OUTCOME,
               'responded_at': DATETIME, 'received_via': nullable(RECEIVED_VIA)})
ADOPTION = obj({'id': ID, 'revision_id': ID, 'finance_intake_id': nullable(ID), 'current': BOOLEAN})
PACKET = obj({'id': ID, 'revision_id': nullable(ID), 'sow': TEXT, 'prd': TEXT, 'contract': TEXT, 'authenticity': TEXT})
RESULT = obj({'case_revision': REVISION, 'record_ids': array(ID, limit=50)})
SENT_HOW = choice(*sow_sent.HOW)
# 8 Dec 2026: how the current SOW version reached the client: the factory's own delivery, or the PM's record that they sent it.
SENT = obj({'kind': choice('factory', 'pm'), 'receipt_id': nullable(ID), 'record_id': nullable(ID), 'to': TEXT, 'how': nullable(SENT_HOW),
            'how_label': nullable(TEXT), 'where': nullable(TEXT), 'sent_on': TEXT, 'by': nullable(TEXT), 'recorded_at': DATETIME,
            'proof': nullable(obj({'id': ID, 'name': TEXT}))})
SOW_SEND = obj({'version_id': nullable(ID), 'mode': choice('factory', 'manual'), 'sent': nullable(SENT), 'can_record': BOOLEAN,
                'record_reason': nullable(TEXT), 'prefill': obj({'how': nullable(SENT_HOW), 'where': nullable(TEXT)})})


def send_state(actor, case):
    """Whether the SOW reached the client and how: the factory's receipt, the PM's record, or not yet (8 Dec 2026)."""
    version = sow_sent.current_version(case)
    found = sow_sent.delivered(version) if version else None
    sent = None
    if found and found[0] == 'factory':
        receipt = found[1]
        sent = {'kind': 'factory', 'receipt_id': receipt.pk, 'record_id': None, 'to': person(receipt.recipient), 'how': None, 'how_label': None,
                'where': None, 'sent_on': timezone.localtime(receipt.created_at).date().isoformat(), 'by': None,
                'recorded_at': receipt.created_at, 'proof': None}
    elif found:
        row = found[1]
        sent = {'kind': 'pm', 'receipt_id': None, 'record_id': row.pk, 'to': row.sent_to, 'how': row.how, 'how_label': sow_sent.HOW[row.how],
                'where': row.where or None, 'sent_on': row.sent_on.isoformat(), 'by': person(row.actor), 'recorded_at': row.created_at,
                'proof': {'id': row.proof_id, 'name': row.proof.name} if row.proof_id else None}
    reason = sow_sent.why_not(actor, case, version)
    return {'version_id': version.pk if version else None, 'mode': 'factory' if sow_sent.sending_set_up(case) else 'manual', 'sent': sent,
            'can_record': reason is None, 'record_reason': reason, 'prefill': sow_sent.prefill(case)}


def project(actor, case_id):
    case = get_object_or_404(project_cases(actor), pk=case_id, kind='project')
    witness.readable(actor, case)
    return case


def file_value(row):
    return {'id': row.pk, 'name': row.name, 'size': row.size, 'sha256': row.sha256}


def signature_response(actor, case, response_id, *, recheck=None):
    response = get_object_or_404(ClientResponse.objects.select_related('evidence', 'revision__dossier'),
                                 revision__dossier__case=case, pk=response_id)
    if response.revision.dossier.current_id != response.revision_id:
        # A proposal is not an adoption. A signed baseline may be rechecked while
        # a successor is drafted, but neither its approval nor its sources may move.
        stale = Problem(409, 'stale_version', 'Choose the response to the current statement of work.')
        if recheck is None:
            raise stale
        require(actor, case, 'baseline.sign')
        try:
            baseline, use = signatures.baseline_use(case)
            signatures.current_baseline_documents(case, baseline, use)
        except ValidationError:
            raise stale from None
        if (not use.adoption_id or use.adoption.response_id != response.pk
                or use.packet.revision_id != response.revision_id
                or use.packet.sources['prd']['id'] != recheck['prd_id']
                or use.packet.signatures != recheck['signatures']):
            raise stale
    if response.kind != 'signed':
        raise Problem(422, 'invalid_input', 'Select the actual signed client response.')
    witness.current_for_signature(actor, case, response.evidence, response.revision_id)
    return response


@endpoint(response=obj({'case_revision': REVISION, 'current_revision_id': nullable(ID), 'can_record': BOOLEAN,
    'receipts': array(OPTION, limit=50), 'owned_files': array(FILE, limit=50),
    'witness': nullable(WITNESS), 'witness_files': array(FILE, limit=50),
    'parties': array(obj({'reference': TEXT, 'label': TEXT})), 'responses': array(RESPONSE, limit=25),
    'packet': nullable(PACKET), 'signature_proofs': array(PROOF, limit=50), 'requirements': array(PROOF, limit=50),
    'adoption': nullable(ADOPTION), 'revision_drafts': array(OPTION, limit=25), 'sow_send': SOW_SEND,
    'document_checks': CHECKS}, optional=('document_checks',)),
    summary='Read current delivered versions, private witness proof, signature choices and verified baseline handoff')
def desk(request, case_id):
    actor = request.user
    case = project(actor, case_id)
    with limit_queries(1400):
        dossier = CommercialCase.objects.select_related('current').filter(case=case).first()
        revision = dossier.current if dossier else None
        try:
            witness.witness(actor, case)
        except (PermissionDenied, ValidationError):
            can_record = False
        else:
            can_record = True
        form = ResponseForm(actor=actor, case=case, revision=revision) if can_record else None
        receipts = [{'id': row.pk, 'label': form.fields['receipt'].label_from_instance(row)}
                    for row in form.fields['receipt'].queryset] if form else []
        owned_files = [file_value(row) for row in form.fields['proofs'].queryset] if form else []
        parties = [{'reference': key, 'label': label} for key, label in form.fields['party_ref'].choices if key] if form else []
        metadata = witness.latest(case)
        observed, files, revisions = None, [], []
        if metadata:
            try:
                value, response = witness.read(actor, case, metadata)
                files = witness.proof_rows(actor, case, metadata)
            except (PermissionDenied, ValidationError):
                pass
            else:
                channel = case.audit.filter(action=CHANNEL_EVENT, data__witness_id=metadata.pk).values_list(
                    'data__channel', flat=True).first()
                observed = {'id': metadata.pk, 'response_id': response.pk, **{
                    key: value[key] for key in ('client_name', 'outcome', 'responded_at')},
                    'client_title': value.get('client_title'), 'received_via': channel}
                if can_record and value['outcome'] == 'changes_requested' and metadata.created_by_id == actor.pk and case.synthetic:
                    form_data = revision_context(actor, case, metadata, files)
                    draft_form = form_data.get('form')
                    if draft_form:
                        revisions = [{'id': int(pk), 'label': label} for pk, label in draft_form.fields['job'].choices if pk][:25]
        current_rows = ClientResponse.objects.filter(revision=revision).select_related('evidence').defer('note', 'evidence__body').order_by('-pk')[:25]
        responses = [{'id': row.pk, 'evidence_id': row.evidence_id, 'revision_id': row.revision_id,
                      'receipt_id': row.receipt_id, 'kind': row.kind} for row in current_rows
                     if witness.source_note_visible(actor, case, row.evidence.source)]
        adoption = BaselineAdoption.objects.filter(revision=revision).select_related('signedbaselineintake').first()
        adoption_value, packet_value, proof_choices, requirement_choices = None, None, [], []
        if adoption and any(row['id'] == adoption.response_id for row in responses):
            current = False
            try:
                signatures.assert_current_signed_baseline(case)
            except (PermissionDenied, ValidationError):
                pass
            else:
                current = True
            intake = getattr(adoption, 'signedbaselineintake', None)
            adoption_value = {'id': adoption.pk, 'revision_id': adoption.revision_id,
                              'finance_intake_id': intake.pk if intake else None, 'current': current}
        if can_record:
            try:
                require(actor, case, 'baseline.sign')
            except PermissionDenied:
                pass
            else:
                packet = signatures.latest(case)
                if packet:
                    packet_value = {'id': packet.pk, 'revision_id': packet.revision_id, **signatures.packet_status(packet)}
                signed = next((row for row in responses if row['kind'] == 'signed'), None)
                if signed:
                    controls = signature_form(case, ClientResponse.objects.get(pk=signed['id']))
                    proof_choices = proof_rows(public_evidence(controls.fields['prd_signature'].queryset).order_by('-pk')[:50])
                    requirement_choices = proof_rows(public_evidence(controls.fields['prd'].queryset).order_by('-pk')[:50])
    return {'case_revision': case.revision, 'current_revision_id': revision.pk if revision else None, 'can_record': can_record,
            'receipts': receipts, 'owned_files': owned_files, 'witness': observed, 'witness_files': list(map(file_value, files)),
            'document_checks': document_readback(actor, witness=metadata) if observed else [],
            'parties': parties, 'responses': responses, 'packet': packet_value, 'signature_proofs': proof_choices,
            'requirements': requirement_choices, 'adoption': adoption_value, 'revision_drafts': revisions,
            'sow_send': send_state(actor, case)}


FIELDS = {
    'witness': {'revision_id': ID, 'receipt_id': nullable(ID), 'client_name': {**TEXT, 'maxLength': 160}, 'responded_at': DATETIME,
                'outcome': OUTCOME, 'genuine': {'const': True}, 'proof_ids': array(ID, limit=50), 'note': NOTE,
                'operation_key': UUID, 'predecessor_id': nullable(ID), 'party_ref': nullable(KEY),
                'received_via': RECEIVED_VIA, 'client_title': {**TEXT, 'maxLength': 160}, 'sent_id': nullable(ID)},
    'sow_sent': {'version_id': ID, 'sent_to': {**TEXT, 'maxLength': 160}, 'how': SENT_HOW, 'where': {**TEXT, 'maxLength': 300},
                 'sent_on': {'type': 'string', 'format': 'date'}, 'proof_id': nullable(ID), 'operation_key': UUID},
    'signatures': {'response_id': ID, 'prd_id': ID, 'signatures': SIGNATURES, 'note': NOTE,
                   'operation_key': KEY, 'predecessor_id': nullable(ID)},
    'adopt': {'response_id': ID},
    'reaffirm': {'packet_id': ID},
    'internal_exemption': {'prd_id': ID, 'note': NOTE, 'operation_key': KEY, 'predecessor_id': nullable(ID)},
    'signature_policy': {'value': VALUE, 'evidence_id': ID, 'effective_from': DATETIME},
    'review_changes': {'witness_id': ID},
    'save_revision': {'witness_id': ID, 'job_id': ID, 'sources': obj(dict.fromkeys(SOURCE_KINDS, nullable(ID))),
                      'scope': {**TEXT, 'maxLength': 20000}, 'note': NOTE, 'confirmed': {'const': True},
                      'operation_key': UUID, 'predecessor_id': nullable(ID)},
    'prepare_revision': {'draft_id': ID},
}
ACTIONS = {'oneOf': [obj({'action': {'const': key}, 'case_revision': REVISION, **fields},
                         optional=('received_via', 'client_title', 'sent_id') if key == 'witness' else ('where',) if key == 'sow_sent' else ())
                     for key, fields in FIELDS.items()]}


@endpoint(method='POST', request=ACTIONS, response=RESULT, status=201,
    summary='Capture actual commercial response, review changes, record separate signatures, or adopt the exact signed baseline')
@transaction.atomic
def command(request, case_id, *, body):
    actor = request.user
    case = project(actor, case_id)
    expected = body['case_revision']
    action = body['action']
    if action == 'witness':
        row, _ = witness.record(actor, case.pk, body['revision_id'], body['receipt_id'], body['client_name'],
            parse_datetime(body['responded_at']), body['outcome'], body['genuine'], body['proof_ids'], body['note'],
            body['operation_key'], expected, body['predecessor_id'], body['party_ref'], body.get('client_title'), body.get('sent_id'))
        if 'received_via' in body:
            prior = case.audit.filter(action=CHANNEL_EVENT, data__witness_id=row.pk).values_list('data__channel', flat=True).first()
            if prior and prior != body['received_via']:
                raise Problem(409, 'idempotency_conflict', 'The original response has a different recorded channel.')
            if prior is None:
                event(actor, case, CHANNEL_EVENT, witness_id=row.pk, channel=body['received_via'])
    elif action == 'sow_sent':
        row = sow_sent.record(actor, case.pk, body['version_id'], body['sent_to'], body['how'], body.get('where', ''),
                              parse_date(body['sent_on']), body['proof_id'], body['operation_key'], expected)
    elif action in ('signatures', 'adopt'):
        case = lock_case(actor, case.pk, 'commercial.response', expected)
        response = signature_response(actor, case, body['response_id'], recheck=body if action == 'signatures' else None)
        if action == 'signatures':
            supplied = body['signatures']
            if supplied.get('sow', {}).get('evidence_id', response.evidence_id) != response.evidence_id:
                raise Problem(422, 'invalid_input', 'Use the exact statement-of-work signature from the selected response.')
            row = signatures.capture_packet(actor, case.pk, body['prd_id'], supplied, body['note'],
                body['operation_key'], expected, response.revision_id, body['predecessor_id'])
        else:
            row = native.adopt_signed(actor, case.pk, response.revision_id, response.pk, expected)
    elif action == 'reaffirm':
        get_object_or_404(CommercialSignaturePacket, case=case, pk=body['packet_id'])
        row = signatures.reaffirm_baseline(actor, case.pk, body['packet_id'], expected)
    elif action == 'internal_exemption':
        row = record_exemption(actor, case.pk, body['prd_id'], body['note'], body['operation_key'], expected, body['predecessor_id'])
    elif action == 'signature_policy':
        row = signatures.draft_contract(actor, case.pk, body['value'], body['evidence_id'],
                                        parse_datetime(body['effective_from']), expected)
    elif action == 'review_changes':
        jobs = commercial_rework.ask_agent(actor, case.pk, body['witness_id'], expected)
        return {'case_revision': case.revision, 'record_ids': [job.pk for job in jobs]}
    elif action == 'save_revision':
        row = commercial_rework.capture(actor, case.pk, body['witness_id'], body['job_id'], body['sources'], body['scope'],
            body['note'], body['confirmed'], body['operation_key'], expected, body['predecessor_id'])
    else:
        row = commercial_rework.prepare_revision(actor, case.pk, body['draft_id'], expected)
    case.refresh_from_db(fields=['revision'])
    return {'case_revision': case.revision, 'record_ids': [row.pk]}


@endpoint(method='POST', request=obj({'case_revision': REVISION, 'file': {'type': 'string', 'format': 'binary'}}),
    response=FILE, status=201, multipart=True, summary='Upload private evidence for a witnessed client response')
@transaction.atomic
def upload(request, case_id):
    actor = request.user
    case = project(actor, case_id)
    witness.witness(actor, case)
    try:
        expected = int(request.POST['case_revision'])
    except (ValueError, TypeError):
        raise Problem(422, 'invalid_input', 'Use the current project revision.') from None
    lock_case(actor, case.pk, 'commercial.response', expected)
    return file_value(upload_file(actor, case, request.FILES['file']))


@endpoint(response={'type': 'string', 'format': 'binary'}, media_type='application/octet-stream',
    summary='Download only a private file cited by this exact authorised client response')
def download(request, case_id, evidence_id, upload_id):
    case = project(request.user, case_id)
    evidence = get_object_or_404(case.evidence.defer('body'), pk=evidence_id)
    rows = witness.proof_rows(request.user, case, evidence)
    file = next((row for row in rows if row.pk == upload_id), None)
    if file is None:
        raise PermissionDenied
    try:
        body = case_uploads.read(file)
    except OSError:
        raise Problem(503, 'source_unavailable', 'The private file is temporarily unavailable.') from None
    return FileResponse(BytesIO(body), as_attachment=True, filename=file.name, content_type='application/octet-stream')


@endpoint(response={'type': 'string', 'format': 'binary'}, media_type='application/octet-stream',
    summary='Download the proof file the PM kept with a recorded send of the SOW')
def sent_proof(request, case_id, record_id):
    case = project(request.user, case_id)
    row = get_object_or_404(sow_sent.SowSentRecord.objects.select_related('proof'), pk=record_id, case=case)
    witness.readable(request.user, case)
    if row.proof is None or (row.actor_id != request.user.pk and not _can_read_proof(request.user, case)):
        raise PermissionDenied
    try:
        body = case_uploads.read(row.proof)
    except OSError:
        raise Problem(503, 'source_unavailable', 'The private file is temporarily unavailable.') from None
    return FileResponse(BytesIO(body), as_attachment=True, filename=row.proof.name, content_type='application/octet-stream')


def _can_read_proof(actor, case):
    require(actor, case, 'commercial.proof.read')
    return True


SENDING = obj({'set_up': BOOLEAN, 'recipients': array(TEXT, limit=20), 'retention_days': nullable(ID), 'summary': TEXT, 'can_edit': BOOLEAN,
               'missing': array(TEXT, limit=4)})


@endpoint(response=SENDING, summary="Read whether sending the SOW to the client is set up for a project: its recipients and its storage and retention rule")
def sending(request, case_id):
    """8 Dec 2026: sending is optional. Not set up means the project's PM records when the SOW was sent. Editing the two policy components
    goes through their own draft, validation and activation (guide/10-POLICY-CONFIGURATION.md); this read only says where they stand."""
    from django.contrib.auth import get_user_model
    from apps.policy.services import reference_values, resolve
    case = get_object_or_404(readable_cases(request.user), pk=case_id)
    require(request.user, case, 'policy.read')
    missing, names, days = [], [], None
    recipients = resolve(sow_sent.RECIPIENTS, case)
    storage = resolve(sow_sent.STORAGE, case)
    if recipients.status != 'ACTIVE':
        missing.append('Who receives the SOW')
    else:
        rows = [r for r in reference_values(recipients.configuration) if r.get('audience') == 'client']
        users = get_user_model().objects.filter(pk__in=[r['user_id'] for r in rows])
        names = sorted({person(u) for u in users})
        if not names:
            missing.append('Who receives the SOW')
    if storage.status != 'ACTIVE':
        missing.append('How long the sent SOW is kept')
    else:
        days = reference_values(storage.configuration)[0].get('retention_days')
    on = not missing
    return {'set_up': on, 'recipients': names, 'retention_days': days if on else None, 'missing': missing, 'can_edit': False,
            'summary': 'The factory sends the SOW to the client.' if on else 'Not set up. The project’s PM records when the SOW is sent.'}
