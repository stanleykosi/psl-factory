"""Project issue register and exact owner follow-up controls."""

from datetime import datetime
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.db.models import OuterRef, Subquery
from django.utils import timezone

from adapters import case_uploads
from adapters.pmo_issue_workbook import MAX_XLSX_BYTES, build_blank_template, detect_image
from apps.agents.upload_views import upload_file
from apps.core.evidence_access import public_evidence
from apps.core.services import bump, event, lock_case
from apps.core.views import accessible_case
from apps.finance import project_money
from apps.identity.services import require
from apps.pmo import issue_follow_up as follow_up, issue_workbook_link as workbook_link, issue_teams, issues as native
from apps.pmo.activity_feeds import resolve_jira_ticket, visible_jira_tickets
from apps.pmo.issue_access import public_current_issues, public_states
from apps.pmo.issue_workbook_import import import_issue_workbook
from apps.pmo.models import Issue, Milestone
from apps.policy.document_validators import ROLES
from apps.policy.issue_team_validators import CHANNELS
from apps.policy.services import reference_values, resolve
from apps.workflows import factory_issues as flow
from apps.workflows.factory_issue_views import presentation

from .commands import require_line
from .delivery import NOTE, PROOF, proof_rows
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, UUID, Problem, array, choice, endpoint, nullable, obj
from .reviews import VERSIONS
from .work import WORK_RESULT, result


REASON = {**TEXT, 'maxLength': 2000}
NEXT = {**TEXT, 'maxLength': 1000}
SEVERITY = nullable(choice(*native.SEVERITIES))
ACTION = choice('acknowledge', 'start', 'progress', 'resolve', 'manage')
OWNER = obj({'id': ID, 'name': TEXT})
ROLE = choice(*ROLES)
DATE = {'type': 'string', 'format': 'date'}
JIRA_LINK = obj({'key': TEXT, 'url': nullable(TEXT)})
FOLLOW_UP = obj({'state': choice('none', 'investigating', 'waiting_owner', 'not_followed', 'held'), 'label': TEXT,
                 'work_id': nullable(ID), 'removed_from_workbook': BOOLEAN, 'from_workbook': BOOLEAN},
                 optional=('from_workbook',))   # 10 Dec 2026 (L06 boards): whether the issue was read from the project's workbook
STATE = obj({'id': ID, 'state_id': ID, 'reference': TEXT, 'title': TEXT, 'kind': TEXT,
             'module': {'type': 'string'}, 'description': {'type': 'string'},
             'assigned_engineer': {'type': 'string'},
             'date_opened': nullable(DATE), 'date_opened_text': {'type': 'string'},
             'date_closed': nullable(DATE), 'date_closed_text': {'type': 'string'},
             'jira_ticket': {'type': 'string'}, 'jira': nullable(JIRA_LINK),
             'screenshot_url': nullable(TEXT),
             'status': choice('Open', 'In Progress', 'Resolved', 'Closed'),
             'severity': SEVERITY, 'owner_id': ID, 'next_action': TEXT,
             'opened_at': nullable(DATETIME), 'age_days': nullable({'type': 'integer', 'minimum': 0}),
             'acknowledged_at': nullable(DATETIME), 'resolved_at': nullable(DATETIME), 'follow_up': FOLLOW_UP},
            optional=('follow_up', 'module', 'description', 'assigned_engineer', 'date_opened', 'date_opened_text',
                      'date_closed', 'date_closed_text', 'jira_ticket', 'jira', 'screenshot_url'))
