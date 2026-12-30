"""Progress recorded by the worker, independent reviewers, and native delivery services."""
import hashlib
import json

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.agents.models import AgentRun
from apps.core.evidence_access import public_agent_runs
from apps.core.services import add_evidence, lock_case
from apps.core.presentation import readable
from apps.core.read_observation import read_observation
from apps.documents.models import PublicationReceipt
from apps.documents.controlled import validate_review
from apps.finance.models import InvoiceDelivery, InvoiceReview
from apps.workflows import line_stations
from apps.workflows.factory import uncertain_job
from apps.workflows.models import FactoryAttempt, FactoryWork, HumanTask, TaskEvent

from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, Problem, array, choice, endpoint, nullable, obj
from .work import FINANCE_INVOICE, observed_work, panels_for
from .work_proofs import KIND


FACTS = ('drafted', 'reviewed', 'approved', 'sent', 'receipt', 'verified')
OUTCOME = choice('delivered', 'not_delivered', 'unknown')
OBSERVATION_KIND = 'agent_private_delivery_observation_v1'
EFFECT = obj({'job_id': ID, 'job_type': TEXT})
OBSERVATION = obj({'id': ID, 'effect': EFFECT, 'outcome': OUTCOME, 'proof_id': ID, 'reason': TEXT, 'recorded_at': DATETIME})
STEPS = {
    'intake': 'Intake', 'execution': 'Agent and team work', 'decision': 'Human decision',
    'delivery': 'Delivery and receipt', 'verified': 'Verified result',
}
STATION = obj({'key': choice(*STEPS), 'name': TEXT, 'position': ID,
               'status': choice('recorded', 'current', 'pending', 'unknown'), 'owner': nullable(TEXT)})
# 6 Dec 2026: the line's own stations (apps/workflows/line_stations) and this reader's next step; the page draws these
# instead of the generic five steps above, which stay for older readers.
LINE_STATION = obj({'key': TEXT, 'label': TEXT, 'role': TEXT, 'agent': BOOLEAN, 'status': choice('done', 'current', 'todo', 'skipped')})
NEXT_STEP = obj({'text': TEXT, 'for_you': BOOLEAN, 'target': nullable(TEXT), 'button': nullable(TEXT)})
LINE = obj({'stations': array(LINE_STATION, limit=12), 'current_station': nullable(TEXT), 'closed': BOOLEAN, 'next_step': NEXT_STEP})


