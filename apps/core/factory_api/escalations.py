"""Client escalation authority, exact outward review and delivery receipts."""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import F, OuterRef, Subquery
from django.shortcuts import get_object_or_404

from apps.core.evidence_access import public_evidence
from apps.core.read_budget import limit_queries
from apps.core.views import accessible_case
from apps.documents.controlled import publication_requirements
from apps.identity.services import active_case_grants, require
from apps.pmo import escalations as native
from apps.pmo.change_deciders import is_pmo_lead, is_project_pm
from apps.pmo.issue_access import public_current_issues
from apps.pmo.models import EscalationDecision, EscalationProfile, EscalationRequest
from apps.workflows import factory_escalation as factory, factory_escalation_sent as sent, factory_escalation_start as start_line

from .commands import require_line
from .delivery import NOTE, PROOF, proof_rows
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, UUID, Problem, array, choice, endpoint, nullable, obj
from .intake import START_RESULT, progress_result
from .reviews import VERDICT, VERSIONS
from .work import PAGE, WORK_RESULT, page_number, result


ROLE = choice('PM', 'PMO Lead', 'Head of PMO')
DIRECTION = choice('escalate', 'de_escalate')
DESTINATION = choice('Client', 'PMO', 'CTO')
CLASSIFICATION = choice('unclassified', 'internal', 'client_dependent')
COMMANDS = {
    'decide_client_action': {'request_id': ID, 'role': ROLE, 'verdict': VERDICT, 'note': {'type': 'string', 'maxLength': 4000}, 'delegated': BOOLEAN},
    'request_communication_review': {'version_id': ID},
    'recover_delivery': {'job_id': ID, 'operation': choice('cancel', 'retry'), 'reason': NOTE},
    'check_original_delivery': {},
    'record_sent': {'sent_to': {**TEXT, 'maxLength': 160}, 'how': choice(*[key for key, _ in sent.EscalationSentRecord.HOW]),
                    'where': {**TEXT, 'maxLength': 300}, 'sent_on': {'type': 'string', 'format': 'date'}, 'operation_key': UUID},
    'write_again': {'reason': {**TEXT, 'maxLength': 2000}},
    'record_answer': {'answer': {**TEXT, 'maxLength': 2000}, 'answered_on': {'type': 'string', 'format': 'date'}},
}
SENDING = obj({'mode': choice('none', 'factory', 'record'), 'can_record_sent': BOOLEAN, 'record_reason': nullable(TEXT),
    'sent': nullable(obj({'to': TEXT, 'how': TEXT, 'where': nullable(TEXT), 'sent_on': TEXT, 'by': TEXT, 'recorded_at': DATETIME})),
    'can_record_answer': BOOLEAN,
    'answers': array(obj({'id': ID, 'text': TEXT, 'answered_on': TEXT, 'by': TEXT, 'recorded_at': DATETIME}))})
DESTINATION_CHOICE = choice('internal', 'client')
REWORK = obj({'note': {'type': 'string'}, 'by': TEXT, 'can_write_again': BOOLEAN, 'asked': BOOLEAN})
OPTION = obj({'id': ID, 'reference': TEXT, 'title': TEXT, 'severity': nullable(TEXT), 'status': TEXT, 'owner': TEXT, 'days_open': {'type': 'integer', 'minimum': 0},
              'can_escalate': BOOLEAN, 'reason': nullable(TEXT), 'work_id': nullable(ID)})
DECISION = obj({'id': ID, 'request_id': ID, 'role': TEXT, 'verdict': VERDICT, 'created_at': DATETIME})
COMMUNICATION = obj({'title': TEXT, 'version': ID, 'sections': array(
    obj({'heading': TEXT, 'text': {'type': 'string'}})), 'recipients': nullable(array(TEXT))})
# 10 Dec 2026 (L09 stations): the issue behind the escalation and why it was raised (for the Problem station), and who drafted and reviewed the
# note and when (for the Review and Send stations). Read from the request's own records; a reader who may not read them gets null.
PROBLEM = obj({'reference': TEXT, 'title': TEXT, 'severity': nullable(TEXT), 'status': TEXT, 'owner': TEXT, 'days_open': {'type': 'integer', 'minimum': 0},
               'next_action': nullable(TEXT), 'milestone': nullable(TEXT), 'reason': nullable({'type': 'string'}), 'raised_by': TEXT, 'raised_at': DATETIME})
