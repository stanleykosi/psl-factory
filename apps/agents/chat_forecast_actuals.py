"""Reconcile one authorised forecast month using private, replayable chat forms."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.factory_api import forecasting
from apps.core.models import Case
from apps.documents.contracts import digest
from apps.finance import forecast
from apps.finance.models import ForecastScenario
from apps.identity.services import require
from apps.workflows.models import FactoryWork

from .chat_line_tools import Flow, Stop, Unavailable, invoke
from .chat_types import Reply


OPEN = re.compile(r'(?:please )?(?:show |open |check |reconcile )?(?:the )?forecast actuals? '
                  r'(?:for )?(?:work )?#?([1-9]\d{0,15}) (?:in |for )?(\d{4}-\d{2})', re.I)
ACTIONS = {
    'Record actual': ('actual', 'actual', 'forecast_actual'),
    'Verify actual': ('verify', 'actual_verify', 'forecast_actual_verification'),
    'Match actual': ('match', 'match', 'forecast_match'),
    'Leave unmatched': ('note', 'match', None),
    'Reverse match': ('unmatch', 'match', 'forecast_match'),
}
LABELS = {label.casefold(): label for label in ACTIONS}
CONFIRM = 'Confirm forecast action'


def matches(question, state):
    q = question.strip().rstrip('?.')
    return bool(OPEN.fullmatch(q) or state.get('month') and (
        state.get('asking') or q.casefold() in {*LABELS, 'cancel', 'refresh actuals', CONFIRM.casefold()}))


def needs_worker(*args, **kwargs):
    return False


def _read(c, state, lock=False):
    from .assistant import open_cases
    if c.persona != 'chidi':
        raise PermissionDenied
    allowed = open_cases(c.actor, 'chidi') if c.scope == 'department' else Case.objects.filter(pk=c.case_id)
    works = FactoryWork.objects.filter(pk=state['work_id'], case__in=allowed, case__tenant=c.case.tenant,
                                       case__synthetic=c.case.synthetic).select_related('case')
    work = (works.select_for_update(of=('self',)) if lock else works).first()
    if not work:
        raise PermissionDenied
    page = invoke(c.actor, forecasting.month, work.pk, state['month'])
    return work.case, page


def current(c, state):
    try:
        return not state or digest(_read(c, state)[1]) == state['pin']
    except (PermissionDenied, Unavailable, ValidationError):
        return False


def _amount(value):
    return value if value is not None else 'unknown'


def _summary(page):
    lines = [f"{row['key']} · expected {_amount(row['expected'])}, matched {_amount(row['actual'])} · "
             f"{row['status']} · {len(row['notes'])} note{'' if len(row['notes']) == 1 else 's'}" for row in page['rows'][:10]]
    lines += [f"Actual #{a['id']} · {a['direction']} {_amount(a['amount'])} · "
              f"{'verified' if a['verified'] else 'awaiting verification'}" for a in page['actuals'][:10]]
    lines += [f"Match #{m['id']} · {m['amount']} from actual #{m['actual_id']} to {m['item_key']}"
              + (' · reversed' if m['reversed'] else '') for m in page['history'][:10]]
    if any(page[k] for k in ('more_actuals', 'more_history', 'more_notes')) or any(
            len(page[k]) > 10 for k in ('rows', 'actuals', 'history')):
        lines.append('Partial view. Only the first 10 entries per section and available notes are shown.')
    return '\n'.join(lines) or 'No forecast items, cash records or matches were returned for this month.'


def _id(text):
    if not re.fullmatch(r'#?[1-9]\d{0,15}', text):
        raise ValueError
    return int(text.lstrip('#'))


def _execute(f, page):
    label = f.state['selection']
    action, grant, proof = ACTIONS[label]
    require(f.actor, f.case, 'finance.forecast.' + grant)
    body = {k: page[k] for k in ('expected_revision', 'case_revision')}
    if action != 'note':
        body.update(action=action, scenario_id=page['scenario_id'])
    if action in ('match', 'note'):
        body['item_key'] = f.choose('item_key', 'Forecast item', [
            (r['key'], f"{r['key']} · expected {_amount(r['expected'])}, matched {_amount(r['actual'])}")
            for r in page['rows']], auto=False)
    if action in ('verify', 'match', 'note'):
        body['actual_id'] = f.choose('actual_id', 'Actual', [
            (a['id'], f"Actual #{a['id']} · {a['direction']} {_amount(a['amount'])}")
            for a in page['actuals'] if action == 'note' or a['verified'] == (action == 'match')], auto=False)
    if action == 'actual':
        body['lot_id'] = f.field('lot_id', 'Verified cash lot', 'If this comes from a verified cash lot, '
                                 'give its number. Otherwise say Skip.', skip=True, parse=_id, suggestions=['Skip'])
    if action == 'verify':
        roles = forecast.method(f.case)[1]['actual_roles']
        body['role'] = f.choose('role', 'Verification role', [(role, role) for role in roles], auto=False)
    if action == 'match':
        body['amount'] = f.field('amount', 'Amount', 'How much of this actual should be matched?', max_len=128)
        body['operation_key'] = f.state['operation_key']
    if action == 'unmatch':
        body['match_id'] = f.choose('match_id', 'Match', [
            (m['id'], f"Match #{m['id']} · {m['amount']} from actual #{m['actual_id']} to {m['item_key']}")
            for m in page['history'] if not m['reversed']], auto=False)
    if proof:
        rows = f.case.evidence.filter(kind=proof).order_by('-pk').values_list('pk', 'version')[:100]
        body['evidence_id'] = f.choose('evidence_id', 'Evidence', [
            (pk, f"Evidence #{pk} · v{version}") for pk, version in rows], auto=False,
            prompt=f"Which {proof.replace('_', ' ')} evidence supports this? Showing up to 100 latest records.")
    if action in ('unmatch', 'note'):
        body['reason'] = f.field('reason', 'Reason', 'Why should these remain separate?')
    f.confirm(CONFIRM, [f.state['pin'], body], f"{label} · {f.title}")
    work = f.state['work_id']
    if action == 'note':
        return invoke(f.actor, forecasting.leave_unmatched, work, page['month'], body=body)
    return invoke(f.actor, forecasting.command, work, body=body)


def handle(c, question, previous, key, *, hint=None):
    q = question.strip().rstrip('?.')
    opening = OPEN.fullmatch(q)
    if q.casefold() == 'cancel':
        return Reply('I discarded the forecast proposal.')
    state = (dict(work_id=int(opening[1]), month=opening[2]) if opening else
             {k: previous[k] for k in ('work_id', 'month')})
    label = LABELS.get(q.casefold())
    try:
        with transaction.atomic():
            case, page = _read(c, state, lock=previous.get('asking') == 'confirm')
            state['pin'] = digest(page)
            if not opening and previous.get('pin') != state['pin']:
                return Reply('The forecast changed. Reopen this month before deciding.', status='Check required')
            currency = ForecastScenario.objects.get(pk=page['scenario_id'], case=case).payload['currency']
            title = f"Forecast #{state['work_id']} · {state['month']} · {currency}"
            prefix = ''
            if label or previous.get('asking') and not opening and q.casefold() != 'refresh actuals':
                form = (dict(state, selection=label, operation_key='chat-' + digest(str(key))) if label else previous)
                f = Flow(c, question, form, key)
                f.title, f.case = title, case
                record = _execute(f, page)
                _, page = _read(c, state)
                if form['selection'] == 'Record actual' and not any(
                        a['id'] == record['record_id'] for a in page['actuals']):
                    raise Unavailable('That cash record could not be verified in this month and forecast scope. '
                                      'No changes were saved.')
                state['pin'] = digest(page)
                prefix = f"{form['selection']} · record #{record['record_id']} confirmed.\n"
    except Stop as stop:
        result = stop.args[0]
        result.kind = 'lines'
        return result
    except (PermissionDenied, ValidationError, Unavailable) as exc:
        return Reply(exc.message if isinstance(exc, Unavailable) else 'I can’t verify this step with your current access.',
                     status='Check required')
    return Reply(prefix + _summary(page), state=state, title=title, kind='lines', status='Checked',
                 suggestions=list(ACTIONS))
