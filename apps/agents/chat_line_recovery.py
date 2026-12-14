"""A human observation cannot resend a delivery or replace an independent receipt."""
from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.core.factory_api import handoffs, work_proofs, work_tracking
from apps.documents.contracts import digest
from apps.identity.services import can
from apps.workflows.factory_execution import can_control
from apps.workflows.line_stations import invoice_check
from apps.workflows.models import FactoryWork

from .chat_line_actions import recorded, tracking_state
from .chat_line_reviews import show
from .chat_line_tools import Unavailable, display, invoke
from .chat_types import Reply, link
from .specialist_coordination import retry_candidate

OBSERVE = 'Record delivery observation'
HISTORY = 'Show delivery observations'
RETRY = 'Retry invoice source check'
OUTCOMES = [
    ('delivered', 'It arrived', 'delivered', 'arrived', 'received'),
    ('not_delivered', 'It did not arrive', 'not delivered', 'did not arrive', 'it didn’t arrive', 'not received'),
    ('unknown', 'I can’t tell yet', 'unknown', 'uncertain', 'not sure', 'I don’t know'),
]
LABELS = {key: title for key, title, *_ in OUTCOMES}


def job_name(effect):
    names = {'invoicejob': 'Internal invoice operation', 'publicationjob': 'Document publication'}
    return names.get(effect['job_type'], effect['job_type'].replace('_', ' ').capitalize()) + f" #{effect['job_id']}"


def observation(f, row, action):
    panel = f.read(work_tracking.tracking, row.pk)
    history = f.read(work_tracking.delivery_observations, row.pk)['items']
    permitted = bool(panel['can_record_delivery_observation'] and panel['uncertain_effects']
                     and can(f.actor, row.case, 'evidence.add'))
    f.links.append(link('Work history', f'/work/{row.pk}/history'))
    if action == 'observations':
        lines = [f"{job_name(item['effect'])} · {LABELS[item['outcome']]} · {item['recorded_at']}\n"
                 f"{display(item['reason'])} · Proof #{item['proof_id']}" for item in history[:10]]
        if not lines:
            lines.append('I found no recorded observations for this delivery.')
        lines.append('A human observation leaves receipt verification to the delivery service.')
        return show(f, '\n\n'.join(lines), status='Delivery observations', suggestions=[OBSERVE] if permitted else [])
    if not permitted:
        raise Unavailable('I can’t find an uncertain delivery you can record against this item. Check its current progress.')
    options = [(i, job_name(job)) for i, job in enumerate(panel['uncertain_effects'])]
    choice = f.choose('effect', 'Original delivery', options, prompt='Which original delivery did you check?')
    effect = panel['uncertain_effects'][choice]
    previous = next((h for h in history if h['effect'] == effect), None)
    if previous:
        f.facts.append(('Last recorded observation', LABELS[previous['outcome']] + ' · ' + previous['recorded_at']))
    result = f.choose('result', 'Observed outcome', OUTCOMES, prompt='What could you establish about the original delivery?')
    reason = f.field('reason', 'What you checked', 'What did you check and what did you find?', max_len=4000)
    proofs = f.read(work_proofs.proofs, row.pk)
    mine = [(p['evidence_id'], f"{p['name']} · Proof #{p['evidence_id']}", p['name'])
            for p in proofs['items'] if p['kind'] == 'pdf_copy' and p['download_url'] and p['sha256']]
    proof_id, upload = None, None
    if mine and not f.state.get('attachments'):
        proof_id = f.choose('proof_id', 'Proof', [*mine, (None, 'Attach a new PDF', 'new', 'upload')],
                            auto=False, upload=True, prompt='Which of your PDFs supports this observation? You can also attach a new PDF.')
    if proof_id is None:
        upload = f.uploaded('proof', 'Supporting PDF', ('.pdf',), 'Attach the PDF that supports your observation.')
        f.facts.append(('File fingerprint', upload.sha256[:12]))
    body = dict(expected_revision=row.revision, case_revision=proofs['case_revision'], effect=effect,
                outcome=result, reason=reason, proof_id=proof_id)
    f.confirm('Confirm delivery observation', body,
              'I’ll record this observation under your name. This step cannot resend, approve or verify the delivery.',
              durable=bool(upload))
    # Keep both native writes together, in the same work-then-case lock order as
    # record_delivery_observation. A stale effect cannot leave an orphan proof.
    with transaction.atomic():
        locked = FactoryWork.objects.select_for_update().get(pk=row.pk, case_id=row.case_id)
        if locked.revision != row.revision:
            raise Unavailable('The delivery changed. Check progress before recording a new observation.')
        if upload:
            attached = invoke(f.actor, work_proofs.attach, row.pk, body=dict(
                kind='pdf_copy', upload_id=upload.pk, case_revision=body['case_revision']))
            if attached['sha256'] != upload.sha256:
                raise PermissionDenied
            body['proof_id'] = attached['evidence_id']
            # The native attachment is idempotent. A reused proof does not advance the case.
            if not any(p['evidence_id'] == body['proof_id'] for p in proofs['items']):
                body['case_revision'] += 1
        invoke(f.actor, work_tracking.record_delivery_observation, row.pk, body=body)
    return Reply('Your observation and supporting proof are recorded. The original receipt still needs verification.',
                 title=f.title, status='Observation recorded', state=tracking_state(f.state), work_id=row.pk,
                 suggestions=[HISTORY, 'Reconcile this work', 'Check progress'], links=f.links)


def retry_pin(actor, row):
    """Check the exact pending job without fetching private report bodies while reading history."""
    if invoice_check(row) == 'paused' and can_control(actor, row) and can(actor, row.case, 'finance.read'):
        job = retry_candidate(row)
        if job:
            return digest([row.revision, row.source_head_id, job.pk, job.status, job.attempts,
                           job.input_sha256, job.finding, job.packet_id])


def retry(f, row, option):
    pin = retry_pin(f.actor, row)
    if not pin or f.state.get('invoice_retry', pin) != pin:
        raise Unavailable('The coordinator check changed. Check the current invoice sources again.')
    f.state['invoice_retry'] = pin
    f.links.append(link('Check the original history', f'/work/{row.pk}/history'))
    warning = ('The first request may already have been charged. Check the original history before requesting another paid check.'
               if option['uncertain'] else 'This is one more coordinator check on the same evidence. It may incur a model charge.')
    f.facts.extend([('Previous check', display(option['reason'])), ('Before you confirm', warning)])
    reason = f.field('reason', 'Your reason',
                     option['reason'] + '\n' + warning + '\nWhat did you check, and why is a fresh check needed?')
    body = dict(revision=option['revision'], reason=reason)
    f.confirm('Confirm invoice recheck', [option, pin, body],
              'I’ll request one fresh check and resume eligible background work. The invoice still needs approval before sending.',
              durable=True)
    invoke(f.actor, handoffs.retry, row.pk, option['check_id'], body=body)
    return recorded(f, 'I requested a fresh check on the original invoice sources. Approval and sending remain separate.')