TRAIL = obj({'drafted_at': DATETIME, 'decision': nullable(obj({'verdict': VERDICT, 'by': TEXT, 'at': DATETIME}))})
RECEIPT = obj({'id': ID, 'publication_id': ID, 'recorded_at': DATETIME})
REGISTER = {
    'classify': {'issue_id': ID, 'state_id': ID, 'classification': CLASSIFICATION, 'timeline_impact': nullable(BOOLEAN),
                 'trigger_at': nullable(DATETIME), 'evidence_id': ID, 'note': NOTE},
    'request': {'profile_id': ID, 'direction': DIRECTION, 'target': DESTINATION, 'evidence_id': ID, 'note': NOTE},
}


@endpoint(response=obj({'revision': REVISION, 'can_request': BOOLEAN, 'issues': array(obj({'id': ID, 'reference': TEXT,
    'current_id': ID}), limit=20), 'profiles': array(obj({'id': ID, 'state_id': ID, 'classification': CLASSIFICATION}), limit=20),
    'requests': array(obj({'id': ID, 'profile_id': ID, 'direction': DIRECTION, 'target': DESTINATION}), limit=20),
    'evidence': array(PROOF, limit=35), 'next_page': nullable(PAGE)}), query={'page': PAGE},
    summary='Read current public issue facts and available communications before creating an escalation')
def register(request, case_id):
    actor = request.user
    case = accessible_case(actor, case_id, source_action='issue.read')
    require(actor, case, 'issue.read')
    number = page_number(request)
    offset = (number - 1) * 20
    window = slice(offset, offset + 21)
    issues = public_current_issues(case)
    may_request = bool(active_case_grants(actor, [case.pk], actions=['issue.escalate']))
    primary = list(issues.order_by('-pk').values('id', 'reference', 'current_id')[window])
    evidence = public_evidence(case.evidence.all())
    selected = EscalationProfile.objects.filter(state__issue_id__in=issues.values('pk'),
                                                 state_id=F('state__issue__current_id'), evidence__in=evidence)
    latest = EscalationProfile.objects.filter(state__issue_id=OuterRef('state__issue_id')).order_by('-pk').values('pk')[:1]
    selected = selected.filter(pk=Subquery(latest))
    profiles = list(selected.order_by('-pk').values('id', 'state_id', 'classification')[window])
    requests = list(EscalationRequest.objects.filter(profile__in=selected, evidence__in=evidence)
                    .order_by('-pk').values('id', 'profile_id', 'direction', 'target')[window])
    return {'revision': case.revision, 'can_request': may_request, 'issues': primary[:20], 'profiles': profiles[:20],
            'requests': requests[:20], 'evidence': proof_rows(evidence.only('id', 'kind', 'version').order_by('-pk')[:35]) if may_request else [],
            'next_page': number + 1 if max(len(primary), len(profiles), len(requests)) > 20 and number < PAGE['maximum'] else None}


@endpoint(response=obj({'id': ID, 'issue_id': ID, 'profile_id': ID, 'reference': TEXT,
    'direction': DIRECTION, 'target': DESTINATION, 'recorded_at': DATETIME, 'decisions': array(DECISION, limit=25),
    'start_options_url': TEXT}), summary='Read the exact escalation register record and recorded client decisions')
def request_record(request, case_id, request_id):
    actor = request.user
    case = accessible_case(actor, case_id, source_action='issue.read')
    require(actor, case, 'issue.read')
    proof = public_evidence(case.evidence.all())
    row = get_object_or_404(EscalationRequest.objects.select_related('profile__state__issue').filter(
        profile__state__issue_id__in=public_current_issues(case).values('pk'), evidence_id__in=proof.values('pk')), pk=request_id)
    decisions = EscalationDecision.objects.filter(request=row).order_by('-pk')
    issue = row.profile.state.issue
    return {'id': row.pk, 'issue_id': issue.pk, 'profile_id': row.profile_id, 'reference': issue.reference,
            'direction': row.direction, 'target': row.target, 'recorded_at': row.created_at,
            'decisions': list(decisions.values('id', 'request_id', 'role', 'verdict', 'created_at')[:25]),
            'start_options_url': f'/api/v1/lines/projects?line={factory.DEFINITION}'}


