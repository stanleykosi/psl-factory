"""Existing bid calculations. The Finance view never opens a PMO work packet."""
import re

from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.factory_api import bid_pricing
from apps.finance.rules import decimal
from apps.identity.factory_access import department_cases
from apps.workflows import factory_rfp
from apps.workflows.models import FactoryWork

from .chat_line_tools import Unavailable, invoke
from .chat_types import Reply

PRICES = 'Show bid pricing'
PROPOSE = 'Propose bid price change'
APPROVE = 'Approve bid price change'
RETURN = 'Return bid price change'
ADJUST = 'Adjust bid calculation'
TITLE = {'bid_prices': PRICES, 'finance_propose': PROPOSE, 'finance_approve': APPROVE, 'finance_return': RETURN}
READ = r'(?:show|review|check|read) (?:me )?(?:a |this |the |my )?(?:rfp|bid) (?:pricing|prices?|costing|calculation|figures)'
ACTIONS = {'bid_prices': READ, 'adjust': r'adjust (?:the |this )?(?:rfp|bid) calculation'}


def finance_command(q):
    if re.search(r'\b(?:' + READ + r')\b', q):
        return 'bid_prices'
    change = re.search(r'\b(propose|approve|return) (?:a |the |this )?(?:rfp|bid) (?:pricing|price) (?:change|adjustment)\b', q)
    return 'finance_' + change[1] if change else ''


def finance_cases(conversation):
    from .chat_line_tools import cases
    granted = department_cases(conversation.actor, 'finance-lead')
    rows = FactoryWork.objects.filter(definition=factory_rfp.DEFINITION, case__in=granted)
    return cases(conversation).filter(pk__in=rows.values('case_id')).order_by('title', 'pk')


def plan(f, previous):
    from .chat_line_actions import work_ref
    pk = work_ref(f.text)
    if pk:
        work = bid_pricing.finance_work(f.actor, pk)
        if not work:
            raise PermissionDenied
        if re.fullmatch(r'work(?: item)?\s*#?\s*\d+', f.raw.get('project', ''), re.I):
            f.raw.pop('project')
        if not f.raw.get('project'):
            f.state['case_id'] = str(work.case_id)
        f.state['bid_id'] = pk
    elif previous.get('action') in TITLE and previous.get('bid_id') and not f.raw.get('project'):
        f.state.update(case_id=previous['case_id'], bid_id=previous['bid_id'])


def amount(text):
    try:
        return format(decimal(text.strip()), 'f')
    except ValidationError:
        raise ValueError from None


def facts(f, panel):
    if panel['commercial_revision']:
        f.facts.append(('Commercial revision', f"#{panel['commercial_revision']}"))
    f.facts.append(('Costing', panel['costing_note']))
    for item in panel['inputs']:
        f.facts.append((item['label'], f"v{item['version']}" if item['version'] else 'Missing'))
    for item in panel['amounts']:
        value = 'Unknown' if item.get('value') is None else f"{item['unit']} {item['value']}"
        f.facts.append((item['key'].replace('_', ' '), value))
    for item in panel['approvals']:
        f.facts.append((item['label'], item['status']))
    pending = panel['finance_pending']
    if pending:
        f.facts.extend([('Pending adjustment', f"#{pending['id']} · {pending['target']} · NGN {pending['before']} → {pending['after']}"),
                        ('Proposed because', pending['reason']), ('Proposed at', pending['at'])])
    if panel['finance_last_decision']:
        last = panel['finance_last_decision']
        f.facts.append(('Last decision', f"{last['status']} · {last['reason']}"))


