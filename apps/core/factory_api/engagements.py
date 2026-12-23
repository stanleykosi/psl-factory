"""Source-owned engagement, assignment and exact Planning registration handoff."""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.core.models import ClientContactRevision
from apps.core.presentation import workspace_name
from apps.core.read_budget import limit_queries
from apps.identity.services import can, effective_actions, require
from apps.pmo import engagement, engagement_details
from apps.pmo.engagement_forms import PROOFS
from apps.pmo.sow_document import client_of, signed_billing_stages, signed_price
from apps.policy.document_validators import ROLES
from apps.policy.engagement_validators import REGISTER
from apps.policy.services import active_component, reference_values
from apps.workflows import factory_engagement as workflow

from .commands import require_line
from .delivery import NOTE, PROOF, proof_rows, recorded
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, array, choice, endpoint, nullable, obj
from .intake import KEY, start_projects
from .intake_sources import positive_id
from .reviews import VERSIONS
from .work import WORK_RESULT


ROUTE = choice('A', 'B', 'C')
REFERENCE = {**TEXT, 'maxLength': 120}
ROLE = choice(*ROLES)
DATE = {'type': 'string', 'format': 'date'}
CAPTURE = obj({'id': ID, 'route': ROUTE, 'reference': TEXT, 'evidence_id': ID, 'rfp_disposition_id': nullable(ID)})
SHARED = {'key': KEY, 'evidence_id': ID}
# One form for the PM (8 Dec 2026, D-236): the project details may travel with the registration.
# 10 Dec 2026 (finding 40): the PM may add the primary contact on this form instead of the client page. The email is required here;
# the contact's evidence is the engagement's own source, taken by the server.
NEW_CONTACT = obj({'client_name': {**TEXT, 'maxLength': 160}, 'name': {**TEXT, 'maxLength': 160}, 'role': {'type': 'string', 'maxLength': 100},
                   'email': {**TEXT, 'maxLength': 254}})
DETAILS_INPUT = obj({'capture_id': ID, 'reference': REFERENCE, 'plan_id': ID, 'evidence_id': ID, 'checked': {'const': True},
                     'planned_start': nullable(DATE), 'contact_id': nullable(ID), 'brief': {'type': 'string', 'maxLength': 2000},
                     'contact': NEW_CONTACT},
                    optional=('brief', 'contact'))
COMMANDS = {
    'assign': {**SHARED, 'role': ROLE, 'pm_id': ID},
    'details': {**SHARED, 'capture_id': ID, 'reference': REFERENCE, 'plan_id': ID, 'checked': {'const': True},
                'planned_start': nullable(DATE), 'contact_id': nullable(ID), 'brief': {'type': 'string', 'maxLength': 2000}, 'contact': NEW_CONTACT},
    'register': {**SHARED, 'role': ROLE, 'value': REFERENCE, 'plan_id': ID, 'details_id': nullable(ID), 'details': DETAILS_INPUT},
    'reassess': {'capture_id': nullable(ID), 'reason': {**NOTE, 'maxLength': 2000}},
}
DETAILS = obj({'id': ID, 'reference': TEXT, 'plan_id': ID, 'evidence_id': ID, 'planned_start': nullable(DATE),
               'contact_id': nullable(ID), 'brief': {'type': 'string'}})
LINK = obj({'label': TEXT, 'url': TEXT})
# 10 Dec 2026 (L04 stations): what the station boards show that the server already holds. The contact and client name are the project
# contact's (read only by the people who may manage the engagement); the contract total is the signed SOW's (finance readers only).
CONTACT = obj({'id': ID, 'name': TEXT, 'role': TEXT, 'client_name': TEXT, 'email': {'type': 'string'}})
STEP = obj({'at': DATETIME, 'by': TEXT})


