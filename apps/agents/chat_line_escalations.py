"""The decision on a client request is separate from review of the outward message."""
from django.core.exceptions import PermissionDenied

from apps.core.factory_api import escalations
from apps.identity import role_work
from apps.identity.services import can

from .chat_line_actions import VERDICTS, recorded
from .chat_line_tools import Unavailable, display, invoke

LINE = 'pmo-escalation/v1'
SHOW = 'Show escalation decision'
PREVIEW = 'Show escalation message'
REWRITE = 'Rewrite escalation message'
DIRECTION = {'escalate': 'escalation', 'de_escalate': 'de-escalation'}
MESSAGE = r'(?:the |this )?(?:client )?(?:de )?escalation (?:message|draft|note|letter)'
READ = r'(?:show|read|check|review|see|open) (?:me )?'
ACTIONS = {
    'escalation_queue': (r'(?:what|which) escalations are waiting (?:for|on) me|'
                         r'(?:show|list|check) (?:me )?my (?:pending )?escalations'),
    'preview': READ + MESSAGE,
    'rewrite_escalation': r'(?:revise|rewrite|redraft|edit) ' + MESSAGE,
    **{verb: verb + ' ' + MESSAGE for verb in VERDICTS},
    'escalation_details': (READ + r'(?:the |this )?(?:client )?(?:de )?escalation(?: decision| request| evidence| details)?|'
                           r'who (?:can |will )?(?:decide|decides|approve|approves) (?:this |the )?(?:client )?escalation'),
    **{direction + '_' + verb: verb + r' (?:the |this )?(?:client )?' + label.replace('-', ' ')
       for direction, label in DIRECTION.items() for verb in VERDICTS},
}


def _facts(panel):
    facts = [('Request', f"#{panel['id']} · {panel['target']} {DIRECTION[panel['direction']]}")]
    if problem := panel.get('problem'):
        facts.extend([
            ('Issue', f"{problem['reference']} · {display(problem['title'])}"),
            ('Raised by', f"{display(problem['raised_by'])} · {problem['raised_at']}"),
            ('Current status', f"{problem['status']} · {problem['days_open']} days open · {display(problem['owner'])}"),
        ])
        for label, key in (('Reason', 'reason'), ('Severity', 'severity'), ('Milestone', 'milestone'),
                           ('Next issue action', 'next_action')):
            if problem.get(key):
                facts.append((label, display(problem[key])))
    return facts


def _ready(panel):
    return (panel['target'] == 'Client' and panel['stage'] == 'decision'
            and bool((panel.get('problem') or {}).get('reason'))
            and not any(row['request_id'] == panel['id'] for row in panel['history']))


def assignment_sections(actor, row):
    """Enrich the assignee's exact review only with facts exposed by the native reader."""
    if (row.factory_kind != 'escalation' or row.work.definition != LINE or row.work.case_id != row.case_id
            or not _assigned(actor, row.work_id, row.factory_subject).filter(pk=row.pk).exists()):
        raise PermissionDenied
    try:
        panel = invoke(actor, escalations.detail, row.work_id)
    except Unavailable as exc:
        raise PermissionDenied from exc
    if panel['id'] != row.factory_subject or not _ready(panel):
        raise PermissionDenied
    return [{'heading': label, 'text': text} for label, text in _facts(panel)] + [
        {'heading': 'Decision scope', 'text': 'The client message still needs separate review. This decision sends nothing.'}]


def _assigned(actor, work_id, request_id):
    return role_work.scoped_rows(actor).filter(
        membership__user=actor, membership__role='pmo-lead', work_id=work_id, factory_kind='escalation',
        factory_subject=request_id, stafffactoryreviewuse__isnull=True)


def queue(f, scope):
    """A short list of available steps, using the same reads as the individual cards."""
    f.state.pop('work_id', None)
    f.title = 'Your escalation decisions'
    rows = list(scope.filter(definition=LINE, cancel_requested=False).exclude(
        status__in=('verified', 'cancelled', 'followup_needed')).select_related('case').order_by('-updated_at', '-pk')[:6])
    lines, steps, checked = [], [], 0
    for work in rows[:5]:
        pk = work.pk
        try:
            panel = f.read(escalations.detail, pk)
        except (PermissionDenied, Unavailable):
            continue
        checked += 1
        if _ready(panel) and panel['client_decisions'] and (
                can(f.actor, work.case, 'issue.escalation_decide') or _assigned(f.actor, pk, panel['id']).exists()):
            step, description = SHOW, 'Decide the request'
        elif panel['communication'] and panel['review_verdicts']:
            step, description = PREVIEW, 'Review the wording'
        else:
            continue
        issue = panel.get('problem') or {}
        label = issue.get('reference') or panel['target']
        lines.append(f"#{pk} · {label} · {description}")
        steps.append(f'{step} for work #{pk}')
    if not lines:
        lines.append('I found no request or message awaiting your decision in the items I could check.')
    lines.append(f'Checked {checked} of the five most recently updated active escalations.' if len(rows) > 5
                 else f'Checked {checked} of {len(rows)} active escalations.')
    f.reply('\n'.join(lines), 'Escalation reviews', suggestions=steps + ['My pending reviews'])


