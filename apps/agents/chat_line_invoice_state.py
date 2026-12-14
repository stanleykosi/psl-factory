"""Follow an invoice work item through the register, client delivery and cash.

The work row points at the first invoice even after correction. Only the latest
in its native replacement chain can be the subject of “this invoice”. A work
receipt is not proof that the client received it or that cash was allocated.
"""
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.utils.dateparse import parse_datetime

from apps.core.factory_api import invoice_stations, work
from apps.core.factory_api.invoice_dispatch import printable
from apps.core.read_observation import read_observation
from apps.finance import invoice_stations as stations, signed_billing
from apps.finance.fixed_charge import preparation_access
from apps.finance.invoice_numbers import of_issue
from apps.finance.models import FinancialCorrectionReview, InvoiceCorrection, InvoiceDelivery, InvoiceIssue, InvoiceReview
from apps.identity.services import can, require

from .chat_line_actions import bound, recorded, title
from .chat_line_billing import ACTIONS, money
from .chat_line_inputs import INVOICE
from .chat_line_tools import ZONE, Unavailable, cache_read, display, invoke
from .chat_types import Reply, link, metric


CHANGED = 'The invoice attached to this work changed. Check progress to see the current version before continuing.'


def read(conversation, row):
    if conversation.persona != 'chidi' or row.definition != INVOICE:
        raise PermissionDenied
    return cache_read(conversation, ('invoice-stations', row.pk),
                      lambda: invoke(conversation.actor, invoice_stations.read, row.pk))


def target(panel):
    item = panel['invoice']
    return [item['id'], item['issue_id']] if item else None


def records(conversation, row):
    """Use after bound() has checked exact work and conversation scope.

    Match invoice_stations.read's case, Finance and latest preparation checks
    even when all we need is identity. Never infer authority from a stored ID.
    """
    if conversation.persona != 'chidi' or row.definition != INVOICE:
        raise PermissionDenied
    actor = conversation.actor
    for action in ('case.read', 'finance.read'):
        require(actor, row.case, action)
    invoice = stations.following(row)
    if invoice is not None:
        if invoice.case_id != row.case_id or invoice.preparation.case_id != row.case_id:
            raise PermissionDenied
        preparation_access(actor, invoice.preparation)
    return invoice, stations.issue_of(invoice)


def identity(invoice, issue):
    return [invoice.pk, issue.pk if issue else None] if invoice else None


@read_observation
def resolve(conversation, previous, *, replacement=False):
    """Bind a billing action to one authorised, current, numbered issue.

    The native replacement service takes the preceding voided issue as input,
    and resolves its latest draft again under the case lock before a decision.
    """
    if (conversation.persona != 'chidi' or previous.get('flow') not in ('track', 'action', 'status')
            or previous.get('line') != INVOICE or type(previous.get('work_id')) is not int):
        raise PermissionDenied
    row = bound(conversation, previous['work_id'])
    if row.definition != INVOICE or str(row.case_id) != previous.get('case_id'):
        raise PermissionDenied
    invoice, issued = records(conversation, row)
    if 'invoice_target' in previous and previous['invoice_target'] != identity(invoice, issued):
        raise Unavailable(CHANGED)
    if not invoice:
        raise Unavailable('There’s no draft on this work yet. Check progress for the next preparation step.')
    if invoice.pk != row.invoice_id and 'invoice_target' not in previous:
        raise Unavailable(CHANGED)
    if not replacement:
        if not issued or not getattr(of_issue(issued), 'number', None):
            raise Unavailable('This invoice has no issued number yet. Check progress for its review and issue steps.')
        return str(row.case_id), issued.pk
    if issued or invoice.pk == row.invoice_id:
        raise Unavailable('I can’t find an unissued replacement on this work. Check progress before continuing.')
    chain = stations.chain(row.invoice)
    if len(chain) < 2 or chain[-1].pk != invoice.pk:
        raise Unavailable(CHANGED)
    before, draft = chain[-2:]
    issue = stations.issue_of(before)
    if (not issue or before.case_id != row.case_id or draft.case_id != row.case_id or stations.issue_of(draft)
            or draft.preparation.snapshot.get('replaces') != issue.pk
            or draft.preparation.coverage_id != before.preparation.coverage_id):
        raise Unavailable(CHANGED)
    preparation_access(conversation.actor, before.preparation)
    return str(row.case_id), issue.pk


