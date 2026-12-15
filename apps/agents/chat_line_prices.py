"""Commercial prices stay on the project's rate card and approved discount services."""
import re
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.factory_api import project_rates, proposal_discount, work
from apps.documents.contracts import digest
from apps.pmo import proposal_discount as discounts

from .chat_line_actions import recorded
from .chat_line_reviews import show, versions
from .chat_line_tools import Unavailable, invoke


def amount(raw):
    if not re.fullmatch(r'(?:\d{1,18}|\d{1,3}(?:,\d{3}){1,5})(?:\.\d{1,2})?', raw):
        raise ValueError
    number = raw.replace(',', '')
    if Decimal(number) <= 0:
        raise ValueError
    return number


def attached(f, prompt):
    proof = f.uploaded('proof', 'Supporting file', ('.docx', '.pdf', '.xlsx', '.csv', '.txt'), prompt)
    return [proof.pk]


def rates(f, action):
    data = f.read(project_rates.detail, f.state['work_id'])
    if not data['rates_visible']:
        raise PermissionDenied
    if not data['roles']:
        raise Unavailable(data['note'] or data['request_reason'] or 'The project needs an applicable rate card.')
    unit = f"{data['currency']} per {data['rate_unit']}"
    f.facts.append(('Unit', unit))
    offers = [r for r in data['roles'] if not r['waiting']]
    waiting = [r for r in data['roles'] if r['waiting']]
    if action == 'rates':
        lines = [unit]
        suggestions = []
        for row in data['roles']:
            line = f"{row['name']} · {row['project_monthly']}"
            if row['differs']:
                line += f" (rate card {row['card_monthly']})"
            if row['waiting']:
                pending = row['waiting']
                line += f" · requested {pending['monthly_rate']} by {pending['asked_by']}"
                if pending['can_decide']:
                    suggestions.extend(['Approve rate request', 'Return rate request'])
                if pending['can_withdraw']:
                    suggestions.append('Withdraw rate request')
            lines.append(line)
        if data['note']:
            lines.append(data['note'])
        if data['can_request'] and offers:
            suggestions.append('Request project rate')
        return show(f, '\n'.join(lines), status='Project rates', suggestions=list(dict.fromkeys(suggestions)))
    body = versions(data)
    if action == 'request_rate':
        if not data['can_request']:
            raise Unavailable(data['request_reason'] or 'A new rate request is unavailable for this proposal.')
        role = f.choose('role', 'Costed role', [(r['key'], r['name'], r['key']) for r in offers],
                        auto=False, empty='All roles already have a rate request open.')
        current = next(r for r in offers if r['key'] == role)
        f.facts.append(('Current rate', current['project_monthly']))
        value = f.field('amount', 'Requested rate', f'What rate in {unit} should I request?', parse=amount)
        body.update(action='request', role_key=role, monthly_rate=value, operation_key=f.state['request_key'],
                    reason=f.field('reason', 'Reason', 'Why should the rate for this project be different?', max_len=4000),
                    upload_ids=attached(f, 'Attach the quote or other evidence for this rate.'))
        phrase = 'Confirm rate request'
        effect = 'I’ll submit the rate for an independent decision. The existing rate stays in effect until approval.'
        success = 'The new rate is awaiting a decision.'
    else:
        verb = action.removesuffix('_rate')
        capability = 'can_withdraw' if verb == 'withdraw' else 'can_decide'
        choices = [(r['waiting']['id'], f"{r['name']} · {r['project_monthly']} to {r['waiting']['monthly_rate']}", r['name'])
                   for r in waiting if r['waiting'][capability]]
        if not choices or verb not in ('approve', 'return', 'withdraw'):
            raise Unavailable('I don’t see a rate request open to you for that decision.')
        key = f.choose('rate', 'Requested change', choices)
        request = next(r['waiting'] for r in waiting if r['waiting']['id'] == key)
        f.facts.append(('Reason given', request['reason']))
        body.update(action=verb, rate_id=key,
                    note=f.field('note', 'Reason for decision', f'Why do you want to {verb} this rate?', max_len=4000))
        phrase = f'Confirm {verb} rate'
        effect = f'I’ll {verb} this exact project rate request under your name.'
        success = 'I recorded your rate decision.'
    f.confirm(phrase, [body, digest(data)], effect)
    invoke(f.actor, project_rates.decide, f.state['work_id'], body=body)
    return recorded(f, success, suggestions=['Show project rates'])


