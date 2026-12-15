"""Human issue-register decisions beyond the coordinator's owner follow-up."""
import re

from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.evidence_access import public_evidence
from apps.core.factory_api import issues
from apps.identity.services import can, require
from apps.pmo import issue_teams
from apps.pmo.issue_access import public_current_issues
from apps.policy.services import decision_authority

from .chat_line_actions import recorded
from .chat_line_reviews import evidence, show
from .chat_line_tools import Unavailable, command_text, invoke, normal, past

DECISIONS = ('close_log', 'reopen', 'severity')
ACTIONS = (*DECISIONS, 'link_issue', 'unlink_issue', 'issue_review')


def permitted_roles(f, row, action):
    grant = {'close_log': 'issue.close_log', 'reopen': 'issue.reopen', 'severity': 'issue.manage'}[action]
    if not can(f.actor, f.case, grant):
        return []
    if action == 'severity':
        options = ['PM'] if row['status'] in ('Open', 'In Progress') else []
    elif action == 'close_log' and row['status'] == 'Resolved':
        issue = public_current_issues(f.case).select_related('current').filter(pk=row['id'], current_id=row['state_id']).first()
        if not issue:
            return []
        entries = issue.current.closure_entries.filter(evidence_id__in=public_evidence(f.case.evidence.all()).values('pk'))
        done = set(entries.values_list('role', flat=True))
        options = [role for role in ('QA', 'PM') if role not in done]
    elif action == 'reopen' and row['status'] == 'Closed':
        options = ['QA', 'PM']
    else:
        options = []
    result = []
    for role in options:
        try:
            decision_authority(f.actor, f.case, role, 'reopen' if action == 'reopen' else 'approve')
        except (ValidationError, PermissionDenied):
            continue
        result.append((role, role))
    return result


def overview(f, panel):
    row, team = panel['issue'], panel['team']
    blocked = panel['blocked_milestone'] or panel['blocked_planned_milestone']
    lines = [f"{row['reference']} · {row['title']}",
             f"{row['status']} · {row['severity'] or 'Severity not set'} · {team['label']}",
             row['next_action']]
    if blocked:
        lines.append('Milestone held · ' + blocked['name'])
    choices = []
    if team['mode'] == 'team' and can(f.actor, f.case, 'issue.message.read'):
        choices.append('Show owner messages')
    if row['status'] in ('Open', 'In Progress'):
        if panel['can_request_update']:
            choices.append('Request an owner update')
        if panel['response_task'] or panel['can_report'] or team['mode'] == 'team' and team['can_record']:
            if not row['acknowledged_at']:
                choices.append('Acknowledge issue')
            else:
                choices.append('Record issue progress')
                if row['severity'] and team['mode'] == 'internal':
                    choices.append('Resolve issue')
        if team['can_resolve'] and row['acknowledged_at'] and row['severity']:
            choices.append('Resolve issue')
        if permitted_roles(f, row, 'severity'):
            choices.append('Set issue severity')
        if can(f.actor, f.case, 'issue.manage'):
            choices.append('Clear issue milestone block' if blocked else 'Link issue to a milestone')
        lines.append(panel['next_action'])
    elif row['status'] == 'Resolved':
        lines.append('Both QA and the project manager must update the log against this resolution to close it.')
        if permitted_roles(f, row, 'close_log'):
            choices.append('Record issue closure')
    elif permitted_roles(f, row, 'reopen'):
        choices.append('Reopen issue')
    return show(f, '\n'.join(s for s in lines if s), status='Issue details', suggestions=choices)


