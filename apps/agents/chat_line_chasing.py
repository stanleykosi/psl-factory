"""P50 owner correspondence. A draft, release, delivery and reply are independent records."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.core.factory_api import issue_communications as api
from apps.documents.contracts import digest
from apps.identity.services import can, require
from apps.pmo import issue_messages as domain
from apps.policy.services import decision_authority

from .chat_line_actions import recorded
from .chat_line_reviews import evidence, show
from .chat_line_tools import Unavailable, ZONE, display, invoke, parse_when, past


TARGET = r'(?:(?:the|this|a|an|my|issue|external|team) )*(?:owner (?:messages?|requests?|reminders?|chase)|issue messages?)'
ACTIONS = {
    'message_reply': r'(?:record|log|capture) (?:a |the |an )?(?:external |issue )?(?:owner|team) (?:reply|response)',
    'message_show': r'(?:show|check|review|read|view|preview|list) (?:me )?' + TARGET + r'|show (?:the )?issue correspondence',
    'message_reminder': r'(?:draft|prepare|write|create|send) (?:a |an |the )?(?:issue )?owner reminder|remind (?:the )?(?:issue )?owner',
    'message_draft': r'(?:draft|write|prepare|create) ' + TARGET,
    'message_chase': r'chase (?:the |this )?(?:issue |external )?owner|follow up with (?:the )?(?:issue )?owner',
    'message_edit': r'(?:edit|change|correct|rewrite|revise) ' + TARGET,
    'message_approve': r'approve ' + TARGET,
    'message_reject': r'reject ' + TARGET,
    'message_return': r'(?:return|send back) ' + TARGET,
    'message_release': r'(?:release|send|schedule) (?:the |an? |this )?(?:approved )?' + TARGET,
    'message_begin': r'(?:begin|start) (?:the )?manual (?:issue )?owner (?:send|delivery|message)',
    'message_attest': r'(?:record|confirm|attest|log) (?:the )?(?:manual )?(?:issue )?owner (?:send|delivery|receipt)',
    'message_lookup': r'(?:check|recover|reconcile|look up) (?:the )?(?:original )?(?:issue )?owner (?:send|receipt|delivery)',
    'message_cancel': r'cancel (?:the )?(?:unsent |scheduled )?(?:issue )?owner (?:send|delivery|message)',
}
SHOW = 'Show owner messages'
FOLLOW = 'Show issue details'
OPEN_SEND = {'Queued', 'Scheduled', 'Ready for manual sending', 'Needs review', 'Receipt needed'}


def local(stamp):
    return parse_datetime(stamp).astimezone(ZONE).strftime('%d %b %Y, %H:%M WAT')


def authorised(f, config, purpose, decision=None):
    roles = []
    for name in config.get(purpose + '_roles', []):
        try:
            domain.role_authority(f.actor, f.case, name, config, purpose)
            if decision:
                decision_authority(f.actor, f.case, name, decision)
        except (PermissionDenied, ValidationError):
            continue
        roles.append((name, name))
    return roles


def step_options(f, panel, data, item):
    """Only offer controls the current role can reach on the original item."""
    issue = panel['issue']
    options = []
    current = issue['status'] in ('Open', 'In Progress') and panel['team']['mode'] == 'team'
    timing = data['timing'] or {}
    if not item or item['status'] not in OPEN_SEND:
        if current and can(f.actor, f.case, 'issue.message.prepare'):
            if timing.get('last_receipt_id') and timing.get('reminder_due_at'):
                options.append('Prepare owner reminder')
            elif not timing.get('last_receipt_id'):
                options.append('Prepare owner message')
    if not item or item['status'] in ('Review needs access', 'Evidence needs access'):
        return options
    try:
        _, rules = domain.rules(f.case)
    except (ValidationError, PermissionDenied):
        rules = {}
    sender = authorised(f, rules, 'sender')
    release = can(f.actor, f.case, 'issue.message.release')
    if item['dispatch_id']:
        dispatch = domain.original(f.actor, f.case, item['dispatch_id'])
        manual = dispatch.route['mode'] == 'manual_evidence'
        if item['status'] == 'Receipt needed':
            if sender and can(f.actor, f.case, 'issue.message.recover'):
                options.append('Record owner receipt' if manual else 'Recover owner receipt')
        elif item['status'] in OPEN_SEND and release:
            if item['status'] == 'Ready for manual sending' and dispatch.actor_id == f.actor.pk:
                options.append('Begin manual owner send')
            if sender:
                options.append('Cancel owner send')
        return options
    if not current:
        return options
    try:
        draft = domain.IssueMessageDraft.objects.get(pk=item['draft_id'], issue_id=issue['id'])
        domain.check_draft(f.actor, draft)
        if item['verdict'] == 'approve' and sender and release:
            _, routes = approved(f, item, data)
            if routes:
                options.insert(0, 'Release owner message')
    except (ValidationError, PermissionDenied, Unavailable):
        return options
    if item['review_id'] is None and can(f.actor, f.case, 'issue.message.review'):
        for verb in ('approve', 'return', 'reject'):
            if authorised(f, rules, 'reviewer', verb):
                options.append(verb.capitalize() + ' owner message')
    if can(f.actor, f.case, 'issue.message.prepare'):
        options.append('Edit owner message')
    return [step for step in options if step not in ('Prepare owner message', 'Prepare owner reminder')]


def preview(f, panel, data):
    item = data['items'][0] if data['items'] else None
    row = panel['issue']
    lines = [f"{row['reference']} · {row['title']}", 'Current owner · ' + panel['team']['label'], row['next_action']]
    if not item:
        lines.append('I don’t see an owner message on this investigation yet.')
    for i, msg in enumerate(data['items']):
        lines.append(f"{msg['kind'].capitalize()} v{msg['version']} · {msg['status']}")
        if not i:
            lines.extend([msg['body'], msg['finding']])
        receipt = msg.get('receipt')
        if receipt:
            when = local(receipt['delivered_at']) if receipt['delivered_at'] else 'delivery time unknown'
            lines.append(f"Original receipt · {display(receipt['reference'])} · {when}")
    timing = data['timing'] or {}
    for kind in ('reminder', 'escalation'):
        due = timing.get(kind + '_due_at')
        if due:
            target = timing.get('escalation_target') if kind == 'escalation' else ''
            state = 'overdue' if timing[kind + '_overdue'] else 'due'
            lines.append(' · '.join(v for v in (kind.capitalize(), target, state, local(due)) if v))
    lines.extend([timing.get('finding'), 'A delivery receipt does not acknowledge or resolve the issue.'])
    options = step_options(f, panel, data, item)
    if panel['team']['can_record'] and row['status'] in ('Open', 'In Progress') and can(f.actor, f.case, 'issue.work'):
        options.append('Record team reply')
    return show(f, '\n'.join(v for v in lines if v), suggestions=options + [FOLLOW], status='Owner messages')


def approved(f, item, data):
    if not item or item['verdict'] != 'approve' or not item['review_id']:
        raise Unavailable('A human must approve this exact wording before release. Check the current owner message.')
    if item['dispatch_id'] or any(row['status'] in OPEN_SEND for row in data['items']):
        raise Unavailable('Check the original send and its receipt before any new release.')
    entry, _, rules = domain.current_review(f.actor, f.case, item['review_id'])
    independent = rules['independent_release']
    if independent is None:
        raise Unavailable('The project needs a decision about separate reviewers and senders before release.')
    if independent and entry.actor_id == f.actor.pk:
        raise Unavailable('Another authorised sender must release the wording you approved.')
    if entry.draft.kind == 'reminder' and not (data['timing'] or {}).get('reminder_due_at'):
        raise Unavailable('The original receipt and reminder timing must be verified before release.')
    routes = [r for r in rules['routes'] if r['team_key'] == entry.draft.assignment.team_key]
    return rules, routes


def prepare(f, panel, data, reminder):
    row = panel['issue']
    require(f.actor, f.case, 'issue.message.prepare')
    issue, owner = domain.source(f.actor, f.case, row['id'])
    if any(item['status'] in OPEN_SEND for item in data['items']):
        raise Unavailable('Check the original owner send before preparing another message.')
    receipt = domain.delivered(issue)
    same_owner = receipt and receipt.dispatch.review.draft.assignment_id == owner.pk and receipt.dispatch.review.draft.state_id == data['state_id']
    if reminder and not same_owner:
        raise Unavailable('I need verified delivery to this owner on the current issue before preparing a reminder.')
    if not reminder and same_owner:
        raise Unavailable('The owner request was delivered. Ask me to prepare an owner reminder.')
    if same_owner:
        domain.receipt_current(f.actor, receipt)
        f.facts.append(('Original delivery', display(receipt.reference)))
    f.facts.extend([('Purpose', 'Reminder' if reminder else 'Owner request'),
                    ('Next action', display(row['next_action']))])
    body = dict(action='prepare', state_id=data['state_id'], operation_key=f.state['request_key'],
                case_revision=data['case_revision'], kind='reminder' if reminder else 'request')
    f.confirm('Confirm owner draft', body, 'I’ll draft from these issue facts for your review. Nothing will be sent.')
    result = invoke(f.actor, api.command, f.state['case_id'], row['id'], body=body)
    f.state.pop('reads', None)
    updated = f.read(api.index, f.state['case_id'], row['id'])
    if updated['items'] and updated['items'][0]['draft_id'] == result['id']:
        return preview(f, panel, updated)
    return recorded(f, 'I recorded the draft. Check the latest wording before review.', suggestions=[SHOW])


def reason(f):
    return f.field('reason', 'Reason', 'What did you check, and why are you taking this step?')


def role(f, rules, kind, decision=None):
    options = authorised(f, rules, kind, decision)
    if not options:
        raise PermissionDenied
    return f.choose('role', 'Authorised role', options)


def wording(f, item, data, verb):
    if item['dispatch_id'] or item['status'] == 'Review needs access':
        raise Unavailable('The original message needs a delivery check or access review before another decision.')
    draft = domain.IssueMessageDraft.objects.get(pk=item['draft_id'], issue__case=f.case)
    domain.check_draft(f.actor, draft)
    body = dict(draft_id=item['draft_id'], case_revision=data['case_revision'])
    if verb == 'edit':
        require(f.actor, f.case, 'issue.message.prepare')
        note = f.field('message', 'New wording', 'What should the full message say?', max_len=3000)
        f.facts[-1] = ('New wording', '\n' + note)
        body.update(action='edit', operation_key=f.state['request_key'], state_id=data['state_id'],
                    kind=item['kind'], body=note)
        phrase = 'Confirm wording edit'
        effect = 'I’ll save a new version for review. No earlier approval can release your edits.'
    else:
        require(f.actor, f.case, 'issue.message.review')
        if item['review_id']:
            raise Unavailable('This wording already has a human review. Edit it for a new decision.')
        body.update(action='review', role=role(f, domain.rules(f.case)[1], 'reviewer', verb), verdict=verb)
        phrase = 'Confirm wording ' + {'approve': 'approval', 'return': 'return', 'reject': 'rejection'}[verb]
        effect = f'I’ll record your decision to {verb} this exact wording. A release is separate.'
    body.update(evidence_id=evidence(f, data['evidence']), reason=reason(f))
    f.confirm(phrase, body, effect)
    return body


def future(text):
    value = parse_when(text)
    if parse_datetime(value) <= timezone.now():
        raise ValueError
    return value


def release(f, item, data):
    require(f.actor, f.case, 'issue.message.release')
    rules, routes = approved(f, item, data)
    sender = role(f, rules, 'sender')
    channel = f.choose('channel', 'Channel', [(r['channel'], r['channel'].capitalize()) for r in routes],
                       empty='No current delivery route is configured for this team.')
    route = next(r for r in routes if r['channel'] == channel)
    manual = route['mode'] == 'manual_evidence'
    f.facts.append(('Delivery', 'Manual with original proof' if manual else 'Synthetic test mailbox'))
    when = None
    if f.state.get('schedule_message') or 'not_before' in f.raw or 'not_before' in f.values:
        when = f.field('not_before', 'Scheduled for', 'When should it become eligible? Give a future date and time in WAT.',
                       parse=future)
        if parse_datetime(when) <= timezone.now():
            f.clear('not_before')
            f.ask('not_before', 'That time has passed. Give a new future date and time in WAT.')
    if item['kind'] == 'reminder':
        f.facts.append(('Earliest reminder', local(data['timing']['reminder_due_at'])))
    body = dict(action='release', case_revision=data['case_revision'], review_id=item['review_id'],
                role=sender, channel=channel, not_before=when)
    effect = ('I’ll authorise this version for manual delivery to the owner’s configured destination. '
              'You must still begin the manual send and supply the original receipt.' if manual else
              'I’ll queue this approved wording for the synthetic test mailbox. No external message is sent.')
    f.confirm('Confirm owner release', [body, digest(route)], effect)
    return body


def recovery(f, item, data, verb):
    if not item['dispatch_id'] or item['status'] not in OPEN_SEND:
        raise Unavailable('There is no outstanding send on this message. Check the original delivery record.')
    dispatch = domain.original(f.actor, f.case, item['dispatch_id'])
    manual = dispatch.route['mode'] == 'manual_evidence'
    started = item['status'] == 'Receipt needed'
    f.facts.extend([('Original channel', dispatch.route['channel']),
                    ('Original team', display(dispatch.review.draft.assignment.team_label)),
                    ('Send status', item['status'])])
    body = dict(action=verb, case_revision=data['case_revision'], dispatch_id=dispatch.pk)
    if verb == 'begin':
        require(f.actor, f.case, 'issue.message.release')
        if dispatch.actor_id != f.actor.pk or item['status'] != 'Ready for manual sending' or not manual:
            raise Unavailable('Only the original sender may begin a ready manual send.')
        body.update(action='begin_manual')
        phrase, effect = ('Confirm manual send', 'I’ll open this manual delivery for you to send outside the factory. '
                          'Once started, it requires original evidence and cannot be cancelled.')
    elif verb == 'cancel':
        require(f.actor, f.case, 'issue.message.release')
        if started:
            raise Unavailable('Delivery may already have started. Inspect the original receipt instead of cancelling.')
        body.update(role=role(f, domain.rules(f.case)[1], 'sender'), reason=reason(f))
        phrase, effect = 'Confirm send cancellation', 'I’ll cancel this unsent release. The issue stays open.'
    else:
        require(f.actor, f.case, 'issue.message.recover')
        if not started:
            raise Unavailable('This message hasn’t started. Check the schedule or cancel the unsent release.')
        body.update(role=role(f, domain.rules(f.case)[1], 'sender'))
        if verb == 'attest':
            if not manual:
                raise Unavailable('Use the original mailbox lookup for this send.')
            delivered = f.choose('result', 'Delivery outcome', [(True, 'Delivered'), (False, 'Not delivered')], auto=False)
            when = f.field('delivered_at', 'Delivered at', 'When did it arrive? Give the exact time or say “unknown”.',
                           parse=past, skip=True, suggestions=['Unknown']) if delivered else None
            body.update(delivered=delivered, delivered_at=when, checked=True,
                        reference=f.field('reference', 'Original receipt', 'What is the actual receipt reference?', max_len=160),
                        source_evidence_id=evidence(f, data['evidence'], label='Original delivery evidence'))
            phrase, effect = ('Confirm owner receipt', 'Confirm only after checking this original evidence against '
                              'the exact message and recipient. The owner’s reply is still separate.')
        else:
            phrase, effect = 'Confirm receipt lookup', 'I’ll check the original operation for a receipt. I won’t send again.'
    f.confirm(phrase, [body, digest(dispatch.route)], effect, durable=verb == 'lookup')
    return body


def apply(f, panel, action):
    row, team = panel['issue'], panel['team']
    data = f.read(api.index, f.state['case_id'], row['id'])
    if data['state_id'] != row['state_id'] or data['case_revision'] != panel['case_revision']:
        raise Unavailable('This issue changed. Check the owner and message again.')
    verb = action.removeprefix('message_')
    item = data['items'][0] if data['items'] else None
    if verb == 'show' or verb == 'chase' and item:
        return preview(f, panel, data)
    f.facts.append(('Current owner', team['label']))
    if verb in ('draft', 'reminder', 'chase'):
        return prepare(f, panel, data, verb == 'reminder')
    if not item:
        raise Unavailable('There’s no message to review. Prepare an owner message first.')
    if verb in ('begin', 'cancel', 'lookup', 'attest'):
        item = next((r for r in data['items'] if r['status'] in OPEN_SEND), item)
    f.facts.append((f"Original {item['kind']} v{item['version']}", '\n' + item['body']))
    if verb in ('edit', 'approve', 'return', 'reject'):
        body = wording(f, item, data, verb)
        text = 'I saved your wording for a fresh review.' if verb == 'edit' else 'I recorded your decision on this wording.'
    elif verb == 'release':
        body = release(f, item, data)
        text = 'The release is recorded. A delivery receipt is still required.'
    else:
        body = recovery(f, item, data, verb)
        text = {'begin': 'The manual send is open. Record the actual channel outcome once you have the receipt.',
                'attest': 'I recorded the delivery outcome. This does not record an owner reply.',
                'cancel': 'I cancelled the unsent release. The issue remains on record.',
                'lookup': 'I checked the original operation. Inspect its receipt before taking further action.'}[verb]
    result = invoke(f.actor, api.command, f.state['case_id'], row['id'], body=body)
    if verb == 'lookup' and not result['id']:
        text = 'There is still no verified receipt. The original send remains unresolved and I haven’t retried it.'
    return recorded(f, text, suggestions=[SHOW, FOLLOW])
