"""Record ordinary changes for an exact emergency outcome. Ordinary work keeps its own controls."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.factory_api import changes, emergency, intake
from apps.identity.services import can
from apps.pmo import changes as ordinary
from apps.policy.services import decision_authority
from apps.workflows import factory_change, factory_change_request

from .chat_line_actions import recorded
from .chat_line_reviews import evidence, show
from .chat_line_tools import Unavailable, display, invoke
from .chat_types import Reply, link

LIST = 'Show emergency follow-ups'
ADD = 'Add emergency follow-up'
CHECK = 'Review emergency follow-up'
REVISE = 'Link emergency follow-up revision'
COMPLETE = 'Complete emergency follow-up'
START = 'Start emergency follow-up work'
FOLLOWUP = r'(?:an? |the |this |ordinary )*(?:emergency|incident) follow ?up'
ACTIONS = {
    'list_followups': r'(?:show|check|list|read) (?:me )?' + FOLLOWUP + r's?',
    'select_followup': r'(?:review|inspect) ' + FOLLOWUP,
    'start_followup': r'(?:start|begin|launch) ' + FOLLOWUP + r' (?:work|assessment|process)',
    'create_followup': r'(?:add|register|create|record|log|open) ' + FOLLOWUP + r'|add (?:a |an? )?follow ?up change',
    'link_followup': r'(?:link|attach|use) ' + FOLLOWUP + r' (?:change |new )?(?:revision|version)',
    'complete_followup': r'(?:complete|close|finish) ' + FOLLOWUP,
}


def may_manage(f, panel):
    if not panel['can_manage']:
        return False
    try:
        decision_authority(f.actor, f.case, 'PM')
    except (PermissionDenied, ValidationError):
        return False
    return True


def page_number(value):
    page = int(value)
    if not 1 <= page <= emergency.PAGE['maximum']:
        raise ValueError
    return page


def check_current(f, version):
    try:
        ordinary.require_open_version(ordinary.current_change(f.case, version))
    except ValidationError:
        return False
    return True


def new_change(f, outcome, panel):
    if not can(f.actor, f.case, 'change.manage'):
        raise PermissionDenied
    if not panel['evidence']:
        raise Unavailable('This needs evidence of the separate ordinary change request.')
    body = dict(
        action='create', revision=panel['revision'],
        reference=f.field('reference', 'Change reference', 'What unique reference identifies this ordinary change?', max_len=160),
        category=f.choose('category', 'Category', [('Normal', 'Normal'), ('Standard', 'Standard')]),
        module=f.field('module', 'Affected module', 'Which module needs further work?', max_len=160),
        description=f.field('description', 'Description', 'What further work is being requested?', max_len=4000),
        evidence_id=evidence(f, panel['evidence'], label='Change request evidence'),
        note=f.field('note', 'Reason', 'Why is this separate follow-up necessary?', max_len=4000))
    f.confirm('Confirm emergency follow-up', [outcome, body],
              'I’ll record a separate ordinary change. It receives no approval from the emergency. '
              'The retrospective and any cost approval still need their own evidence.')
    invoke(f.actor, emergency.followup_command, f.state['case_id'], outcome, body=body)
    return recorded(f, 'I linked the new ordinary change to this outcome. It still needs its own assessment.',
                    suggestions=[CHECK, LIST])


def start_work(f, source, revision):
    """Use the already recorded version, never register a duplicate ordinary change."""
    template = factory_change_request.change_template(f.case)
    inputs = dict(template_id=template.pk if template else None, authorization_id=None)
    f.facts.append(('Change notices', 'Existing project template' if template else 'No template available yet'))
    f.confirm('Confirm follow-up start', [revision, source, inputs],
              'I’ll open the ordinary change for this exact request and ask the coordinator to continue its assessment. '
              'Its approvals and delivery are separate from the incident.')
    with transaction.atomic():
        item = factory_change.start(f.actor, f.case.pk, f.state['request_key'], source['id'], inputs,
                                    f'{source["reference"]} · {source["module"]}'[:160], revision)
        result = intake.progress_result(f.actor, item, True)
    status = result['background']
    message = {'queued': 'I queued the ordinary change for assessment.',
               'existing': 'This change already has work under way. I’ll show its current station.',
               'held': 'The change is recorded. Background progress is on hold.'}[status]
    return Reply(message, title='Ordinary change', status='On hold' if status == 'held' else 'Work recorded',
                 work_id=item.pk, state=dict(flow='track', line=item.definition, case_id=str(f.case.pk), work_id=item.pk),
                 refresh=True, links=[link('Open change', f'/work/{item.pk}')],
                 suggestions=['Show change impact', 'Check progress'])


def apply(f, action, outcome):
    if not outcome:
        raise Unavailable('First record the exact emergency outcome. This follow-up has to refer to that record.')
    cid = f.state['case_id']
    page = 1
    if 'page_number' in f.raw or 'page_number' in f.values or f.waiting == 'page_number':
        page = f.field('page_number', 'Page', 'Which page of follow-ups? Give a page number.', parse=page_number)
    panel = f.read(emergency.followups, cid, outcome, query={'page': page})
    f.facts.append(('Emergency outcome', f'#{outcome}'))
    manage = may_manage(f, panel)
    if action == 'create_followup':
        if not manage:
            raise PermissionDenied
        return new_change(f, outcome, panel)
    superseded = {r['supersedes_id'] for r in panel['records']}
    open_items = [r for r in panel['records'] if not r['closure_id'] and r['id'] not in superseded]
    if action == 'list_followups':
        lines, suggestions = [f'Follow-ups for outcome #{outcome} · page {page}'], []
        for item in panel['records']:
            status = 'Complete' if item['closure_id'] else 'Superseded' if item['id'] in superseded else 'Linked'
            lines.append(f'• {status} · change version #{item["version_id"]} · {display(item["note"])}')
        if not panel['records']:
            lines.append('There are no follow-up records on this page.')
        if manage and open_items:
            suggestions.append(CHECK + (f'; page: {page}' if page > 1 else ''))
        if manage and panel['evidence'] and can(f.actor, f.case, 'change.manage'):
            suggestions.append(ADD)
        if panel['next_page']:
            suggestions.append(f'{LIST}; page: {panel["next_page"]}')
        return show(f, '\n'.join(lines), suggestions=suggestions)
    if not manage:
        raise PermissionDenied
    chosen = f.choose('followup_id', 'Follow-up', [
        (r['id'], f'Change version #{r["version_id"]} · {display(r["note"])}') for r in open_items],
        empty='There’s no open follow-up on this page. Ask to see the emergency follow-ups.')
    item = next(r for r in open_items if r['id'] == chosen)
    detail = f.read(emergency.followup_options, cid, outcome, chosen)
    current = detail['current_version_id']
    active = current == item['version_id']
    source = f.read(changes.version, cid, current) if current and can(f.actor, f.case, 'change.read') else None
    if source:
        f.facts.extend([('Current change', f'{source["reference"]} · v{source["number"]} · {source["category"]}'),
                        ('Module', source['module']), ('Request', source['description'])])
    actions = {}
    if detail['recorded_closures']:
        actions['complete_followup'] = COMPLETE
    if current and check_current(f, current):
        if not active and source and source['category'] in ('Standard', 'Normal'):
            actions['link_followup'] = REVISE
        if (active and source and intake.start_projects(f.actor, factory_change.DEFINITION).filter(pk=cid).exists()
                and can(f.actor, f.case, 'evidence.add')):
            actions['start_followup'] = START
    if action == 'select_followup':
        lines = [f'{key} · {value}' for key, value in f.facts]
        lines.append('A change needs its own verified closure to complete this follow-up.')
        # Multiple open items require a fresh explicit choice at the next step.
        return show(f, '\n'.join(lines), suggestions=[
            command + (f'; page: {page}' if page > 1 else '') for command in actions.values()] + [LIST])
    if action not in actions:
        raise Unavailable('I need a current change revision for this step. Completion also requires its exact signed closure.')
    if action == 'start_followup':
        return start_work(f, source, detail['revision'])
    body = dict(followup_id=chosen, revision=detail['revision'])
    if action == 'link_followup':
        body.update(action='link_revision', version_id=current)
        phrase = 'Confirm follow-up revision'
        effect = 'I’ll link the current ordinary revision and retain the earlier link. No prior approval carries over.'
    else:
        closure = f.choose('closure_id', 'Closure', [(pk, f'Closure #{pk}') for pk in detail['recorded_closures']])
        body.update(action='complete', closure_id=closure)
        phrase = 'Confirm follow-up completion'
        effect = 'I’ll complete only this follow-up against its recorded closure. The emergency retrospective stays separate.'
    body['note'] = f.field('note', 'Reason', 'What did you verify about this ordinary change?', max_len=4000)
    f.confirm(phrase, [outcome, body], effect)
    invoke(f.actor, emergency.followup_command, cid, outcome, body=body)
    return recorded(f, 'I linked the revised change.' if action == 'link_followup' else 'I recorded the completed follow-up.',
                    suggestions=[LIST])
