"""Current Planning packet, received facts and scoped Delivery handoff."""
import re
from time import monotonic

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_datetime

from adapters.planning_packet import INPUT, PURPOSES
from apps.core.evidence_access import public_evidence
from apps.core.read_budget import limit_queries
from apps.core.read_observation import read_observation
from apps.core.services import lock_case
from apps.identity.services import active_case_grants, visible_cases
from apps.pmo import planning as domain, planning_inputs, planning_sources
from apps.pmo.models import ActionItem
from apps.pmo.models import DeliveryDossier, DeliverySource
from apps.policy.services import decision_authority
from apps.workflows import factory_planning
from apps.workflows.factory_progress import wake_waiting

from .commands import require_line
from .delivery import PROOF, RESPONSE, proof_rows, recorded
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, array, choice, endpoint, nullable, obj


DEPARTMENT = choice(*planning_inputs.DEPARTMENTS)
EFFORT = choice('known', 'unknown', 'not_applicable')
DAYS = {'type': 'string', 'pattern': r'^[0-9]{1,9}(?:\.[0-9]{1,3})?$'}
NOTE = {**TEXT, 'maxLength': 4000}
EMPTY_TEXT = {'type': 'string'}
FACT = obj({'id': ID, 'version': REVISION, 'source_id': ID, 'source_party': TEXT, 'received_at': DATETIME,
    'summary': TEXT, 'effort_state': EFFORT, 'person_days': nullable(DAYS), 'changed_effort': BOOLEAN})
RECORDED = obj({'revision': REVISION, 'record_id': ID})
DATE = {'type': 'string', 'format': 'date'}
CONFIRMATION = obj({'confirmed': BOOLEAN, 'can_confirm': BOOLEAN})
BASELINE = obj({'state': choice('adopted', 'ready', 'held', 'not_ready'), 'revision': nullable(REVISION), 'held': EMPTY_TEXT,
    'steps': array(obj({'key': TEXT, 'label': TEXT, 'state': choice('done', 'waiting', 'held'), 'detail': TEXT}), limit=10),
    'sources': array(obj({'label': TEXT, 'evidence_id': ID}), limit=10), 'can_agree': BOOLEAN,
    'methods': array(TEXT, limit=20), 'signer': nullable(TEXT), 'signer_named': BOOLEAN, 'signer_title': nullable(TEXT), 'agreed_on': nullable(DATE)},
    optional=('signer_named', 'signer_title', 'agreed_on'))


# 10 Dec 2026 (L05 stations): the plan the station boards draw, from records the server already holds: Costing's milestones by week and
# billing split, the planned start from the engagement, and who recorded the plan, the baseline and the hand-off, and when.
STEP = obj({'at': DATETIME, 'by': TEXT})
WEEK = {'type': 'integer', 'minimum': 1, 'maximum': 52}
# 10 Dec 2026: the PM's own version of the plan (a phase and its milestone by name, its weeks, and which Costing milestone it came from)
# 10 Dec 2026: and the billing stage it carries (an index into the stages below, or none) with Tola's reason for the phase
PHASE = obj({'origin': nullable({'type': 'integer', 'minimum': 0, 'maximum': 13}), 'phase': {**TEXT, 'maxLength': 160}, 'milestone': {**TEXT, 'maxLength': 160}, 'weeks': WEEK,
             'stage': nullable({'type': 'integer', 'minimum': 0, 'maximum': 5}), 'why': {**EMPTY_TEXT, 'maxLength': 600}})
SCHEDULE = obj({'planned_start': nullable(DATE), 'weeks': nullable(WEEK),
    'milestones': array(obj({'name': TEXT, 'start_week': WEEK, 'end_week': WEEK}), limit=14),
    'billing_stages': array(obj({'name': TEXT, 'percent': TEXT, 'trigger': TEXT, 'amount': nullable(TEXT)}), limit=6),
    'sow_total': nullable(TEXT), 'initial_stage': nullable({'type': 'integer', 'minimum': 0, 'maximum': 5}),
    'tola_phases': array(PHASE, limit=14),
    'planned_milestones': array(obj({'name': TEXT, 'phase': TEXT, 'weeks': WEEK, 'start_week': WEEK, 'end_week': WEEK,
                                     'billing_stage': nullable(obj({'name': TEXT, 'percent': TEXT, 'trigger': TEXT}))}), limit=14),
    'confirmed': nullable(STEP), 'agreed': nullable(obj({'at': DATETIME, 'by': TEXT, 'version': REVISION, 'signer': nullable(TEXT), 'client': nullable(TEXT)}, optional=('signer', 'client'))), 'handed_at': nullable(DATETIME),
    'revision': nullable(obj({'number': REVISION, 'at': DATETIME, 'by': TEXT, 'phases': array(PHASE, limit=14)}))}, optional=('revision',))