def prices(f, figures):
    if not figures:
        return
    f.facts.append(('Currency', figures['currency'] or 'Unknown'))
    for key, label in (('price_before', 'Original price'), ('discount_amount', 'Discount'), ('price_after', 'Client price'),
                       ('project_cost', 'Project cost'), ('price_floor', 'Floor'), ('margin_percent', 'Margin (%)')):
        f.facts.append((label, 'Unknown' if figures[key] is None else str(figures[key])))
    f.facts.append(('Assessment', discounts.LABELS[figures['label']]))


def discount(f, action):
    pk = f.state['work_id']
    panel = f.read(proposal_discount.detail, pk)
    if not panel['figures_visible']:
        raise PermissionDenied
    if not panel['proposal_id']:
        raise Unavailable('This work needs a calculated proposal before its client price can be checked.')
    f.facts.append(('Proposal', f"#{panel['proposal_number']}"))
    before = panel['discount']
    body = versions(panel)
    if action == 'record_discount':
        if not panel['can_record']:
            raise Unavailable(panel['record_reason'] or 'There is no current proposal open to a discount.')
        kind = f.choose('kind', 'Discount type', [('percent', 'Percent', 'percentage'), ('amount', 'Amount', 'fixed')])
        number = f.field('amount', 'Agreed discount', 'What discount did the client agree? Give the number only.', parse=amount)
        source = proposal_discount.current_proposal(work.bound_work(f.actor, pk))
        if not source or source.pk != panel['proposal_id']:
            raise Unavailable('The proposal changed. Please open the latest price breakdown.')
        try:
            proposed = discounts.figures(source, kind, number)
        except ValidationError as exc:
            raise Unavailable(exc.messages[0]) from exc
        prices(f, proposed)
        body.update(action='record', proposal_id=source.pk, value=number, kind=kind,
                    predecessor_id=before['id'] if before else None, operation_key=f.state['request_key'],
                    reason=f.field('reason', 'Reason', 'Why was this discount agreed?', max_len=4000),
                    upload_ids=attached(f, 'Attach the client’s request for the discount.'))
        phrase = 'Confirm discount'
        effect = 'I’ll record this client discount. Earlier approvals may need to be given again for the changed price.'
    else:
        prices(f, before['figures'] if before else panel['standard'])
        if panel['hold']:
            f.facts.append(('Hold', panel['hold']))
        if action == 'discount':
            suggestions = ['Record client discount'] if panel['can_record'] else []
            if panel['below_floor']['can_approve']:
                suggestions.append('Approve below floor discount')
            return show(f, '\n'.join(f'{k} · {v}' for k, v in f.facts), status='Proposal price', suggestions=suggestions)
        if not before or not panel['below_floor']['can_approve']:
            raise Unavailable('I don’t see a below-floor decision open to you on this proposal.')
        body.update(action='approve_below_floor', discount_id=before['id'],
                    note=f.field('note', 'Decision', 'What justifies this below-floor approval?'))
        phrase = 'Confirm below floor approval'
        effect = 'I’ll record your approval of this exact below-floor discount. Other proposal approvals remain separate.'
    f.confirm(phrase, [body, digest(panel)], effect)
    invoke(f.actor, proposal_discount.decide, pk, body=body)
    return recorded(f, 'I recorded your decision on this discount.', suggestions=['Show price breakdown'])


def price_action(f, action):
    return rates(f, action) if action == 'rates' or action.endswith('_rate') else discount(f, action)
