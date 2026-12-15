"""Owner-supplied delivery records, independent gate checks and post-release handoff."""
import re

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.core.factory_api import delivery
from apps.core.services import lock_case
from apps.documents.contracts import digest
from apps.identity.models import Grant
from apps.identity.services import can, require
from apps.pmo import approvals, delivery as domain, gates
from apps.pmo.models import DeliveryRecord, DeliverySource, GateRecord, MeetingVersion
from apps.policy.services import decision_authority
from apps.workflows import factory, factory_delivery as workflow
from apps.workflows.models import FactoryWork

from .chat_line_actions import recorded
from .chat_line_delivery import actual_release
from .chat_line_reviews import evidence, show, versions
from .chat_line_tools import Unavailable, invoke, normal, past

LABELS = {
    'capture_source': 'Record delivery source', 'verify_source': 'Verify delivery source',
    'capture_gate': 'Record gate evidence', 'verify_gate': 'Verify gate evidence',
    'record_progress': 'Record delivery progress', 'record_glpi_request': 'Record release request',
    'prepare_readiness': 'Prepare release readiness', 'observe_release': 'Record release observation',
}


def source_options(actor, case):
    return [(key, f"{key.replace('_', ' ').title()} · {domain.SOURCE_OWNERS[key]}", key)
            for key in delivery.SOURCE_KINDS if key != 'scope_baseline' or can(actor, case, 'planning.read')]


def choices(actor, case, dossier_id, action):
    dossier = domain.dossier_for(case, dossier_id)
    domain.ensure_open(dossier)
    require(actor, case, 'delivery.read')
    require(actor, case, delivery.DELIVERY_ACTIONS[action])
    public = public_evidence(case.evidence.all()).values('pk')
    if action == 'record_progress':
        require(actor, case, 'meeting.read')
        plan = domain.approved_plan(dossier)
        meetings = MeetingVersion.objects.filter(meeting__case=case, kind='kickoff', pk=F('meeting__current_id'),
            occurred_at__range=(plan.created_at, timezone.now()), evidence_id__in=public).select_related('meeting')
        return [(r.pk, f"{r.meeting.reference} · {r.purpose} · {r.occurred_at:%d %b %Y}", r.meeting.reference)
                for r in meetings.order_by('-pk')[:50]]
    if action == 'verify_source':
        model = DeliverySource
        kinds = [r[0] for r in source_options(actor, case)]
        rows = dossier.sources.filter(kind__in=kinds)
    elif action == 'verify_gate':
        model = GateRecord
        kinds = [kind for kind in delivery.GATE_KINDS if not approvals.candidate_requests(dossier.candidate, kind)]
        if 'uat_client' in kinds and dossier.sources.filter(kind='uat_client_target').exists():
            kinds.remove('uat_client')
        rows = dossier.candidate.gates.filter(kind__in=kinds)
    else:
        raise PermissionDenied
    current = rows.order_by('kind', '-pk').distinct('kind').values('pk')
    records = model.objects.filter(pk__in=current, evidence_id__in=public).order_by('kind')
    return [(r.pk, f"{r.kind.replace('_', ' ').title()} · {r.external_ref}", r.external_ref, r.kind) for r in records]


def select(f, dossier, action):
    options = choices(f.actor, f.case, dossier.pk, action)
    f.state['release_options'] = [dossier.pk, action, digest(options)]
    return f.choose('record_id', 'Kickoff meeting' if action == 'record_progress' else 'Owner record',
                    options, auto=False, empty='I can’t find a current eligible record for that check in this delivery.')


def sha256(value):
    if not re.fullmatch('[0-9a-fA-F]{64}', value):
        raise ValueError
    return value.lower()