def register_decision(f, panel, action):
    row, cid = panel['issue'], f.state['case_id']
    if action == 'issue_review':
        return overview(f, panel)
    if action in ('link_issue', 'unlink_issue'):
        return milestone(f, panel, clear=action == 'unlink_issue')
    roles = permitted_roles(f, row, action)
    if not roles:
        raise Unavailable('I can’t record that decision under your current role and issue status. Check the issue details.')
    body = dict(action=action, case_revision=panel['case_revision'], state_id=row['state_id'])
    if action == 'severity':
        f.facts.append(('Current severity', row['severity'] or 'Unclassified'))
        body.update(action='update', operation='manage', owner_id=None, next_action=None, fix_id=None, root_cause_id=None,
                    severity=f.choose('severity', 'New severity', [(s, s) for s in issues.native.SEVERITIES], auto=False))
        phrase = 'Confirm severity'
        effect = 'I’ll record your PM severity classification. The owner follow-up may need a fresh review.'
        result = 'Your severity classification is in the issue register.'
    else:
        if not f.waiting:
            role = re.search(r'\b(qa|pm)\b', normal(command_text(f.text)))
            if role:
                f.raw.setdefault('role', role[1])
        body['role'] = f.choose('role', 'Your role', roles, auto=False)
        if action == 'close_log':
            f.facts.extend([('Resolution recorded at', row['resolved_at'] or 'Time unknown'), ('Next action', row['next_action'])])
            phrase = 'Confirm closure entry'
            effect = 'I’ll add your entry to this resolution. If both QA and PM entries are present, the register will close the issue.'
            result = 'Your closure entry is recorded. Check the issue details for its current status.'
        else:
            body['next_action'] = f.field('next_action', 'Next action', 'What needs investigation now?', max_len=1000)
            phrase = 'Confirm reopening'
            effect = 'I’ll reopen this issue and preserve its prior closure. The owner must acknowledge the new work.'
            result = 'The issue is open again. Its earlier closure remains on record.'
    body.update(evidence_id=evidence(f, f.read(issues.register, cid)['proofs']),
                note=f.field('note', 'Reason', 'What does the evidence establish for your decision?'))
    f.confirm(phrase, body, effect)
    invoke(f.actor, issues.command, cid, row['id'], body=body)
    return recorded(f, result, suggestions=['Show issue details'])


def milestone(f, panel, *, clear):
    row, cid = panel['issue'], f.state['case_id']
    data = f.read(issues.milestone_options, cid, row['id'])
    if data['state_id'] != row['state_id'] or data['case_revision'] != panel['case_revision']:
        raise Unavailable('The project or issue changed. Check its details again.')
    current = data['selected'] or data['selected_planned']
    if current:
        f.facts.append(('Current blocked milestone', current['name']))
    body = dict(state_id=row['state_id'], case_revision=panel['case_revision'], milestone_id=None)
    if clear:
        if not current:
            raise Unavailable('There is no current milestone link to clear.')
        effect = 'I’ll clear the link to this milestone. Completion, billing and release checks remain separate.'
    else:
        planned = {entry['stage']: entry for entry in data['planned_choices']}
        choices = [(r['id'], 'Recorded · ' + r['name'], r['name']) for r in data['choices']]
        choices += [(stage, 'Planned · ' + r['name'], r['name']) for stage, r in planned.items()]
        target = f.choose('milestone_id', 'Blocked milestone', choices, auto=False)
        if target in planned:
            body.update(planned_stage=target, planned_policy_id=planned[target]['policy_id'])
        else:
            body['milestone_id'] = target
        effect = 'I’ll record that this issue blocks this exact milestone. This replaces any earlier milestone link.'
    body.update(evidence_id=evidence(f, f.read(issues.register, cid)['proofs']),
                reason=f.field('reason', 'Reason', 'What does the source say about this milestone?'))
    f.confirm('Confirm milestone link', body, effect)
    invoke(f.actor, issues.link_milestone, cid, row['id'], body=body)
    return recorded(f, 'The milestone link is updated.', suggestions=['Show issue details'])