@endpoint(method='POST', request={'oneOf': [obj({'action': {'const': action}, 'revision': REVISION, **fields})
    for action, fields in REGISTER.items()]}, response=obj({'id': ID, 'revision': REVISION}), status=201,
    summary='Record exact issue classification or create a source-bound communication request')
def prepare(request, case_id, *, body):
    actor = request.user
    case = accessible_case(actor, case_id)
    require(actor, case, 'issue.read')
    require(actor, case, 'issue.escalate')
    evidence = get_object_or_404(public_evidence(case.evidence.all()), pk=body['evidence_id'])
    args = (actor, case.pk)
    if body['action'] == 'classify':
        issue = get_object_or_404(public_current_issues(case), pk=body['issue_id'])
        row = native.capture_profile(*args, issue.pk, body['state_id'], body['classification'], body['timeline_impact'],
                                     body['trigger_at'], evidence.pk, body['note'], body['revision'])
    else:
        profile = get_object_or_404(EscalationProfile, pk=body['profile_id'],
            state__issue__in=public_current_issues(case), evidence__in=public_evidence(case.evidence.all()))
        row = native.request_escalation(*args, profile.pk, body['direction'], body['target'],
                                        evidence.pk, body['note'], body['revision'])
    case.refresh_from_db(fields=['revision'])
    return {'id': row.pk, 'revision': case.revision}


@endpoint(response=obj({**VERSIONS, 'id': ID, 'direction': TEXT, 'target': TEXT, 'stage': {'type': 'string'},
    'document_version_id': nullable(ID), 'can_request_communication_review': BOOLEAN, 'review_verdicts': array(VERDICT),
    'client_decisions': array(obj({'role': ROLE, 'verdicts': array(VERDICT)})),
    'history': array(obj({**DECISION['properties'], 'note': nullable({'type': 'string'}), 'by': TEXT}, optional=('by',)), limit=30),
    'communication': nullable(COMMUNICATION), 'receipts': array(RECEIPT, limit=30),
    'jobs': array(obj({'id': ID, 'state': TEXT, 'operations': array(choice('cancel', 'retry'))}), limit=30),
    'sending': SENDING, 'rework': nullable(REWORK), 'deciders': array(TEXT), 'next_action': TEXT,
    'problem': nullable(PROBLEM), 'trail': nullable(TRAIL)}, optional=('problem', 'trail')),
    summary='Read the scoped client decision, communication review and original delivery records')
def detail(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, factory.DEFINITION)
    with limit_queries(800):
        panel = factory.projection(actor, work)
        row = panel['request']
        eligible = factory.decision_controls(actor, work.case, panel['decision_roles'])
        communication = None
        # 10 Dec 2026: the project's PM (who sends) and a PMO Lead (who reviews) read the note and who it goes to at every station, not only
        # while a review or a send is open for them.
        if panel['document'] and (panel['review_verdicts'] or panel['can_request_review'] or panel['sending']['can_record_sent'] or
                                  actor.pk == panel['document'].created_by_id or is_project_pm(actor, work.case) or is_pmo_lead(actor, work.case)):
            try:
                require(actor, work.case, 'document.read')
                _, _, version = factory.exact_document(work, actor)
            except (PermissionDenied, ValidationError):
                pass
            else:
                recipients = None
                try:
                    _, ids, _ = publication_requirements(work.case, version)
                except PermissionDenied:
                    pass
                except ValidationError:
                    recipients = []  # sending is not set up for this project: nobody is configured to receive it
                else:
                    people = get_user_model().objects.in_bulk(ids)
                    recipients = [people[pk].get_full_name() or people[pk].get_username() for pk in ids]
                communication = {'title': version.document.title, 'version': version.number, 'recipients': recipients,
                                 'sections': letter_sections(version.payload['sections'])}
    trail = trail_view(panel['document']) if communication else None
    return {'expected_revision': work.revision, 'case_revision': work.case.revision, 'id': row.pk,
            'problem': problem_view(actor, work.case, row, bool(eligible)), 'trail': trail,
            'direction': row.direction, 'target': row.target, 'stage': panel['native'].get('stage', ''),
            'document_version_id': panel['document'].pk if panel['document'] else None,
            'can_request_communication_review': panel['can_request_review'], 'review_verdicts': panel['review_verdicts'],
            'client_decisions': eligible, 'next_action': panel['next_action'], 'communication': communication,
            'sending': {key: value for key, value in panel['sending'].items() if key != 'waiting_for_record'},
            'deciders': panel['owner_names'], 'rework': panel['rework'],
            'history': [{'id': decision.pk, 'request_id': decision.request_id, 'role': decision.role,
                         'verdict': decision.verdict, 'created_at': decision.created_at,
                         'note': decision.note if eligible or actor.pk in (row.actor_id, decision.actor_id) else None,
                         'by': decision.actor.get_full_name() or decision.actor.get_username()}
                        for decision in panel['decision_history'][-30:]],
            'receipts': [{'id': receipt.pk, 'publication_id': receipt.publication_id,
                          'recorded_at': receipt.created_at} for receipt in panel['receipts'][-30:]],
            'jobs': [{'id': job.pk, 'state': job.status,
                      'operations': ['cancel', 'retry'] if job.can_retry else ['cancel'] if job.can_operate else []}
                     for job in panel['jobs'][-30:]]}