def schedule(actor, case, head, ready):
    """The plan as it stands: None when the project has no milestones, billing split or recorded step yet."""
    from apps.identity.services import can
    from apps.pmo import commercial_stations as stations, plan_split, planning_costing, planning_revision
    from apps.pmo.commercial_models import BaselineAdoption
    from apps.pmo.engagement_models import EngagementDetails
    from apps.pmo.models import CommercialCase

    name_of = lambda user: user.get_full_name() or user.username
    estimates = stations.current_estimates(case)
    milestones = [{key: row[key] for key in ('name', 'start_week', 'end_week')} for row in (estimates.payload.get('milestones') or [])] if estimates else []
    dossier = CommercialCase.objects.filter(case=case).select_related('current').first()
    split = stations.current_split(dossier.current) if dossier and dossier.current else None
    readable_split = bool(split and can(actor, case, 'commercial.read'))
    stages = planning_revision.costing_stages(case) if readable_split else []
    sow_total, amounts = planning_revision.sow_amounts(case) if readable_split else (None, [])
    stages = [{**row, 'amount': amount} for row, amount in zip(stages, amounts)]
    start = EngagementDetails.objects.filter(case=case).order_by('-pk').values_list('planned_start', flat=True).first() if can(actor, case, 'engagement.read') else None
    done = planning_costing.confirmation(case, head) if head else None
    adoption = BaselineAdoption.objects.filter(revision__dossier__case=case).select_related('actor', 'revision').order_by('-pk').first()
    handed = DeliverySource.objects.filter(dossier__case=case, kind='scope_baseline', evidence=ready).order_by('-pk').first() if ready and can(actor, case, 'delivery.read') else None
    revised = planning_revision.latest(case, head)
    if not (milestones or stages or done or adoption or handed):
        return None
    first = plan_split.initial_index(stages)
    planned = planning_revision.milestones(case, head) if done else []
    return {'planned_start': start, 'weeks': max((row['end_week'] for row in milestones), default=None), 'milestones': milestones, 'billing_stages': stages,
            'confirmed': {'at': done.created_at, 'by': name_of(done.actor)} if done else None,
            'agreed': {'at': adoption.created_at, 'by': name_of(adoption.actor), 'version': adoption.revision.number,
                       **agreed_by(actor, case, adoption)} if adoption else None,
            'handed_at': handed.created_at if handed else None,
            'revision': {'number': revised.number, 'at': revised.created_at, 'by': name_of(revised.actor), 'phases': planning_revision.readable(revised.phases)} if revised else None,
            'sow_total': sow_total, 'initial_stage': first, 'tola_phases': planning_revision.readable(planning_revision.baseline(case, head)),
            'planned_milestones': [{'name': m.name, 'phase': m.phase, 'weeks': m.weeks, 'start_week': m.start_week, 'end_week': m.end_week, 'billing_stage': m.billing_stage} for m in planned]}


def agreed_by(actor, case, adoption):
    """Who agreed for the client and which client, when the recorded response and contact can be read (the PM only recorded it)."""
    from apps.core.models import ClientContactRevision
    from apps.identity.services import can
    from apps.pmo import commercial_client_response as responses

    signer = client = None
    try:
        metadata = responses.current_for_signature(actor, case, adoption.response.evidence, adoption.revision_id)
        signer = responses.read(actor, case, metadata)[0]['client_name'] if metadata is not None else None
    except (ValidationError, PermissionDenied, TypeError, AttributeError, KeyError):
        pass
    if can(actor, case, 'engagement.read'):
        contact = ClientContactRevision.objects.filter(case=case, purpose='project').order_by('-number').first()
        client = contact.client_name if contact else None
    return {'signer': signer, 'client': client}