def source_payload(f, kind):
    if kind == 'ui_applicability':
        flags = [(True, 'Yes'), (False, 'No'), (None, 'Unknown')]
        return dict(requires_ui=f.choose('requires_ui', 'UI required', flags, prompt='Does the project require a user interface?'),
                    client_signoff_required=f.choose('client_signoff_required', 'Client sign-off required', flags,
                                                     prompt='Does this design require client sign-off?'))
    if kind not in ('ui_target', 'ui_design', 'ui_client'):
        return {}
    artifact = dict(artifact_ref=f.field('artifact_ref', 'Artifact', 'What is the design artifact reference?', max_len=240),
                    artifact_version=f.field('artifact_version', 'Version', 'Which exact artifact version?', max_len=240),
                    artifact_sha256=f.field('artifact_sha256', 'SHA-256', 'What SHA-256 identifies the exact artifact?', parse=sha256))
    if kind == 'ui_target':
        return dict(protocol='ui-target/v1', artifact_evidence=None, **artifact)
    return dict(protocol='ui-approval/v1', approved_ui_target=artifact,
                source_version=f.field('source_version', 'Decision version', 'What is the source decision version?', max_len=240),
                signatory_ref=f.field('signatory_ref', 'Signatory', 'Who signed this decision? Give their reference.', max_len=240),
                decided_at=f.field('decided_at', 'Decided at', 'When did the source owner actually decide?', parse=past))


def available(f, panel, dossier, requested):
    # Once a person has chosen a step, avoid re-checking every unrelated gate and
    # policy on each answer. The command service independently validates at commit.
    permitted = set(panel['actions'])
    if requested != 'preview':
        permitted.intersection_update({requested})
    if permitted & {'observe_release', 'prepare_readiness'} and (
            panel['release'] or dossier.records.filter(kind='release_outcome').exists()):
        permitted -= {'observe_release', 'prepare_readiness'}
    if permitted - {'observe_release'}:
        try:
            domain.ensure_open(dossier)
        except (PermissionDenied, ValidationError):
            permitted.intersection_update({'observe_release'})
    for action in list(permitted):
        try:
            if action in ('capture_source', 'capture_gate', 'record_progress', 'observe_release', 'record_glpi_request') and not panel['proofs']:
                permitted.remove(action)
                continue
            if action in ('record_glpi_request', 'record_progress'):
                decision_authority(f.actor, f.case, 'PM')
                if action == 'record_progress':
                    domain.approved_plan(dossier)
                else:
                    domain.upstream(dossier)
            if action == 'prepare_readiness':
                domain.readiness_inputs(dossier)
            if requested == 'preview' and action in ('verify_source', 'verify_gate') and not choices(f.actor, f.case, dossier.pk, action):
                permitted.remove(action)
        except (PermissionDenied, ValidationError):
            permitted.discard(action)
    return permitted


def reassessment(actor, row):
    """A failed verification alone can mean lost access. Require a real successor to the verified inputs."""
    if (row.definition != workflow.DEFINITION or row.status != 'verified' or row.cancel_requested
            or row.lease_until and row.lease_until > timezone.now()):
        return None
    try:
        factory.access(actor, row.case, 'factory.manage', workflow.DEFINITION)
        dossier = workflow.subject(row, actor)
        domain.ensure_open(dossier)
        ready = workflow.prepared(row)
        if not ready or domain.latest(dossier, 'release_outcome', False):
            return None
        require(ready.actor, row.case, 'delivery.manage')
        before = ready.snapshot
        try:
            current = domain.readiness_inputs(dossier)
        except ValidationError as exc:
            # The native service stops at an obsolete request before returning any inputs.
            # Fail closed for every other validation failure, including an unknown future hold.
            if getattr(exc, 'code', None) != domain.REQUEST_INPUTS_CHANGED:
                return None
            request = domain.latest(dossier, 'glpi_request')
            if request.pk != before.get('request_id') or request.snapshot != before.get('upstream'):
                return None
            current = dict(upstream=domain.upstream(dossier), request_id=request.pk,
                           glpi=domain.verified_gates(dossier, domain.GLPI_GATES, request.data['external_ref']))
            if current['upstream'] == request.snapshot:
                return None
    except (PermissionDenied, ValidationError):
        return None
    changes = []
    prior = before.get('upstream') or {}
    if current['upstream'] != prior:
        if current['upstream']['gates'] != prior.get('gates'):
            changes.append('delivery approvals')
        if current['upstream']['planning_id'] != prior.get('planning_id'):
            changes.append('Planning approval')
        if current['upstream']['kickoff_id'] != prior.get('kickoff_id'):
            changes.append('kickoff record')
    if current['request_id'] != before.get('request_id'):
        changes.append('release request')
    if current['glpi'] != before.get('glpi'):
        changes.append('GLPI approvals')
    if not changes:
        return None
    pin = digest([actor.pk, str(row.case_id), row.case.revision, row.pk, row.revision, row.source_head_id,
                  dossier.pk, ready.pk, before, current])
    return {'pin': pin, 'changed': ', '.join(changes)}