def decision(f, action, panel):
    from .chat_line_reviews import show, versions

    facts = _facts(panel)
    direction = panel['direction']
    target = 'client ' + DIRECTION[direction]
    roles = panel['client_decisions'] if _ready(panel) and can(f.actor, f.case, 'issue.escalation_decide') else []
    assignee = None
    if panel['stage'] == 'decision' and panel['target'] == 'Client':
        assignee = _assigned(f.actor, f.state['work_id'], panel['id']).order_by('-pk').values_list('pk', flat=True).first()
    verb = action.removeprefix(direction + '_')
    choices = [(r['role'], r['role']) for r in roles if verb in r['verdicts']]
    if assignee or not choices:
        lines = [f'{label} · {value}' for label, value in facts]
        steps = []
        if panel['deciders']:
            lines.append('Who can decide · ' + ', '.join(panel['deciders']))
        if assignee:
            steps.append(f'Open assignment #{assignee}')
            lines.append(f'Open your assignment #{assignee} to review and decide this exact request.')
        elif roles:
            for row in roles:
                lines.append(f"Your choices as {row['role']} · " + ', '.join(row['verdicts']))
            steps += [f'{v.capitalize()} {target}' for v in VERDICTS if any(v in r['verdicts'] for r in roles)]
            lines.append('The client message needs its own review. This decision sends nothing.')
        elif panel['stage'] == 'decision' and panel['target'] == 'Client':
            lines.append('I can’t offer a decision without both a current role and the supporting issue and reason.')
        for row in panel['history'][-3:]:
            lines.append(f"Request #{row['request_id']} · {row['verdict']} · {row.get('by') or row['role']} · {row['created_at']}"
                         + (' · ' + display(row['note']) if row['note'] else ''))
        if panel['communication']:
            steps.append(PREVIEW)
        if panel.get('next_action'):
            lines.append(display(panel['next_action']))
        if action != 'escalation_details':
            lines.insert(0, 'I haven’t applied that decision. Here’s the current request.')
        return show(f, '\n'.join(lines), suggestions=steps, status='Escalation request')

    f.state['escalation_decision'] = panel['id']
    f.facts.extend(facts)
    role = f.choose('role', 'Your decision role', choices)
    if 'reason' in f.raw and 'note' not in f.raw:
        f.clear('note')
        f.raw['note'] = f.raw.pop('reason')
    note = ''
    if verb != 'approve' or 'note' in f.raw or 'note' in f.values:
        note = f.field('note', 'Decision note', f'Why should I {verb} this {target} request?', max_len=4000)
    body = dict(**versions(panel), action='decide_client_action', request_id=panel['id'], role=role,
                verdict=verb, note=note, delegated=False)
    name = {'approve': 'approval', 'return': 'return', 'reject': 'rejection'}[verb]
    f.confirm(f'Confirm {DIRECTION[direction]} {name}', body,
              f'I’ll record your {name} of this {target} request. This does not approve or send the message.')
    receipt = invoke(f.actor, escalations.command, f.state['work_id'], body=body)
    return recorded(f, f"Recorded your {name} as {role} for request #{panel['id']} · decision #{receipt['record_id']}. "
                    'No message was sent by this decision.', suggestions=[SHOW])


def rewrite(f, panel):
    from .chat_line_reviews import versions

    rework = panel.get('rework') or {}
    if not rework.get('can_write_again') or rework.get('asked'):
        raise Unavailable('Only a returned message awaiting your changes can be rewritten. Check the current draft.')
    reason = f.field('reason', 'Requested wording', 'What should the revised escalation message say?')
    body = dict(**versions(panel), action='write_again', reason=reason)
    f.confirm('Confirm escalation rewrite', body,
              'I’ll request a new draft using your instructions. The revised message still needs review.')
    invoke(f.actor, escalations.command, f.state['work_id'], body=body)
    return recorded(f, 'I requested a revised message. Check the new wording before submitting it for review.',
                    status='Draft requested', suggestions=[PREVIEW])