SCREENSHOT_FILE = obj({'id': ID, 'name': TEXT, 'size': ID, 'sha256': TEXT})
IMPORT_SHEET = obj({'sheet': TEXT, 'rows': {'type': 'integer', 'minimum': 0}})
IMPORT_RESULT = obj({
    'case_revision': REVISION, 'filename': TEXT, 'evidence_id': ID,
    'created': {'type': 'integer', 'minimum': 0}, 'updated': {'type': 'integer', 'minimum': 0},
    'skipped': {'type': 'integer', 'minimum': 0}, 'screenshots_imported': {'type': 'integer', 'minimum': 0},
    'sheets': array(IMPORT_SHEET, limit=30), 'issue_ids': array(ID, limit=1000),
})
RECORD = obj({'issue_id': ID, 'state_id': ID, 'case_revision': REVISION})
LOGGED = obj({**RECORD['properties'], 'reference': TEXT, 'follow_up': FOLLOW_UP})
MILESTONE = obj({'id': ID, 'name': TEXT, 'url': TEXT})
PLANNED_STAGE = choice('uat', 'completion')
PLANNED_MILESTONE = obj({'stage': PLANNED_STAGE, 'name': TEXT, 'policy_id': ID})
MILESTONE_LINK = 'issue.milestone_block'
LINK = obj({'kind': choice('risk', 'incident', 'change'), 'source_ref': {**TEXT, 'maxLength': 240}, 'evidence_id': ID})


def project(actor, case_id):
    case = accessible_case(actor, case_id, source_action='issue.read')
    require(actor, case, 'issue.read')
    return case


def record(case, state):
    case.refresh_from_db(fields=['revision'])
    return {'issue_id': state.issue_id, 'state_id': state.pk, 'case_revision': case.revision}


def state(issue, *, jira_tickets=None):
    row = issue.current
    opened_at = getattr(issue, 'opened_at', None)
    jira = resolve_jira_ticket(row.jira_ticket, jira_tickets or {}) if row.jira_ticket else None
    screenshot_url = (
        f'/api/v1/projects/{issue.case_id}/issues/{issue.pk}/screenshot'
        if row.screenshot_id else None
    )
    return {'id': issue.pk, 'state_id': row.pk, 'reference': issue.reference, 'title': row.title, 'kind': row.kind,
            'module': row.module, 'description': row.description, 'assigned_engineer': row.assigned_engineer,
            'date_opened': row.date_opened.isoformat() if row.date_opened else None,
            'date_opened_text': row.date_opened_text,
            'date_closed': row.date_closed.isoformat() if row.date_closed else None,
            'date_closed_text': row.date_closed_text,
            'jira_ticket': row.jira_ticket, 'jira': jira, 'screenshot_url': screenshot_url,
            'status': row.status, 'severity': row.severity or None, 'owner_id': row.owner_id, 'next_action': row.next_action,
            'opened_at': opened_at, 'age_days': max((timezone.now() - opened_at).days, 0) if opened_at else None,
            'acknowledged_at': row.acknowledged_at, 'resolved_at': row.resolved_at, 'follow_up': follow_up.summary(issue)}


def issue_records(case):
    opening = public_states(case).filter(issue_id=OuterRef('pk'), number=1).values('created_at')[:1]
    return public_current_issues(case).select_related('follow_up').annotate(opened_at=Subquery(opening))


def milestone_records(case):
    return Milestone.objects.filter(case=case, evidence_id__in=public_evidence(case.evidence.all()).values('pk'))


def milestone_data(case, milestone):
    return {'id': milestone.pk, 'name': milestone.name, 'url': f'/api/v1/projects/{case.pk}/milestones/{milestone.pk}'}


def milestone_block(case, issue):
    pk = case.audit.filter(action=MILESTONE_LINK, data__issue_id=issue.pk).order_by('-pk').values_list(
        'data__milestone_id', flat=True).first()
    milestone = milestone_records(case).filter(pk=pk).only('id', 'name').first() if pk else None
    return milestone_data(case, milestone) if milestone else None


def planned_milestones(actor, case):
    try:
        require(actor, case, 'delivery.read')
    except PermissionDenied:
        return {}
    _, baseline, coverage_id, _ = project_money.terms(case)
    result = {}
    if baseline and coverage_id:
        for stage in PLANNED_STAGE['enum']:
            policy = resolve(f'D12.{stage}_billing_predicate_ref', case)
            if policy.status != 'ACTIVE':
                continue
            rule = reference_values(policy.configuration)[0]
            if rule['coverage_id'] == coverage_id:
                result[stage] = {'stage': stage, 'name': rule['milestone_name'], 'policy_id': policy.configuration.pk}
    return result


