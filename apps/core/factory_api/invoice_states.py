"""The one plain invoice state in the API (13 Dec 2026, design engineer), derived by apps.finance.invoice_state."""
from apps.finance.invoice_state import LABELS
from apps.finance.rules import amount_text

from .http import ID, TEXT, array, choice, nullable, obj


DATES = {'type': 'string', 'format': 'date'}
AMOUNT = nullable({'type': 'string'})
STATE = obj({'code': choice(*LABELS), 'label': TEXT, 'detail': {'type': 'string'}, 'due_date': nullable(DATES),
             'days_overdue': nullable({'type': 'integer', 'minimum': 0}), 'paid': AMOUNT, 'owed': AMOUNT})
STAGE = obj({'position': ID, 'name': TEXT, 'percent': TEXT, 'on_signing': {'type': 'boolean'}, 'milestone': nullable(TEXT),
             'amount': AMOUNT, 'currency': TEXT, 'invoice_reference': nullable(TEXT), 'state': STATE,
             'sent_on': nullable(DATES), 'paid_on': nullable(DATES)}, optional=('sent_on', 'paid_on'))
STAGES = array(STAGE, limit=12)
# The signed record behind the stages: its facts and totals (amounts null without Finance read, never 0).
RECORD = obj({'reference': TEXT, 'version': ID, 'signed_on': DATES, 'recorded_by': nullable(TEXT),
              'contact': nullable(obj({'name': TEXT, 'role': nullable(TEXT)})), 'approvers': array(TEXT, limit=8),
              'plan_version': nullable(ID), 'currency': TEXT, 'basis': TEXT, 'contract': AMOUNT, 'invoiced': AMOUNT,
              'paid': AMOUNT, 'left_to_invoice': AMOUNT})


def text(value):
    return str(value) if value is not None else None


def payload(value):
    return {**value, 'paid': amount_text(value['paid']), 'owed': amount_text(value['owed'])}


def stages(rows):
    return [{**row, 'amount': text(row['amount']), 'state': payload(row['state'])} for row in rows]


def record(value):
    return {**value, **{key: text(value[key]) for key in ('contract', 'invoiced', 'paid', 'left_to_invoice')}} if value else None