def registration_needs(case):
    """What registering this project needs, said before anyone submits: a live project needs all three (PMO standard of
    2 Dec 2026); otherwise the project-identifiers rule's own required details."""
    if not case.synthetic:
        return {'planned_start': True, 'brief': True, 'client_contact': True}
    try:
        required = reference_values(active_component(REGISTER, case))[0].get('required_details') or {}
    except (PermissionDenied, ValidationError):
        required = {}
    return {'planned_start': bool(required.get('planned_start')), 'brief': False, 'client_contact': bool(required.get('client_contact'))}


def capture_projection(case, pk=None):
    try:
        capture = workflow.capture_current(case, pk)
    except (PermissionDenied, ValidationError):
        return None
    return {'id': capture.pk, 'route': capture.data['route'], 'reference': capture.data['reference'],
            'rfp_disposition_id': capture.data['rfp_disposition'], 'evidence_id': capture.evidence_id}


@endpoint(response=obj({'revision': REVISION, 'capture': nullable(CAPTURE), 'sources': array(PROOF, limit=30),
                        'won_dispositions': array(ID, limit=30),
                        'won_bids': array(obj({'id': ID, 'reference': TEXT, 'decided_on': DATE, 'evidence_id': nullable(ID)}), limit=30),
                        'next_before': nullable(ID)}), query={'before': ID},
          summary='Read exact engagement source options and the current captured original')
def options(request, case_id):
    actor = request.user
    case = get_object_or_404(start_projects(actor, workflow.DEFINITION), pk=case_id)
    workflow.readable(actor, case, 'factory.start')
    before = positive_id(request, 'before')
    evidence = public_evidence(case.evidence.filter(kind__in=['engagement_source', 'product_input', 'rfp_outcome']))
    if before:
        evidence = evidence.filter(pk__lt=before)
    rows = list(evidence.only('id', 'kind', 'version').order_by('-pk')[:31])
    won = []
    if can(actor, case, 'rfp.read'):
        won = list(engagement.won_dispositions(case).select_related('rfp', 'outcome').order_by('-pk')[:30])
    shown = {row.pk for row in rows[:30]}
    bids = [{'id': row.pk, 'reference': row.rfp.reference, 'decided_on': timezone.localtime(row.outcome.observed_at).date(),
             'evidence_id': row.outcome.evidence_id if row.outcome.evidence_id in shown else None} for row in won]
    return {'revision': case.revision, 'capture': capture_projection(case), 'sources': proof_rows(rows[:30]),
            'won_dispositions': [row.pk for row in won], 'won_bids': bids, 'next_before': rows[29].pk if len(rows) > 30 else None}


@endpoint(response=obj({**VERSIONS, 'capture': nullable(CAPTURE), 'assignment_id': nullable(ID),
    'registration_id': nullable(ID), 'planning_work_id': nullable(ID), 'planning_receipt_id': nullable(ID),
    'planning_packet_id': nullable(ID), 'finding': {'type': 'string'}, 'actions': array(choice(*COMMANDS)),
    'assignment_automatic': BOOLEAN, 'assignment_roles': array(ROLE), 'registration_roles': array(ROLE),
    'managers': array(obj({'id': ID, 'name': TEXT}), limit=30), 'source_proofs': array(PROOF, limit=35),
    'project': LINK, 'planning': nullable(LINK),
    'packet_sources': array(obj({'key': choice('scope', 'price', 'plan'), 'label': TEXT,
                                 'evidence_id': nullable(ID), 'url': nullable(TEXT)}), limit=3),
    'details': nullable(DETAILS), 'project_contact_id': nullable(ID), 'request_source_id': nullable(ID),
    'registration_needs': obj({'planned_start': BOOLEAN, 'brief': BOOLEAN, 'client_contact': BOOLEAN}),
    'project_name': TEXT, 'client_name': nullable(TEXT), 'contact': nullable(CONTACT), 'contract_total': nullable(TEXT), 'contract_currency': nullable(TEXT), 'billing_stage_count': nullable({'type': 'integer', 'minimum': 0}),
    'pm': nullable(obj({'name': TEXT, 'role': TEXT})), 'steps': obj({'details': nullable(STEP), 'assignment': nullable(STEP), 'registration': nullable(STEP)})},
    optional=('request_source_id',)),
    summary='Read the exact engagement assignment, registration inputs and Planning handoff')