def planned_block(actor, case, issue):
    row = case.audit.filter(action=MILESTONE_LINK, data__issue_id=issue.pk).order_by('-pk').values_list('data', flat=True).first()
    if not row or not row.get('planned_stage'):
        return None
    current = planned_milestones(actor, case).get(row['planned_stage'])
    return current if current and current['policy_id'] == row['planned_policy_id'] else None


@endpoint(response=obj({'case_revision': REVISION, 'issues': array(STATE, limit=50), 'next_before': nullable(ID),
                        'owners': array(OWNER, limit=100), 'proofs': array(PROOF, limit=40)}),
    query={'before': ID}, summary='Page readable project issues and exact owner and evidence choices')
def register(request, case_id):
    case = project(request.user, case_id)
    issues = issue_records(case).select_related('current').order_by('-pk')
    before = request.GET.get('before')
    if before:
        if not before.isascii() or not before.isdecimal() or len(before) > 19 or not 1 <= int(before) <= ID['maximum']:
            raise ValidationError('Choose the previous issue page.')
        issues = issues.filter(pk__lt=int(before))
    rows = list(issues[:51])
    owners = get_user_model().objects.filter(is_active=True, grant__case=case, grant__action='issue.own',
                                             grant__active=True).distinct().order_by('pk')[:100]
    evidence = public_evidence(case.evidence.all()).only('id', 'kind', 'version').order_by('-pk')[:40]
    jira_tickets = visible_jira_tickets(request.user, case)
    return {'case_revision': case.revision, 'issues': [state(issue, jira_tickets=jira_tickets) for issue in rows[:50]],
            'next_before': rows[49].pk if len(rows) > 50 else None, 'proofs': proof_rows(evidence),
            'owners': [{'id': owner.pk, 'name': owner.get_full_name() or owner.username} for owner in owners]}


@endpoint(method='POST', request=obj({'case_revision': REVISION,
    'title': {**TEXT, 'maxLength': 240}, 'kind': {**TEXT, 'maxLength': 100}, 'owner_id': ID, 'next_action': NEXT,
    'evidence_id': ID, 'note': NOTE, 'severity': SEVERITY, 'external_links': array(LINK, limit=20),
    'module': {'type': 'string', 'maxLength': 120}, 'description': {'type': 'string', 'maxLength': 4000},
    'assigned_engineer': {'type': 'string', 'maxLength': 240}, 'date_opened': nullable(DATE),
    'jira_ticket': {'type': 'string', 'maxLength': 240}, 'screenshot_id': nullable(ID)},
    optional=('module', 'description', 'assigned_engineer', 'date_opened', 'jira_ticket', 'screenshot_id')),
    response=LOGGED, status=201,
    summary='Log an issue: record it in the project register with the next number and start its Issues follow-up')
def capture(request, case_id, *, body):
    actor = request.user
    case = project(actor, case_id)
    opened = body.get('date_opened')
    if opened and opened > timezone.localdate().isoformat():
        raise Problem(422, 'invalid_input', 'The date opened can’t be in the future.',
                      fields=[{'name': 'date_opened', 'message': 'The date opened can’t be in the future.'}])
    row = native.log_issue(actor, case.pk, None, body['title'], body['kind'], body['owner_id'],
                           body['next_action'], body['evidence_id'], body['note'], body['case_revision'],
                           body['severity'], body['external_links'],
                           module=body.get('module', ''), description=body.get('description', ''),
                           assigned_engineer=body.get('assigned_engineer', ''),
                           date_opened=body.get('date_opened'),
                           jira_ticket=body.get('jira_ticket', ''),
                           screenshot_id=body.get('screenshot_id'))
    # Recording and following up are one action; a refused follow-up leaves the issue recorded, with the reason.
    case.refresh_from_db(fields=['revision'])
    follow_up.start(actor, case, row.issue)
    return {**record(case, row), 'reference': row.issue.reference, 'follow_up': follow_up.summary(Issue.objects.select_related('follow_up').get(pk=row.issue_id))}


