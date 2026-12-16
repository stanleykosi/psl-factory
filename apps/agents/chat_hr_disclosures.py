"""Finance's side of the HR handoff. Chat only handles scope and receipt metadata."""
import re
from datetime import date

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.core.factory_api import hr_handoffs as api
from apps.core.models import Case
from apps.documents.contracts import digest
from apps.finance.hrfinance import NEED_FORMAT_V2
from apps.policy.hrfinance_validators import EXTENDED_FIELDS, FIELDS, REQUIRED, money_fields

from .chat_line_inputs import project
from .chat_line_tools import Flow, Stop, Unavailable, cache_read, command_text, invoke, normal
from .chat_types import Reply

COMMANDS = {
    'need': 'Request HR disclosure', 'contract': 'Prepare HR disclosure', 'show': 'Show HR disclosures',
    'receive': 'Receive HR snapshot', 'correction': 'Request HR correction', 'scope_request': 'Request HR clarification',
    'scope_cancel': 'Cancel HR clarification', 'investigate': 'Investigate HR handoff',
}
EFFECT = {
    'need': 'Record a Finance request for these fields. HR still controls disclosure.',
    'contract': 'Prepare a disclosure against the configured source and recipients for HR to decide.',
    'receive': 'Acknowledge this exact snapshot as yourself. HR data stays unchanged.',
    'correction': 'Record a correction request for HR using your supporting evidence. HR owns any replacement.',
    'scope_request': 'Open a clarification with the configured HR owner. Rejected fields stay excluded.',
    'scope_cancel': 'Cancel your open clarification.',
    'investigate': 'Run a metadata-only investigation of the latest 20 requests.',
}
CANCEL = {'cancel', 'never mind', 'stop', 'start over'}


def _open(text):
    q = normal(command_text(text)).removeprefix('please ')
    if q in ('check hr handoff', 'show hr disclosure', 'list hr disclosures', 'check hr disclosures'):
        return 'show', None
    for action, phrase in COMMANDS.items():
        if q == normal(phrase):
            return action, None
    match = re.fullmatch(r'(show hr disclosure|prepare hr disclosure for request) ([1-9]\d{0,17})', q)
    if match:
        return ('show' if match[1].startswith('show') else 'contract'), int(match[2])
    return None


def matches(question, state):
    return bool(_open(question) or state.get('asking') and not question.strip().endswith('?'))


def needs_worker(*args, **kwargs):
    return False


def _projects(c):
    from .assistant import open_cases
    if c.persona != 'chidi' or not c.actor.is_active:
        raise PermissionDenied
    rows = open_cases(c.actor, 'chidi') if c.scope == 'department' else Case.objects.filter(pk=c.case_id)
    return rows.filter(tenant=c.case.tenant, synthetic=c.case.synthetic)


def current(c, state):
    try:
        rows = _projects(c)
        key = state.get('case_id')
        if not key:
            ids = state.get('option_cases', [])
            return rows.filter(pk__in=ids).count() == len(ids)
        if not cache_read(c, ('hr-handoff-scope', key), lambda: rows.filter(pk=key).exists()):
            return False
        options = cache_read(c, ('hr-handoff-options', key), lambda: invoke(c.actor, api.options, key))
        return options['revision'] == state.get('revision') and (
            state['action'] == 'show' or state['action'] in options['actions'])
    except (PermissionDenied, ValidationError, Unavailable):
        return False


def _key(value):
    if not re.fullmatch(api.KEY['pattern'], value):
        raise ValueError
    return value


def _as_of(value):
    day = date.fromisoformat(value)
    if day > timezone.localdate():
        raise ValueError
    return day.isoformat()


def _justifications(text):
    reasons = {}
    for pair in text.split('|'):
        field, _, why = pair.partition('=')
        field = field.strip()
        if field not in EXTENDED_FIELDS or field in reasons or not 1 <= len(why.strip()) <= 1000:
            raise ValueError
        reasons[field] = why.strip()
    if not set(REQUIRED) <= reasons.keys() or money_fields(list(reasons)) != ('currency' in reasons):
        raise ValueError
    return list(reasons.items())


def _recipients(text):
    ids = [int(value) for value in text.split(',')]
    if not 1 <= len(ids) <= 100 or len(set(ids)) != len(ids) or min(ids) < 1:
        raise ValueError
    return ids