def review_reason(value):
    if normal(value) in {'', 'skip', 'unknown', 'none', 'confirm', 'yes', 'go ahead', 'confirm delivery reassessment'}:
        raise ValueError
    return value.strip()


def reassess(f, row):
    proposal = reassessment(f.actor, row)
    if not proposal or f.state.get('release_reassessment', proposal['pin']) != proposal['pin']:
        raise Unavailable('I can’t confirm a change to this verified delivery under your current access. '
                          'Review the release checks before requesting another assessment.')
    f.state['release_reassessment'] = proposal['pin']
    f.facts.append(('Changed evidence', proposal['changed']))
    reason = f.field('reason', 'Your reason', 'What changed, and why should I reopen this readiness check?',
                     parse=review_reason)
    f.confirm('Confirm delivery reassessment', [proposal, reason],
              'I’ll return this work for a fresh readiness check. The prior record and budget stay in place. '
              'This does not approve or dispatch a deployment.')
    # Serialize with both native work actions and project evidence changes. Recheck under those locks.
    with transaction.atomic():
        locked = FactoryWork.objects.select_for_update(of=('self',)).select_related('source_head').get(
            pk=row.pk, case_id=row.case_id, definition=workflow.DEFINITION)
        locked.case = lock_case(f.actor, row.case_id, 'factory.manage', row.case.revision)
        list(Grant.objects.select_for_update().filter(case_id=row.case_id).order_by('pk').values_list('pk', flat=True))
        actor = get_object_or_404(get_user_model(), pk=f.conversation.actor_id, is_active=True)
        if reassessment(actor, locked) != proposal:
            raise Unavailable('The delivery evidence changed. Review the current release checks again.')
        workflow.reassess(actor, locked.pk, row.revision, reason)
    return recorded(f, 'I reopened this delivery for a readiness check. No deployment was approved or sent.',
                    suggestions=['Show release checks'])


def planning_hold(f, row):
    """Answer a readiness question at the first known hold. Full gate reviews stay separate."""
    if row.status != 'waiting' or row.cancel_requested:
        return None
    panel = f.read(delivery.planning_exit, row.pk)
    checks = {item['name']: item['status'] for item in panel['checklist']}
    # Use only the authorised checklist, never an exception message or hidden source.
    # Additional checks indicate an intake or baseline problem. For those, or
    # any prior readiness/actual release, keep the full historical view.
    if (checks.keys() == {'planning_sources', 'planning_decision'} and 'held' in checks.values()
            and not DeliveryRecord.objects.filter(dossier__case=row.case, dossier_id=row.request['dossier'],
                                                  kind__in=('release_ready', 'release_outcome')).exists()):
        blocker = 'planning_sources' if checks['planning_sources'] == 'held' else 'planning_decision'
        title, next_step = workflow.STATIONS[blocker]
        return show(f, f'I can’t confirm go-live readiness yet. {title} is on hold. '
                    f'{next_step}\nI stopped at this check. Choose “Show release checks” to see the later gates.',
                    status='Release checks', suggestions=['Show planning exit', 'Show release checks'])
    # A full-register reply pins its own authorised source, not this preliminary check.
    f.state['reads'].pop()