WORKBOOK = obj({'connection': choice('ready', 'missing'), 'can_link': BOOLEAN, 'interval_minutes': ID,
                'link': nullable(obj({'name': TEXT, 'checked_at': nullable(DATETIME), 'ok': BOOLEAN, 'message': TEXT}))})


def workbook_state(actor, case):
    row = workbook_link.link_for(case)
    return {'connection': 'ready' if workbook_link.connection_for(case) else 'missing', 'can_link': workbook_link.can_link(actor, case),
            'interval_minutes': int(workbook_link.INTERVAL.total_seconds() // 60),
            'link': None if row is None else {'name': row.name, 'checked_at': row.checked_at, 'ok': row.last_ok, 'message': row.last_message}}


@endpoint(response=WORKBOOK, summary='Read the project’s linked issue workbook and whether PSL’s Microsoft 365 connection is set up')
def workbook(request, case_id):
    return workbook_state(request.user, project(request.user, case_id))


@endpoint(method='POST', request=obj({'case_revision': REVISION, 'share_url': {**TEXT, 'maxLength': 2000}, 'drive': {**TEXT, 'maxLength': 200},
                                      'item': {**TEXT, 'maxLength': 200}, 'name': {**TEXT, 'maxLength': 240}},
                                     optional=('share_url', 'drive', 'item', 'name')),
          response=WORKBOOK, status=201, summary='Link the project’s Microsoft 365 issue workbook (its PM or a PMO lead)')
def link_workbook(request, case_id, *, body):
    case = project(request.user, case_id)
    workbook_link.link(request.user, case.pk, body['case_revision'], share_url=body.get('share_url'), drive=body.get('drive'),
                       item=body.get('item'), name=body.get('name'))
    return workbook_state(request.user, case)


@endpoint(method='POST', request=obj({'case_revision': REVISION}), response=WORKBOOK,
          summary='Read the linked workbook now, the same way the scheduled check does')
def check_workbook(request, case_id, *, body):
    case = project(request.user, case_id)
    require(request.user, case, 'issue.manage')
    row = workbook_link.link_for(case)
    if row is None:
        raise Problem(422, 'invalid_input', 'No workbook is linked to this project.')
    workbook_link.check(row)
    return workbook_state(request.user, case)


@endpoint(response={'type': 'string', 'format': 'binary'},
          media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          summary='Download a blank PSL Issue & Incident Tracker Excel template')
def template(request, case_id):
    project(request.user, case_id)
    body = build_blank_template()
    response = FileResponse(
        BytesIO(body),
        as_attachment=True,
        filename='PSL-Issue-Incident-Tracker-Template.xlsx',
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Cache-Control'] = 'no-store'
    return response


@endpoint(method='POST', request=obj({'case_revision': REVISION, 'file': {'type': 'string', 'format': 'binary'}}),
          response=SCREENSHOT_FILE, status=201, multipart=True,
          summary='Upload a private screenshot image to attach to a project issue')
@transaction.atomic
def upload_screenshot(request, case_id):
    actor = request.user
    case = project(actor, case_id)
    require(actor, case, 'issue.manage')
    try:
        expected = int(request.POST['case_revision'])
    except (KeyError, ValueError, TypeError):
        raise Problem(422, 'invalid_input', 'Use the current project revision.') from None
    file = request.FILES.get('file')
    if file is None:
        raise Problem(422, 'invalid_input', 'Choose a PNG, JPEG, WEBP, or GIF screenshot.')
    head = file.read(16)
    file.seek(0)
    if detect_image(head) is None:
        raise Problem(422, 'invalid_input', 'Upload a valid PNG, JPEG, WEBP, or GIF image.')
    lock_case(actor, case.pk, 'issue.manage', expected)
    uploaded = upload_file(actor, case, file)
    return {'id': uploaded.pk, 'name': uploaded.name, 'size': uploaded.size, 'sha256': uploaded.sha256}


@endpoint(response={'type': 'string', 'format': 'binary'}, media_type='application/octet-stream',
          summary='Download the private screenshot attached to this project issue')
def screenshot(request, case_id, issue_id):
    case = project(request.user, case_id)
    issue = get_object_or_404(public_current_issues(case).select_related('current__screenshot'), pk=issue_id)
    upload = issue.current.screenshot if issue.current_id else None
    if upload is None or upload.case_id != case.pk:
        raise Http404
    try:
        data = case_uploads.read(upload)
    except OSError:
        raise Problem(503, 'source_unavailable', 'The screenshot is temporarily unavailable.') from None
    response = FileResponse(BytesIO(data), as_attachment=True, filename=upload.name, content_type='application/octet-stream')
    response['Cache-Control'] = 'no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@endpoint(method='POST', request=obj({
    'case_revision': REVISION, 'owner_id': ID,
    'project_reference': {'type': 'string', 'maxLength': 160},
    'file': {'type': 'string', 'format': 'binary'},
}, optional=('project_reference',)),
    response=IMPORT_RESULT, status=201, multipart=True,
    summary='Import a PSL Issue & Incident Tracker .xlsx workbook into this project register')
