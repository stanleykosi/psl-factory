"""The management accounts line's stations: what the person has recorded and what the factory computed for them (read), and the seven
person commands (send for review, save adjustments, notes, balance sheet, budget, income breakdown, and publish)."""

from apps.core.read_budget import limit_queries
from apps.core.read_observation import read_observation
from apps.finance import accounts_stations as stations
from apps.workflows import factory_accounting as native, factory_accounting_views as native_views

from .commands import require_line
from .http import ID, REVISION, TEXT, array, choice, endpoint, nullable, obj
from .work import WORK_RESULT, result

MONEY = nullable({'type': 'string', 'maxLength': 64})
NOTE = {'type': 'string', 'maxLength': 2000}
LABEL = {'type': 'string', 'maxLength': 160}
VERSION = {'expected_version': {'type': 'integer', 'minimum': 0, 'maximum': 2**31 - 1}}
TOKENS = {'expected_revision': REVISION, **VERSION}
LINES = array(obj({'label': LABEL, 'amount': MONEY}), limit=100)
RECORD = nullable({'type': 'object'})
READ = obj({'worked': {'type': 'boolean'}, 'records': {'type': 'object'}, 'can': {'type': 'object'}, 'held': {'type': 'object'},
            'accounting_basis': nullable(TEXT), 'period': nullable(TEXT), 'mapped_rows': nullable(ID), 'report_lines': array(TEXT, limit=500),
            'unmatched': array({'type': 'object'}, limit=500), 'notes': array({'type': 'object'}, limit=500),
            'adjustments': array({'type': 'object'}, limit=100), 'available_adjustments': array(ID, limit=500),
            'balance': RECORD, 'budget': RECORD, 'breakdown': RECORD, 'publish_ready': {'type': 'boolean'},
            'publish_why_not': nullable(TEXT), 'work_revision': REVISION})
ADJUSTMENT = obj({'reference': {'type': 'string', 'maxLength': 100}, 'kind': choice('additive', 'reclassification'), 'why': NOTE,
                  'lines': array(obj({'account': {'type': 'string', 'maxLength': 100}, 'amount': {'type': 'string', 'maxLength': 64}}), limit=100)})
MOVE = obj({'label': LABEL, 'change': MONEY, 'reason': NOTE}, optional=('reason',))
ROW = obj({'client': nullable(LABEL), 'amount': MONEY})
INCOME_MOVE = obj({'to': LABEL, 'amount': {'type': 'string', 'maxLength': 64}, 'kind': {'type': 'string', 'maxLength': 20}, 'why': NOTE})


def action(name, optional=(), **fields):
    return obj({'action': {'const': name}, **TOKENS, **fields}, optional=optional)


@endpoint(response=READ, summary='Read what the people at the management accounts stations have recorded, with the notes and totals worked out from the mapping')
@read_observation
def detail(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, native.DEFINITION)
    with limit_queries(1400):
        observed = native_views.station_review(actor, work)
        return {**stations.read(actor, work, observed), 'work_revision': work.revision}


@endpoint(method='POST', status=201, response=WORK_RESULT, request={'oneOf': [
    action('send_for_review', choices=array(obj({'account': {'type': 'string', 'maxLength': 200}, 'report_line': nullable(TEXT)}), limit=500)),
    action('save_adjustments', adjustment_ids=array(ID, limit=100), new=array(ADJUSTMENT, limit=20), movements=array(MOVE, limit=50), optional=('new', 'movements')),
    action('save_notes', remark=NOTE, optional=('remark',)),
    action('save_balance', assets=LINES, liabilities=LINES, equity=LINES, optional=('assets', 'liabilities', 'equity')),
    action('save_budget', reference={'type': 'string', 'maxLength': 100}, completeness=choice('complete', 'partial', 'unknown'),
           file_text={'type': 'string', 'minLength': 1, 'maxLength': 100000}, approval=NOTE),
    action('save_breakdown', rows=array(ROW, limit=500), moves=array(INCOME_MOVE, limit=50), trial_balance_income=MONEY, optional=('moves', 'trial_balance_income')),
    action('publish'),
]}, summary='Record a management accounts station: send the lined-up accounts for review, save a station, or publish the accounts')
def command(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, native.DEFINITION)
    name, version = body['action'], body['expected_version']
    if name == 'send_for_review':
        stations.send_for_review(actor, work.pk, version, body['expected_revision'], body['choices'])
    elif name == 'publish':
        stations.publish(actor, work.pk, version, body['expected_revision'], native_views.presentation(actor, work)['accounting'])
    else:
        stations.save(actor, work.pk, name.removeprefix('save_'), version, body)
    work.refresh_from_db(fields=['status', 'revision', 'lease_until'])
    return result(work)