@endpoint(response=obj({
    'work_id': ID, 'as_of': DATETIME, 'next_step': TEXT, 'blocker': {'type': 'string'},
    'owner': nullable(TEXT),
    'station': STATION, 'stations': array(STATION), 'line': nullable(LINE),
    'started_at': DATETIME, 'started_by': TEXT, 'verified_at': nullable(DATETIME),
    'facts': obj(dict.fromkeys(FACTS, nullable(BOOLEAN))),
    'worker_history_url': TEXT, 'decision_history_url': TEXT, 'evidence_history_url': TEXT,
    'can_record_delivery_observation': BOOLEAN, 'delivery_observation_url': nullable(TEXT),
    'uncertain_effects': array(EFFECT),
    'last_activity': nullable(obj({
        'kind': TEXT, 'status': TEXT, 'at': DATETIME, 'agent_process': nullable(TEXT),
        'evidence_id': nullable(ID),
    })),
}), summary='Read observed work progress and independently recorded results')
@read_observation
def tracking(request, work_id):
    work, row, protected = observed_work(request.user, work_id)
    if protected.get('recipient_only') or protected.get('handoff'):
        raise Http404
    attempt = FactoryAttempt.objects.filter(activity__work=work).select_related('activity').order_by('-pk').first()
    activity = None
    if attempt:
        source = public_agent_runs(AgentRun.objects.filter(case_id=work.case_id, pk=attempt.agent_run_id)).values(
            'process_id', 'evidence_id').first() if attempt.agent_run_id else None
        activity = {'kind': readable(attempt.activity.kind), 'status': attempt.phase, 'at': attempt.created_at,
                    'agent_process': source['process_id'] if source else None,
                    'evidence_id': source['evidence_id'] if source else None}

    reviews = TaskEvent.objects.filter(task__case_id=work.case_id, task__context__work=work.pk,
                                       task__factory_key__startswith=f'factory:{work.pk}:',
                                       data__verdict__in=('approve', 'return', 'reject'))
    recorded_decision = reviews.select_related('actor').order_by('-pk').first()
    latest = recorded_decision.data['verdict'] if recorded_decision else None
    facts = dict.fromkeys(FACTS)
    facts['reviewed'] = True if latest else None
    facts['approved'] = True if latest == 'approve' else False if latest else None
    facts['verified'] = work.status == 'verified' and not row.get('readiness_changed', False)
    weekly_task = None
    weekly_review = None
    if work.definition == 'pmo-weekly-report/v1':
        panel = row['reporting']
        version = panel['document']
        facts.update(drafted=bool(version), reviewed=False, approved=False, sent=False, receipt=False)
        if version:
            weekly_task = HumanTask.objects.filter(case=work.case, version=version, status='open').first()
            weekly_review = version.reviews.select_related('actor').order_by('-pk').first()
            facts['reviewed'] = weekly_review is not None
            if weekly_review and weekly_review.verdict == 'approve' and not panel['readiness_changed']:
                try:
                    facts['approved'] = validate_review(work.case, version) is not None
                except (PermissionDenied, ValidationError):
                    pass
    if work.definition == FINANCE_INVOICE:
        facts['drafted'] = work.invoice_id is not None
        if work.invoice_id:
            latest = InvoiceReview.objects.filter(invoice_id=work.invoice_id).order_by('-pk').values_list(
                'verdict', flat=True).first()
            facts['reviewed'] = latest is not None
            facts['approved'] = latest == 'approve'
            delivered = InvoiceDelivery.objects.filter(invoice_id=work.invoice_id).exists()
            facts['sent'] = facts['receipt'] = True if delivered else None
    else:
        publication = work.document_publications.filter(factory_source_id=work.source_head_id,
            version__document__case_id=work.case_id).select_related('review').order_by('-pk').first()
        if publication:
            facts['drafted'] = True
            if work.definition != 'pmo-weekly-report/v1' and publication.review_id and publication.review.version_id == publication.version_id:
                facts['reviewed'] = True
                facts['approved'] = publication.review.verdict == 'approve'
            recipients = set(publication.recipient_ids)
            received = set(PublicationReceipt.objects.filter(publication=publication).values_list('recipient_id', flat=True))
            facts['receipt'] = bool(recipients & received)
            facts['sent'] = bool(recipients) and recipients == received

    station = 'intake'
    if activity or work.status not in ('ready', 'configuration_needed'):
        station = 'execution'
    if weekly_task or any(task.status == 'open' for task in row.get('tasks', ())) or row.get('department_wait'):
        station = 'decision'
    if work.status == 'waiting_effect' or facts['receipt']:
        station = 'delivery'
    if facts['verified']:
        station = 'verified'
    history = f'/api/v1/work/{work.pk}/history?kind='
    effects = original_effects(row)
    owner = row.get('owner') or None
    if weekly_task and station == 'decision' and not row['reporting']['review_verdicts']:
        owner = weekly_task.required_role
    initiator = work.actor.get_full_name() or work.actor.get_username()
    reviewer = weekly_review.actor if weekly_review else recorded_decision.actor if recorded_decision else None
    station_actors = {'intake': initiator, 'decision': reviewer.get_full_name() or reviewer.get_username() if reviewer else None}
    if work.definition == 'pmo-weekly-report/v1':
        content_id = panel['data']['inputs']['content_id']
        if content_id and work.weekly_writing.filter(status='ready', evidence_id=content_id).exclude(generation_id='').exists():
            station_actors['execution'] = 'Tola'
        delivered_to = [entry['recipient'] for entry in panel['delivery'] if entry['receipt']]
        if delivered_to:
            station_actors['delivery'] = delivered_to[0] if len(delivered_to) == 1 else f'{len(delivered_to)} recipients'
    recorded = {'intake': True, 'execution': bool(attempt), 'decision': facts['reviewed'],
                'delivery': facts['receipt'], 'verified': facts['verified']}
    names = list(STEPS)
    index = names.index(station)
    stations = [{'key': key, 'name': STEPS[key], 'position': position + 1,
                 'status': 'current' if key == station else 'recorded' if recorded[key]
                 else 'unknown' if position < index else 'pending',
                 'owner': owner if key == station else station_actors.get(key)} for position, key in enumerate(names)]
    return {'work_id': work.pk, 'as_of': timezone.now(), 'next_step': row.get('next_action') or 'Review the current work.',
            'line': line_read(work, row, request.user),
            'blocker': row.get('blocker') or '', 'owner': owner,
            'started_at': work.created_at, 'started_by': initiator,
            'verified_at': work.last_verification_at if facts['verified'] else None,
            'station': stations[index], 'facts': facts, 'last_activity': activity, 'stations': stations,
            'can_record_delivery_observation': bool(effects), 'uncertain_effects': effects,
            'delivery_observation_url': f'/api/v1/work/{work.pk}/delivery-observations',
            'worker_history_url': history + 'worker', 'decision_history_url': history + 'decision',
            'evidence_history_url': history + 'evidence'}


