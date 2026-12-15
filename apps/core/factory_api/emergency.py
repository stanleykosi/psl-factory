"""Prescribed human decisions and observed work for an exact Emergency incident."""

from uuid import UUID

from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.core.read_budget import limit_queries
from apps.core.services import add_evidence, lock_case
from apps.core.views import accessible_case
from apps.documents import design_review
from apps.documents.models import Template
from apps.identity.factory_access import project_actions, readable_cases
from apps.identity.services import can, require
from apps.pmo.models import ChangeClosure, ChangeRequest, DeliveryCandidate, EmergencyAuthorization, EmergencyFollowup
from apps.pmo.models import EmergencyFollowupCompletion, EmergencyOutcome, EmergencyProfile
from apps.pmo import changes, emergencies, emergency_followups
from apps.policy.document_validators import ROLES
from apps.workflows import factory_emergency as workflow, factory_emergency_intake as intake

from .commands import require_line
from .delivery import NOTE, PROOF, proof_rows, recorded
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, UUID as UUID_SCHEMA, Problem, array, choice, endpoint, nullable, obj
from .intake import START_RESULT, progress_result
from .pmo_document_checks import CHANGE_FIELDS, change_readback
from .reviews import VERDICT, VERSIONS
from .work import PAGE, WORK_RESULT, page_number


PREAUTH_ROLE = choice('Incident Lead', 'Engineering Lead', 'CTO', *(f'GLPI exception:{role}' for role in ROLES))
AUTHORITY = choice(*ROLES)
HUMAN_ACTIONS = {
    'preauthorization_decision': ('emergency.decide', 'emergency_decision'),
    'authorize': ('emergency.authorize', None),
    'capture_outcome': ('emergency.record_outcome', 'change_implementation'),
    'record_review': ('emergency.review', 'post_implementation_review'),
    'retrospective_decision': ('emergency.retrospective_decide', 'emergency_decision'),
    'reconcile_retrospective': ('emergency.manage', None),
}
PROOF_AND_NOTE = {'evidence_id': nullable(ID), 'note': NOTE}
IMPACT = {'customers_affected': nullable({'type': 'integer', 'minimum': 0, 'maximum': 2**31 - 1}),
          'side_effects': nullable(NOTE)}
FIELDS = {
    'preauthorization_decision': {**PROOF_AND_NOTE, 'role': PREAUTH_ROLE, 'authority_role': AUTHORITY, 'verdict': VERDICT},
    'authorize': {},
    'capture_outcome': {**PROOF_AND_NOTE, 'implemented_at': DATETIME, **IMPACT},
    'record_review': PROOF_AND_NOTE,
    'retrospective_decision': {**PROOF_AND_NOTE, 'role': choice('Product', 'Engineering Lead'), 'verdict': VERDICT},
    'reconcile_retrospective': {},
}
OPTION = obj({'role': PREAUTH_ROLE, 'authority_role': AUTHORITY, 'verdicts': array(VERDICT)})
RECORD = obj({'id': ID, 'role': PREAUTH_ROLE, 'authority_role': AUTHORITY, 'verdict': VERDICT})
REF = {**TEXT, 'maxLength': 160}


def intake_scope(actor, case_id):
    case = accessible_case(actor, case_id)
    if case.kind != 'project':
        raise Http404
    intake._request_authority(actor, case)
    return case


@endpoint(response=obj({'revision': REVISION, 'incidents': array(PROOF, limit=40)}),
          summary='Read authorised incident sources for a new Emergency request')
def incidents(request, case_id):
    case = intake_scope(request.user, case_id)
    return {'revision': case.revision, 'incidents': proof_rows(intake._sources(case, 'incident')[:40])}


@endpoint(method='POST', request=obj({'revision': REVISION, 'request_id': UUID_SCHEMA, 'incident_id': ID,
                                     'module': REF, 'plan': NOTE}), status=201,
          response=obj({'version_id': ID, 'revision': REVISION}),
          summary='Open one incident-linked Emergency request using its current project revision')