# 10 Dec 2026: the note reads as a short letter. The stored sections keep their template keys; the page and the printed note show them in
# letter order under plain headings (the greeting needs none, so it is shown as "In short").
LETTER = {'executive_summary': 'In short', 'scope': 'The problem', 'risks': 'Why it matters', 'dependencies': 'What we need from you',
          'timeline': 'When', 'status': 'Where it stands', 'next_steps': 'Next steps'}


def letter_sections(sections):
    order = list(LETTER)
    ranked = sorted(sections, key=lambda item: order.index(item['heading']) if item['heading'] in LETTER else len(order))
    return [{'heading': LETTER.get(item['heading'], item['heading'].replace('_', ' ').capitalize()), 'text': item['text']} for item in ranked]


def problem_view(actor, case, row, deciding):
    """The issue the escalation is about and the reason it was raised; None where the reader may not read the project's issues."""
    from .issues import milestone_block
    try:
        require(actor, case, 'issue.read')
    except PermissionDenied:
        return None
    issue = public_current_issues(case).select_related('current__owner').filter(pk=row.profile.state.issue_id).first()
    if issue is None:
        return None
    state = issue.current
    block = milestone_block(case, issue)
    # the reason is the requester's own words: for the requester, the deciders and anyone who may escalate on this project
    may = deciding or actor.pk == row.actor_id or bool(active_case_grants(actor, [case.pk], actions=['issue.escalate']))
    return {'reference': issue.reference, 'title': state.title, 'severity': state.severity or None, 'status': state.status,
            'owner': state.owner.get_full_name() or state.owner.get_username(), 'days_open': start_line._days_open(state),
            'next_action': state.next_action or None, 'milestone': block['name'] if block else None, 'reason': row.note if may else None,
            'raised_by': row.actor.get_full_name() or row.actor.get_username(), 'raised_at': row.created_at}


def trail_view(version):
    """When the note was drafted and its latest review decision, for a reader who may read the note."""
    decided = version.reviews.select_related('actor').order_by('-pk').first()
    return {'drafted_at': version.created_at,
            'decision': {'verdict': decided.verdict, 'by': decided.actor.get_full_name() or decided.actor.get_username(), 'at': decided.created_at}
            if decided and decided.verdict in ('approve', 'return', 'reject') else None}


@endpoint(method='POST', request={'oneOf': [obj({'action': {'const': action}, **VERSIONS, **fields}, optional=('where',) if action == 'record_sent' else ())
    for action, fields in COMMANDS.items()]}, response=obj({**WORK_RESULT['properties'], 'record_id': nullable(ID)}),
    summary='Record the exact client decision or advance and reconcile the reviewed communication')
