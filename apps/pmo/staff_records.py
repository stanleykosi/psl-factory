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
