"""Bank statement, verification and allocation remain three independent human actions."""
import re
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from apps.core.factory_api import bank_payments as bank
from apps.core.presentation import workspace_name
from apps.core.read_budget import ReadBudget, limit_queries
from apps.finance import payments_overview
from apps.identity.factory_access import readable_cases

from .chat_line_tools import (
    BACK, NEXT, Unavailable, cache_read, cases, file_for, invoke, normal, ordinal, parse_when,
)
from .chat_types import Reply, link, metric


BASES = [('gross_including_tax', 'Gross including tax', 'gross', 'including tax'),
         ('net_excluding_tax', 'Net excluding tax', 'net', 'excluding tax'), ('unknown', 'Unknown')]
TITLES = {'report': 'Record a bank payment', 'verify': 'Verify a payment', 'allocate': 'Apply verified cash',
          'amount': 'Supply the missing amount', 'status': 'Check a payment'}


def command(q):
    if not re.search(r'\b(?:payment|cash receipt|bank receipt|verified cash|receipt amount|bank transfer)\b', q):
        return ''
    if re.search(r'\b(?:reminder|exception|plan|schedule|report for|forecast|due date)\b', q):
        return ''
    for action, phrase in (('amount', 'supply|add missing|confirm missing'),
                           ('allocate', 'allocate|apply|match'), ('verify', 'verify|validate'),
                           ('report', 'record|log|report|capture|register|received'),
                           ('status', 'check|show|status|find|track|review')):
        if re.search(r'\b(?:' + phrase + r')\b', q):
            return action
    return ''


def plan(f, previous):
    action = command(normal(f.text)) or 'status'
    f.state.update(action=action, request_key=f.key)
    if previous.get('flow') == 'payment_receipt' and action != 'report' and not f.raw.get('project'):
        for name in ('case_id', 'issue_id', 'receipt_id'):
            if previous.get(name):
                f.state[name] = previous[name]
    f.state['search'] = f.raw.pop('project', '')[:120]


def selectable(conversation, term='', keys=None):
    actor = conversation.actor
    projects = cases(conversation).filter(pk__in=readable_cases(actor).values('pk'))
    found = payments_overview.invoice_rows(projects, term, None).filter(invoiceissue__isnull=False)
    if keys:
        found = found.filter(invoiceissue__pk__in=keys)
    result, seen = [], {}
    budget = ReadBudget()
    with limit_queries(600):
        for invoice in found[:payments_overview.SCAN_LIMIT]:
            if invoice.case_id not in seen:
                try:
                    seen[invoice.case_id] = payments_overview.case_scope(actor, invoice.case, budget)
                except (PermissionDenied, ValidationError, Http404):
                    seen[invoice.case_id] = None
            fields = seen[invoice.case_id]
            if fields and (fields['record_payment'] or fields['review_payment']):
                result.append(invoice)
    return result


def current(conversation, state):
    if conversation.persona != 'chidi':
        return False
    selected = state.get('issue_id')
    if selected:
        case_id = state['case_id']
        if not cases(conversation).filter(pk=case_id).exists():
            return False
        case, issue = cache_read(conversation, ('issue', case_id, selected),
                                 lambda: bank.scope(conversation.actor, case_id, selected))
        if state.get('receipt_id'):
            data = cache_read(conversation, ('receipt', selected, state['receipt_id']),
                              lambda: invoke(conversation.actor, bank.detail, case_id, selected, state['receipt_id']))
            if data['id'] != state['receipt_id']:
                return False
        return case
    ids = state.get('option_invoices', [])
    return not ids or cache_read(conversation, ('invoices', tuple(ids)),
                                 lambda: len(selectable(conversation, keys=ids)) == len(ids))


def amount(text):
    value = text.strip()
    if not re.fullmatch(r'(?:\d{1,32}|\d{1,3}(?:,\d{3}){1,10})(?:\.\d{1,8})?', value):
        raise ValueError
    parsed = Decimal(value.replace(',', ''))
    if parsed <= 0 or len(parsed.as_tuple().digits) > 32:
        raise ValueError
    return format(parsed, 'f')