def import_workbook(request, case_id):
    actor = request.user
    case = project(actor, case_id)
    require(actor, case, 'issue.manage')
    require(actor, case, 'evidence.add')
    try:
        expected = int(request.POST['case_revision'])
        owner_id = int(request.POST['owner_id'])
    except (KeyError, ValueError, TypeError):
        raise Problem(422, 'invalid_input', 'Provide the current project revision and default responsible owner.') from None
    file = request.FILES.get('file')
    if file is None or not 0 < file.size <= MAX_XLSX_BYTES:
        raise Problem(422, 'invalid_input', 'Choose a .xlsx issue tracker workbook up to 25 MiB.')
    data = file.read()
    project_ref = (request.POST.get('project_reference') or '').strip() or None
    return import_issue_workbook(actor, case.pk, data, file.name, owner_id, expected, project_reference=project_ref)


TEAM = obj({'mode': choice('team', 'internal'), 'status': TEXT, 'assignment_id': nullable(ID), 'label': TEXT,
            'can_record': BOOLEAN, 'can_resolve': BOOLEAN, 'finding': {'type': 'string'}})


def team_projection(actor, issue):
    team = issue_teams.projection(actor, issue)
    return {'mode': team['mode'], 'status': team['status'], 'label': team['label'], 'can_record': team['can_record'],
            'assignment_id': team['assignment'].pk if team['assignment'] else None,
            'can_resolve': team.get('can_resolve', False), 'finding': team.get('finding', '')}


@endpoint(response=obj({'case_revision': REVISION, 'issue': STATE, 'team': TEAM,
    'blocked_milestone': nullable(MILESTONE),
    'blocked_planned_milestone': nullable(PLANNED_MILESTONE),
    'history': array(obj({'id': ID, 'status': TEXT, 'at': DATETIME}), limit=25), 'messages_url': TEXT,
    'timeline': array(obj({'id': nullable(ID), 'kind': choice('state', 'acknowledgement', 'request', 'reminder'),
                           'status': TEXT, 'at': DATETIME}), limit=66),
    'acknowledgement': obj({'status': TEXT, 'at': nullable(DATETIME), 'basis': nullable(TEXT), 'reply_id': nullable(ID)})}),
    summary='Read the exact current issue and source-bound owner acknowledgement without changing the issue')
