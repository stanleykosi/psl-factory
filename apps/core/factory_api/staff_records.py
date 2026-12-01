"""Steps staff record on behalf of roles with no login: change decisions, the client go-live
sign-off and the Support/Operations handover receipt (design engineer decision, 1 Dec 2026).

Each step names who may record it under the configured rule, or why it is held. The change
decisions are recorded here; the go-live sign-off and Support receipt keep their existing routes.
"""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.pmo import changes, handover_replies, staff_records as domain
from apps.workflows import factory_change, factory_go_live, factory_handover
from apps.workflows.factory_progress import wake_waiting

from .commands import require_line
from .delivery import NOTE, RESPONSE, recorded
from .http import BOOLEAN, DATETIME, ID, TEXT, array, choice, endpoint, nullable, obj
from .reviews import VERSIONS
from .work import STAFF_RECORD_STEPS, bound_work


LINES = {factory_change.DEFINITION: 'change', factory_go_live.DEFINITION: 'go_live',
         factory_handover.DEFINITION: 'handover'}
RECORD = obj({'id': ID, 'for_role': TEXT, 'outcome': TEXT, 'reported_by': nullable(TEXT),
              'reported_at': nullable(DATETIME), 'received_via': nullable(TEXT), 'evidence_id': nullable(ID),
              'recorded_by': TEXT, 'recorded_at': DATETIME, 'label': TEXT})
STEP = obj({'key': TEXT, 'for_role': TEXT, 'label': TEXT, 'status': TEXT, 'can_record': BOOLEAN,
            'recorders': array(TEXT, limit=20), 'held_reason': nullable(TEXT), 'url': TEXT,
            'action': nullable(TEXT), 'verdicts': array(choice('approve', 'return', 'reject')),
            'channels': array(TEXT)})
# The compact form served on the work item read so the frontend can draw "Record their decision".
SUMMARY = STAFF_RECORD_STEPS


def names(users):
    return [domain.person_name(user) for user in users][:20]


def open_work(work):
    return not work.cancel_requested and work.status not in ('verified', 'cancelled', 'followup_needed') and not (
        work.lease_until and work.lease_until > timezone.now())


def change_steps(actor, work):
    version, _ = factory_change.source(work, actor)
    if version.category not in ('Standard', 'Normal') or version.change.current_id != version.pk:
        return [], []
    try:
        rows = changes.normal_decision_status(version)
    except (PermissionDenied, ValidationError):
        return [], []
    values = domain.assignments(work.case)
    held = domain.hold_reason(work.case, values)
    people = [] if held else domain.recorders(work.case, values)
    allowed = open_work(work) and actor.pk in {user.pk for user in people}
    steps = []
    for row in rows:
        role = row['role']
        if role not in domain.CHANGE_ROLES:
            continue
        mine = domain.assigned_to(values, actor, role)
        steps.append({'key': f'change:{role}', 'for_role': role, 'label': f'{role} decision', 'status': row['status'],
                      'can_record': allowed and not mine, 'recorders': names(people), 'held_reason': held or None,
                      'url': f'/api/v1/work/{work.pk}/staff-records', 'action': 'record_change_decision',
                      'verdicts': domain.verdicts(work.case, role) if not held else [],
                      'channels': list(domain.CHANNELS)})
    return steps, domain.change_records(version)


def go_live_steps(actor, work):
    dossier, _, _ = factory_go_live.source(work, actor, current=False)
    owners = factory_go_live.attestation_owners(work, dossier)
    held = '' if owners else ('No Project Manager with delivery access is assigned to this project, so no one may '
                              'record the client sign-off yet. Ask the process owner to assign one.')
    try:
        factory_go_live.published(work, actor)
        delivered = True
    except (PermissionDenied, ValidationError):
        delivered = False
    previous = factory_go_live.native.latest_go_live(dossier, False)
    status = 'Recorded' if previous else 'Waiting' if delivered else 'Report not yet delivered'
    step = {'key': 'go_live:Client', 'for_role': 'Client', 'label': 'Client sign-off', 'status': status,
            'can_record': bool(owners) and delivered and open_work(work) and actor.pk in {user.pk for user in owners},
            'recorders': names(owners), 'held_reason': held or None,
            'url': f'/api/v1/work/{work.pk}/go-live-signoff', 'action': None, 'verdicts': [], 'channels': []}
    records = []
    attestation = previous.data.get('attestation') if previous else None
    if isinstance(attestation, dict):
        client = attestation.get('signatures', {}).get('Client', {})
        evidence = previous.data.get('client_signature_id')
        visible = public_evidence(work.case.evidence.filter(pk=evidence)).exists() if evidence else False
        recorder = domain.person_name(previous.actor)
        records.append({'id': previous.pk, 'for_role': 'Client', 'outcome': 'signed',
                        'reported_by': client.get('signer_reference') if visible else None,
                        'reported_at': client.get('signed_at') if visible else None,
                        'received_via': client.get('source_system') if visible else None,
                        'evidence_id': evidence if visible else None, 'recorded_by': recorder,
                        'recorded_at': previous.created_at, 'label': domain.label(recorder, 'Client')})
    return [step], records