def handoff_label(reference, made):
    """The delivery hand-off as a person reads it: the stored id 'planning-packet-188' is a machine reference, not a name."""
    if re.fullmatch(r'planning-packet-\d+', reference or ''):
        return f"Planning handoff, {made.strftime('%-d %b %Y')}"
    return reference


@endpoint(response=obj({
    'revision': REVISION, 'packet_id': nullable(ID), 'packet': nullable(INPUT), 'finding': EMPTY_TEXT,
    'can_record_input': BOOLEAN, 'review_roles': array(TEXT), 'effort_reviewed': BOOLEAN,
    'departments': array(obj({'department': DEPARTMENT, 'input': nullable(FACT)})),
    'readiness': nullable(obj({'evidence_id': ID, 'delivery_dossiers': array(obj({'id': ID, 'label': TEXT}), limit=25),
        'source_ids': array(ID, limit=25)})),
    'can_attach_plan': BOOLEAN, 'agreed_plan_id': nullable(ID), 'baseline': nullable(BASELINE), 'plan_confirmation': nullable(CONFIRMATION),
    'schedule': nullable(SCHEDULE),
}, optional=('can_attach_plan','agreed_plan_id','baseline','plan_confirmation','schedule')), summary='Read the current Planning packet, received department input, readiness and exact Delivery handoff')
@read_observation
def detail(request, case_id):
    from apps.identity.factory_access import readable_cases
    from apps.identity.services import can

    actor = request.user
    case = get_object_or_404(readable_cases(actor), pk=case_id, kind='project')
    domain.readable(actor, case)
    with limit_queries(1400, deadline=monotonic() + 10):
        head = domain.latest(case, 'packet')
        packet_value = None
        collection = {}
        finding = ''
        if head:
            try:
                packet, data = domain.packet(case, head.pk)
            except (ValidationError, PermissionDenied):
                finding = 'Review the current scope, packet sources and recording authority.'
            else:
                packet_value = data['payload']
                collection = planning_inputs.received_projection(case, packet, packet_value) or {}
        records = [row['record'] for row in collection.get('rows', []) if row['record']]
        visible_ids = set(public_evidence(case.evidence.filter(pk__in=[row['source'] for row in records]))
                          .values_list('pk', flat=True))
        visible_facts = {row['department']: {**{key: row[key] for key in FACT['properties'] if key != 'source_id'},
                         'source_id': row['source']} for row in records if row['source'] in visible_ids}
        review_roles = []
        if collection.get('changed') and all(can(actor, case, a) for a in ('planning.coordinate', 'commercial.read', 'costing.read', 'costing.source.read')):
            try:
                _, criteria = domain.criteria(case)
            except (ValidationError, PermissionDenied):
                criteria = {}
            for role in criteria.get('department_inputs', {}).get('reviewer_roles', []):
                try:
                    decision_authority(actor, case, role)
                except (ValidationError, PermissionDenied):
                    continue
                review_roles.append(role)
        readiness = None
        if packet_value is not None and can(actor, case, 'delivery.read'):
            ready = domain.latest(case, 'ready')
            if ready:
                try:
                    pinned = domain.current_readiness(case, ready.pk)
                except (ValidationError, PermissionDenied):
                    finding = 'The recorded readiness needs review against the current sources.'
                else:
                    dossiers = DeliveryDossier.objects.filter(case=case, candidate_id=pinned['inputs']['candidate_id'])
                    handoffs = DeliverySource.objects.filter(dossier__in=dossiers, kind='scope_baseline', evidence=ready)
                    readiness = {'evidence_id': ready.pk, 'delivery_dossiers': [
                        {'id': pk, 'label': handoff_label(label, made)}
                        for pk, label, made in dossiers.order_by('-pk').values_list('pk', 'candidate__reference', 'created_at')[:25]],
                        'source_ids': list(handoffs.order_by('-pk').values_list('pk', flat=True)[:25])}
    from apps.pmo import planning_agreement
    agreed = planning_agreement.latest(case, head) if head and packet_value is not None else None
    from apps.pmo import planning_baseline
    try:
        baseline = planning_baseline.read(actor, case) if packet_value is not None else None
    except (ValidationError, PermissionDenied):
        baseline = None
    from apps.pmo import planning_costing
    try:
        confirmation = (planning_costing.state(actor, case, head) if head and packet_value is not None and packet_value.get('costing_backed') else None)
    except (ValidationError, PermissionDenied):
        confirmation = None
    plan = schedule(actor, case, head, domain.latest(case, 'ready')) if packet_value is not None else None
    return {'schedule': plan, 'baseline': baseline, 'plan_confirmation': confirmation, 'can_attach_plan': bool(head and packet_value is not None and planning_agreement.may_attach(actor, case)),
            'agreed_plan_id': agreed.pk if agreed else None,
            'revision': case.revision, 'packet_id': head.pk if head else None, 'packet': packet_value,
            'finding': finding or collection.get('finding') or '', 'review_roles': review_roles,
            'can_record_input': bool(collection) and can(actor, case, 'planning.coordinate'),
            'effort_reviewed': collection.get('effort_reviewed', False),
            'departments': [{'department': row['department'], 'input': visible_facts.get(row['department'])}
                            for row in collection.get('rows', [])], 'readiness': readiness}