def reply_facts(f, panel):
    team = panel['team']
    if not team['can_record']:
        raise Unavailable('Only the current team recorder can attest to this response.')
    rules = issue_teams.rules(f.case)[1]
    f.facts.append(('Team', team['label']))
    return dict(assignment_id=team['assignment_id'], operation_key=f.state['request_key'],
                party=f.field('party', 'Responder', 'Who actually replied for the team?', max_len=160),
                channel=f.choose('channel', 'Channel', [(v, v) for v in sorted(rules['channels'])], auto=False),
                responded_at=f.field('responded_at', 'Replied at (WAT)', 'When did the team reply? Include the time.', parse=past),
                source_ref=f.field('source_ref', 'Source', 'What is the source reference for this reply?', max_len=240))


def team_reply(f, panel, action):
    """A named team recorder may capture the actual reply without an open owner task."""
    row, cid = panel['issue'], f.state['case_id']
    require(f.actor, f.case, 'issue.work')
    reply = reply_facts(f, panel)
    body = dict(case_revision=panel['case_revision'], state_id=row['state_id'], operation=action,
                evidence_id=evidence(f, f.read(issues.register, cid)['proofs']), **reply,
                note=f.field('note', 'Owner update', 'What did the team confirm?', max_len=4000),
                next_action=f.field('next_action', 'Next action', 'What happens next?', max_len=1000),
                fix_id=None, root_cause_id=None, resolution_role=None)
    label = 'acknowledgement' if action == 'acknowledge' else 'progress update'
    f.confirm('Confirm team reply', body, f'I’ll record the team’s actual {label} against this issue.')
    invoke(f.actor, issues.team_reply, cid, row['id'], body=body)
    return recorded(f, 'I recorded the team’s response against this issue.', suggestions=['Show issue details'])


def resolution(f, panel):
    """The register owns external-team resolution and critical root-cause evidence."""
    row, team, cid = panel['issue'], panel['team'], f.state['case_id']
    require(f.actor, f.case, 'issue.work')
    if not (row['severity'] and row['acknowledged_at'] and row['status'] in ('Open', 'In Progress')):
        raise Unavailable('The owner must acknowledge an active issue and the PM must set its severity before resolution.')
    body = dict(operation='resolve', case_revision=panel['case_revision'], state_id=row['state_id'], root_cause_id=None)
    if team['mode'] == 'team':
        if not team['can_resolve']:
            raise Unavailable('The currently authorised team resolution recorder must enter the response.')
        rules = issue_teams.rules(f.case)[1]
        roles = []
        for role in rules.get('resolution_recorder_roles', []):
            try:
                issue_teams.resolution_authority(f.actor, f.case, role, rules)
            except (PermissionDenied, ValidationError):
                continue
            roles.append((role, role))
        body.update(resolution_role=f.choose('role', 'Recorder role', roles, auto=False), **reply_facts(f, panel))
        operation = issues.team_reply
    else:
        if row['owner_id'] != f.actor.pk or not (panel['response_task'] or panel['can_report']):
            raise Unavailable('Only the assigned owner may record the fix for that investigation.')
        body.update(action='update', owner_id=None, severity=None)
        operation = issues.command
    proofs = f.read(issues.register, cid)['proofs']
    body.update(evidence_id=evidence(f, proofs), fix_id=evidence(f, proofs, 'fix_id', 'Fix', 'resolution'))
    if row['severity'] == 'Critical' or 'root_cause_id' in f.raw or 'root_cause_id' in f.values:
        body['root_cause_id'] = evidence(f, proofs, 'root_cause_id', 'Root cause', 'root_cause')
    body.update(note=f.field('note', 'Resolution note', 'What fix was applied and how did you verify it?'),
                next_action=f.field('next_action', 'Next action', 'What should the reviewers do next?', max_len=1000))
    f.confirm('Confirm issue resolution', body,
              'I’ll record this fix in the issue register. QA and PM closure entries are still required.')
    invoke(f.actor, operation, cid, row['id'], body=body)
    return recorded(f, 'The resolution is in the issue register. The QA and PM closure log is separate.',
                    suggestions=['Show issue details'])
