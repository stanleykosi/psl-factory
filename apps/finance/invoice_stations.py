"""The invoice line's three stations, Prepare, Send and Paid (F01 · Invoicing boards, design engineer, 14 Dec 2026).

The factory's ten invoice steps (apps/workflows/line_stations.INVOICE_STEPS: check the milestone evidence ... verify receipts) run
behind Prepare, which is done once the invoice is issued with its PSL-INV number and the factory has verified its receipts. Send is
done once a send of the issued invoice is recorded as sent (apps/finance/invoice_sends), and Paid once its plain state reads Paid
(apps/finance/invoice_state). A correction voids the issued invoice; its replacement follows it on the same work page, from Prepare
again (apps/finance/invoice_replacements). Nothing here decides or changes anything: each station is a reading of the records, and
what the reader may do is the shared permission answer (apps.identity.services.can) that the services themselves check again.
"""
import re

from django.core.exceptions import PermissionDenied, ValidationError

from apps.identity.services import can

from . import invoice_state, signed_billing
from .models import Invoice, InvoiceIssue, InvoiceSend

CHAIN_LIMIT = 10
SEND_ACTIONS = ('finance.read', 'finance.invoice.deliver')
PAYMENT_ACTIONS = ('finance.read', 'finance.cash.record', 'finance.cash.verify', 'finance.cash.assign', 'finance.cash.allocate')
CORRECTION_ACTIONS = ('finance.read', 'finance.invoice.correction.draft', 'evidence.add')
CORRECTION_REVIEW_ACTIONS = ('finance.read', 'finance.correction.review', 'finance.invoice.correct', 'finance.billing.prepare',
                             'finance.invoice.draft', 'evidence.add')
REPLACEMENT_ACTIONS = ('finance.read', 'finance.invoice.review', 'finance.invoice.issue', 'finance.invoice.deliver', 'evidence.add')


def holds(actor, case, actions):
    return actor is not None and all(can(actor, case, action) for action in actions)


def issue_of(invoice):
    return InvoiceIssue.objects.filter(invoice=invoice).first() if invoice is not None else None


def chain(invoice):
    """The invoice and the replacements that follow it after corrections, oldest first. A replacement's preparation names the
    voided issue it replaces (signed_billing.prepare(replaces=...)); its newest draft counts."""
    rows = [invoice]
    while len(rows) < CHAIN_LIMIT:
        issue = issue_of(rows[-1])
        if issue is None:
            break
        following = (Invoice.objects.filter(case_id=invoice.case_id, preparation__kind=signed_billing.KIND,
                                            preparation__snapshot__replaces=issue.pk)
                     .select_related('preparation').order_by('-pk').first())
        if following is None:
            break
        rows.append(following)
    return rows


def following(work):
    """The invoice the work page follows: the work's own invoice, or the newest replacement after a correction (None before Chidi drafts)."""
    return chain(work.invoice)[-1] if work.invoice_id else None


def done(work, row):
    """{'prepare', 'send', 'paid'}: which of the three stations the records show done."""
    from apps.workflows.line_stations import invoice_step

    invoice = following(work)
    if invoice is None:
        return {'prepare': False, 'send': False, 'paid': False}
    issue = issue_of(invoice)
    prepared = invoice_step(work, row) is None if invoice.pk == work.invoice_id else issue is not None
    sent = prepared and InvoiceSend.objects.filter(issue=issue, status='sent').exists()
    paid = prepared and invoice_state.of_invoice(invoice)['code'] == 'paid'
    return {'prepare': prepared, 'send': sent, 'paid': paid}


def _name(user):
    return (user.get_full_name() or user.get_username()) if user is not None else None


def _milestone(work):
    if work.request.get('handoff') is None:
        return None
    from .models import Handoff

    handoff = Handoff.objects.select_related('milestone').filter(case=work.case, pk=work.request['handoff']).first()
    return handoff.milestone if handoff else None