def line_read(work, row, actor=None):
    """The line's own stations and this reader's next step, or None for a line with none registered."""
    walked = line_stations.progress(work, row)
    if walked is None:
        return None
    rows, current = walked
    panels = {panel['key'] for panel in panels_for(work, row)[0]}
    return {'stations': rows, 'current_station': current, 'closed': work.status == 'cancelled',
            'next_step': line_stations.next_step(work, row, current, panels, actor)}


def delivery_work(actor, work_id):
    work, row, protected = observed_work(actor, work_id)
    if protected.get('recipient_only') or protected.get('handoff'):
        raise Http404
    return work, row


def original_effects(row):
    if not row.get('can_reconcile'):
        return []
    return [{'job_id': job.pk, 'job_type': job._meta.model_name}
            for job in row.get('jobs', ()) if uncertain_job(job)]


def observation(row):
    return {'id': row.pk, 'recorded_at': row.created_at, **json.loads(row.body)}


@endpoint(response=obj({'items': array(OBSERVATION, limit=25)}),
          summary='Read human observations about the original delivery')
def delivery_observations(request, work_id):
    work, _ = delivery_work(request.user, work_id)
    recorded = work.case.evidence.filter(kind=OBSERVATION_KIND, source=f'work-delivery/v1:{work.pk}')
    return {'items': [observation(row) for row in recorded.order_by('-pk')[:25]]}


@endpoint(method='POST', request=obj({'expected_revision': REVISION, 'case_revision': REVISION, 'outcome': OUTCOME,
    'effect': EFFECT, 'proof_id': ID, 'reason': {**TEXT, 'maxLength': 4000}}), response=OBSERVATION, status=201,
          summary='Record an authorised human observation while native delivery reconciliation is pending')
def record_delivery_observation(request, work_id, *, body):
    actor = request.user
    work, _ = delivery_work(actor, work_id)
    reason = body['reason'].strip()
    if not reason:
        raise ValidationError('Enter what you checked about the original delivery.')
    with transaction.atomic():
        work = FactoryWork.objects.select_for_update().get(pk=work_id)
        case = lock_case(actor, work.case_id, 'evidence.add')
        current, row = delivery_work(actor, work_id)
        if not row.get('can_reconcile'):
            raise PermissionDenied('Current recovery responsibility is required.')
        if current.revision != body['expected_revision'] or body['effect'] not in original_effects(row):
            raise Problem(409, 'conflict', 'Review the current delivery before recording an observation.')
        proof = get_object_or_404(case.evidence, pk=body['proof_id'], kind=KIND, source=f'work-proof/v1:{work.pk}')
        source = f'work-delivery/v1:{work.pk}'
        recorded = json.dumps({'outcome': body['outcome'], 'effect': body['effect'], 'proof_id': proof.pk,
                               'reason': reason}, sort_keys=True)
        existing = case.evidence.filter(kind=OBSERVATION_KIND, source=source, created_by=actor,
                                        sha256=hashlib.sha256(recorded.encode()).hexdigest()).first()
        row = existing or add_evidence(actor, case.pk, OBSERVATION_KIND, recorded, source, body['case_revision'])
        return observation(row)