def detail(request, case_id, issue_id):
    from .issue_communications import timeline_events

    case = project(request.user, case_id)
    issue = get_object_or_404(issue_records(case).select_related('case', 'current__owner'), pk=issue_id)
    clock = issue_teams.acknowledgement_clock(issue)
    events = public_states(case).filter(issue=issue).order_by('-number').values('id', 'status', 'created_at')[:25]
    history = [{'id': row['id'], 'status': row['status'], 'at': row['created_at']} for row in events]
    timeline = [dict(row, kind='state') for row in history]
    if clock['at']:
        timeline.append({'id': clock['reply_id'], 'kind': 'acknowledgement', 'status': clock['status'], 'at': clock['at']})
    try:
        timeline.extend(timeline_events(request.user, issue))
    except PermissionDenied:
        pass
    timeline.sort(key=lambda row: row['at'], reverse=True)
    jira_tickets = visible_jira_tickets(request.user, case)
    return {'case_revision': case.revision, 'issue': state(issue, jira_tickets=jira_tickets), 'team': team_projection(request.user, issue),
            'blocked_milestone': milestone_block(case, issue),
            'blocked_planned_milestone': planned_block(request.user, case, issue),
            'history': history, 'timeline': timeline,
            'messages_url': f'/api/v1/projects/{case.pk}/issues/{issue.pk}/messages',
            'acknowledgement': {key: clock[key] for key in ('status', 'at', 'basis', 'reply_id')}}


@endpoint(response=obj({'case_revision': REVISION, 'state_id': ID, 'selected': nullable(MILESTONE),
    'choices': array(MILESTONE, limit=50), 'has_more': BOOLEAN,
    'planned_choices': array(PLANNED_MILESTONE, limit=2), 'selected_planned': nullable(PLANNED_MILESTONE)}),
    summary='Read recorded milestones available for an exact issue block')
def milestone_options(request, case_id, issue_id):
    case = project(request.user, case_id)
    require(request.user, case, 'issue.manage')
    issue = get_object_or_404(public_current_issues(case), pk=issue_id)
    rows = list(milestone_records(case).only('id', 'name').order_by('name', 'pk')[:51])
    return {'case_revision': case.revision, 'state_id': issue.current_id, 'selected': milestone_block(case, issue),
            'planned_choices': list(planned_milestones(request.user, case).values()),
            'selected_planned': planned_block(request.user, case, issue),
            'choices': [milestone_data(case, row) for row in rows[:50]], 'has_more': len(rows) > 50}


@endpoint(method='POST', request=obj({'case_revision': REVISION, 'state_id': ID,
    'milestone_id': nullable(ID), 'evidence_id': ID, 'reason': REASON,
    'planned_stage': nullable(PLANNED_STAGE), 'planned_policy_id': nullable(ID),
}, optional=('planned_stage', 'planned_policy_id')), response=RECORD, status=201,
    summary='Record or clear a source-backed issue link to an exact milestone')
@transaction.atomic
def link_milestone(request, case_id, issue_id, *, body):
    actor = request.user
    project(actor, case_id)
    case = lock_case(actor, case_id, 'issue.manage', body['case_revision'])
    issue = get_object_or_404(public_current_issues(case).select_related('current'), pk=issue_id)
    if issue.current_id != body['state_id']:
        raise ValidationError('Open the current issue before changing its milestone link.')
    milestone_id, stage, policy_id = body['milestone_id'], body.get('planned_stage'), body.get('planned_policy_id')
    if stage or policy_id:
        current = planned_milestones(actor, case).get(stage)
        if milestone_id or current is None or current['policy_id'] != policy_id:
            raise ValidationError('Choose the current approved planned milestone or a recorded milestone.')
    if milestone_id is not None:
        get_object_or_404(milestone_records(case), pk=milestone_id)
    get_object_or_404(public_evidence(case.evidence.all()), pk=body['evidence_id'])
    reason = body['reason'].strip()
    if not reason:
        raise ValidationError('Explain what the source says about the blocked milestone.')
    event(actor, case, MILESTONE_LINK, issue_id=issue.pk, state_id=issue.current_id,
          milestone_id=milestone_id, planned_stage=stage, planned_policy_id=policy_id,
          evidence_id=body['evidence_id'], reason=reason)
    bump(case)
    return record(case, issue.current)


COMMANDS = {
    'update': {'operation': ACTION, 'next_action': nullable(NEXT), 'owner_id': nullable(ID), 'severity': SEVERITY,
               'fix_id': nullable(ID), 'root_cause_id': nullable(ID)},
    'close_log': {'role': choice('QA', 'PM')},
    'reopen': {'role': choice('QA', 'PM'), 'next_action': NEXT},
}


