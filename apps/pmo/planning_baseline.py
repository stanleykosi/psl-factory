"""Line 5 (9 Dec 2026, design engineer decision, PSL to confirm): the project's baseline from Costing's own records.

The agreed baseline is the plan, the costing and the statement of work the client signed. Costing already holds every one of
them, and its PM, PMO Lead, Finance and CEO approvals; nothing is approved a second time here. Tola proposes the baseline from
those records and shows what each part rests on; the PM confirms the two places in the client's signed document where the SOW and
the PRD were signed; the existing adoption (`commercial.adopt_signed`) then makes it the project's baseline. Where PSL has not
set who may sign for the client and how, the step holds in plain words and nothing is invented.
"""
import json
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils.dateparse import parse_datetime

from apps.core.models import Case, Evidence
from apps.core.services import add_evidence, lock_case
from apps.identity.services import can, require
from apps.policy.services import PolicyHold, active_component, reference_values

from apps.policy import client_signature

from . import commercial, commercial_client_response as client_response, signatures
from .models import Baseline, CommercialCase

DONE, WAITING, HELD = 'done', 'waiting', 'held'
SIGNATURE_RULES = 'PSL has not yet set who may sign for the client and how a signature is recorded, so the baseline cannot be agreed. Ask the process owner to set the client signature rules.'


def _step(key, label, state, detail):
    return {'key': key, 'label': label, 'state': state, 'detail': detail}


def _current(case):
    dossier = CommercialCase.objects.filter(case=case).select_related('current').first()
    return dossier.current if dossier else None


def _rules(case):
    """(rules, held message): the owner-supplied client signature contract, when it is in force and requires signatures."""
    try:
        rules = reference_values(active_component('D11.client_signature_contract', case))[0]
    except (PolicyHold, ValidationError, PermissionDenied):
        return None, SIGNATURE_RULES
    if rules['signature_requirement'] != 'required' or not rules['parties'] or not rules['methods']:
        return None, SIGNATURE_RULES
    return rules, ''


def _prd(case):
    return case.evidence.filter(kind='prd').order_by('-version').first()


def read(actor, case):
    """Tola's baseline proposal and what stands between it and agreement; None when the project has no costing proposal."""
    revision = _current(case)
    baseline = Baseline.objects.filter(case=case).first()
    if baseline and baseline.signed_id:
        return {'state': 'adopted', 'revision': revision.number if revision else None, 'steps': [], 'sources': [],
                'can_agree': False, 'methods': [], 'signer': None, 'held': ''}
    if revision is None:
        return None
    sources = [{'label': label, 'evidence_id': revision.sources[key]}
               for key, label in [('plan', 'Plan'), ('costing', 'Costing'), ('sow', 'Statement of work')] if revision.sources.get(key)]
    steps = []
    try:
        commercial.valid_approvals(revision)
        steps.append(_step('approved', 'Costing and SOW approved', DONE, 'The PM, PMO Lead, Finance and CEO approved this exact proposal in Costing.'))
    except (ValidationError, PermissionDenied) as exc:
        steps.append(_step('approved', 'Costing and SOW approved', WAITING, '; '.join(exc.messages) if isinstance(exc, ValidationError) else 'Approvals are outside your access.'))
    response = revision.responses.order_by('-pk').first()
    signed = response is not None and response.kind == 'signed'
    steps.append(_step('signed', 'Client signed the SOW', DONE if signed else WAITING,
                       'The client’s signed response is recorded.' if signed else 'The client has not signed this statement of work yet; record their response in Costing.'))
    rules, held = _rules(case)
    signer, methods, named, title, agreed_on = None, [], False, None, None
    metadata = value = None
    if signed:
        try:
            metadata = client_response.current_for_signature(actor, case, response.evidence, revision.pk)
            value = client_response.read(actor, case, metadata)[0] if metadata is not None else None
        except (ValidationError, PermissionDenied) as exc:
            steps.append(_step('rules', 'Who signed for the client', HELD, '; '.join(exc.messages) if isinstance(exc, ValidationError) else 'The signed response is outside your access.'))
            value = False
    if value is False:
        pass
    elif not signed:
        if rules is None and not client_signature.available(case):
            steps.append(_step('rules', 'Who signed for the client', HELD, held))
        else:
            steps.append(_step('rules', 'Who signed for the client', WAITING, 'Checked once the client has signed.'))
    elif value is None:
        steps.append(_step('rules', 'Who signed for the client', HELD, 'The client’s signed response is not recorded in the current form. Record it again in Costing.'))
    else:
        signer, title, agreed_on = value['client_name'], value.get('client_title'), (value.get('responded_at') or '')[:10] or None
        if rules is None and client_signature.available(case):
            methods = list(client_signature.METHODS)
            steps.append(_step('rules', 'Who signed for the client', DONE, f'{signer}, as you recorded on Costing. The company rule: the signer you name, by email or signed PDF.'))
        elif rules is None:
            steps.append(_step('rules', 'Who signed for the client', HELD, held))
        else:
            party = next((p for p in rules['parties'] if 'sow' in p['documents'] and 'prd' in p['documents']
                          and (p['party_ref'] == value.get('party_ref') or p['party_ref'] == client_signature.SIGNER_REF)), None)
            if party is None:
                steps.append(_step('rules', 'Who signed for the client', HELD,
                                   'The client’s signed response does not name an owner-confirmed signer of both the SOW and the PRD. Correct the response in Costing.'))
            else:
                methods, named = list(rules['methods']), value.get('party_ref') == party['party_ref']
                steps.append(_step('rules', 'Who signed for the client', DONE, f'{signer}, as you recorded on Costing.'))
    prd = _prd(case)
    requirements = case.evidence.filter(pk=revision.sources.get('requirements')).first()
    if prd is not None:
        steps.append(_step('prd', 'Product requirements (PRD)', DONE, 'The PRD is recorded on the project.'))
        sources.append({'label': 'Product requirements', 'evidence_id': prd.pk})
    elif requirements is not None:
        steps.append(_step('prd', 'Product requirements (PRD)', DONE, 'The requirements that Costing priced are recorded as the PRD when you confirm.'))
        sources.append({'label': 'Requirements (becomes the PRD)', 'evidence_id': requirements.pk})
    else:
        steps.append(_step('prd', 'Product requirements (PRD)', WAITING, 'No requirements document is on the project.'))
    ready = all(s['state'] == DONE for s in steps)
    held_message = next((s['detail'] for s in steps if s['state'] == HELD), '')
    return {'state': 'ready' if ready else 'held' if held_message else 'not_ready', 'revision': revision.number, 'steps': steps,
            'sources': sources, 'can_agree': bool(ready and can(actor, case, 'baseline.sign')), 'methods': methods,
            'signer': signer, 'signer_named': named, 'signer_title': title, 'agreed_on': agreed_on, 'held': held_message}