def invoice(f):
    if not f.state.get('issue_id'):
        term = f.state.get('search', '')
        if f.waiting == 'invoice' and normal(f.text) not in NEXT | BACK | {'check again'} and ordinal(f.text) is None:
            term = f.text.strip()[:120]
        matches = selectable(f.conversation, term)
        if not matches and term:
            matches = selectable(f.conversation)
        if not matches:
            f.ask('invoice', 'I couldn’t find an issued invoice you can manage. Give me its reference or customer name, '
                  'or check whether Finance has confirmed issue.', suggestions=['Check again', 'Cancel'])
        rows = []
        for inv in matches:
            reference = inv.reference
            customer = inv.preparation.coverage.customer
            rows.append((inv.invoiceissue.pk, f'{reference} · {customer} · {workspace_name(inv.case)}',
                         reference, customer, inv.case.title))
        if term and f.waiting != 'invoice':
            f.raw['invoice'] = term
        elif f.waiting != 'invoice':
            query = ' ' + normal(f.text) + ' '
            named = [r for r in rows if any(x and len(normal(x)) >= 3 and ' '+normal(x)+' ' in query for x in r[2:])]
            if len(named) == 1:
                f.raw['invoice'] = named[0][1]
        f.state['option_invoices'] = [r[0] for r in rows]
        key = f.choose('invoice', 'Invoice', rows, auto=False,
                       prompt='Which issued invoice? Give its reference, customer name or a number below.')
        f.facts.pop()
        selected = next(inv for inv in matches if inv.invoiceissue.pk == key)
        f.state.update(case_id=str(selected.case_id), issue_id=key)
        f.state.pop('option_invoices', None)
    cid, key = f.state['case_id'], f.state['issue_id']
    f.case = cases(f.conversation).filter(pk=cid).first()
    if not f.case:
        raise PermissionDenied
    options = f.read(bank.options, cid, key)
    f.title += ' · ' + options['reference']
    f.links = [link('Project billing', f'/projects/{cid}/money')]
    remaining = options['remaining_due']
    f.facts.extend([('Invoice', f"{options['reference']} · {options['customer']} · {workspace_name(f.case)}"),
                    ('Invoice amount', f"{options['currency']} {options['issue_amount']}"),
                    ('Balance', f"{options['currency']} {remaining}" if remaining is not None else 'Awaiting reconciliation')])
    return options


def receipt(f, options):
    pk = f.state.get('receipt_id')
    if not pk:
        rows = []
        for record in options['recent']:
            item = record['facts']
            text = f"{item['transaction_ref']} · {item['currency']} {item['amount'] or 'unknown amount'} · {item['received_at'][:10]}"
            rows.append((record['id'], text, item['transaction_ref']))
        pk = f.choose('receipt', 'Payment', rows, auto=False,
                      prompt='Which of this customer’s recent payments? Choose a number or bank transaction reference.',
                      empty='I couldn’t find a recent bank receipt you can open for this customer. Check who recorded it and which invoice it belongs to.')
        f.facts.pop()
        f.state['receipt_id'] = pk
    cid = f.state['case_id']
    data = f.read(bank.detail, cid, options['issue_id'], pk)
    reported = data['reported']
    for key, title in [('report_url', 'Reported statement'), ('verification_url', 'Verification statement')]:
        if data[key]:
            f.links.append(link(title, data[key], True))
    f.facts.extend([('Payment', f"{reported['currency']} {reported['amount'] or 'unknown amount'} · {reported['amount_basis'].replace('_', ' ')}"),
                    ('Bank reference', f"{reported['source']} · {reported['transaction_ref']}"),
                    ('Received', reported['received_at'])])
    if data['remaining_cash'] is not None:
        f.facts.append(('Available cash', f"{reported['currency']} {data['remaining_cash']}"))
    return data


def proof(f):
    uploaded = f.uploaded('proof', 'Statement', ('.pdf',), 'Attach the original private PDF bank statement for this payment.')
    locator = f.field('locator', 'Statement reference', 'Which statement reference identifies this entry?', max_len=100)
    return uploaded, locator


def _capture(f, operation, *ids, body, files):
    # The bank service owns a durable transaction for staged statement objects.
    from .chat_operations import EXTERNAL_RESERVATION, begin_effect
    begin_effect(EXTERNAL_RESERVATION, ids[0])
    return invoke(f.actor, operation, *ids, body=body, files=files)


def report(f, options):
    if not options['can_report']:
        raise Unavailable(options['reporting_hold'] or 'Ask an authorised Finance recorder to record the receipt.')
    currency = options['currency']
    value = f.field('amount', f'Amount received ({currency})',
                    f'What exact amount reached the bank for {options["reference"]} in {currency}? Enter the number only.', parse=amount)
    basis = f.choose('amount_basis', 'Tax basis', BASES, prompt='Does the payment include tax? Use “Unknown” if the statement doesn’t say.')
    received = f.field('received_at', 'Received (WAT)', 'When did the bank receive it? For example, “today at 09:15”.', parse=parse_when)
    if options['bank_source']:
        f.raw.setdefault('source', options['bank_source'])
    source = f.field('source', 'Bank source', 'What is the bank source reference?', max_len=100)
    ref = f.field('transaction_ref', 'Transaction reference', 'What is the bank transaction reference?', max_len=100)
    uploaded, locator = proof(f)
    if options['reporting_hold']:
        f.facts.append(('Before verification', options['reporting_hold']))
    body = dict(revision=options['revision'], customer=options['customer'], amount=value, currency=currency,
                amount_basis=basis, received_at=received, source=source, transaction_ref=ref, locator=locator)
    f.confirm('Confirm receipt', body, 'I’ll record the bank report. Verification and invoice allocation are separate.', durable=True)
    return _capture(f, bank.report, f.state['case_id'], options['issue_id'], body=body, files={'file': file_for(uploaded)})