def detail(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, workflow.DEFINITION)
    case = work.case
    with limit_queries(900):
        native = workflow.projection(actor, work)
        capture = capture_projection(case, native['capture']) if native['capture'] else None
        grants = effective_actions(actor, case, ('planning.read', 'engagement.capture', 'factory.manage', 'finance.read'))
        prefix = f'/api/v1/projects/{case.pk}'
        link_to_planning = {'label': 'Project planning', 'url': f'{prefix}/planning'} if 'planning.read' in grants else None
        live = not (work.cancel_requested or work.status in ('verified', 'cancelled', 'followup_needed'))
        latest_assignment = engagement.latest(case, 'assignment') if native['assignment'] else None
        automatic = bool(latest_assignment and latest_assignment.pk == native['assignment'] and latest_assignment.data.get('automatic'))
        # A PM recorded from the project's one current appointment needs no PMO Lead step.
        assign = workflow.human_roles(actor, case, 'assign') if live and capture and not automatic else []
        register = workflow.human_roles(actor, case, 'register') if live and capture else []
        manage = live and capture and 'engagement.capture' in grants
        actions = [name for name, allowed in [('assign', assign), ('details', manage), ('register', register),
                   ('reassess', 'factory.manage' in grants and native['changed'])] if allowed]
        managers = [{'id': user.pk, 'name': user.get_full_name() or user.username}
                    for user in engagement.pm_candidates(case)[:30]] if assign else []
        saved = None
        current = engagement_details.Details.objects.filter(case=case, capture_id=native['capture']).order_by('-pk').first()
        if current:
            try:
                details, contact = engagement_details.current(case, current.pk)
                contact_id = contact.pk if contact else None
            except (ValidationError, PermissionDenied):
                # 13 Dec 2026 (finding 63): the contact was recorded again after these details were saved, so they no longer bind a
                # registration. The PM still sees what they entered (with the project's current contact) and confirms again.
                details = current
                contact_id = ClientContactRevision.objects.filter(case=case, purpose='project', customer='').order_by('-number').values_list('pk', flat=True).first() if current.contact_id else None
            saved = {'id': details.pk, 'reference': details.reference, 'plan_id': details.plan_id,
                     'evidence_id': details.evidence_id, 'planned_start': details.planned_start,
                     'contact_id': contact_id, 'brief': details.brief}
        evidence_ids = {row for row in (capture['evidence_id'] if capture else None, saved['plan_id'] if saved else None) if row}
        admitted = set(public_evidence(case.evidence.filter(pk__in=evidence_ids)).values_list('pk', flat=True))
        packet = []
        if capture and capture['evidence_id'] in admitted:
            packet.append({'key': 'scope', 'label': 'Engagement source', 'evidence_id': capture['evidence_id'], 'url': None})
        if 'finance.read' in grants:
            packet.append({'key': 'price', 'label': 'Recorded project figures', 'evidence_id': None, 'url': f'{prefix}/money'})
        if saved and saved['plan_id'] in admitted and link_to_planning:
            packet.append({'key': 'plan', 'label': 'Registration source', 'evidence_id': saved['plan_id'],
                           'url': link_to_planning['url']})
        candidates = public_evidence(case.evidence.filter(kind__in=PROOFS)).only('id', 'kind', 'version').order_by('-pk')
        choices = list(candidates[:35]) if actions else []
        if manage and not any(item.kind == 'plan' for item in choices):
            plan = candidates.filter(kind='plan').first()
            if plan:
                choices = choices[:34] + [plan]
        contact_id = contact = None
        if manage:
            contact = ClientContactRevision.objects.filter(case=case, purpose='project', customer='').order_by('-number').first()
            contact_id = contact.pk if contact else None
        if contact is None and current and current.contact_id:
            # 10 Dec 2026 (finding 44): the contact these details were saved with (recorded on the client page or on the form) still shows
            # on the receipt once the work is no longer open for editing.
            contact = ClientContactRevision.objects.filter(case=case, purpose='project', customer='', pk=current.contact_id).first()
        # the signed SOW's total and number of billing stages, for the readers who may see the project's money
        contract_total = contract_currency = billing_stage_count = None
        # 13 Dec 2026 (finding 62): the PM who confirms the project details reads the signed total there even where their project
        # grants hold no Finance read (only the total, currency and number of stages; the money pages stay with Finance readers).
        if 'finance.read' in grants or 'engagement.capture' in grants:
            try:
                signed = signed_billing_stages(actor, case) if 'finance.read' in grants else None
            except (PermissionDenied, ValidationError):
                signed = None
            if signed:
                contract_total, contract_currency, billing_stage_count = signed['total'], signed['currency'], len(signed['stages'])
            else:
                # 10 Dec 2026 (finding 41): the SOW document may not be kept as its own record; the signed proposal's price is the same total.
                try:
                    agreed = signed_price(actor, case, 'engagement.capture' if 'finance.read' not in grants else 'finance.read')
                except (PermissionDenied, ValidationError):
                    agreed = None
                if agreed:
                    contract_total, contract_currency, billing_stage_count = agreed['total'], agreed['currency'], agreed['stages']
        client_name = contact.client_name if contact else client_of(case)
        name_of = lambda user: user.get_full_name() or user.username
        pm = None
        if latest_assignment and native['assignment']:
            person = get_user_model().objects.filter(pk=latest_assignment.data.get('pm_id')).first()
            pm = {'name': name_of(person), 'role': latest_assignment.data.get('role') or 'PM'} if person else None
        registration = engagement.latest(case, 'registration') if native['registration'] else None
        step = lambda row: {'at': row.created_at, 'by': name_of(row.actor)} if row else None
        steps = {'details': step(current), 'assignment': step(latest_assignment if native['assignment'] else None),
                 'registration': step(registration)}
    return {'expected_revision': work.revision, 'case_revision': case.revision, 'capture': capture,
            'assignment_id': native['assignment'], 'registration_id': native['registration'], 'planning_work_id': native['planning_work'],
            'planning_receipt_id': native.get('receipt'), 'planning_packet_id': native.get('planning_packet'), 'finding': native['finding'],
            'actions': actions, 'assignment_automatic': automatic, 'assignment_roles': assign, 'registration_roles': register, 'managers': managers,
            'project': {'label': workspace_name(case), 'url': prefix}, 'planning': link_to_planning, 'packet_sources': packet,
            'source_proofs': proof_rows(choices), 'details': saved, 'project_contact_id': contact_id,
            'request_source_id': capture['evidence_id'] if capture and manage and not case.synthetic else None,
            'registration_needs': registration_needs(case), 'project_name': workspace_name(case), 'client_name': client_name,
            'contact': {'id': contact.pk, 'name': contact.name, 'role': contact.role, 'client_name': contact.client_name, 'email': contact.email} if contact else None,
            'contract_total': contract_total, 'contract_currency': contract_currency, 'billing_stage_count': billing_stage_count, 'pm': pm, 'steps': steps}


@endpoint(method='POST', request={'oneOf': [obj({'action': {'const': action}, **VERSIONS, **fields}, optional=('brief', 'details', 'contact'))
    for action, fields in COMMANDS.items()]}, response=obj({**WORK_RESULT['properties'], 'record_id': ID}), status=201,
    summary='Assign the PM, attest planning details or register the exact source-owned project identity')
def command(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, workflow.DEFINITION)
    require(actor, work.case, 'engagement.read')
    action = body['action']
    args = (actor, work.pk, body['expected_revision'])
    if action == 'reassess':
        current = workflow.reassess(*args, body['reason'], body['capture_id'], case_expected=body['case_revision'])
    else:
        fields = {key: body[key] for key in COMMANDS[action] if key in body}
        current = workflow.human(*args, body['case_revision'], action, fields)
    return recorded(work, current)