def apply(f, action, row):
    if action == 'reassess_release':
        return reassess(f, row)
    if action == 'preview' and f.state.pop('readiness_question', False):
        hold = planning_hold(f, row)
        if hold:
            return hold
    pk = f.state['work_id']
    panel = f.read(delivery.release_register, pk)
    dossier = domain.dossier_for(f.case, panel['dossier_id'], current=False)
    f.facts.append(('Release candidate', dossier.candidate.reference))
    allowed = available(f, panel, dossier, action)
    if action == 'preview':
        lines = [f"{r['title']} · {r['status']} · {r['authority']}" for phase in panel['phases'] for r in phase['checks']]
        if panel['release']:
            lines.insert(0, 'Observed release · ' + panel['release']['reference'] + ' · ' + panel['release']['released_at'])
        suggestions = [label for key, label in LABELS.items() if key in allowed] + ['Show planning exit']
        proposal = reassessment(f.actor, row)
        if proposal:
            lines.insert(0, 'Changed since verification · ' + proposal['changed'])
            suggestions.insert(0, 'Reassess delivery evidence')
            f.state['release_reassessment'] = proposal['pin']
        return show(f, '\n'.join(lines) or 'No current checks are available.', status='Release checks',
                    suggestions=suggestions)
    if action not in allowed:
        raise Unavailable('This delivery needs the current source, authority and earlier decisions before this step.')
    body = dict(**versions(panel), action=action)
    f.facts.append(('Step', LABELS[action]))
    effect = 'I’ll record the supplied reference. This does not grant deployment authority.'
    if action in ('capture_source', 'capture_gate'):
        kinds = source_options(f.actor, f.case) if action == 'capture_source' else [
            (kind, f"{kind.replace('_', ' ').title()} · {gates.GATE_OWNERS[kind]}", kind) for kind in delivery.GATE_KINDS]
        body.update(kind=f.choose('kind', 'Record type', kinds, auto=False),
                    reference=f.field('reference', 'External reference', 'What reference did the source owner supply?', max_len=240),
                    evidence_id=evidence(f, panel['proofs']))
        if action == 'capture_source':
            body['payload'] = source_payload(f, body['kind'])
    elif action in ('verify_gate', 'verify_source'):
        body['gate_id' if action == 'verify_gate' else 'source_id'] = select(f, dossier, action)
        effect = 'I’ll check this exact owner record through the configured verification service. A check cannot grant external approval.'
    elif action == 'observe_release':
        body.update(actual_release(f, dict(panel, release_evidence=panel['proofs'])), action='observe_release')
        effect = 'I’ll log the release you observed and request the go-live checks. This does not dispatch a deployment.'
    elif action == 'prepare_readiness':
        effect = 'I’ll ask the delivery service to verify the current approvals and record readiness. Deployment stays separate.'
    else:
        if action == 'record_progress':
            kinds = [('progress', 'Progress')]
            if can(f.actor, f.case, 'meeting.read') and choices(f.actor, f.case, dossier.pk, action):
                kinds.append(('kickoff', 'Kickoff'))
            body['kind'] = f.choose('kind', 'Activity', kinds)
            body['meeting_version_id'] = select(f, dossier, action) if body['kind'] == 'kickoff' else None
        else:
            body['reference'] = f.field('reference', 'Release request', 'What is the recorded GLPI request reference?', max_len=240)
        body.update(evidence_id=evidence(f, panel['proofs']), note=f.field('note', 'Note', 'What does the record confirm?'))
    f.confirm('Confirm release record', body, effect, durable=action in ('verify_gate', 'verify_source') or bool(body.get('private_log_id')))
    invoke(f.actor, delivery.release_action, pk, body=body)
    return recorded(f, 'The delivery step is recorded. Check the release register for the current findings.', suggestions=['Show release checks'])