def command(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, factory.DEFINITION)
    args = (actor, work.pk, body['expected_revision'])
    rev = body['case_revision']
    action = body['action']
    record_id = None
    if action == 'decide_client_action':
        row = factory.decide(*args, rev, body['request_id'], body['role'], body['verdict'], body['note'], body['delegated'])
        record_id = row.pk
    elif action == 'request_communication_review':
        row = factory.request_communication_review(*args, rev, body['version_id'])
        record_id = row.pk
    elif action == 'write_again':
        row = factory.request_redraft(*args, rev, body['reason'])
        record_id = row.pk
    elif action == 'record_sent':
        from django.utils.dateparse import parse_date
        row = sent.record_sent(actor, work.pk, body['expected_revision'], rev, body['sent_to'], body['how'], body.get('where', ''),
                               parse_date(body['sent_on']), body['operation_key'])
        record_id = row.pk
    elif action == 'record_answer':
        from django.utils.dateparse import parse_date
        row = sent.record_answer(actor, work.pk, body['expected_revision'], rev, body['answer'], parse_date(body['answered_on']))
        record_id = row.pk
    elif action == 'recover_delivery':
        factory.operate(*args, rev, body['job_id'], body['operation'], body['reason'])
        record_id = body['job_id']
    else:
        factory.reconcile(*args)
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return {**result(work), 'record_id': record_id}


@endpoint(response=obj({'revision': REVISION, 'issues': array(OPTION, limit=100), 'can_raise': BOOLEAN,
    'deciders': array(TEXT), 'new_issue_url': TEXT}),
    summary='List the project’s issues an escalation can start from, and who decides a client escalation')
def start_options(request, case_id):
    actor = request.user
    case = accessible_case(actor, case_id, source_action='issue.read')
    require(actor, case, 'issue.read')
    try:
        for action in ('issue.escalate', 'factory.start', 'evidence.add'):
            require(actor, case, action)
        can_raise = True
    except PermissionDenied:
        can_raise = False
    from apps.policy.services import active_component, reference_values
    names = []
    try:
        for row in reference_values(active_component('D05.role_principal_assignments', case)):
            if row['role'] in native.DECIDER_ROLES:
                user = get_user_model().objects.filter(pk=row['user_id'], is_active=True).first()
                if user and (user.get_full_name() or user.username) not in names:
                    names.append(user.get_full_name() or user.username)
    except (ValidationError, PermissionDenied):
        pass
    return {'revision': case.revision, 'issues': start_line.options(actor, case), 'can_raise': can_raise, 'deciders': names,
            'new_issue_url': f'/api/v1/projects/{case.pk}/issues'}


@endpoint(response=obj({'reason': TEXT, 'why': array(TEXT), 'written_by': TEXT}),
          query={'issue_id': ID, 'to': DESTINATION_CHOICE}, required_query=('issue_id', 'to'),
          summary='Tola’s suggested reason for escalating an issue, with the records it was written from')
def start_suggestion(request, case_id):
    actor = request.user
    case = accessible_case(actor, case_id, source_action='issue.read')
    require(actor, case, 'issue.read')
    issue_id, destination = request.GET.get('issue_id', ''), request.GET.get('to', '')
    if not issue_id.isdecimal() or destination not in ('internal', 'client'):
        raise Problem(422, 'invalid_filter', 'Choose one of the project’s issues and where it goes.')
    try:
        return start_line.suggestion(actor, case, int(issue_id), destination)
    except ValidationError as exc:
        raise Problem(422, 'invalid_input', ' '.join(exc.messages)) from exc


@endpoint(method='POST', request=obj({'case_revision': REVISION, 'request_id': UUID, 'issue_id': ID, 'to': DESTINATION_CHOICE,
    'reason': {**TEXT, 'maxLength': 2000}, 'background': BOOLEAN}, optional=('background',)),
    response=START_RESULT, status=201,
    summary='Raise an escalation from one of the project’s issues: record the request and start the line in one step')
def start_one_step(request, case_id, *, body):
    from uuid import UUID as Uuid

    from apps.core.factory_api import start_refusals
    actor = request.user
    case = accessible_case(actor, case_id)
    if case.kind != 'project':
        raise Problem(404, 'not_found', 'Choose one of your projects.')
    key = 'ESC-' + Uuid(body['request_id']).hex

    def run():
        return start_line.raise_escalation(actor, case.pk, key, body['issue_id'], body['to'], body['reason'], body['case_revision'])

    work = start_refusals.run(actor, factory.DEFINITION, case.pk, key, run)
    return progress_result(actor, work, body.get('background', True))