def update(f, data, action):
    ids = (f.state['case_id'], f.state['issue_id'], data['id'])
    body = {'revision': data['revision']}
    if data['reversed']:
        raise Unavailable('This payment was reversed. Finance needs to check the reversal before matching any cash.')
    if action == 'allocate':
        if not data['allocation_roles']:
            raise Unavailable(data['allocation_hold'] or 'Verification must be complete before the payment can be applied.')
        body['role'] = f.choose('role', 'Allocation role', [(role, role) for role in data['allocation_roles']])
        body['amount'] = f.field('amount', 'Apply', 'What amount of this verified payment should I apply? Enter the number only.', parse=amount)
        body['reason'] = f.field('reason', 'Reason', 'What connects this payment to this invoice?')
        body['key'] = f.state['request_key']
        f.confirm('Confirm allocation', body, 'I’ll apply only this amount of verified cash to the selected invoice.')
        return invoke(f.actor, bank.allocate, *ids, body=body)
    if action == 'amount':
        if not data['can_supply_amount']:
            raise Unavailable('Only the original recorder can add an unknown amount before verification.')
        body['amount'] = f.field('amount', 'Confirmed amount', 'How much did the bank confirm? Enter the number only.', parse=amount)
        body['reason'] = f.field('reason', 'Reason', 'How did the missing amount become known?')
        uploaded, body['locator'] = proof(f)
        f.confirm('Confirm amount', body, 'I’ll add this amount and its supporting statement to the original receipt.', durable=True)
        return _capture(f, bank.supply_amount, *ids, body=body, files={'file': file_for(uploaded)})
    if action != 'verify' or not data['verification_roles']:
        raise Unavailable(data['verification_hold'] or 'There’s no verification available to you on this receipt.')
    body['role'] = f.choose('role', 'Verification role', [(role, role) for role in data['verification_roles']])
    if data['amount_update_id']:
        body['reported_amount_id'] = data['amount_update_id']
    body['confirmed'] = 'on'
    uploaded = None
    if data['independent_file_required']:
        uploaded, body['locator'] = proof(f)
    f.confirm('Confirm verification', body,
              'Confirm only if you personally checked the exact facts against the bank statement. '
              'I’ll record that verification under your name. Allocation stays separate.', durable=True)
    return _capture(f, bank.verify, *ids, body=body, files={'file': file_for(uploaded)} if uploaded else None)


def result_state(f, receipt_id):
    return dict(flow='payment_receipt', case_id=f.state['case_id'], issue_id=f.state['issue_id'], receipt_id=receipt_id)


def apply(f):
    action = f.state['action']
    if f.conversation.persona != 'chidi' or action not in TITLES:
        raise PermissionDenied
    f.title = TITLES[action]
    options = invoice(f)
    if action == 'report':
        result = report(f, options)
    else:
        data = receipt(f, options)
        if action == 'status':
            state = 'Reversed' if data['reversed'] else 'Verified' if data['verified_lot_id'] else 'Reported'
            hold = data['allocation_hold'] if data['verified_lot_id'] else data['verification_hold']
            suggestions = []
            if data['can_supply_amount']:
                suggestions.append('Supply receipt amount')
            if data['verification_roles']:
                suggestions.append('Verify this payment')
            if data['allocation_roles'] and not data['reversed']:
                suggestions.append('Apply this payment')
            return Reply('\n'.join([f'{label} · {value}' for label, value in f.facts] + ([hold] if hold else [])),
                         state=result_state(f, data['id']) | {'reads': f.state['reads']}, title=f.title, status=state,
                         links=f.links, suggestions=suggestions)
        result = update(f, data, action)
    answer = {'report': 'I recorded the bank receipt. It still needs verification before any allocation.',
              'amount': 'The bank amount and its new statement are on record. Verification is still separate.',
              'verify': 'Your verification is recorded. No money has been applied by this step.',
              'allocate': 'The allocation is recorded. Check the payment for the remaining invoice balance.'}[action]
    return Reply(answer, state=result_state(f, result['receipt_id']), title=f.title, status='Recorded',
                 links=f.links[:1], suggestions=['Check this payment'])