@transaction.atomic
def agree(actor, case_id, expected, method, sow_locator, prd_locator, signer_name=None):
    """The PM confirms Tola's proposal: the signed SOW becomes the project's agreed baseline."""
    case = lock_case(actor, case_id, 'baseline.sign', expected)
    require(actor, case, 'baseline.sign')
    require(actor, case, 'commercial.response')
    view = read(actor, case)
    if view is None or view['state'] == 'adopted':
        raise ValidationError('The baseline is already agreed.' if view else 'There is no costing proposal to agree yet.')
    if view['state'] != 'ready':
        raise ValidationError(view['held'] or next(s['detail'] for s in view['steps'] if s['state'] != DONE))
    if method not in view['methods']:
        raise ValidationError('Choose how the client signed.')
    sow_locator, prd_locator = (sow_locator or '').strip(), (prd_locator or '').strip()
    revision = _current(case)
    response = revision.responses.order_by('-pk').first()
    if method == 'email':
        # Agreed by email there is no page to point at: the places are the signed SOW Costing recorded and the PRD recorded with it.
        sow_locator = sow_locator or f'Signed SOW as recorded in Costing (client response {response.evidence_id})'
        prd_locator = prd_locator or f'PRD recorded with the baseline (agreed by email, client response {response.evidence_id})'
    if not sow_locator or not prd_locator or sow_locator == prd_locator:
        raise ValidationError('Say where in the signed document the SOW and the PRD were each signed; the two places must differ.')
    name = (signer_name or '').strip() or view['signer']
    if not name or len(name) > 160:
        raise ValidationError('Name the person who signed for the client.')
    rules, _ = _rules(case)
    if rules is None:
        client_signature.put_in_force(case)
        rules, _ = _rules(case)
    fresh = lambda: Case.objects.get(pk=case.pk).revision
    metadata = client_response.current_for_signature(actor, case, response.evidence, revision.pk)
    value = client_response.read(actor, case, metadata)[0]
    slot = next(p for p in rules['parties'] if 'sow' in p['documents'] and 'prd' in p['documents']
                and (p['party_ref'] == value.get('party_ref') or p['party_ref'] == client_signature.SIGNER_REF))
    if value.get('party_ref') != slot['party_ref'] or value['client_name'] != name:
        # The same client response, recorded again with the signer the PM names; its proof files and send stay as they were.
        _, response = client_response.record(
            actor, case.pk, revision.pk, value['receipt'], name, parse_datetime(value['responded_at']), 'signed', True,
            [pin['id'] for pin in value['proofs']], 'The PM named the client signer when agreeing the baseline.', uuid4(), fresh(),
            predecessor=metadata.pk, party_ref=slot['party_ref'], client_title=value.get('client_title'), sent_id=value.get('sent_record'))
        metadata = client_response.current_for_signature(actor, case, response.evidence, revision.pk)
    party_ref = slot['party_ref']
    prd = _prd(case)
    if prd is None:
        requirements = case.evidence.get(pk=revision.sources['requirements'])
        prd = add_evidence(actor, case.pk, 'prd', requirements.body, f'psl:prd-from-requirements:{requirements.pk}')
    one = lambda locator: {'evidence_id': response.evidence_id, 'party_ref': party_ref, 'method': method, 'locator': locator, 'human_verified': True}
    previous = signatures.latest(case)
    note = ('Baseline agreed from the costing the PM, PMO Lead, Finance and CEO approved and the SOW the client signed; '
            'the PM confirmed where each document was signed.')
    signatures.capture_packet(actor, case.pk, prd.pk, {'sow': one(sow_locator), 'prd': one(prd_locator)}, note,
                              f'baseline-{revision.pk}-{(previous.pk if previous else 0)}', fresh(), revision.pk, previous.pk if previous else None)
    return commercial.adopt_signed(actor, case.pk, revision.pk, response.pk, fresh())
