"""The ledger line's three later stations (FL2 Trial balance, Business units and Review unit totals boards, design engineer, 14 Dec 2026).

One read (GET /work/{id}/ledger-stations) and one write (POST /work/{id}/ledger-stations). The reference check (stations 1 and 2) is
the native ledger and keeps its own panel. These three sit on records a person makes (apps/finance/ledger_stations): a supplied trial
balance CSV or Excel file that Chidi reads and adds up, the person's decision on a difference, the acceptance of the extract, the month's transactions
placed in business units, and the BU reviewer's decision on the unit totals. Every figure is the file's or the policy's own: whatever
PSL has not set (the accounting basis, who may accept a difference, the unit list, the shared-cost shares, whether totals may be approved
with transactions left without a unit) is returned as `null` and drawn as "PSL to confirm". Unknown is never 0. Nothing is posted.
"""
import hashlib
from datetime import datetime
from decimal import Decimal

from apps.finance import ledger as domain, ledger_stations as stations
from apps.identity.factory_access import finance_lead_membership
from apps.workflows import factory_ledger as native

from .commands import require_line
from .delivery import RESPONSE, recorded
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, Problem, array, choice, endpoint, nullable, obj
from .reviews import VERSIONS

NOTE = {'type': 'string', 'maxLength': 2000}
AMOUNT = nullable({'type': 'string'})
COUNT = {'type': 'integer', 'minimum': 0}
CSV = {'type': 'string', 'minLength': 1, 'maxLength': stations.MAX_CHARS}
XLSX = {'type': 'string', 'minLength': 1, 'maxLength': stations.MAX_XLSX_CHARS, 'contentEncoding': 'base64'}
FILENAME = {**TEXT, 'maxLength': 200}
SIDE = obj({'file': AMOUNT, 'chidi': AMOUNT, 'difference': AMOUNT})
WHEN = obj({'by': TEXT, 'at': DATETIME})
TRIAL = obj({
    'file': obj({'name': TEXT, 'format': choice('csv', 'xlsx', 'quickbooks'), 'rows': COUNT, 'fingerprint': TEXT, 'by': TEXT, 'at': DATETIME}),
    'source': choice('quickbooks', 'upload'), 'company': TEXT, 'period': TEXT, 'basis': nullable(TEXT), 'accepted_rows': COUNT,
    'left_out': array(obj({'row': COUNT, 'why': TEXT}), limit=1000),
    'totals': obj({'debit': SIDE, 'credit': SIDE}),
    'suspects': array(obj({'rows': array(COUNT, limit=2), 'account': TEXT, 'name': {'type': 'string'}, 'debit': AMOUNT, 'credit': AMOUNT}), limit=100),
    'decision': nullable(obj({'kind': choice('keep_both', 'leave_out', 'new_export'), 'row': nullable(COUNT), 'by': TEXT, 'at': DATETIME})),
    'accepted': nullable(WHEN), 'held': nullable(TEXT),
})
UNITS = obj({
    'file': obj({'name': TEXT, 'format': choice('csv', 'xlsx', 'account_maps'), 'by': TEXT, 'at': DATETIME}),
    'source': choice('account_maps', 'upload'), 'company_level': nullable(COUNT),
    'unit_list': nullable(array(TEXT, limit=100)), 'shares': nullable(TEXT), 'transactions': COUNT,
    'counts': obj({'direct': COUNT, 'shared': COUNT, 'none': COUNT, 'two': COUNT}),
    'groups': array(obj({'supplier': TEXT, 'rows': array(COUNT, limit=1000), 'amount': AMOUNT, 'suggested': TEXT, 'others': COUNT}), limit=500),
    'no_unit': array(obj({'row': COUNT, 'supplier': TEXT, 'amount': AMOUNT, 'why': TEXT}), limit=1000),
    'placed_rows': array(obj({'supplier': TEXT, 'unit': TEXT, 'amount': AMOUNT}), limit=1000),
    'placed': {'type': 'object', 'additionalProperties': {'type': 'string'}},
    'shared': AMOUNT, 'in_units': AMOUNT, 'gap': AMOUNT, 'ledger': AMOUNT,
    'sent': nullable(obj({'by': TEXT, 'at': DATETIME, 'changes': array(obj({'supplier': TEXT, 'was': TEXT, 'now': TEXT}), limit=500),
                          'choices': {'type': 'object', 'additionalProperties': {'type': 'string'}},
                          'row_units': {'type': 'object', 'additionalProperties': {'type': 'string'}}})),
    'returned': nullable(obj({'by': TEXT, 'at': DATETIME, 'note': TEXT})),
    'review': nullable(obj({'by': TEXT, 'at': DATETIME, 'verdict': choice('approve', 'return'), 'note': nullable(TEXT)})),
    'review_held': nullable(TEXT),
})
READ = obj({
    'work_id': ID, 'expected_revision': REVISION, 'case_revision': REVISION,
    'viewer': obj({'name': TEXT, 'can_prepare': BOOLEAN, 'can_review_units': BOOLEAN, 'finance_lead': BOOLEAN}),
    'ready': BOOLEAN, 'trial': nullable(TRIAL), 'units': nullable(UNITS),
})