COMMAND = {'oneOf': [
    obj({'action': {'const': 'capture'}, 'revision': REVISION, 'previous_id': nullable(ID), 'packet': INPUT}),
    obj({'action': {'const': 'align'}, 'revision': REVISION, 'packet_id': ID,
         'purpose': choice(*PURPOSES), 'meeting_version_id': ID}),
    obj({'action': {'const': 'attach_agreed_plan'}, 'revision': REVISION, 'packet_id': ID, 'upload_id': ID}),
    obj({'action': {'const': 'confirm_plan'}, 'revision': REVISION, 'packet_id': ID}),
    obj({'action': {'const': 'save_plan'}, 'revision': REVISION, 'packet_id': ID, 'phases': array(PHASE, limit=14)}),
    obj({'action': {'const': 'agree_baseline'}, 'revision': REVISION, 'method': {**TEXT, 'maxLength': 200},
         'sow_locator': {**EMPTY_TEXT, 'maxLength': 500}, 'prd_locator': {**EMPTY_TEXT, 'maxLength': 500},
         'signer_name': {**TEXT, 'maxLength': 160}}, optional=('signer_name',)),
    obj({'action': {'const': 'prepare_readiness'}, 'revision': REVISION, 'packet_id': ID}),
    obj({'action': {'const': 'handoff'}, 'revision': REVISION, 'readiness_id': ID, 'dossier_id': ID}),
]}


@endpoint(method='POST', request=COMMAND, response=RECORDED,
          summary='Capture exact Planning sources, align a meeting, prepare readiness or hand it off to Delivery')