def request_change(request, case_id, *, body):
    actor = request.user
    case = intake_scope(actor, case_id)
    revision = intake.request_change(actor, case.pk, body['revision'], UUID(body['request_id']), body['incident_id'],
                                     body['module'], body['plan'])
    case.refresh_from_db(fields=['revision'])
    return {'version_id': revision.pk, 'revision': case.revision}


@endpoint(response=obj({'revision': REVISION, 'incident_id': ID, 'module': TEXT, 'plan': TEXT,
    'profile_id': nullable(ID), 'work_id': nullable(ID), 'can_classify': BOOLEAN,
    'candidates': array(obj({'id': ID, 'reference': TEXT}), limit=40), 'evidence': array(PROOF, limit=40)}),
    summary='Read the requester-owned Emergency plan and exact classification references')
def classification(request, case_id, version_id):
    actor = request.user
    case = intake_scope(actor, case_id)
    revision = intake._request_scope(actor, case, version_id)
    profile_id = EmergencyProfile.objects.filter(version=revision).order_by('-pk').values_list('pk', flat=True).first()
    work = intake._work_for(case, revision)
    can_classify = 'emergency.manage' in project_actions(actor, case)
    candidates = list(DeliveryCandidate.objects.filter(case=case).order_by('-pk').values('id', 'reference')[:40]) if can_classify else []
    return {'revision': case.revision, 'incident_id': revision.incident_id, 'module': revision.module,
            'plan': revision.description, 'profile_id': profile_id, 'work_id': work.pk if work else None,
            'can_classify': can_classify, 'candidates': candidates,
            'evidence': proof_rows(intake._sources(case, 'incident_classification')[:40]) if can_classify else []}


@endpoint(method='POST', request={'oneOf': [obj({'revision': REVISION, 'profile_id': ID}),
    obj({'revision': REVISION, 'candidate_id': ID, 'evidence_id': ID, 'critical_production': nullable(BOOLEAN),
         'p1': nullable(BOOLEAN), 'note': NOTE})]}, response=START_RESULT, status=201,
    summary='Record exact incident classification or use its current profile and start the background work')
def classify(request, case_id, version_id, *, body):
    actor = request.user
    case = intake_scope(actor, case_id)
    require(actor, case, 'emergency.manage')
    values = {'profile': body.get('profile_id')}
    if not values['profile']:
        values.update({'candidate': get_object_or_404(DeliveryCandidate, case=case, pk=body['candidate_id']),
                       'evidence': get_object_or_404(intake._sources(case, 'incident_classification'), pk=body['evidence_id']),
                       'critical_production': body['critical_production'], 'p1': body['p1'], 'note': body['note']})
    work = intake.classify_request(actor, case.pk, version_id, body['revision'], values)
    return progress_result(actor, work, True)


@endpoint(method='POST', request=obj({
    'case_revision': REVISION, 'request_id': UUID_SCHEMA, 'module': REF, 'plan': NOTE,
    'incident_id': nullable(ID), 'incident_summary': nullable(NOTE),
    'candidate_id': nullable(ID), 'critical_production': nullable(BOOLEAN), 'p1': nullable(BOOLEAN),
    'background': BOOLEAN,
}, optional=('incident_id', 'incident_summary', 'candidate_id', 'background')),
    response=START_RESULT, status=201,
    summary='Log and classify an urgent production fix in one step and start the Emergency production fix line')