def _amount(value):
    return None if value is None else str(value)


def _read_at(value):
    return datetime.fromisoformat(value)


def _offered(reading, text):
    """The trial balance Chidi read from QuickBooks, shown before anyone accepts it (accepting records it as the file)."""
    read, _, mine, totals, diff = stations.figures(text, None)
    return {'file': {'name': stations.quickbooks_name(reading), 'format': stations.QUICKBOOKS, 'rows': len(read['accepted']),
                     'fingerprint': hashlib.sha256(text.encode()).hexdigest(), 'by': 'Chidi', 'at': _read_at(reading['checked_at'])},
            'source': 'quickbooks', 'company': reading['company'], 'period': reading['period'], 'basis': 'Accrual',
            'accepted_rows': len(read['accepted']), 'left_out': [row for row in read['left_out'] if row['why'] != stations.TOTAL_LINE],
            'totals': {side: {'file': totals[side], 'chidi': mine[side], 'difference': diff[side]} for side in ('debit', 'credit')},
            'suspects': [], 'decision': None, 'accepted': None, 'held': stations.accept_held(True, None, diff, totals, mine)}


def _trial(work):
    file, decision, accept = stations.current_trial(work)
    if file is None:
        offered = stations.offered_trial(work)
        return None if offered is None else _offered(*offered)
    read, skip, mine, totals, diff = stations.trial_figures(file, decision)
    p = file.payload
    # 20 Dec 2026: a trial balance from Chidi's QuickBooks read says so: read by Chidi at the read's time, on QuickBooks' accrual basis.
    quickbooks = p.get('format') == stations.QUICKBOOKS
    left_out = [row for row in read['left_out'] if not quickbooks or row['why'] != stations.TOTAL_LINE]
    return {'file': {'name': p['filename'], 'format': p.get('format', 'csv'), 'rows': p['rows'], 'fingerprint': p['sha256'],
                     'by': 'Chidi' if quickbooks else stations.name(file.actor), 'at': _read_at(p['read_at']) if quickbooks else file.created_at},
            'source': 'quickbooks' if quickbooks else 'upload',
            'company': p['company'], 'period': p['period'], 'basis': 'Accrual' if quickbooks else None, 'accepted_rows': len(read['accepted']) - len(skip),
            'left_out': left_out + [{'row': r, 'why': 'Left out by your decision'} for r in sorted(skip)],
            'totals': {side: {'file': totals[side], 'chidi': mine[side], 'difference': diff[side]} for side in ('debit', 'credit')},
            'suspects': [{**s} for s in read['suspects']],
            'decision': None if decision is None else {'kind': decision.payload['kind'], 'row': decision.payload['row'], 'by': stations.name(decision.actor), 'at': decision.created_at},
            'accepted': None if accept is None else {'by': stations.name(accept.actor), 'at': accept.created_at},
            'held': None if accept is not None else stations.accept_held(file, decision, diff, totals, mine)}


def _no_unit(rows, maps):
    """An unmapped cost says so; a supplier row keeps Chidi's own reason."""
    default = 'No unit and nothing to suggest one from'
    return [{**row, 'why': stations.NOT_MAPPED} if maps and row['why'] == default else row for row in rows]


def _offered_units(work, text, company):
    """The month's costs as the account maps place them, shown before anyone sends them (sending records them as the transactions)."""
    figures = stations.units_figures(work, text=text)
    trial, _, accept = stations.current_trial(work)
    return {'file': {'name': f'Account maps · {trial.payload["period"]}', 'format': stations.MAPS, 'by': 'Chidi', 'at': accept.created_at},
            'source': 'account_maps', 'company_level': company, 'unit_list': figures['units'], 'shares': None,
            'transactions': figures['transactions'], 'counts': figures['counts'], 'groups': figures['groups'], 'no_unit': _no_unit(figures['no_unit'], True),
            'placed_rows': figures['placed_rows'], 'placed': figures['placed'], 'shared': figures['shared'], 'in_units': figures['in_units'], 'gap': figures['gap'], 'ledger': figures['ledger'],
            'sent': None, 'returned': None, 'review': None, 'review_held': None}


