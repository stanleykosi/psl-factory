"""Staff-recorded decisions for roles that have no login (design engineer decision, 1 Dec 2026).

A Project Manager writes down what the named role actually decided, as it was reported to them:
who reported it, when, how it arrived and the proof. The record keeps the recorder and the
reporting person apart and always reads "Recorded by <staff> for <role>". It never gives the
recorder that role's authority anywhere else, and source text or model output cannot stand in
for the report or widen who may record.
"""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.evidence_access import public_evidence
from apps.core.models import Audit
from apps.core.services import bump, event, lock_case
from apps.identity.models import Grant
from apps.identity.services import require
from apps.policy.services import active_component, decision_authority, reference_values

PROTOCOL = 'staff-recorded-decision/v1'
CHANNELS = ('email', 'meeting', 'phone', 'document')
# The same configured authority as the staff-recorded client response: the assigned Project Manager.
RECORDER_ROLE = 'PM'
# Change roles that have no login (13 Nov and 1 Dec decisions). Product and Engineering decide themselves.
CHANGE_ROLES = ('Client', 'Engineering Lead', 'Security Manager')
CHANGE_ACTION = 'change.decide'
RECORDED_EVENT = 'change.decision_staff_recorded'
ASSIGNMENTS = 'D05.role_principal_assignments'
UNCONFIGURED = ('Project roles are not set up for this project, so no one may record these decisions yet. '
                'Ask the process owner to assign the Project Manager.')
NO_RECORDER = ('No Project Manager with change decision access is assigned to this project, so no one may record '
               'these decisions yet. Ask the process owner to assign one.')


def person_name(user):
    return (user.get_full_name() or user.username).strip()


def same_person(left, right):
    return ' '.join(left.split()).casefold() == ' '.join(right.split()).casefold()


def assignments(case):
    try:
        return reference_values(active_component(ASSIGNMENTS, case))
    except (PermissionDenied, ValidationError):
        return None


def recorder_authority(actor, case):
    """The recorder's own configured PM authority; it is pinned, never extended to the recorded role."""
    if not get_user_model().objects.filter(pk=actor.pk, is_active=True).exists():
        raise PermissionDenied('An active recorder is required.')
    for action in ('case.read', 'change.read', CHANGE_ACTION):
        require(actor, case, action)
    return decision_authority(actor, case, RECORDER_ROLE)


def recorders(case, values=None):
    values = assignments(case) if values is None else values
    if not values:
        return []
    ids = {row['user_id'] for row in values if row['role'] == RECORDER_ROLE}
    result = []
    for user in get_user_model().objects.filter(pk__in=ids, is_active=True).order_by('pk'):
        try:
            recorder_authority(user, case)
        except (PermissionDenied, ValidationError):
            continue
        result.append(user)
    return result


def hold_reason(case, values=None):
    """A plain reason when no configured authority lets anyone record, otherwise ''."""
    values = assignments(case) if values is None else values
    if values is None:
        return UNCONFIGURED
    return '' if recorders(case, values) else NO_RECORDER


def assigned_to(values, user, role):
    return any(row['role'] == role and row['user_id'] == user.pk for row in values or [])


def verdict_authority(case, role, verdict):
    """Return and reject keep the role's configured decision matrix; approval needs no extra rule."""
    if verdict == 'approve':
        return None
    from apps.policy.services import _decision_matrix_actions
    try:
        matrix, configured = _decision_matrix_actions(case, role)
    except (PermissionDenied, ValidationError):
        configured = set()
    if verdict not in configured:
        raise PermissionDenied(f'Only an approval can be recorded for the {role}; no other decision is set up for that role.')
    return {matrix.component: matrix.pk}


def verdicts(case, role):
    result = ['approve']
    for verdict in ('return', 'reject'):
        try:
            verdict_authority(case, role, verdict)
        except PermissionDenied:
            continue
        result.append(verdict)
    return result


def facts(decision):
    data = decision.authority.get('staff_record') if isinstance(decision.authority, dict) else None
    return data if isinstance(data, dict) and data.get('protocol') == PROTOCOL else None