def finance(f):
    from .chat_line_reviews import versions

    cid = f.state['case_id']
    pk = f.state.get('bid_id')
    if not pk:
        rows = FactoryWork.objects.filter(case_id=cid, definition=factory_rfp.DEFINITION).order_by('-pk')[:50]
        pk = f.choose('bid_id', 'Bid', [(r.pk, f"Response #{r.pk} · opened {r.created_at.date()}") for r in rows])
        f.facts.pop()
        f.state['bid_id'] = pk
    work = bid_pricing.finance_work(f.actor, pk)
    if not work or str(work.case_id) != cid:
        raise PermissionDenied
    f.facts.append(('Bid', f'Response #{pk}'))
    action = f.state['action']
    panel = f.read(bid_pricing.detail, pk)
    facts(f, panel)
    if action == 'bid_prices':
        suggestions = ([PROPOSE] if panel['can_propose'] else []) + ([APPROVE, RETURN] if panel['can_decide'] else [])
        return Reply('\n'.join(f'{k} · {v}' for k, v in f.facts), state=f.state, links=f.links,
                     suggestions=suggestions, title=f.title, status='Bid pricing')
    body = dict(**versions(panel), action=action.removeprefix('finance_'))
    if action == 'finance_propose':
        if not panel['can_propose']:
            raise Unavailable('Check for a pending decision and a current naira calculation before proposing a change.')
        body['target'] = f.choose('price_target', 'Price line', [
            (r['key'], f"{r['label']} · {r['kind']} · NGN {r['amount']}", r['label'], r['key']) for r in panel['finance_targets']])
        body['amount'] = f.field('amount', 'Proposed NGN', 'What is the new amount in naira for this line?', parse=amount)
        phrase = 'Confirm price proposal'
        effect = 'I’ll propose this replacement amount for an independent Finance Lead decision. The price stays unchanged for now.'
        answer = 'The price proposal is recorded. Another authorised Finance Lead must decide.'
    else:
        if not panel['can_decide'] or not panel['finance_pending']:
            raise Unavailable('I need a current proposal from a different person and Finance Lead authority.')
        body['proposal_id'] = panel['finance_pending']['id']
        if action == 'finance_approve':
            phrase = 'Confirm price approval'
            effect = 'Your approval applies this price change and starts a fresh bid review with the new calculation.'
            answer = 'I recorded your approval. Check the new calculation and renewed review.'
        else:
            phrase = 'Confirm price return'
            effect = 'I’ll return this proposal to Finance with your reason. The price remains unchanged.'
            answer = 'I returned the proposal with your reason.'
    body['reason'] = f.field('reason', 'Reason', 'Why are you making this decision?')
    f.confirm(phrase, body, effect)
    invoke(f.actor, bid_pricing.adjust, pk, body=body)
    return Reply(answer, title=f.title, status='Recorded', links=f.links, suggestions=[PRICES],
                 state=dict(flow='project', action='bid_prices', case_id=cid, bid_id=pk))


def pmo(f, action):
    from .chat_line_actions import recorded
    from .chat_line_reviews import show, versions

    pk = f.state['work_id']
    panel = f.read(bid_pricing.detail, pk)
    facts(f, panel)
    targets = panel['adjustment_targets']
    if action == 'bid_prices':
        return show(f, '\n'.join(f'{k} · {v}' for k, v in f.facts), status='Bid pricing',
                    suggestions=([ADJUST] if targets else []) + ['Show bid review'])
    if not targets:
        raise Unavailable('No current calculation and permitted adjustment target is available to you here.')
    target = f.choose('price_target', 'Adjustment target', [
        (r['key'], f"{r['label']} · limit {r['max_absolute_value']}", r['label']) for r in targets])
    currency = panel['adjustment_currency'] or ''
    body = dict(**versions(panel), target=target,
                amount=f.field('amount', f'Change in {currency}', 'How much should this figure change by? Use a minus sign to decrease it.',
                               parse=amount), reason=f.field('reason', 'Reason', 'What prompted this change?'))
    f.confirm('Confirm bid adjustment', body, 'I’ll add this signed adjustment to the current input, recalculate and require fresh decisions.')
    invoke(f.actor, bid_pricing.adjust, pk, body=body)
    return recorded(f, 'I applied the adjustment. Check the new calculation before the next review.', suggestions=[PRICES])