def handover_steps(actor, work):
    case = work.case
    factory_handover.source(work, actor, current=False)
    try:
        _, value = handover_replies.rules(case)
        held = ''
    except ValidationError as exc:
        value, held = None, ' '.join(exc.messages)
    people = []
    if value:
        assigned = domain.assignments(case) or []
        seen = set()
        for row in assigned:
            if row['role'] not in value['recorder_roles'] or row['user_id'] in seen:
                continue
            user = get_user_model().objects.filter(pk=row['user_id'], is_active=True).first()
            if not user:
                continue
            try:
                handover_replies.authority(user, case, row['role'])
            except (PermissionDenied, ValidationError):
                continue
            seen.add(user.pk)
            people.append(user)
        if not people:
            held = ('No one with a configured recorder role and Support reply access is assigned to this project, so '
                    'no one may record the Support receipt yet. Ask the process owner to assign one.')
    version = factory_handover.document(work)
    _, receipts = factory_handover.receipt_state(work, version, exact_source=True, limit=100)
    handover_replies.decorate_receipts(case, receipts)
    received = bool(receipts) and all(item['ack'] and item['ack'].data.get('status') == 'received' for item in receipts)
    status = 'Received' if received else 'Waiting' if receipts else 'Handover not yet delivered'
    step = {'key': 'handover:Support/Operations', 'for_role': 'Support/Operations', 'label': 'Support receipt',
            'status': status, 'can_record': bool(people) and bool(receipts) and open_work(work)
            and actor.pk in {user.pk for user in people}, 'recorders': names(people), 'held_reason': held or None,
            'url': f'/api/v1/work/{work.pk}/support-replies', 'action': None, 'verdicts': [],
            'channels': list(value['channels']) if value else []}
    records = []
    for item in receipts:
        ack = item['ack']
        if not ack or not isinstance(ack.data.get('attestation'), dict):
            continue
        recorder = domain.person_name(ack.actor)
        readable = bool(item['reply_party'])
        records.append({'id': ack.pk, 'for_role': 'Support/Operations', 'outcome': ack.data['status'],
                        'reported_by': item['reply_party'] or None, 'reported_at': item['reply_time'],
                        'received_via': item['reply_channel'] or None,
                        'evidence_id': ack.evidence_id if readable else None, 'recorded_by': recorder,
                        'recorded_at': ack.created_at, 'label': domain.label(recorder, 'Support/Operations')})
    return [step], records


STEPS = {'change': change_steps, 'go_live': go_live_steps, 'handover': handover_steps}


def steps_for(actor, work):
    return STEPS[LINES[work.definition]](actor, work)


def summary(actor, work):
    """Compact step list for the work item read; None for lines without staff-recorded steps."""
    if work.definition not in LINES:
        return None
    try:
        steps, _ = steps_for(actor, work)
    except (PermissionDenied, ValidationError):
        return None
    keys = SUMMARY['items']['properties']
    return [{key: step[key] for key in keys} for step in steps]


@endpoint(response=obj({**VERSIONS, 'line': choice(*LINES.values()), 'steps': array(STEP, limit=10),
                        'records': array(RECORD, limit=120)}),
          summary='Read the steps staff record for roles with no login, who may record them and why any is held')
def detail(request, work_id):
    actor = request.user
    work = bound_work(actor, work_id)
    if work.definition not in LINES:
        raise ValidationError('This work has no steps recorded on someone else’s behalf.')
    steps, records = steps_for(actor, work)
    return {'expected_revision': work.revision, 'case_revision': work.case.revision,
            'line': LINES[work.definition], 'steps': steps, 'records': records}


@endpoint(method='POST', request=obj({
    'action': {'const': 'record_change_decision'}, **VERSIONS, 'change_version_id': ID,
    'role': choice(*domain.CHANGE_ROLES), 'verdict': choice('approve', 'return', 'reject'),
    'reported_by': {**TEXT, 'maxLength': 160}, 'reported_at': DATETIME,
    'received_via': choice(*domain.CHANNELS), 'evidence_id': ID, 'note': NOTE,
}), response=RESPONSE, status=201,
    summary='Record the decision a no-login role reported to you, with its proof; it reads "Recorded by you for the role"')
def record(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, factory_change.DEFINITION)
    selected, _ = factory_change.source(work, actor)
    if selected.pk != body['change_version_id']:
        raise ValidationError('Refresh the current change before recording a decision.')
    if work.status in ('verified', 'cancelled', 'followup_needed'):
        raise ValidationError('This change work is closed. Its recorded decisions stay in the history.')
    fields = ('role', 'verdict', 'reported_by', 'reported_at', 'received_via', 'evidence_id', 'note')
    row = factory_change.human_action(actor, work.pk, body['expected_revision'], body['case_revision'], selected.pk,
                                      'staff_record', {key: body[key] for key in fields})
    wake_waiting(work.pk)
    return recorded(work, row)