@endpoint(method='POST', request={'oneOf': [
    obj({'action': {'const': action}, 'case_revision': REVISION, 'state_id': ID, 'evidence_id': ID, 'note': NOTE, **fields})
    for action, fields in COMMANDS.items()
]}, response=RECORD, status=201, summary='Record the exact issue update, closure log or authorised reopening')
def command(request, case_id, issue_id, *, body):
    case = project(request.user, case_id)
    get_object_or_404(public_current_issues(case), pk=issue_id)
    values = (request.user, case.pk, issue_id, body['state_id'])
    proof = (body['evidence_id'], body['note'], body['case_revision'])
    if body['action'] == 'update':
        row = native.update_issue(*values, body['operation'], *proof, body['next_action'], body['owner_id'],
                                  body['severity'], body['fix_id'], body['root_cause_id'])
    elif body['action'] == 'close_log':
        native.close_issue_log(*values, body['role'], *proof)
        row = native.Issue.objects.select_related('current').get(case=case, pk=issue_id).current
    else:
        row = native.reopen_issue(*values, role=body['role'], evidence_id=body['evidence_id'],
                                  note=body['note'], next_action=body['next_action'], expected=body['case_revision'])
    return record(case, row)


@endpoint(method='POST', request=obj({'case_revision': REVISION, 'state_id': ID, 'mode': choice('team', 'internal'),
    'team_key': {'type': 'string', 'maxLength': 100}, 'recorder_id': ID, 'recorder_role': choice(*ROLES, ''), 'evidence_id': nullable(ID),
    'reason': REASON, 'work_id': nullable(ID), 'source_id': nullable(ID)}, optional=('evidence_id', 'work_id', 'source_id')),
    response=obj({'id': ID, 'case_revision': REVISION}), status=201,
    summary='Assign the issue to an internal owner or external team with its exact active recorder')
def assign(request, case_id, issue_id, *, body):
    case = project(request.user, case_id)
    row = issue_teams.assign(request.user, case.pk, issue_id, body['state_id'], body['mode'], body['team_key'],
                             body['recorder_id'], body['recorder_role'], body.get('evidence_id'), body['reason'],
                             body['case_revision'], work_id=body.get('work_id'), source_id=body.get('source_id'))
    if row.auto_work_id:
        # The owner step adopts the issue's new version itself, as the page form does; otherwise the work stops on a stale source.
        try:
            flow.sync_owner(row.auto_work_id)
        except (PermissionDenied, ValidationError):
            pass
    case.refresh_from_db(fields=['revision'])
    return {'id': row.pk, 'case_revision': case.revision}


def team_reply_fields():
    return {'assignment_id': ID, 'operation_key': UUID, 'party': {**TEXT, 'maxLength': 160},
            'channel': choice(*CHANNELS), 'responded_at': nullable(DATETIME), 'source_ref': {**TEXT, 'maxLength': 240}}


@endpoint(method='POST', request=obj({'case_revision': REVISION, 'state_id': ID, **team_reply_fields(),
    'operation': choice('acknowledge', 'start', 'progress', 'resolve'), 'evidence_id': ID, 'note': NOTE,
    'next_action': NEXT, 'fix_id': nullable(ID), 'root_cause_id': nullable(ID), 'resolution_role': nullable(ROLE)}),
    response=RECORD, status=201, summary='Record a source-attested external team reply and requested issue transition')
def team_reply(request, case_id, issue_id, *, body):
    case = project(request.user, case_id)
    at = datetime.fromisoformat(body['responded_at']) if body['responded_at'] else None
    row = issue_teams.record_reply(request.user, case.pk, issue_id, body['state_id'], body['assignment_id'],
                                   body['operation_key'], body['operation'], body['evidence_id'], body['note'],
                                   body['next_action'], body['party'], body['channel'], at, body['source_ref'],
                                   body['case_revision'], fix_id=body['fix_id'], root_cause_id=body['root_cause_id'],
                                   resolution_role=body['resolution_role'])
    return record(case, row.state)