def invoice_facts(item):
    rows = [('Client', item['client']), ('Contract', item['contract'])]
    if item['replaces']:
        rows.append(('Replaces', item['replaces']))
    if item['stage']:
        stage = item['stage']
        rows.extend([('Billing stage', f"{stage['name']} · {stage['percent']}% of the signed fee"),
                     ('Payment instructions', item['payment_instructions'])])
        if item['milestone']:
            milestone = item['milestone']
            rows.append(('Milestone', f"{milestone['name']} · completed by {milestone['completed_by']}"))
        if item['contact']:
            contact = item['contact']
            rows.append(('Client contact', contact['name'] + (' · ' + contact['email'] if contact['email'] else '')))
    if item['due_date']:
        rows.append(('Due', item['due_date']))
    return rows


def review_facts(packet, panel):
    """Use the same billing breakdown and check results as the decision packet."""
    rows = invoice_facts(panel['invoice']) if panel else []
    billing = packet.get('billing')
    if not billing:
        return rows
    if not rows:
        rows.extend([('Client', billing['customer']), ('Contract', billing['contract'])])
        if billing['due_date']:
            rows.append(('Due', billing['due_date']))
    amounts = billing['amounts']
    if amounts['basis'] == 'itemised':
        rows.extend([('Net', money(packet['currency'], amounts['net'])), ('Tax', money(packet['currency'], amounts['tax']))])
    else:
        rows.append(('Tax', 'Not applied' if amounts['basis'] == 'not_applied' else 'No itemised breakdown'))
    charges = billing['charges']
    for group in charges[:8]:
        rows.append((group['period'], f"{group['quantity']} {group['unit']} × {group['rate']} · "
                                      + money(packet['currency'], group['total'])))
    if len(charges) > 8:
        rows.append(('Usage', f"Showing 8 of {len(charges)} groups. Review the full breakdown in the work item."))
    check = billing.get('check') or {}
    findings = check.get('findings', [])
    for finding in findings[:4]:
        rows.append(('Finding', f"{display(finding['issue'])} · {display(finding['evidence'])}"))
    if len(findings) > 4:
        rows.append(('Findings', f'Showing 4 of {len(findings)}. Read the full check in the work item.'))
    return rows


def release(f, row, detail, panel):
    item = panel['invoice']
    preview = detail.get('invoice_release')
    if (not preview or 'release_invoice' not in detail['actions'] or item['id'] != row.invoice_id
            or item['issue_id'] or item['draft_reference'] != preview['reference']
            or item['currency'] != preview['currency'] or Decimal(item['amount']) != Decimal(preview['amount'])):
        raise Unavailable(CHANGED)
    f.facts.extend([('Draft', preview['reference']), ('Amount', money(preview['currency'], preview['amount'])),
                    *invoice_facts(item)])
    body = dict(expected_revision=detail['revision'], action='release_invoice')
    f.confirm('Confirm issue', [body, preview],
              'I’ll request issue of this approved invoice to the internal register. This won’t send a client copy or record payment.')
    invoke(f.actor, work.action, row.pk, body=body)
    return recorded(f, 'I requested issue to the internal register. Check progress for the assigned number. '
                    'Client delivery and payment are separate.', status='Issue requested')


def _replacement(actor, row, item, phrases, lines):
    verdict = InvoiceReview.objects.filter(invoice_id=item['id'], invoice__case=row.case).order_by('-pk').values_list(
        'verdict', flat=True).first()
    if verdict == 'approve':
        lines.append('The replacement is approved. It still needs a new number before a client copy can be sent.')
        if stations.holds(actor, row.case, ACTIONS['issue'][1]):
            phrases.append('Issue replacement invoice')
        return 'Approved replacement'
    if verdict in ('return', 'reject'):
        lines.append('The last replacement review asked for changes.' if verdict == 'return'
                     else 'Finance rejected this replacement.')
        if stations.holds(actor, row.case, ACTIONS['replacement'][1]):
            phrases.append('Prepare replacement invoice')
        return 'Changes needed'
    lines.append('This replacement needs Finance review. The previous number stays voided.')
    if stations.holds(actor, row.case, ACTIONS['approve_replacement'][1]):
        phrases.extend(['Approve replacement invoice', 'Return replacement invoice', 'Reject replacement invoice'])
    return 'Replacement draft'


