"""Steps staff record on behalf of roles with no login: change decisions, the client go-live
sign-off and the Support/Operations handover receipt (design engineer decision, 1 Dec 2026), the
planning department owners' source decisions and the leadership monthly review (3 Dec 2026).

Each step names who may record it under the configured rule, or why it is held. The change
decisions are recorded here; the go-live sign-off and Support receipt keep their existing routes.
"""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.pmo import changes, handover_replies, staff_records as domain
from apps.workflows import factory_change, factory_go_live, factory_handover, factory_leadership, factory_planning
from apps.workflows.factory_progress import wake_waiting

from .commands import require_line
from .delivery import NOTE, PROOF, RESPONSE, proof_rows, recorded
from .http import BOOLEAN, DATETIME, ID, TEXT, array, choice, endpoint, nullable, obj
from .reviews import VERSIONS
from .work import STAFF_RECORD_STEPS, bound_work


LINES = {factory_change.DEFINITION: 'change', factory_go_live.DEFINITION: 'go_live',
         factory_handover.DEFINITION: 'handover', factory_planning.DEFINITION: 'planning',
         factory_leadership.DEFINITION: 'leadership'}
# Planning source decisions are recorded as accepted or rejected; the step offers them as approve and reject.
PLANNING_VERDICTS = {'approve': 'accepted', 'reject': 'rejected'}
RECORD = obj({'id': ID, 'for_role': TEXT, 'outcome': TEXT, 'reported_by': nullable(TEXT),
              'reported_at': nullable(DATETIME), 'received_via': nullable(TEXT), 'evidence_id': nullable(ID),
              'recorded_by': TEXT, 'recorded_at': DATETIME, 'label': TEXT})
STEP = obj({'key': TEXT, 'for_role': TEXT, 'label': TEXT, 'status': TEXT, 'can_record': BOOLEAN,
            'recorders': array(TEXT, limit=20), 'held_reason': nullable(TEXT), 'url': TEXT,
            'action': nullable(TEXT), 'verdicts': array(choice('approve', 'return', 'reject')),
            'channels': array(TEXT), 'subject_id': nullable(ID)})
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
                      'channels': list(domain.CHANNELS), 'subject_id': None})
    return steps, domain.change_records(version)


def go_live_steps(actor, work):
    dossier, _, _ = factory_go_live.source(work, actor, current=False)
    owners = factory_go_live.attestation_owners(work, dossier)
    held = '' if owners else ('No Project Manager with delivery access is assigned to this project, so no one may '
                              'record the client sign-off yet. Ask the process owner to assign one.')
    try:
        factory_go_live.delivered(work, actor)
        delivered = True
    except (PermissionDenied, ValidationError):
        delivered = False
    previous = factory_go_live.native.latest_go_live(dossier, False)
    status = 'Recorded' if previous else 'Waiting' if delivered else 'Report not yet delivered'
    step = {'key': 'go_live:Client', 'for_role': 'Client', 'label': 'Client sign-off', 'status': status,
            'can_record': bool(owners) and delivered and open_work(work) and actor.pk in {user.pk for user in owners},
            'recorders': names(owners), 'held_reason': held or None,
            'url': f'/api/v1/work/{work.pk}/go-live-signoff', 'action': None, 'verdicts': [], 'channels': [],
            'subject_id': None}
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
    dossier, _, _ = factory_handover.source(work, actor, current=False)
    from apps.pmo import support_handover as support
    if dossier.contract_handover or support.selected(dossier) is not None:
        return [], []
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
            'channels': list(value['channels']) if value else [], 'subject_id': None}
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


def planning_steps(actor, work):
    """One step per department request of the current packet: the PM records the owner's reported decision."""
    from apps.pmo import approvals
    from apps.pmo.models import ApprovalRequest

    case = work.case
    requests = list(ApprovalRequest.objects.filter(case=case, pk__in=factory_planning.department_requests(work))
                    .order_by('pk'))
    values = domain.assignments(case)
    pms = [] if values is None else list(get_user_model().objects.filter(
        pk__in={row['user_id'] for row in values if row['role'] == domain.RECORDER_ROLE}, is_active=True).order_by('pk'))
    steps = []
    for request in requests:
        try:
            _, _, route, _, _ = approvals.rules(case, request.kind)
        except (PermissionDenied, ValidationError):
            continue
        people = []
        for user in pms:
            try:
                domain.department_recorder(user, case, route)
            except (PermissionDenied, ValidationError):
                continue
            people.append(user)
        role = route['owner_role']
        held = (domain.UNCONFIGURED if values is None else domain.SIGNS_IN.format(role=role)
                if domain.signs_in([route['owner_id']]) else '' if people else
                'No Project Manager with planning access is assigned to this project, so no one may record this '
                'decision yet. Ask the process owner to assign one.')
        receipt = request.source_receipts.order_by('-pk').first()
        seen = receipt.observations.order_by('-pk').first() if receipt else None
        try:
            current = bool(seen) and approvals.current_observation(seen) is not None
        except (PermissionDenied, ValidationError):
            current = False
        status = f'Recorded: {receipt.payload["decision"]}' if current else 'Waiting'
        steps.append({'key': f'planning:{request.pk}', 'for_role': role, 'label': f'{role} decision', 'status': status,
                      'can_record': not held and open_work(work) and actor.pk in {user.pk for user in people}
                      and not domain.assigned_to(values, actor, role),
                      'recorders': names(people), 'held_reason': held or None,
                      'url': f'/api/v1/work/{work.pk}/staff-records', 'action': 'record_department_decision',
                      'verdicts': [] if held else list(PLANNING_VERDICTS), 'channels': list(domain.CHANNELS),
                      'subject_id': request.pk})
    return steps, domain.department_records(case, requests)


