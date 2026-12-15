"""Read the invoice card on an already bound work item.

A chat status needs no routing simulation, project-wide billing roll-up, team
alerts, payment sources or event timeline. Read history only when requested.
Keep native decision and reconciliation controls separate.
"""
from apps.core.factory_api import invoice_stations as panels
from apps.core.factory_api.invoice_dispatch import printable
from apps.core.read_observation import read_observation
from apps.finance import invoice_sends, invoice_state, invoice_stations as stations, signed_billing
from apps.workflows import factory

from . import chat_line_invoice_state as view
from .chat_line_tools import cache_read


@read_observation
def current_target(conversation, row):
    """History needs the latest authorised pair, never a cached approval or invoice amount."""
    def load():
        return view.identity(*view.records(conversation, row))
    return cache_read(conversation, ('invoice-target', row.pk), load)


@read_observation
def summary(conversation, row, *, polling, history=False):
    # Uncertain original effects need the full work presentation to decide
    # whether this reader can reconcile or submit a delivery observation.
    if any(factory.uncertain_job(job) for job in factory.invoice_jobs(row)):
        return None
    actor, case = conversation.actor, row.case
    invoice, issue = view.records(conversation, row)
    if not invoice:
        return None
    if not issue and (history or invoice.pk == row.invoice_id):
        # The exact review task, routing, holds and release checks are live.
        return view.card(conversation, row, view.read(conversation, row), polling=polling, history=history)

    value, stage = signed_billing.stage_invoice(invoice)
    info = printable(actor, invoice, issue)
    panel = {
        'invoice': panels._invoice(row, invoice, issue, value, stage, True, printable=info,
                                   billing=invoice_sends.review_details(invoice)),
        'prepare': {'approved': panels._approved(invoice), 'replacement': invoice.pk != row.invoice_id},
    }
    if issue:
        state = invoice_state.of_invoice(invoice)
        panel['send'] = panels._send(actor, case, issue, invoice, info)
        panel['paid'] = {
            'state': panels._state(state),
            'can_record': state['code'] not in ('voided', 'paid') and stations.holds(actor, case, stations.PAYMENT_ACTIONS),
            'correction': panels._correction(actor, row, case, invoice, issue, state),
        }
        if history:
            payments = panel['paid']['payments'] = panels._payments(issue)
            panel['events'] = panels._events(row, invoice, issue, value, stage, panel['prepare']['approved'],
                                             panel['send']['sends'], payments, state)
    return view.card(conversation, row, panel, polling=polling, printable_info=info, history=history)