def _issued(actor, row, panel, phrases, lines, metrics, printable_info):
    item, send, paid = panel['invoice'], panel['send'], panel['paid']
    currency, state, correction = item['currency'], paid['state'], paid['correction']
    issue = InvoiceIssue.objects.select_related('invoice__preparation', 'invoice__case').filter(
        pk=item['issue_id'], invoice_id=item['id'], invoice__case=row.case).first()
    if not issue or not state:
        raise Unavailable(CHANGED)
    signed = issue.invoice.preparation.kind == signed_billing.KIND
    numbered = item['number'] and (signed or issue.invoice.preparation.kind == 'usage')
    registered = InvoiceDelivery.objects.filter(invoice=issue.invoice, job__status='confirmed').exists()
    lines.append('Internal register · ' + ('Receipt confirmed.' if registered else 'Awaiting confirmation.'))
    info = (printable_info or printable(actor, issue.invoice, issue)) if numbered else None
    # The native delivery read also covers an older pending send outside the
    # station's latest 20 rows and a worker that stopped during SMTP.
    latest = (info and info['delivery'] or {}).get('latest')
    sent = next((s for s in send['sends'] if s['status'] == 'sent'), None)
    uncertain = next((s for s in send['sends'] if s['status'] in ('unknown', 'pending')), None)
    if latest and latest['status'] in ('unknown', 'pending'):
        uncertain = dict(latest, kind='email')
    if sent:
        lines.append(f"Client delivery · {sent['how_label']} to {sent['sent_to']} on {sent['sent_on']}.")
    elif not send['sends']:
        lines.append('Client delivery · No recorded send to the client.')
    else:
        lines.append('Client delivery · No confirmed send in the latest records.')
    if uncertain:
        lines.append('Check the sent mailbox before any retry.' if uncertain['status'] == 'unknown'
                     else 'A send is still in progress. Wait for its outcome before retrying.')
        if (numbered and uncertain['status'] == 'unknown' and uncertain['kind'] == 'email'
                and stations.holds(actor, row.case, ACTIONS['settle'][1])):
            phrases.append('Reconcile invoice email')
    elif send['sends'] and send['sends'][0]['status'] == 'failed':
        lines.append('The latest attempt failed.')
    if state['code'] == 'voided':
        lines.append('Finance voided this number. It stays in the audit history.')
        if signed and numbered and stations.holds(actor, row.case, ACTIONS['replacement'][1]):
            phrases.append('Prepare replacement invoice')
        return 'Voided'
    lines.append('Payment · ' + state['detail'])
    metrics.extend([metric('Paid', money(currency, state['paid'])), metric('Balance', money(currency, state['owed']))])
    if correction['pending']:
        request = correction['pending']
        current = InvoiceCorrection.objects.filter(case=row.case, issue=issue, kind='void').order_by('-pk')
        approved = FinancialCorrectionReview.objects.filter(correction_id=current.values('pk')[:1]).order_by(
            '-pk').values_list('verdict', flat=True).first() == 'approve'
        lines.append(('Approved void awaiting application' if approved else 'Void request awaiting review') +
                     ' · ' + display(request['reason']))
        if signed and numbered and not uncertain:
            if approved and stations.holds(actor, row.case, ACTIONS['void'][1]):
                phrases.append('Apply approved void')
            elif not approved and stations.holds(actor, row.case, ACTIONS['approve_correction'][1]):
                phrases.extend(['Approve invoice correction', 'Return invoice correction', 'Reject invoice correction'])
        return 'Correction pending'
    status = 'Issued' if state['code'] == 'sent' else state['label']
    if not numbered:
        lines.append('Check the original billing record for delivery options.')
        return status
    if info['hold']:
        lines.append(info['hold'])
    elif info['pdf']:
        phrases.append('Download invoice PDF')
        if not uncertain and info['delivery']:
            if send['can_email']:
                phrases.append('Email this invoice')
            if send['can_record']:
                phrases.append('Record manual invoice send')
    if (signed and paid['can_record'] and state['owed'] is not None and Decimal(state['owed']) > 0
            and can(actor, row.case, 'evidence.add')):
        phrases.append('Record invoice payment')
    if signed and correction['can_request'] and not uncertain:
        phrases.append('Request invoice correction')
    return 'Check client email' if uncertain else status