@transaction.atomic
def command(request, case_id, *, body):
    actor = request.user
    action = body['action']
    if action == 'confirm_plan':
        # The PM's confirmation of Tola's plan from Costing; Planning's own permissions are checked inside.
        from apps.pmo import planning_costing
        from apps.workflows.models import FactoryWork
        from apps.core.models import Case
        planning_costing.confirm(actor, case_id, body['packet_id'], body['revision'])
        pks = list(FactoryWork.objects.filter(case_id=case_id, definition=factory_planning.DEFINITION).values_list('pk', flat=True)[:20])
        transaction.on_commit(lambda: [wake_waiting(pk) for pk in pks])
        return {'revision': Case.objects.get(pk=case_id).revision, 'record_id': body['packet_id']}
    if action == 'save_plan':
        # The PM's changes to Tola's plan, before it is confirmed; the same PM who may confirm it. Costing's estimate is not changed.
        from apps.core.models import Case
        from apps.pmo import planning_revision
        saved = planning_revision.save(actor, case_id, body['packet_id'], body['revision'], body['phases'])
        return {'revision': Case.objects.get(pk=case_id).revision, 'record_id': saved.pk}
    if action == 'agree_baseline':
        # The project's baseline is its own record (Costing's approved, client-signed SOW); no Planning permission is borrowed for it.
        from apps.pmo import planning_baseline
        from apps.workflows.models import FactoryWork
        adopted = planning_baseline.agree(actor, case_id, body['revision'], body['method'], body['sow_locator'], body['prd_locator'], body.get('signer_name'))
        from apps.core.models import Case
        pks = list(FactoryWork.objects.filter(case_id=case_id, definition=factory_planning.DEFINITION).values_list('pk', flat=True)[:20])
        transaction.on_commit(lambda: [wake_waiting(pk) for pk in pks])
        return {'revision': Case.objects.get(pk=case_id).revision, 'record_id': adopted.pk}
    case = lock_case(actor, case_id, 'planning.coordinate' if action in ('capture', 'align','attach_agreed_plan') else 'planning.prepare',
                     body['revision'])
    domain.readable(actor, case)
    if action == 'capture':
        saved = domain.capture(actor, case.pk, body['packet'], body['previous_id'])
    elif action == 'align':
        saved = domain.align(actor, case.pk, body['packet_id'], body['purpose'], body['meeting_version_id'])
    elif action == 'attach_agreed_plan':
        from apps.pmo.planning_agreement import attach
        saved = attach(actor, case, body['packet_id'], body['upload_id'])
    elif action == 'prepare_readiness':
        saved = domain.prepare(actor, case.pk, body['packet_id'])
    else:
        saved = domain.bridge(actor, case.pk, body['readiness_id'], body['dossier_id'])
    case.refresh_from_db(fields=['revision'])
    return {'revision': case.revision, 'record_id': saved.pk}


@endpoint(method='POST', request=obj({
    'revision': REVISION, 'packet_id': ID, 'department': DEPARTMENT, 'previous_id': nullable(ID), 'source_id': ID,
    'source_party': {**TEXT, 'maxLength': 160}, 'received_at': DATETIME,
    'summary': NOTE, 'effort_state': EFFORT, 'person_days': nullable(DAYS),
}), response=RECORDED, status=201, summary='Record exact received department input or its explicit successor')
def record_input(request, case_id, *, body):
    values = dict(body)
    values['expected'] = values.pop('revision')
    values['received_at'] = parse_datetime(values['received_at'])
    row = planning_inputs.record(request.user, case_id, **values)
    return {'revision': row.case.revision, 'record_id': row.pk}


@endpoint(method='POST', request=obj({'revision': REVISION, 'packet_id': ID, 'role': {**TEXT, 'maxLength': 100},
    'disposition': choice('retain_costing', 'new_costing'), 'evidence_id': ID, 'reason': {**TEXT, 'maxLength': 2000}}),
    response=RECORDED, status=201, summary='Review changed department effort against its exact costing and commercial sources')
def review_effort(request, case_id, *, body):
    values = dict(body)
    values['expected'] = values.pop('revision')
    review = planning_inputs.review(request.user, case_id, **values)
    return {'revision': review.case.revision, 'record_id': review.pk}


@endpoint(response=obj({'expected_revision': REVISION, 'requests': array(obj({'request_id': ID,
    'receipt_id': ID, 'role': TEXT, 'reference': TEXT, 'kind': TEXT, 'requested_at': DATETIME,
    'source_received_at': DATETIME, 'proofs': array(PROOF, limit=100)}), limit=2)}),
          summary='Read only the current department-owned request and matching supplied proof choices')
def owner_requests(request, work_id):
    work = require_line(request.user, work_id, factory_planning.DEFINITION)
    with limit_queries(650, deadline=monotonic() + 8):
        available = factory_planning.owner_panels(request.user, work)
    return {'expected_revision': work.revision, 'requests': [
        {'request_id': row['request'].pk, 'receipt_id': row['receipt'].pk, 'role': row['owner_role'],
           'reference': row['request'].reference, 'kind': row['request'].kind,
           'requested_at': row['request'].created_at, 'source_received_at': row['receipt'].created_at,
         'proofs': proof_rows(row['evidence'])} for row in available]}


@endpoint(method='POST', request=obj({'expected_revision': REVISION, 'request_id': ID, 'receipt_id': ID, 'evidence_id': ID}),
          response=RESPONSE, status=201, summary='Record the current department owner’s exact source observation')