ASSIGNMENT = obj({'teams': array(obj({'key': TEXT, 'label': TEXT}), limit=40), 'recorder_roles': array(ROLE, limit=len(ROLES))})


def assignment_choices(actor, case):
    """The configured external teams and recorder roles; null unless this person may assign owners and the rule is active."""
    try:
        require(actor, case, 'issue.manage')
        value = issue_teams.rules(case)[1]
    except (PermissionDenied, ValidationError):
        return None
    return {'teams': [{'key': team['key'], 'label': team['label']} for team in value['teams']],
            'recorder_roles': list(value['recorder_roles'])}


@endpoint(response=obj({**VERSIONS, 'issue': STATE, 'team': TEAM, 'source_id': ID, 'can_request_update': BOOLEAN, 'can_report': BOOLEAN,
                        'assignment': nullable(ASSIGNMENT),
                        'blocked_milestone': nullable(MILESTONE), 'blocked_planned_milestone': nullable(PLANNED_MILESTONE),
                        'response_task': nullable(obj({'id': ID, 'revision': REVISION})),
                        'next_action': TEXT, 'finding': {'type': 'string'}}, optional=('assignment',)),
    summary='Read the exact issue investigation and source-scoped owner response task')
def work_detail(request, work_id):
    work = require_line(request.user, work_id, flow.DEFINITION)
    row = presentation(request.user, work)
    panel = row['issues']
    if not panel:
        raise PermissionDenied
    task = next((task for task in row['tasks'] if task.status == 'open'), None) if panel['can_respond'] else None
    issue = panel['issue']
    issue.opened_at = public_states(work.case).filter(issue=issue, number=1).values_list('created_at', flat=True).first()
    jira_tickets = visible_jira_tickets(request.user, work.case)
    return {'expected_revision': work.revision, 'case_revision': work.case.revision, 'issue': state(issue, jira_tickets=jira_tickets),
            'blocked_milestone': milestone_block(work.case, issue),
            'blocked_planned_milestone': planned_block(request.user, work.case, issue),
            'team': team_projection(request.user, panel['issue']), 'source_id': work.source_head_id,
            'assignment': assignment_choices(request.user, work.case),
            'can_request_update': row['can_request_update'], 'can_report': row['can_report'], 'next_action': row['next_action'], 'finding': row['blocker'],
            'response_task': {'id': task.pk, 'revision': task.revision} if task else None}


@endpoint(method='POST', request={'oneOf': [
    obj({'action': {'const': 'request_update'}, **VERSIONS, 'background': BOOLEAN}),
    obj({'action': {'const': 'respond'}, **VERSIONS, 'task_id': nullable(ID), 'task_revision': nullable(REVISION),
         'operation': choice('acknowledge', 'start', 'progress', 'resolve'), 'evidence_id': nullable(ID), 'note': NOTE, 'next_action': NEXT,
         'team_reply': nullable(obj(team_reply_fields())), 'fix_id': nullable(ID)}, optional=('evidence_id', 'fix_id')),
    obj({'action': choice('refresh', 'restart'), **VERSIONS, 'reason': REASON}),
]}, response=WORK_RESULT, summary='Continue issue investigation with the exact assigned response or follow-up')
def work_command(request, work_id, *, body):
    work = require_line(request.user, work_id, flow.DEFINITION)
    values = (request.user, work.pk, body['expected_revision'], body['case_revision'])
    if body['action'] == 'respond':
        team = body['team_reply']
        if team and team['responded_at'] is not None:
            team = dict(team, responded_at=datetime.fromisoformat(team['responded_at']))
        flow.respond(*values, body['task_id'], body['task_revision'], body['operation'], body.get('evidence_id'),
                     body['note'], body['next_action'], team_reply=team, fix_id=body.get('fix_id'))
    elif body['action'] == 'request_update':
        flow.request_update(*values, body['background'])
    else:
        flow.refresh(*values, body['reason'], restart=body['action'] == 'restart')
    work.refresh_from_db()
    return result(work)