def _resolver(work):
    """Who supplies what Chidi asks for (the line's configured information resolver), or None."""
    from django.contrib.auth import get_user_model

    from apps.workflows import factory

    try:
        _, value = factory.profile(work, recovery=True)
    except (ValidationError, PermissionDenied):
        return None
    return get_user_model().objects.filter(pk=value.get('information_resolver_id')).first()


def hold(work, row):
    """Why Prepare is held, in plain words, and what to do: {'reason', 'todo', 'mine'}, or None while it moves on by itself or
    waits on the approval. Never the factory's own hold fields."""
    tasks = row.get('tasks', ())
    progress = getattr(work, 'background_progress', None)
    if work.cancel_requested or work.status == 'cancelled':
        return {'reason': 'This invoice was stopped before it was issued.',
                'todo': 'Nothing more happens on it. If the stage still needs billing, start its invoice again from the milestone.',
                'mine': False}
    if work.status == 'owner_needed':
        return {'reason': 'No one is named to approve invoices on this project yet.',
                'todo': 'Name the Finance Lead in Setup, Who does what. The invoice carries on by itself once someone is named.',
                'mine': bool(row.get('needs_me'))}
    if work.status == 'configuration_needed':
        return {'reason': 'The invoice line is not set up on this project yet.',
                'todo': 'Ask an administrator to turn the invoice line on in Setup. Chidi starts as soon as it is on.', 'mine': False}
    if row.get('review_needs_update'):
        mine = bool(row.get('can_advance'))
        return {'reason': 'A rule, an assignment or the invoice changed after it was put together for approval.',
                'todo': ('Choose Put it together again so Chidi rebuilds it for your approval under the current rules.' if mine
                         else 'Waiting for Finance to put it together again.'), 'mine': mine}
    if row.get('can_release_invoice'):
        return None
    asked = [t for t in tasks if t.kind == 'factory_information' and t.status == 'open']
    if asked:
        milestone = _milestone(work)
        if not milestone and 'handoff' not in work.request:
            return {'reason':'Chidi needs a check on the billing source.',
                    'todo':'Review the findings before approving the invoice.',
                    'mine':any(getattr(t,'can_claim',False) or getattr(t,'can_supply',False) for t in asked)}
        resolver = _resolver(work)
        what = f'that {milestone.name} is complete' if milestone else 'of the completed milestone'
        mine = any(getattr(t, 'can_claim', False) or getattr(t, 'can_supply', False) for t in asked)
        return {'reason': f'Chidi needs the proof {what} before filling the invoice in.',
                'todo': ('Attach the proof on this invoice: the completion email or the signed acceptance.' if mine else
                         f'Waiting for {_name(resolver)} to attach the proof.' if resolver else
                         'Waiting for the person who holds the proof to attach it.'), 'mine': mine}
    if work.status == 'blocked':
        if work.finding == 'Finance returned or rejected this exact packet':
            return {'reason': 'The Finance Lead sent this invoice back to Chidi.',
                    'todo': 'Stop this draft from the More menu, then start the invoice again from the milestone.',
                    'mine': bool(row.get('can_manage'))}
        # the preparation's own finding is a sentence ("The signed SOW’s billing stage changed; prepare the invoice again."); a coded
        # finding (STALE_VERSION: ...) is said by the presentation row's blocker instead
        finding = (work.finding or '').strip()
        coded = re.match(r'^[A-Z][A-Z_]{3,}:', finding) or finding.startswith(('policy_', 'owner_needed', 'Exact ', 'Native '))
        reason = (finding if finding and not coded else row.get('blocker') or 'A source, rule or permission it relies on needs checking.').strip()
        return {'reason': reason,
                'todo': 'Ask the Finance Lead to check it. Once it is fixed, choose Continue background work in the More menu.',
                'mine': False}
    if progress is not None and progress.status == 'paused' and work.status not in ('verified', 'waiting_effect'):
        mine = bool(row.get('can_advance'))
        return {'reason': 'This invoice is paused.',
                'todo': 'Choose Continue background work in the More menu to carry on.' if mine else 'Waiting for Finance to carry it on.',
                'mine': mine}
    return None


