"""The one plain invoice state in the API (13 Dec 2026, design engineer), derived by apps.finance.invoice_state."""
from apps.finance.invoice_state import LABELS

from .http import ID, TEXT, array, choice, nullable, obj


DATES = {'type': 'string', 'format': 'date'}
AMOUNT = nullable({'type': 'string'})
STATE = obj({'code': choice(*LABELS), 'label': TEXT, 'detail': {'type': 'string'}, 'due_date': nullable(DATES),
             'days_overdue': nullable({'type': 'integer', 'minimum': 0}), 'paid': AMOUNT, 'owed': AMOUNT})
STAGE = obj({'position': ID, 'name': TEXT, 'percent': TEXT, 'on_signing': {'type': 'boolean'}, 'milestone': nullable(TEXT),
             'amount': AMOUNT, 'currency': TEXT, 'invoice_reference': nullable(TEXT), 'state': STATE})
STAGES = array(STAGE, limit=12)


def text(value):
    return str(value) if value is not None else None


def payload(value):
    return {**value, 'paid': text(value['paid']), 'owed': text(value['owed'])}


def stages(rows):
    return [{**row, 'amount': text(row['amount']), 'state': payload(row['state'])} for row in rows]