def _history(panel):
    """Display dated facts, including failed attempts. Never conflate an issue with a client send."""
    lines = []
    chain = panel['paid']['correction']['chain']
    if len(chain) > 1:
        lines.append('Invoice history · ' + ' → '.join(r['reference'] for r in chain))
    for event in panel['events']:
        if event['key'] in ('approved', 'issued', 'milestone') and event['at']:
            at = parse_datetime(event['at']) if isinstance(event['at'], str) else event['at']
            lines.append(f"{at.astimezone(ZONE):%d %b %Y, %H:%M WAT} · {event['label']}")
    sends = panel['send']['sends']
    for sent in sends[:8]:
        what = 'Client copy' if sent['copy'] else 'Client send'
        lines.append(f"{sent['sent_on']} · {what} · {sent['status_label']} · {sent['how_label']} "
                     f"to {sent['sent_to']} · {sent['by']}")
    if len(sends) > 8:
        lines.append('Showing the latest 8 recorded send attempts.')
    payments = panel['paid']['payments']
    for payment in payments[:8]:
        paid = money(payment['currency'], payment['amount'])
        how = ' · ' + payment['how'] if payment['how'] else ''
        lines.append(f"{payment['received_on'] or 'Date unavailable'} · {paid} allocated{how} · {payment['recorded_by']}")
    if len(payments) > 8:
        lines.append('Showing the first 8 allocations. The balance includes all verified allocations.')
    return lines


def card(conversation, row, panel, *, detail=None, polling=False, recovery=(), history=False, printable_info=None):
    """Show the three independent stations using the same record as the work page."""
    item, prepare = panel['invoice'], panel['prepare']
    if not item:
        raise Unavailable('There’s no invoice draft yet. Check progress for the current step.')
    name = item['number'] or item['draft_reference']
    currency = item['currency']
    lines = [f"{name} · {item['client']} · {money(currency, item['amount'])}"]
    if item['replaces']:
        lines.append('Replaces ' + item['replaces'])
    if item['stage']:
        lines.append(f"{item['stage']['name']} · {item['stage']['percent']}% of {item['contract']}")
    if item['due_date']:
        lines.append('Due · ' + item['due_date'])
    if prepare['approved']:
        lines.append('Approved by ' + prepare['approved']['by'])
    phrases = list(recovery)
    metrics = [metric('Invoice', money(currency, item['amount']), name)]
    if recovery:
        lines.append('Verify the original register operation before trying again.')
        status = 'Register check needed'
    elif item['issue_id']:
        status = _issued(conversation.actor, row, panel, phrases, lines, metrics, printable_info)
    elif prepare['replacement']:
        status = _replacement(conversation.actor, row, item, phrases, lines)
    elif row.status == 'cancelled':
        lines.append('Preparation stopped before issue.')
        status = 'Stopped'
    elif prepare['held']:
        lines.extend([display(prepare['held']['reason']), display(prepare['held']['todo'])])
        status = 'On hold'
    elif prepare['approved']:
        detail = detail or invoke(conversation.actor, work.detail, row.pk)
        lines.append('The approved draft still needs a number. Issue records it internally. Client delivery is a separate step.')
        if 'release_invoice' in detail['actions'] and detail.get('invoice_release'):
            phrases.append('Issue this invoice')
        elif detail['blocker']:
            lines.append(detail['blocker'])
        status = 'Awaiting issue'
    else:
        if prepare['can_approve']:
            lines.append('Check the exact review packet before deciding.')
            phrases.append('Show the review packet')
        else:
            lines.append(prepare['doing'] or prepare['approve_reason'] or 'Review is still pending.')
        status = 'Draft'
    if history:
        lines.extend(_history(panel))
    elif item['issue_id'] and not recovery:
        phrases.append('Show invoice history')
    phrases.append('Check progress')
    return Reply('\n'.join(lines), title=title(row), status=status,
                 state=dict(flow='track', line=INVOICE, work_id=row.pk, case_id=str(row.case_id), invoice_target=target(panel)),
                 metrics=metrics, suggestions=phrases, links=[link('Open work', f'/work/{row.pk}')],
                 work_id=row.pk, refresh=polling)