def leadership_steps(actor, work):
    """The monthly report's review, when its configured reviewer cannot sign in: the PMO Lead records it."""
    from apps.pmo.leadership_reporting import review_context
    from apps.workflows.models import HumanTask

    if work.request.get('kind') != 'monthly_executive':
        return [], []
    version = factory_leadership.document(work)
    if version is None:
        return [], []
    case = work.case
    try:
        role, _ = review_context(version)
    except (PermissionDenied, ValidationError):
        return [], []
    values = domain.assignments(case) or []
    holders = [row['user_id'] for row in values if row['role'] == role]
    if not holders or domain.signs_in(holders):
        return [], domain.leadership_records(case, version)
    leads = get_user_model().objects.filter(
        staffmembership__active=True, staffmembership__mode='lead', staffmembership__role='pmo-lead',
        staffmembership__case__tenant=case.tenant, staffmembership__case__synthetic=case.synthetic,
        is_active=True).distinct().order_by('pk')
    people = []
    for user in leads:
        try:
            domain.leadership_recorder(user, case)
        except (PermissionDenied, ValidationError):
            continue
        people.append(user)
    task = HumanTask.objects.filter(case=case, version=version).order_by('-pk').first()
    status = 'Waiting' if task and task.status == 'open' else 'Recorded' if task else 'Review not yet requested'
    held = '' if people else 'No current PMO Lead may record this review yet.'
    step = {'key': f'leadership:{version.pk}', 'for_role': role, 'label': 'Monthly report review', 'status': status,
            'can_record': bool(task and task.status == 'open') and open_work(work) and not held
            and actor.pk in {user.pk for user in people} and not domain.assigned_to(values, actor, role),
            'recorders': names(people), 'held_reason': held or None, 'url': f'/api/v1/work/{work.pk}/staff-records',
            'action': 'record_leadership_review', 'verdicts': [] if held else list(domain.REVIEW_VERDICTS),
            'channels': list(domain.CHANNELS), 'subject_id': version.pk}
    return [step], domain.leadership_records(case, version)


STEPS = {'change': change_steps, 'go_live': go_live_steps, 'handover': handover_steps, 'planning': planning_steps,
         'leadership': leadership_steps}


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


# What a record can cite as proof: the project's own readable records, not the source receipts a record itself creates.
NOT_PROOF = ('approval_source', 'approval_observation')


@endpoint(response=obj({**VERSIONS, 'line': choice(*LINES.values()), 'steps': array(STEP, limit=10),
                        'records': array(RECORD, limit=120), 'proofs': array(PROOF, limit=50)}),
          summary='Read the steps staff record for roles with no login, who may record them and why any is held')
def detail(request, work_id):
    actor = request.user
    work = bound_work(actor, work_id)
    if work.definition not in LINES:
        raise ValidationError('This work has no steps recorded on someone else’s behalf.')
    steps, records = steps_for(actor, work)
    proofs = public_evidence(work.case.evidence.exclude(kind__in=NOT_PROOF)).only('id', 'kind', 'version')
    return {'expected_revision': work.revision, 'case_revision': work.case.revision,
            'line': LINES[work.definition], 'steps': steps, 'records': records,
            'proofs': proof_rows(proofs.order_by('-pk')[:50]) if any(step['can_record'] for step in steps) else []}


REPORTED = {'reported_by': {**TEXT, 'maxLength': 160}, 'reported_at': DATETIME,
            'received_via': choice(*domain.CHANNELS), 'evidence_id': ID, 'note': NOTE}
REPORTED_FIELDS = ('reported_by', 'reported_at', 'received_via', 'evidence_id', 'note')


@endpoint(method='POST', request={'oneOf': [
    obj({'action': {'const': 'record_change_decision'}, **VERSIONS, 'change_version_id': ID,
         'role': choice(*domain.CHANGE_ROLES), 'verdict': choice('approve', 'return', 'reject'), **REPORTED}),
    obj({'action': {'const': 'record_department_decision'}, **VERSIONS, 'request_id': ID,
         'verdict': choice(*PLANNING_VERDICTS), **REPORTED}),
    obj({'action': {'const': 'record_leadership_review'}, **VERSIONS, 'version_id': ID,
         'verdict': choice(*domain.REVIEW_VERDICTS), **REPORTED}),
]}, response=RESPONSE, status=201,
    summary='Record the decision a no-login role reported to you, with its proof; it reads "Recorded by you for the role"')
def record(request, work_id, *, body):
    actor = request.user
    if body['action'] == 'record_department_decision':
        work = require_line(actor, work_id, factory_planning.DEFINITION)
        values = {key: body[key] for key in REPORTED_FIELDS}
        row = factory_planning.record_department(actor, work.pk, body['expected_revision'], body['case_revision'],
                                                 body['request_id'], dict(values, verdict=PLANNING_VERDICTS[body['verdict']]))
        wake_waiting(work.pk)
        return recorded(work, row)
    if body['action'] == 'record_leadership_review':
        work = require_line(actor, work_id, factory_leadership.DEFINITION)
        values = {key: body[key] for key in REPORTED_FIELDS}
        row = factory_leadership.record_review(actor, work.pk, body['expected_revision'], body['case_revision'],
                                               body['version_id'], dict(values, verdict=body['verdict']))
        wake_waiting(work.pk)
        return recorded(work, row)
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