def latest_decisions(version):
    latest = {}
    for decision in version.decisions.select_related('actor').order_by('pk'):
        latest[decision.role] = decision
    return latest


def independence(actor, version, role, reported_by, values):
    """The recorder is a scribe: never the role itself, and one named person per role."""
    if assigned_to(values, actor, role):
        raise PermissionDenied(f'You are assigned as the {role}. Record your own decision directly instead.')
    if same_person(reported_by, person_name(actor)) or same_person(reported_by, actor.username):
        raise ValidationError(f'Name the person who made the decision. You cannot record yourself as the {role}.')
    for other, decision in latest_decisions(version).items():
        if other == role:
            continue
        data = facts(decision)
        named = data['reported_by'] if data else person_name(decision.actor)
        if same_person(named, reported_by):
            raise ValidationError(f'{reported_by} already holds the {other} decision on this change. '
                                  'Each role needs its own person.')


def clean_name(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 160:
        raise ValidationError('Name the person who reported the decision, in at most 160 characters.')
    return ' '.join(value.split())


@transaction.atomic
def record_change_decision(actor, case_id, version_id, role, verdict, reported_by, reported_at, received_via,
                           evidence_id, note, expected):
    from .changes import current_change, impact, require_open_version, required_roles
    from .clocks import aware
    from .commercial import note_required
    from .models import ChangeDecision
    from .rfp import past
    from .services import subject

    if any(type(pk) is not int or pk < 1 for pk in (version_id, expected)):
        raise ValidationError('Use the exact current change and project versions.')
    if type(evidence_id) is not int or evidence_id < 1:
        raise ValidationError('Attach the proof of the decision: an email, meeting note, call note or document.')
    case = lock_case(actor, case_id, CHANGE_ACTION, expected)
    list(Grant.objects.select_for_update().filter(case=case, user=actor).order_by('pk'))
    version = current_change(case, version_id)
    require_open_version(version)
    if version.category not in ('Standard', 'Normal'):
        raise ValidationError('Emergency changes use their own decision route.')
    if role not in CHANGE_ROLES:
        raise ValidationError('Only the Client, Engineering Lead or Security Manager decision can be recorded on their behalf.')
    if verdict not in ('approve', 'return', 'reject'):
        raise ValidationError('Choose the decision that was reported.')
    values = assignments(case)
    if values is None:
        raise ValidationError(UNCONFIGURED)
    authority = recorder_authority(actor, case)
    reported_by = clean_name(reported_by)
    if received_via not in CHANNELS:
        raise ValidationError('Choose how the decision reached you: email, meeting, phone or document.')
    reported_at = aware(reported_at, 'The decision time')
    past(reported_at)
    if reported_at < version.created_at:
        raise ValidationError('The decision must come after the change it decides.')
    note_required(note)
    ids, flags = impact(version)
    if role not in required_roles(flags):
        raise ValidationError(f'This change does not need a {role} decision.')
    independence(actor, version, role, reported_by, values)
    allowed = verdict_authority(case, role, verdict)
    proof = subject(case, evidence_id)
    if not public_evidence(case.evidence.filter(pk=proof.pk)).exists():
        raise ValidationError('Choose proof of the decision that is available on this project.')
    record = {'protocol': PROTOCOL, 'for_role': role, 'reported_by': reported_by,
              'reported_at': reported_at.isoformat(), 'received_via': received_via,
              'recorder_role': RECORDER_ROLE, 'recorder': authority, 'verdict': allowed}
    decision = ChangeDecision.objects.create(version=version, role=role, verdict=verdict, assessment_ids=ids,
        authority={'staff_record': record}, evidence=proof, note=note, actor=actor)
    event(actor, case, 'change.decision', decision=decision.pk, version=version.pk)
    event(actor, case, RECORDED_EVENT, decision=decision.pk, version=version.pk, for_role=role,
          reported_by=reported_by, received_via=received_via, reported_at=record['reported_at'],
          evidence=proof.pk, sha256=proof.sha256)
    bump(case)
    return decision


def require_current(case, decision):
    """A staff-recorded decision stays valid only while its recorder keeps the same configured authority."""
    data = facts(decision)
    if not data or decision.role not in CHANGE_ROLES or data['for_role'] != decision.role:
        raise ValidationError('The recorded decision no longer matches its role. Record it again.')
    if recorder_authority(decision.actor, case) != data['recorder']:
        raise ValidationError('Change decision authority changed')
    if decision.verdict != 'approve' and verdict_authority(case, decision.role, decision.verdict) != data['verdict']:
        raise ValidationError('Change decision authority changed')
    if not Audit.objects.filter(case=case, actor=decision.actor, action=RECORDED_EVENT,
                                data__decision=decision.pk, data__sha256=decision.evidence.sha256).exists():
        raise ValidationError('The recorded decision needs its original recording history.')


def label(recorder, role):
    return f'Recorded by {recorder} for {role}'


def change_records(version, limit=20):
    rows = []
    visible = set(public_evidence(version.change.case.evidence.all()).values_list('pk', flat=True))
    for decision in version.decisions.filter(role__in=CHANGE_ROLES).select_related('actor').order_by('-pk')[:limit]:
        data = facts(decision)
        if not data:
            continue
        recorder = person_name(decision.actor)
        source = decision.evidence_id in visible
        rows.append({'id': decision.pk, 'for_role': decision.role, 'outcome': decision.verdict,
                     'reported_by': data['reported_by'] if source else None,
                     'reported_at': data['reported_at'] if source else None,
                     'received_via': data['received_via'], 'evidence_id': decision.evidence_id if source else None,
                     'recorded_by': recorder, 'recorded_at': decision.created_at, 'label': label(recorder, decision.role)})
    return rows


# -- 3 Dec 2026: planning department owners and the leadership monthly review ---------------------------------------------
# The design engineer decided on 3 December that steps waiting on people who cannot sign in are recorded the same way:
# the planning department owners' source decisions by the project's PM, and the PSL leadership monthly report review by
# the PMO Lead. Each record keeps who reported it, when, how, the proof and the recorder, and reads "Recorded by X for Y".

PLANNING_EVENT = 'planning.department_decision_staff_recorded'
LEADERSHIP_EVENT = 'leadership.review_staff_recorded'
PLANNING_VERDICTS = ('accepted', 'rejected')
REVIEW_VERDICTS = ('approve', 'return', 'reject')
LEADERSHIP_RECORDER = 'PMO Lead'
SIGNS_IN = 'The {role} can sign in, so they record this themselves.'


def signs_in(user_ids):
    """True when any of these people has an active account with a password: they act for themselves."""
    users = get_user_model().objects.filter(pk__in=user_ids, is_active=True)
    return any(user.has_usable_password() for user in users)


def details(reported_by, reported_at, received_via, note, after, actor, role):
    from .clocks import aware
    from .commercial import note_required
    from .rfp import past

    reported_by = clean_name(reported_by)
    if received_via not in CHANNELS:
        raise ValidationError('Choose how the decision reached you: email, meeting, phone or document.')
    reported_at = aware(reported_at, 'The decision time')
    past(reported_at)
    if reported_at < after:
        raise ValidationError('The decision must come after the request it answers.')
    note_required(note)
    if same_person(reported_by, person_name(actor)) or same_person(reported_by, actor.username):
        raise ValidationError(f'Name the person who made the decision. You cannot record yourself as the {role}.')
    return reported_by, reported_at


def proof_for(case, evidence_id):
    from .services import subject

    if type(evidence_id) is not int or evidence_id < 1:
        raise ValidationError('Attach the proof of the decision: an email, meeting note, call note or document.')
    proof = subject(case, evidence_id)
    if not public_evidence(case.evidence.filter(pk=proof.pk)).exists():
        raise ValidationError('Choose proof of the decision that is available on this project.')
    return proof


def department_recorder(actor, case, route):
    """The project's assigned PM with planning coordination and the source's read; never the department owner."""
    if not get_user_model().objects.filter(pk=actor.pk, is_active=True).exists():
        raise PermissionDenied('An active recorder is required.')
    for action in ('case.read', 'approval.read', 'planning.coordinate', 'approval.source.read:' + route['system']):
        require(actor, case, action)
    if actor.pk == route['owner_id']:
        raise PermissionDenied(f'You are the {route["owner_role"]}. Record your own decision directly instead.')
    return decision_authority(actor, case, RECORDER_ROLE)


def observation_facts(observation):
    data = (observation.snapshot.get('source_authority') or {}).get('staff_record') if isinstance(
        observation.snapshot, dict) else None
    return data if isinstance(data, dict) and data.get('protocol') == PROTOCOL else None


@transaction.atomic
def record_department_decision(actor, case_id, request_id, verdict, reported_by, reported_at, received_via,
                               evidence_id, note, expected):
    """The PM records a planning department owner's source decision: the source receipt and its observation."""
    import json

    from django.utils import timezone

    from adapters.approvals import SuppliedApprovalReadAdapter
    from apps.core.services import add_evidence
    from . import approvals, planning
    from .models import ApprovalObservation

    if any(type(pk) is not int or pk < 1 for pk in (request_id, expected)):
        raise ValidationError('Use the exact current department request and project versions.')
    case = lock_case(actor, case_id, 'planning.coordinate', expected)
    list(Grant.objects.select_for_update().filter(case=case).order_by('pk'))
    request = approvals.exact(case, request_id)
    approvals.current_request(request)
    if request.kind not in planning.SUBJECTS.values():
        raise ValidationError('Only a planning department decision can be recorded here.')
    if verdict not in PLANNING_VERDICTS:
        raise ValidationError('Choose the decision that was reported: accepted or rejected.')
    _, _, route, _, _ = approvals.rules(case, request.kind)
    role = route['owner_role']
    values = assignments(case)
    if values is None:
        raise ValidationError(UNCONFIGURED)
    if signs_in([route['owner_id']]):
        raise ValidationError(SIGNS_IN.format(role=role))
    authority = department_recorder(actor, case, route)
    if assigned_to(values, actor, role):
        raise PermissionDenied(f'You are assigned as the {role}. Record your own decision directly instead.')
    reported_by, reported_at = details(reported_by, reported_at, received_via, note, request.created_at, actor, role)
    proof = proof_for(case, evidence_id)
    source = {'request_id': request.pk, 'kind': request.kind, 'subject': request.subject, 'system': route['system'],
              'source_owner': route['source_owner'], 'source_actor_ref': route['source_actor_ref'],
              'external_ref': f'staff-record-{request.pk}-{request.source_receipts.count() + 1}', 'source_version': 'v1',
              'decision': verdict, 'decided_at': reported_at.isoformat(), 'signature_ref': f'evidence-{proof.pk}',
              'critical_defects': None}
    receipt = approvals.receive(actor, case, request, add_evidence(actor, case.pk, 'approval_source', json.dumps(source),
                                                                   'staff-record:planning'))
    pins, route, _ = approvals.context(receipt)
    now = timezone.now()
    body = json.dumps({'receipt_id': receipt.pk, 'system': receipt.system, 'external_ref': receipt.external_ref,
                       'source_version': receipt.source_version, 'observed_at': now.isoformat(), 'outcome': 'available',
                       'payload_sha256': receipt.sha256, 'decision': verdict})
    seen = add_evidence(actor, case.pk, 'approval_observation', body, 'staff-record:planning')
    payload = SuppliedApprovalReadAdapter().read(seen, approvals.READ, 'approval_observation')
    record = {'protocol': PROTOCOL, 'for_role': role, 'reported_by': reported_by, 'reported_at': reported_at.isoformat(),
              'received_via': received_via, 'evidence_id': proof.pk, 'recorder_role': RECORDER_ROLE,
              'recorder': authority}
    pins['source_authority'] = {'staff_record': record}
    later = any(approvals.timestamp(value) > reported_at
                for value in request.source_receipts.values_list('payload__decided_at', flat=True))
    observation = ApprovalObservation.objects.create(receipt=receipt, actor=actor, evidence=seen, payload=payload,
                                                     snapshot=pins, status='conflicting' if later else 'referenced')
    event(actor, case, 'approval.source_observed', observation=observation.pk, receipt=receipt.pk,
          status=observation.status, native_verified=False, approval_granted=False)
    event(actor, case, PLANNING_EVENT, observation=observation.pk, request=request.pk, for_role=role,
          reported_by=reported_by, received_via=received_via, reported_at=record['reported_at'], evidence=proof.pk,
          sha256=proof.sha256)
    bump(case)
    return observation


def require_current_department(observation, route, data):
    """A recorded department decision counts while its recorder keeps the same PM authority and its history is intact."""
    case = observation.receipt.request.case
    if data.get('for_role') != route['owner_role']:
        raise ValidationError('The recorded decision no longer matches its department owner. Record it again.')
    if department_recorder(observation.actor, case, route) != data['recorder']:
        raise ValidationError('Planning decision recording authority changed')
    if not Audit.objects.filter(case=case, actor=observation.actor, action=PLANNING_EVENT,
                                data__observation=observation.pk).exists():
        raise ValidationError('The recorded decision needs its original recording history.')


def department_records(case, requests, limit=20):
    from .models import ApprovalObservation

    rows = []
    visible = set(public_evidence(case.evidence.all()).values_list('pk', flat=True))
    for observation in (ApprovalObservation.objects.filter(receipt__request__in=requests).select_related('actor')
                        .order_by('-pk')[:limit]):
        data = observation_facts(observation)
        if not data:
            continue
        recorder = person_name(observation.actor)
        source = data['evidence_id'] in visible
        rows.append({'id': observation.pk, 'for_role': data['for_role'], 'outcome': observation.payload['decision'],
                     'reported_by': data['reported_by'] if source else None,
                     'reported_at': data['reported_at'] if source else None, 'received_via': data['received_via'],
                     'evidence_id': data['evidence_id'] if source else None, 'recorded_by': recorder,
                     'recorded_at': observation.created_at, 'label': label(recorder, data['for_role'])})
    return rows


def leadership_recorder(actor, case):
    """A current PMO Lead (lead staff role in the project's organisation) with controlled review; pins that position."""
    from apps.identity.factory_access import department_memberships

    if not get_user_model().objects.filter(pk=actor.pk, is_active=True).exists():
        raise PermissionDenied('An active recorder is required.')
    lead = department_memberships(actor, 'pmo-lead').filter(mode='lead').filter(
        case__tenant=case.tenant, case__synthetic=case.synthetic).order_by('pk').first()
    if lead is None:
        raise PermissionDenied('Only the current PMO Lead can record the leadership review.')
    for action in ('case.read', 'document.review_controlled'):
        require(actor, case, action)
    return {'staff_role': 'pmo-lead', 'membership': lead.pk}


def review_facts(review):
    data = review.authority.get('staff_record') if isinstance(review.authority, dict) else None
    return data if isinstance(data, dict) and data.get('protocol') == PROTOCOL else None


@transaction.atomic
def record_leadership_review(actor, case_id, version_id, verdict, reported_by, reported_at, received_via, evidence_id,
                             note, expected):
    """The PMO Lead records the monthly leadership review the configured reviewer, who cannot sign in, reported."""
    from apps.documents.controlled import current_version
    from apps.documents.models import ControlledReview
    from apps.workflows.models import HumanTask, TaskEvent
    from .leadership_reporting import binding_access, lock_report_scope, review_context

    if any(type(pk) is not int or pk < 1 for pk in (version_id, expected)):
        raise ValidationError('Use the exact current report and project versions.')
    case = lock_case(actor, case_id, 'document.review_controlled', expected)
    lock_report_scope(actor, case, version_id)
    version = current_version(case, version_id)
    from .models import MinutesReportBinding
    if verdict == 'approve' and version.audience == 'client' and MinutesReportBinding.objects.filter(
            version=version, report__kind='weekly_client').exists():
        raise ValidationError('Review the six section checks on the weekly report work item before approving.')
    binding_access(actor, version)
    task = HumanTask.objects.select_for_update().filter(case=case, version=version, status='open').first()
    if not task:
        raise ValidationError('This report has no open review.')
    role, pins = review_context(version)
    if role is None or task.required_role != role:
        raise ValidationError('Current configured leadership role differs from the requested review')
    if verdict not in REVIEW_VERDICTS:
        raise ValidationError('Choose the decision that was reported.')
    values = assignments(case)
    if values is None:
        raise ValidationError(UNCONFIGURED)
    holders = [row['user_id'] for row in values if row['role'] == role]
    if not holders:
        raise ValidationError(f'No {role} is assigned to review this report. Ask the process owner to assign one.')
    if signs_in(holders):
        raise ValidationError(SIGNS_IN.format(role=role))
    recorder = leadership_recorder(actor, case)
    if assigned_to(values, actor, role):
        raise PermissionDenied(f'You are assigned as the {role}. Review it directly instead.')
    reported_by, reported_at = details(reported_by, reported_at, received_via, note, version.created_at, actor, role)
    proof = proof_for(case, evidence_id)
    record = {'protocol': PROTOCOL, 'for_role': role, 'reported_by': reported_by, 'reported_at': reported_at.isoformat(),
              'received_via': received_via, 'evidence_id': proof.pk, 'recorder_role': LEADERSHIP_RECORDER,
              'recorder': recorder}
    authority = dict(pins, staff_record=record)
    review = ControlledReview.objects.create(version=version, actor=actor, verdict=verdict, note=note,
                                             authority=authority, delegated=False, payload_sha256=version.payload_sha256)
    task.status = {'approve': 'completed', 'return': 'returned', 'reject': 'rejected'}[verdict]
    task.save(update_fields=['status'])
    TaskEvent.objects.create(task=task, actor=actor, action=verdict, data={'review': review.pk, 'authority': authority})
    event(actor, case, 'document.controlled_review', review=review.pk, version=version.pk, verdict=verdict,
          authority=authority)
    event(actor, case, LEADERSHIP_EVENT, review=review.pk, version=version.pk, for_role=role, reported_by=reported_by,
          received_via=received_via, reported_at=record['reported_at'], evidence=proof.pk, sha256=proof.sha256)
    bump(case)
    return review


def require_current_review(case, version, review, role, pins):
    """A recorded leadership review counts while its recorder is still the PMO Lead and its history is intact."""
    data = review_facts(review)
    if data['for_role'] != role or {key: value for key, value in review.authority.items() if key != 'staff_record'} != pins:
        raise ValidationError('Review authority changed; create a fresh version and review')
    if leadership_recorder(review.actor, case) != data['recorder']:
        raise ValidationError('Review authority changed; create a fresh version and review')
    if not Audit.objects.filter(case=case, actor=review.actor, action=LEADERSHIP_EVENT, data__review=review.pk).exists():
        raise ValidationError('The recorded review needs its original recording history.')


def leadership_records(case, version, limit=20):
    rows = []
    visible = set(public_evidence(case.evidence.all()).values_list('pk', flat=True))
    for review in version.reviews.select_related('actor').order_by('-pk')[:limit]:
        data = review_facts(review)
        if not data:
            continue
        recorder = person_name(review.actor)
        source = data['evidence_id'] in visible
        rows.append({'id': review.pk, 'for_role': data['for_role'], 'outcome': review.verdict,
                     'reported_by': data['reported_by'] if source else None,
                     'reported_at': data['reported_at'] if source else None, 'received_via': data['received_via'],
                     'evidence_id': data['evidence_id'] if source else None, 'recorded_by': recorder,
                     'recorded_at': review.created_at, 'label': label(recorder, data['for_role'])})
    return rows