def _units(work):
    file, proposal, review = stations.units_state(work)
    trial, _, accept = stations.current_trial(work)
    if accept is None:
        return None
    if file is None:
        offered = stations.offered_units(work)
        return None if offered is None else _offered_units(work, *offered)
    returned = review if review and review.payload['verdict'] == 'return' else None
    sent = proposal.payload if proposal and not returned else None
    figures = stations.units_figures(work, sent and sent['choices'], sent and sent['row_units'])
    maps = file.payload.get('format') == stations.MAPS
    return {'file': {'name': file.payload['filename'], 'format': file.payload.get('format', 'csv'), 'by': 'Chidi' if maps else stations.name(file.actor), 'at': file.created_at},
            'source': 'account_maps' if maps else 'upload', 'company_level': file.payload.get('company_level') if maps else None,
            'unit_list': figures['units'], 'shares': None, 'transactions': figures['transactions'], 'counts': figures['counts'],
            'groups': figures['groups'], 'no_unit': _no_unit(figures['no_unit'], maps), 'placed_rows': figures['placed_rows'], 'placed': figures['placed'], 'shared': figures['shared'],
            'in_units': figures['in_units'], 'gap': figures['gap'], 'ledger': figures['ledger'],
            'sent': None if sent is None else {'by': stations.name(proposal.actor), 'at': proposal.created_at, 'changes': sent['changes'],
                                                               'choices': sent['choices'], 'row_units': sent['row_units']},
            'returned': None if not returned else {'by': stations.name(returned.actor), 'at': returned.created_at, 'note': returned.payload['note']},
            'review': None if not review or returned else {'by': stations.name(review.actor), 'at': review.created_at, 'verdict': review.payload['verdict'], 'note': review.payload['note']},
            'review_held': None if sent is None else stations.review_held(sent)}


@endpoint(response=READ, summary='Read the ledger line’s trial balance and business unit stations for this reader')
def read(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, native.DEFINITION)
    domain.readable(actor, work.case)
    return {'work_id': work.pk, 'expected_revision': work.revision, 'case_revision': work.case.revision,
            'viewer': {'name': stations.name(actor), 'can_prepare': stations.prepares(actor, work.case),
                       'can_review_units': stations.reviews_units(actor, work.case),
                       # 19 Dec 2026: the current Finance Lead may review unit totals she sent herself.
                       'finance_lead': finance_lead_membership(actor, work.case) is not None},
            'ready': stations.ready_for_stations(work, actor), 'trial': _trial(work), 'units': _units(work)}


ACTIONS = {
    'add_trial_balance': {'filename': FILENAME, 'csv': CSV, 'xlsx': XLSX, 'company': {**TEXT, 'maxLength': 100}, 'period': {'type': 'string', 'pattern': r'^\d{4}-(0[1-9]|1[0-2])$'}},
    'decide': {'kind': choice('keep_both', 'leave_out', 'new_export'), 'row': nullable(COUNT)},
    'accept': {},
    'add_transactions': {'filename': FILENAME, 'csv': CSV, 'xlsx': XLSX},
    'send_units': {'choices': {'type': 'object', 'additionalProperties': {**TEXT, 'maxLength': 100}},
                   'row_units': {'type': 'object', 'additionalProperties': {**TEXT, 'maxLength': 100}}},
    'review_units': {'verdict': choice('approve', 'return'), 'note': NOTE},
}


FILE_ACTIONS = ('add_trial_balance', 'add_transactions')


@endpoint(method='POST', request={'oneOf': [obj({'action': {'const': action}, **VERSIONS, **fields}, optional=('csv', 'xlsx') if action in FILE_ACTIONS else ())
                                            for action, fields in ACTIONS.items()]},
          response=RESPONSE, status=201,
          summary='Add the trial balance, decide a difference, accept it, add the transactions, send or review the unit totals')
def act(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, native.DEFINITION)
    if work.revision != body['expected_revision']:
        raise Problem(409, 'stale_version', 'The work changed. Refresh the page and try again.')
    action, case_revision = body['action'], body['case_revision']
    if action == 'add_trial_balance':
        row = stations.add_trial_balance(actor, work, case_revision, body['filename'], body.get('csv'), body['company'], body['period'], body.get('xlsx'))
    elif action == 'decide':
        row = stations.decide_difference(actor, work, case_revision, body['kind'], body['row'])
    elif action == 'accept':
        row = stations.accept_trial_balance(actor, work, case_revision)
    elif action == 'add_transactions':
        row = stations.add_transactions(actor, work, case_revision, body['filename'], body.get('csv'), body.get('xlsx'))
    elif action == 'send_units':
        row = stations.send_units(actor, work, case_revision, body['choices'], body['row_units'])
    else:
        row = stations.review_units(actor, work, case_revision, body['verdict'], body['note'])
    return recorded(work, row)