@transaction.atomic
def observe(request, work_id, *, body):
    work = require_line(request.user, work_id, factory_planning.DEFINITION)
    observation = factory_planning.observe_department(request.user, work.pk, body['expected_revision'], body['request_id'],
                                                     body['receipt_id'], body['evidence_id'])
    wake_waiting(work.pk)
    return recorded(work, observation)


CORRELATION = obj({'key': TEXT, 'code': TEXT, 'detail': TEXT, 'source_ids': array(ID)})
CLARIFICATION = obj({'key': TEXT, 'action_id': ID, 'action_version': REVISION, 'owner_id': nullable(ID),
    'owner_status': choice('unassigned', 'assigned', 'source_access_held'), 'status': TEXT, 'response_id': nullable(ID),
    'approval_granted': {'const': False}})
COST = obj({'disposition': TEXT, 'proposal': REVISION, 'previous': REVISION}, optional=('proposal', 'previous'))


@endpoint(response=obj({'revision': REVISION, 'packet_id': nullable(ID), 'findings': array(CORRELATION),
    'clarifications': array(CLARIFICATION), 'reviewed_costing': nullable(COST), 'can_assign': BOOLEAN}),
    summary='Read exact Planning source gaps, owner responses and current reviewed costing')
@read_observation
def sources(request, case_id):
    from apps.identity.factory_access import readable_cases
    from apps.identity.services import can

    actor = request.user
    case = get_object_or_404(readable_cases(actor), pk=case_id, kind='project')
    domain.readable(actor, case)
    with limit_queries(1450, deadline=monotonic() + 12):
        facts = domain.report(actor, case.pk)
        findings = facts.get('source_correlation', {}).get('findings', [])
        ids = {pk for finding in findings for pk in finding['source_ids']}
        readable = set(public_evidence(case.evidence.filter(pk__in=ids)).values_list('pk', flat=True))
        collection = (facts.get('readiness_inputs') or {}).get('department_inputs') or {}
        costing = factory_planning.reviewed_costing(actor, case, collection)
    return {'revision': case.revision, 'packet_id': facts.get('packet_id'),
            'findings': [{**{key: finding[key] for key in ('key', 'code', 'detail')},
                          'source_ids': [pk for pk in finding['source_ids'] if pk in readable]} for finding in findings],
            'clarifications': facts.get('source_clarifications', []), 'reviewed_costing': costing,
            'can_assign': can(actor, case, 'planning.coordinate') and can(actor, case, 'action.manage')}


CLARIFICATION_ACTION = {'oneOf': [
    obj({'action': {'const': 'assign'}, 'revision': REVISION, 'packet_id': ID, 'key': {**TEXT, 'maxLength': 100},
         'owner_id': nullable(ID)}),
    obj({'action': {'const': 'respond'}, 'revision': REVISION, 'packet_id': ID, 'key': {**TEXT, 'maxLength': 100},
         'action_id': ID, 'expected_action': REVISION, 'disposition': choice('source_correction_required', 'exclude_in_successor'),
         'evidence_id': ID, 'replacement_source_id': nullable(ID), 'target_prd_id': nullable(ID), 'target_scope_id': nullable(ID)}),
]}


@endpoint(method='POST', request=CLARIFICATION_ACTION, response=RECORDED, status=201,
    summary='Assign an exact Planning source clarification or record the currently assigned owner’s evidenced response')
@transaction.atomic
def clarify(request, case_id, *, body):
    actor = request.user
    action = body['action']
    case = lock_case(actor, case_id, 'planning.coordinate' if action == 'assign' else 'planning.participate', body['revision'])
    domain.readable(actor, case)
    values = {key: value for key, value in body.items() if key not in ('action', 'revision')}
    if action == 'assign':
        record = planning_sources.clarify(actor, case.pk, **values)
    else:
        get_object_or_404(ActionItem, case=case, pk=body['action_id'])
        record = planning_sources.resolve(actor, case.pk, **values)
    case.refresh_from_db(fields=['revision'])
    return {'revision': case.revision, 'record_id': record.pk}