def step_text(work, row):
    """What is happening behind Prepare now, in plain words ("Chidi is checking the milestone evidence"), or None."""
    from apps.workflows.factory import INVOICE_ISSUE_WAIT_STATES
    from apps.workflows.line_stations import AGENT, PERSON, invoice_step

    step = invoice_step(work, row)
    if row.get('can_release_invoice'):
        return 'Choose Issue invoice to assign a number in the PSL register. Send the client copy separately.'
    if step and step.key == 'issue' and getattr(work, 'finding', '') in INVOICE_ISSUE_WAIT_STATES:
        return 'Waiting for a Finance Lead to confirm issue to the PSL register.'
    if step is None or step.kind == PERSON:
        return None
    who = 'Chidi' if step.kind == AGENT else 'PSL Factory'
    return f'{who} is {step.wait}.'


def can_approve(actor, work, row, invoice):
    """(may approve, why not): the factory's Finance review for the work's own invoice, the review permissions for a replacement."""
    if invoice is None:
        return False, 'Chidi is still filling the invoice in.'
    if issue_of(invoice) is not None:
        return False, 'This invoice is already approved and issued.'
    if invoice.pk != work.invoice_id:
        if holds(actor, work.case, REPLACEMENT_ACTIONS):
            return True, None
        return False, 'Only the Finance Lead approves invoices and corrections.'
    review = next((t for t in row.get('tasks', ()) if t.kind == 'factory_review' and t.status == 'open'), None)
    if review is None:
        return False, 'Chidi is still putting the invoice together for approval.'
    if getattr(review, 'can_decide', False) or getattr(review, 'can_claim', False):
        return True, None
    if review.claimed_by_id and review.claimed_by_id != actor.pk:
        return False, f'{_name(review.claimed_by)} is approving this invoice.'
    if row.get('review_needs_update'):
        return False, 'The invoice needs putting together again before it can be approved.'
    return False, 'Only the Finance Lead named for this project approves invoices.'


def next_step(work, row, current, actor):
    """(what the reader does now in plain words, whether it is theirs) for the station the line is at."""
    invoice = following(work)
    case = work.case
    if current == 'prepare':
        if invoice is not None and invoice.pk != work.invoice_id:
            mine = holds(actor, case, REPLACEMENT_ACTIONS)
            return ('Check the replacement invoice, then approve it.' if mine
                    else 'Waiting for the Finance Lead to approve the replacement invoice.'), mine
        if row.get('can_release_invoice') and not row.get('review_needs_update'):
            return 'Choose Issue invoice to assign its number. Send the client copy separately.', True
        held = hold(work, row)
        if held:
            return held['todo'], held['mine']
        mine, _ = can_approve(actor, work, row, invoice) if actor is not None else (False, None)
        doing = step_text(work, row)
        if doing:
            return f'{doing} Nothing is needed from you now.', False
        return ('Check Chidi’s invoice, then approve it.' if mine else 'Waiting for the Finance Lead to approve the invoice.'), mine
    if current == 'send':
        mine = holds(actor, case, SEND_ACTIONS)
        return ('Send the invoice to the client, or record how you sent it.' if mine
                else 'Waiting for Finance to send the invoice to the client.'), mine
    state = invoice_state.of_invoice(invoice) if invoice is not None else None
    mine = holds(actor, case, PAYMENT_ACTIONS)
    code = state['code'] if state else 'unknown'
    if code == 'voided':
        return 'This invoice was voided by a correction. Its replacement is prepared next.', False
    if code == 'unknown':
        return 'The payments recorded against this invoice need reconciling before its balance can be read.', False
    text = {'overdue': f'It is {state["days_overdue"]} day{"" if state["days_overdue"] == 1 else "s"} overdue. ',
            'part_paid': 'It is part-paid. '}.get(code, '')
    return (text + ('Record the client’s payment when it arrives.' if mine else 'Waiting for Finance to record the client’s payment.')), mine