@transaction.atomic
def start_one_step(request, case_id, *, body):
    actor = request.user
    case = accessible_case(actor, case_id)
    if case.kind != 'project':
        raise Http404
    for action in ('case.read', 'factory.start', 'factory.read', 'emergency.read', 'emergency.manage', 'change.manage', 'evidence.add'):
        require(actor, case, action)
    case = lock_case(actor, case.pk, 'factory.start', body['case_revision'])
    key = UUID(body['request_id'])
    module = body['module'].strip()
    plan = body['plan'].strip()
    if not module or not plan:
        raise Problem(422, 'invalid_input', 'Describe the affected service or module and what needs to change.')
    incident_id = body.get('incident_id')
    if incident_id is not None:
        if not intake._sources(case, 'incident').filter(pk=incident_id).exists():
            raise Problem(422, 'invalid_input', 'Choose an available incident record on this project.')
    else:
        summary = (body.get('incident_summary') or f'Emergency incident on {module}: {plan}').strip()[:4000]
        incident_ev = add_evidence(actor, case.pk, 'incident', summary, f'psl:emergency-incident/{key.hex}', case.revision)
        incident_id = incident_ev.pk
        case.refresh_from_db(fields=['revision'])
    candidate_id = body.get('candidate_id')
    if candidate_id is not None:
        candidate = get_object_or_404(DeliveryCandidate, case=case, pk=candidate_id)
    else:
        candidate = DeliveryCandidate.objects.filter(case=case).order_by('-pk').first()
        if candidate is None:
            req = public_evidence(case.evidence.filter(kind='requirements')).order_by('-pk').first()
            if req is None:
                raise Problem(422, 'missing_prerequisite',
                              'Attach project requirements or create a release candidate before starting an emergency fix.')
            from apps.pmo import gates as pmo_gates
            candidate = pmo_gates.register_candidate(actor, case.pk, f'REL-EMG-{key.hex[:8].upper()}', req.pk, case.revision)
            case.refresh_from_db(fields=['revision'])
    existing_count = ChangeRequest.objects.filter(case=case, reference__startswith='EMG-').count()
    reference = f'EMG-{existing_count + 1:03d}'
    while ChangeRequest.objects.filter(case=case, reference=reference).exists():
        existing_count += 1
        reference = f'EMG-{existing_count + 1:03d}'
    change_ev = add_evidence(actor, case.pk, 'change_request', plan, f'psl:emergency-request/{key.hex}', case.revision)
    case.refresh_from_db(fields=['revision'])
    version = changes.log_change(actor, case.pk, reference, 'Emergency', module, plan,
                                 'Emergency production fix preauthorisation request.', change_ev.pk,
                                 case.revision, incident_id)
    case.refresh_from_db(fields=['revision'])
    cls_text = (f'Emergency classification for {module}: critical_production={body["critical_production"]}, '
                f'p1={body["p1"]}. {plan}')[:4000]
    cls_ev = add_evidence(actor, case.pk, 'incident_classification', cls_text, f'psl:emergency-classification/{key.hex}', case.revision)
    case.refresh_from_db(fields=['revision'])
    profile = emergencies.capture_profile(actor, case.pk, version.pk, candidate.pk, body['critical_production'],
                                          body['p1'], cls_ev.pk, cls_text[:2000], case.revision)
    case.refresh_from_db(fields=['revision'])
    template = Template.objects.filter(
        case=case, definition__document_type__in=['status_report', 'project_artifact']
    ).order_by('-pk').first()
    inputs = {'template_id': template.pk if template else None, 'authorization_id': None,
              'outcome_id': None, 'audience': 'internal' if template else None}
    work = workflow.start(actor, case.pk, f'EMG-START-{key.hex}', profile.pk, inputs,
                          f'{reference} · {module}'[:160], case.revision)
    return progress_result(actor, work, body.get('background', True))


def report_version(actor, work, version):
    """The drafted report when this reader may read documents and every source it cites is still readable; otherwise None."""
    if version is None or not can(actor, work.case, 'document.read'):
        return None
    try:
        design_review.sources_for(work.case, version)
    except Http404:
        return None
    return version


def report_read(actor, work, version):
    version = report_version(actor, work, version)
    if version is None:
        return None
    return {'title': version.document.title, 'pdf_url': f'/api/v1/work/{work.pk}/emergency/report.pdf',
            'sections': [{'heading': section['heading'], 'text': section['text']} for section in version.payload['sections']][:40]}


@endpoint(response={'type': 'string', 'format': 'binary'}, media_type='application/pdf',
          summary="Download the drafted Emergency report as a PDF, rendered from the report's template sections")