def _need(f, options):
    reference = f.field('reference', 'Request reference', 'Give this request a short reference without spaces. '
                        'Reusing one supersedes the previous request.', parse=_key)
    previous = next((r for r in options['needs'] if r['reference'] == reference), None)
    if previous:
        f.facts.append(('Supersedes', f"Request #{previous['id']} · v{previous['version']}"))
    entity = f.field('entity', 'Entity', 'Which exact entity code is this for?', parse=_key)
    purpose = f.field('purpose', 'Purpose', 'What is the registered purpose code for these fields?', parse=_key)
    as_of = f.field('as_of', 'As of', 'What date should the snapshot cover? Give a date through today as YYYY-MM-DD.', parse=_as_of)
    recipients = f.field('recipients', 'Recipient IDs', 'Give the nominated Finance user IDs, separated by commas. '
                         'You can say “myself” for your own ID.', parse=lambda t: [f.actor.pk] if normal(t) == 'myself' else _recipients(t))
    reasons = f.field('reasons', 'Reasons', 'Explain why each field is needed. Give field names only, never employee values. '
                      'Use employee_id = reason | bu = reason | effective_from = reason | effective_until = reason. '
                      'Add only necessary fields. Pay fields also require currency.', parse=_justifications, max_len=12500)
    f.facts.pop()
    reasons = dict(reasons)
    f.facts.extend(reasons.items())
    need = dict(entity=entity, period=as_of[:7], as_of=as_of, purpose=purpose, fields=list(reasons),
                justification=reasons, recipient_ids=recipients)
    if not set(reasons) <= set(FIELDS):
        need['format'] = NEED_FORMAT_V2
    return dict(reference=reference, need=need)


def _snapshot(f, detail, action):
    if action == 'scope_cancel':
        rows = [r for r in detail['questions'] if r['can_cancel']]
        task = f.choose('task', 'Clarification', [(r['task_id'], f"Task #{r['task_id']} · snapshot #{r['snapshot_id']}") for r in rows])
        return dict(task_id=task, task_revision=next(r['revision'] for r in rows if r['task_id'] == task))
    rows = detail['snapshots']
    if action == 'scope_request':
        rows = [r for r in rows if r['status'] == 'rejected' and 'out_of_contract_fields' in r['findings']]
    else:
        rows = [r for r in rows if r['status'] == 'accepted' and detail['current_approval_id']
                and bool(r['receipt_id']) == (action == 'correction')]
    pk = f.choose('snapshot', 'Snapshot', [(r['id'], f"Snapshot #{r['id']} · {r['status']} · retain until {r['retain_until']}")
                                          for r in rows], empty='No snapshot qualifies for this step. Check HR disclosures for approval and receipt status.')
    return dict(snapshot_id=pk)


def _display(f, options, detail=None):
    if detail:
        lines = [f"{detail['entity']} · {detail['period']} · " + ('current HR approval' if detail['current_approval_id'] else 'no current approval'),
                 'Requested fields · ' + ', '.join(detail['fields'])]
        if not detail['snapshots']:
            lines.append('No snapshot has arrived.')
        for row in detail['snapshots']:
            receipt = f"your receipt #{row['receipt_id']}" if row['receipt_id'] else 'no receipt from you'
            lines.append(f"Snapshot #{row['id']} · {row['status']} · {receipt}")
        for row in detail['corrections']:
            lines.append(f"Correction #{row['id']} · {row['decision'] or 'pending'}")
        for row in detail['questions']:
            lines.append(f"Clarification #{row['task_id']} · {row['status']}")
    else:
        lines = [f"Request #{r['id']} · {r['reference']} · {r['entity']} · {r['period']}" for r in options['needs']]
        lines.extend(f"Disclosure #{r['id']} · request #{r['need_id']} · latest decision {r['latest_decision'] or 'pending'}"
                     for r in options['disclosures'])
        if options['next_page']:
            lines.append('Showing the latest 25 in each group. Open an older disclosure by its number.')
    choices = [f"Show HR disclosure #{r['id']}" for r in options['disclosures'][:2]] if not detail else []
    choices += [COMMANDS[a] for a in ('receive', 'correction', 'scope_request', 'scope_cancel') if a in options['actions']] if detail else [
        COMMANDS[a] for a in ('need', 'contract', 'investigate') if a in options['actions']]
    f.reply('\n'.join(lines) or 'No HR requests or disclosures are recorded here.', 'Checked', suggestions=choices[:4])


def _run(f):
    action, target = f.state['action'], f.state['target']
    key = str(f.case.pk)
    options = f.read(api.options, key)
    f.state['revision'] = options['revision']
    if action == 'show' and not target:
        _display(f, options)
    if action != 'show' and action not in options['actions']:
        raise PermissionDenied
    body = dict(action=action, revision=options['revision'])
    if action == 'need':
        body.update(_need(f, options))
    elif action == 'contract':
        requests = [(r['id'], f"Request #{r['id']} · {r['reference']} · {r['entity']} · {r['period']} · {r['purpose']}")
                    for r in options['needs'] if not target or target == r['id']]
        body['need_id'] = f.choose('need_id', 'Finance request', requests)
    elif action != 'investigate':
        contract = target or f.choose('contract_id', 'Disclosure', [
            (r['id'], f"Disclosure #{r['id']} · request #{r['need_id']} · {r['latest_decision'] or 'pending'}")
            for r in options['disclosures']])
        detail = f.read(api.detail, key, contract)
        if action == 'show':
            _display(f, options, detail)
        f.facts.append(('Scope', f"{detail['entity']} · {detail['period']}"))
        body.update(_snapshot(f, detail, action))
    if action in api.PROOF_TYPES:
        body['evidence_id'] = f.choose('evidence_id', 'Evidence', [
            (r['id'], f"Evidence #{r['id']} · {r['kind']} · v{r['version']}") for r in options['proofs'][action]],
            empty='No supporting evidence for this step is on file. Add the required evidence before continuing.')
    if action in ('contract', 'receive', 'correction'):
        body['operation_key'] = 'hr-chat-' + digest([key, f.actor.pk, body])
    f.confirm('Confirm HR handoff', body, EFFECT[action])
    saved = invoke(f.actor, api.operate, key, body=body)
    pk = saved['record_id']
    message = {
        'need': f'Finance request #{pk} recorded. HR has not approved a disclosure.',
        'contract': f'Disclosure #{pk} prepared for HR review. No export has been released.',
        'receive': f'Receipt #{pk} recorded for your snapshot. HR records are unchanged.',
        'correction': f'Correction request #{pk} recorded. HR must decide how to respond.',
        'scope_request': f'Clarification #{pk} recorded. The rejected fields remain excluded.',
        'scope_cancel': f'Clarification #{pk} cancelled.',
        'investigate': f'HR handoff investigation #{pk} completed.',
    }[action]
    if action == 'investigate':
        from .models import AgentRun
        run = AgentRun.objects.get(pk=pk, actor=f.actor, case=f.case, process_id='F35')
        for finding in run.result['findings']:
            message += f"\nRequest #{finding['need_id']} · " + (' '.join(finding['questions']) or 'No scope questions raised.')
    suggestions = [COMMANDS['show']]
    if action == 'need' and 'contract' in options['actions']:
        suggestions.insert(0, f'Prepare HR disclosure for request #{pk}')
    if action == 'contract':
        suggestions.insert(0, f'Show HR disclosure #{pk}')
    return Reply(message, title=f.title, status='Recorded', suggestions=suggestions,
                 state=dict(case_id=key, revision=saved['revision'], action=action))


def handle(c, question, previous, key, *, hint=None):
    if normal(question) in CANCEL:
        return Reply('I discarded this draft.', status='Cancelled')
    opening = _open(question)
    state = dict(flow='hr_disclosures', action=opening[0], target=opening[1]) if opening else previous
    try:
        f = Flow(c, question, state, key)
        f.title = 'HR disclosure'
        project(f, None, rows=_projects(c))
        return _run(f)
    except Stop as stop:
        return stop.args[0]
    except (PermissionDenied, ValidationError):
        return Reply('I can’t verify this HR handoff with your current access and policy.', status='Check required')
    except Unavailable as exc:
        return Reply(exc.message, status='Check required', suggestions=[COMMANDS['show']])