def report_pdf(request, work_id):
    from adapters import rfp_pdf

    actor = request.user
    work = require_line(actor, work_id, workflow.DEFINITION)
    require(actor, work.case, 'emergency.read')
    require(actor, work.case, 'document.read')
    version = report_version(actor, work, workflow.document(work))
    if version is None:
        raise Http404
    response = HttpResponse(rfp_pdf.render({'title': version.document.title, 'sections': version.payload['sections']}),
                            content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="emergency-report-v{version.number}.pdf"'
    return response


@endpoint(response=obj({**VERSIONS, 'profile_id': ID, 'change_version_id': ID, 'incident_id': ID,
    'critical_production': nullable(BOOLEAN), 'p1': nullable(BOOLEAN), 'stage': TEXT, 'finding': {'type': 'string'},
    'actions': array(choice(*HUMAN_ACTIONS)), 'options': array(OPTION), 'decisions': array(RECORD),
    'authorization_id': nullable(ID), 'recorded_authorizations': array(ID, limit=20),
    'outcome_id': nullable(ID), 'recorded_outcomes': array(ID, limit=20),
    'outcome_impact': nullable(obj(IMPACT)),
    # 10 Dec 2026 (L12 boards): the words the station pages show, read only. The change's module and plan, the incident as logged, what
    # was recorded as done and when, and the drafted report's sections (with the PDF of them) for a reader who may read documents.
    'module': {'type': 'string'}, 'plan': {'type': 'string'}, 'incident': nullable({'type': 'string'}),
    'implemented_at': nullable(DATETIME), 'outcome_note': nullable({'type': 'string'}),
    'report': nullable(obj({'title': TEXT, 'sections': array(obj({'heading': TEXT, 'text': {'type': 'string'}}), limit=40),
                            'pdf_url': TEXT})),
    'authorization_history': array(obj({'id': ID, 'by': TEXT, 'at': DATETIME}), limit=20),
    'outcome_history': array(obj({'id': ID, 'by': TEXT, 'at': DATETIME}), limit=20),
    'document_version_id': nullable(ID), 'review_verdicts': array(VERDICT),
    'receipt_ids': array(ID, limit=30), 'evidence': array(PROOF, limit=50), **CHANGE_FIELDS}, optional=tuple(CHANGE_FIELDS)),
    summary='Read the incident, prescribed decisions, actual outcome and retained publication receipts')
def detail(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, workflow.DEFINITION)
    with limit_queries(900):
        panel = workflow.projection(actor, work, include_worker=False)
        profile = panel['profile']
        status = panel['status']
        grants = project_actions(actor, work.case)
        allowed, current = workflow.preauthorization_decisions(actor, work.case, profile)
        actions = [name for name, (action, _) in HUMAN_ACTIONS.items() if panel['human'].get(name) and action in grants]
        if 'preauthorization_decision' in actions and not allowed:
            actions.remove('preauthorization_decision')
        if not status.get('outcome'):
            actions = [name for name in actions if name not in ('record_review', 'retrospective_decision',
                                                                 'reconcile_retrospective')]
        authorizations = list(EmergencyAuthorization.objects.filter(profile=profile).select_related('actor').order_by('-pk')[:20])
        outcomes = list(EmergencyOutcome.objects.filter(profile=profile).select_related('actor').order_by('-pk')[:20])
        # Preauthorization closes for the entire change version. Actual implementation
        # can still be recorded once for a new profile, including after a refusal.
        if outcomes or EmergencyOutcome.objects.filter(profile__version_id=profile.version_id).exists():
            actions = [name for name in actions if name not in ('preauthorization_decision', 'authorize')]
            allowed = []
        if authorizations and 'authorize' in actions:
            actions.remove('authorize')
        if outcomes and 'capture_outcome' in actions:
            actions.remove('capture_outcome')
        selected_kinds = [HUMAN_ACTIONS[action][1] for action in actions if HUMAN_ACTIONS[action][1]]
        proof = public_evidence(work.case.evidence.filter(kind__in=selected_kinds)).only('id', 'kind', 'version').order_by('-pk')[:50]
        def history(rows):
            return [{'id': row.pk, 'by': row.actor.get_full_name() or row.actor.get_username(),
                     'at': row.created_at} for row in rows]
        outcome_id = panel['data']['inputs']['outcome_id']
        recorded_outcome = EmergencyOutcome.objects.filter(profile=profile, pk=outcome_id).values(*IMPACT, 'implemented_at', 'note').first() if outcome_id else None
        impact = {key: recorded_outcome[key] for key in IMPACT} if recorded_outcome else None
        can_read = can(actor, work.case, 'emergency.read')
        incident = public_evidence(work.case.evidence.filter(pk=profile.version.incident_id)).values_list('body', flat=True).first() if can_read else None
        if work.cancel_requested or work.lease_until and work.lease_until > timezone.now():
            allowed = []
        return {'expected_revision': work.revision, 'case_revision': work.case.revision,
                'profile_id': profile.pk, 'change_version_id': profile.version_id, 'incident_id': profile.version.incident_id,
                'module': profile.version.module if can_read else '', 'plan': profile.version.description if can_read else '',
                'incident': incident, 'implemented_at': recorded_outcome['implemented_at'] if recorded_outcome and can_read else None,
                'outcome_note': recorded_outcome['note'] if recorded_outcome and can_read else None, 'report': report_read(actor, work, panel['document']),
                'critical_production': profile.critical_production, 'p1': profile.p1, 'stage': status['stage'],
                'finding': status.get('finding', ''), 'actions': actions, 'options': allowed,
                'decisions': [{'id': row.pk, 'role': row.role, 'authority_role': row.authority_role,
                               'verdict': row.verdict} for row in current],
                'authorization_id': panel['data']['inputs']['authorization_id'],
                'recorded_authorizations': [row.pk for row in authorizations],
                'outcome_id': outcome_id, 'recorded_outcomes': [row.pk for row in outcomes], 'outcome_impact': impact,
                'authorization_history': history(authorizations), 'outcome_history': history(outcomes),
                'document_version_id': panel['document'].pk if panel['document'] else None,
                'review_verdicts': panel['review_verdicts'], 'receipt_ids': [row.pk for row in panel['receipts'][:30]],
                **change_readback(actor, work, profile.version), 'evidence': proof_rows(proof)}


@endpoint(method='POST', request={'oneOf': [obj({'action': {'const': action}, **VERSIONS, 'profile_id': ID, **fields},
    optional=(*(() if 'evidence_id' not in fields else ('evidence_id',)), *(tuple(IMPACT) if action == 'capture_outcome' else ())))
    for action, fields in FIELDS.items()]}, response=obj({**WORK_RESULT['properties'], 'record_id': ID}), status=201,
    summary='Record the exact human Emergency decision, implementation evidence or retrospective')
@transaction.atomic
def command(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, workflow.DEFINITION)
    action = body['action']
    values = {key: body[key] for key in FIELDS[action] if key in body}
    case_revision = body['case_revision']
    required_kind = HUMAN_ACTIONS[action][1]
    if required_kind:
        evidence_id = values.pop('evidence_id', None)
        if evidence_id is not None:
            if not public_evidence(work.case.evidence.filter(pk=evidence_id, kind=required_kind)).exists():
                raise Problem(422, 'invalid_input', 'Choose available evidence for this Emergency step.')
            values['evidence'] = evidence_id
        else:
            note_text = (values.get('note') or f'Recorded {action}').strip()
            ev = add_evidence(actor, work.case_id, required_kind, note_text, f'psl:emergency-{action}', case_revision)
            values['evidence'] = ev.pk
            work.case.refresh_from_db(fields=['revision'])
            case_revision = work.case.revision
    row = workflow.human_action(actor, work.pk, body['expected_revision'], case_revision, body['profile_id'],
                                action, values, pending_only=True)
    return recorded(work, row)


FOLLOWUP = obj({'id': ID, 'version_id': ID, 'supersedes_id': nullable(ID), 'closure_id': nullable(ID), 'note': TEXT})
FOLLOWUP_FIELDS = {
    'create': {'reference': REF, 'category': choice('Normal', 'Standard'), 'module': REF,
               'description': NOTE, 'note': NOTE, 'evidence_id': ID},
    'link_revision': {'followup_id': ID, 'version_id': ID, 'note': NOTE},
    'complete': {'followup_id': ID, 'closure_id': ID, 'note': NOTE},
}


def followup_scope(actor, case_id, outcome_id):
    case = get_object_or_404(readable_cases(actor), pk=case_id)
    require(actor, case, 'emergency.read')
    outcome = get_object_or_404(EmergencyOutcome, profile__version__change__case=case, pk=outcome_id)
    return case, outcome


@endpoint(response=obj({'revision': REVISION, 'outcome_id': ID, 'can_manage': BOOLEAN,
    'records': array(FOLLOWUP, limit=20), 'evidence': array(PROOF, limit=30), 'next_page': nullable(PAGE)}),
    query={'page': PAGE}, summary='Read ordinary scope or cost changes linked to the exact Emergency outcome')
def followups(request, case_id, outcome_id):
    case, outcome = followup_scope(request.user, case_id, outcome_id)
    manage = 'emergency.followup' in project_actions(request.user, case)
    page = page_number(request)
    offset = (page - 1) * 20
    rows = list(EmergencyFollowup.objects.filter(outcome=outcome).order_by('-pk')[offset:offset + 21])
    completions = dict(EmergencyFollowupCompletion.objects.filter(followup__in=rows[:20]).values_list('followup_id', 'closure_id'))
    evidence = public_evidence(case.evidence.filter(kind='change_request')).only('id', 'kind', 'version').order_by('-pk')[:30]
    return {'revision': case.revision, 'outcome_id': outcome.pk, 'can_manage': manage,
            'records': [{'id': row.pk, 'version_id': row.version_id, 'supersedes_id': row.supersedes_id,
                         'closure_id': completions.get(row.pk), 'note': row.note} for row in rows[:20]],
            'evidence': proof_rows(evidence) if manage else [],
            'next_page': page + 1 if len(rows) > 20 and page < PAGE['maximum'] else None}


@endpoint(response=obj({'revision': REVISION, 'followup_id': ID, 'current_version_id': nullable(ID),
                        'recorded_closures': array(ID, limit=20)}),
          summary='Read the exact current ordinary change and its recorded closure options')
def followup_options(request, case_id, outcome_id, followup_id):
    case, outcome = followup_scope(request.user, case_id, outcome_id)
    require(request.user, case, 'emergency.followup')
    item = get_object_or_404(EmergencyFollowup.objects.select_related('version__change'), outcome=outcome, pk=followup_id)
    closures = list(ChangeClosure.objects.filter(authorization__version_id=item.version_id).order_by('-pk')
                    .values_list('pk', flat=True)[:20])
    return {'revision': case.revision, 'followup_id': item.pk, 'current_version_id': item.version.change.current_id,
            'recorded_closures': closures}


@endpoint(method='POST', request={'oneOf': [obj({'action': {'const': action}, 'revision': REVISION, **fields})
    for action, fields in FOLLOWUP_FIELDS.items()]}, response=obj({'id': ID, 'revision': REVISION}), status=201,
    summary='Open, revise or complete an ordinary change for an exact Emergency outcome')
def followup_command(request, case_id, outcome_id, *, body):
    actor = request.user
    case, outcome = followup_scope(actor, case_id, outcome_id)
    require(actor, case, 'emergency.followup')
    args = (actor, case.pk)
    action, revision = body['action'], body['revision']
    if action == 'create':
        if not public_evidence(case.evidence.filter(pk=body['evidence_id'], kind='change_request')).exists():
            raise Problem(422, 'invalid_input', 'Choose available proof of the ordinary change request.')
        row = emergency_followups.create_followup(*args, outcome.pk, body['reference'], body['category'], body['module'],
                                                 body['description'], body['note'], body['evidence_id'], revision)
    else:
        item = get_object_or_404(EmergencyFollowup, outcome=outcome, pk=body['followup_id'])
        if action == 'link_revision':
            row = emergency_followups.link_followup_revision(*args, item.pk, body['version_id'], body['note'], revision)
        else:
            row = emergency_followups.complete_followup(*args, item.pk, body['closure_id'], body['note'], revision)
    case.refresh_from_db(fields=['revision'])
    return {'id': row.pk, 'revision': case.revision}
