"""Approved pack, submission evidence, actual customer outcome, and reviewed follow-up."""
import re

from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.factory_api import bid_delivery, bid_responses, bid_submission, commands
from apps.identity.services import can
from apps.pmo import rfp_followup

from .chat_line_actions import recorded
from .chat_line_bid_answers import number
from .chat_line_bid_prices import amount
from .chat_line_inputs import date_input
from .chat_line_reviews import show, versions
from .chat_line_tools import Unavailable, flag, invoke, parse_when, past
from .chat_types import link

STATUS = 'Show bid submission'
SUBMIT = 'Submit approved bid'
PORTAL = 'Record bid portal receipt'
OUTCOME = 'Record submission outcome'
HISTORY = 'Show bid outcomes'
FOLLOW = 'Show bid follow-up'
DRAFT = 'Draft bid follow-up'
REVIEW = 'Review bid follow-up'
SEND = 'Release bid follow-up'
RECEIPT = 'Record bid follow-up receipt'
ACTIONS = {
    'submission': r'(?:show|check|download|read) (?:the |my |this )?(?:bid|rfp) (?:submission|pdf|portal|pack pdf)',
    'submit': r'(?:submit|send|queue) (?:the |this )?(?:approved )?(?:bid|rfp)(?! follow ?up| pack for review)(?: pack| submission)?',
    'portal': r'(?:record|log|capture) (?:the |a )?(?:bid|rfp) portal (?:receipt|submission)',
    'outcomes': r'(?:show|read|check) (?:the |my |this )?(?:bid|rfp|submission) (?:outcomes?|results?|history)',
    'outcome': r'(?:record|capture|log) (?:the |a |this )?(?:submitted bid|rfp|submission) (?:outcome|result|decision)',
    'follow': r'(?:show|check) (?:the |this )?(?:bid|rfp) follow ?up',
    'follow_draft': r'(?:start|create|write|draft|prepare) (?:the |a |an |this )?(?:bid|rfp) follow ?up',
    'follow_review': r'(?:review|edit) (?:the |this )?(?:bid|rfp) follow ?up',
    'follow_send': r'(?:release|send) (?:the |this )?(?:bid|rfp) follow ?up',
    'follow_confirm': r'(?:record|confirm) (?:the |a )?(?:bid|rfp) follow ?up receipt',
}


def submission(f, action):
    pk = f.state['work_id']
    panel = f.read(bid_submission.detail, pk)
    version, sent = panel['version_id'], panel['submission']
    manual = panel['route'] == 'manual_client_portal'
    f.facts.extend([('Client version', f'#{version}'), ('Route', panel['route'].replace('_', ' ')),
                    ('Independent approval', flag(panel['approval_recorded']))])
    if panel['sample']:
        f.facts.append(('Environment', 'Synthetic project'))
    file = panel['file']
    if f.state.get('approved_copy') and not panel['approval_recorded']:
        f.facts.append(('Download', 'This version has no verified approval yet. I’ve withheld the file.'))
    elif not file and f.state.get('export'):
        f.facts.append(('Download', 'There is no retained client PDF for this version.'))
    elif file:
        f.links.append(link('Download exact bid PDF', f'/api/v1/work/{pk}/bid-submission/pdf/{version}', download=True))
        f.facts.append(('File', f"{file['size']:,} bytes · SHA-256 {file['sha256'][:16]}"))
        f.facts.extend(('File check', item) for item in file['findings'])
    choices = []
    portal = None
    if sent:
        f.facts.extend([('Submitted at', sent['submitted_at']), ('Late', flag(sent['late'])),
                        ('Receipt records', ', '.join(map(str, sent['receipt_ids'])) or 'Portal record')])
        choices.append(HISTORY)
    elif panel['job_id']:
        f.facts.append(('Original delivery', f"#{panel['job_id']} · {panel['job_status']}"))
    elif panel['approval_recorded'] and can(f.actor, f.case, 'rfp.submit'):
        if manual:
            portal = f.read(bid_delivery.portal, pk)
            if portal['version_id'] != version or portal['case_revision'] != panel['case_revision']:
                raise Unavailable('The current client document changed. Check the latest bid submission.')
            if portal['ready'] and portal['proofs']:
                choices.append(PORTAL)
            elif portal['hold']:
                f.facts.append(('Hold', portal['hold']))
            else:
                f.facts.append(('Next', 'The original portal receipt is required.'))
        else:
            choices.append(SUBMIT)
    if action == 'submission':
        return show(f, '\n'.join(f'{k} · {v}' for k, v in f.facts), status='Bid submission', suggestions=choices + ['Show bid review'])
    if action == 'portal' and PORTAL in choices:
        body = dict(version_id=version, case_revision=portal['case_revision'],
                    evidence_id=f.choose('evidence_id', 'Portal proof', [
                        (r['id'], f"Portal receipt v{r['version']} · #{r['id']}") for r in portal['proofs']], auto=False),
                    attestation=f.field('note', 'Receipt check', 'How did you verify the original portal receipt for this file?', max_len=4000))
        f.confirm('Confirm portal receipt', body, 'You confirm an actual submission already made through the client portal. '
                  'I’ll record its receipt without submitting a second copy.')
        invoke(f.actor, bid_delivery.record_portal, pk, body=body)
        return recorded(f, 'I recorded the exact client portal receipt.', suggestions=[STATUS, HISTORY])
    if action != 'submit' or SUBMIT not in choices:
        raise Unavailable('Check the exact bid submission, any existing delivery and any outstanding independent approval first.')
    body = dict(**versions(panel), version_id=version)
    f.confirm('Confirm bid submission', body, 'I’ll queue submission of this approved version to the configured client destination. '
              'Please check the destination, file and any findings before confirming.')
    invoke(f.actor, bid_submission.queue, pk, body=body)
    return recorded(f, 'I requested submission. Delivery is still unverified until its receipt is recorded.', suggestions=[STATUS])


def currency(text):
    if not re.fullmatch(r'[A-Za-z]{3}', text):
        raise ValueError
    return text.upper()


def timing(f, body):
    if body['verdict'] == 'pending':
        day = f.field('customer_date', 'Client’s expected decision', 'When did the client say they expect to decide? '
                      'Say “skip” if they gave no date.', parse=date_input, skip=True)
        if day:
            body['customer_expected_on'] = day
    mode = f.choose('reminder', 'Internal reminder', [('day', 'Date only'), ('time', 'Exact date and time'), ('none', 'No reminder')])
    if mode == 'day':
        body['followup_on'] = f.field('due_date', 'Follow-up date', 'When should the PM follow up?', parse=date_input)
    if mode == 'time':
        body['remind_at'] = f.field('remind_at', 'Reminder time', 'Give the internal reminder date and time in WAT.', parse=parse_when)


def outcome(f, panel):
    rows = panel['submissions']
    if not rows or not panel['roles'] or panel['handoff']:
        raise Unavailable('This needs an actual submitted response still open for your authorised outcome role.')
    chosen = f.choose('submission_id', 'Original submission', [
        (r['id'], f"Version #{r['version_id']} · {r['submitted_at']} · submission #{r['id']}") for r in rows],
        auto=not panel['selection_required'])
    verdict = f.choose('result', 'Outcome', [('won', 'Won'), ('lost', 'Lost'), ('pending', 'Pending'),
                                            ('unknown', 'Unknown', 'No reply')])
    body = dict(**versions(panel), submission_id=chosen, verdict=verdict, evidence_id=None,
                observed_at=f.field('observed_at', 'Observed at', 'When did you observe this result? Give the date and time.', parse=past),
                role=f.choose('role', 'Recording as', [(role, role) for role in panel['roles']]),
                note=f.field('note', 'Evidence note', 'What did the customer tell you, or what did you check?', max_len=4000))
    effect = 'I’ll record the observed outcome against this exact submission. Any conversion or loss archive is verified separately.'
    if panel['selection_required']:
        if panel['selection_finding']:
            f.facts.append(('Selection hold', panel['selection_finding']))
        else:
            body.update(selection_packet=panel['selection_packet'], selection_acknowledged=True)
            effect += ' You explicitly confirm this selection from the current submitted versions.'
    if verdict in ('pending', 'unknown'):
        timing(f, body)
    if verdict == 'won':
        award = f.field('amount', 'Award amount', 'What is the exact award amount? Say “unknown” if absent.', parse=amount, skip=True)
        if award is not None:
            body.update(award_amount=award, award_currency=f.field('currency', 'Currency', 'Which three-letter currency is stated?', parse=currency))
    if verdict == 'lost':
        reason = f.choose('loss_reason', 'Reason for loss', [(r['key'], r['label']) for r in panel['loss_reasons']], optional=True)
        if reason:
            body.update(loss_reason_key=reason, loss_catalog_id=panel['loss_catalog_id'])
        meeting = f.choose('debrief', 'Debrief', [(r['version_id'], f"{r['reference']} · {r['at']}") for r in panel['debriefs']],
                           optional=True)
        if meeting:
            body['debrief_version_id'] = meeting
    if f.state.get('attachments'):
        proof = f.uploaded('proof', 'Checked proof', ('.pdf',), 'Attach the exact checked PDF from the client.')
        body.update(upload_id=proof.pk, checked=True)
        effect += ' You confirm you checked this exact client copy.'
    else:
        upload = can(f.actor, f.case, 'evidence.add')
        prompt = 'Which outcome evidence record supports this result? Enter its number.'
        if upload:
            prompt += ' You can also attach the checked client PDF.'
        if verdict == 'unknown':
            prompt += ' Say “skip” for an unconfirmed outcome without a reply.'
        body['evidence_id'] = f.field('evidence_id', 'Outcome evidence', prompt, parse=number, upload=upload, skip=verdict == 'unknown')
    f.confirm('Confirm submission outcome', body, effect, durable='upload_id' in body)
    invoke(f.actor, commands.bid_outcome, f.state['work_id'], body=body)
    return recorded(f, 'I recorded the outcome on the original submission.', suggestions=[HISTORY])


def followup(f, action, item):
    if not item or item['result'] not in ('unknown', 'pending'):
        raise Unavailable('Only the current pending or unconfirmed outcome can have a bid follow-up.')
    pk, outcome_id = f.state['work_id'], item['id']
    panel = f.read(bid_delivery.followup, pk, outcome_id)
    draft, review = panel['draft_id'], panel['review_id']
    text = panel['message']
    choices = []
    pending = [r for r in panel['history'] if r['delivered'] is None]
    manual = [r for r in pending if r['mode'] == 'manual_evidence']
    if pending:
        f.facts.append(('Receipt', 'An earlier message still needs verification.'))
        if manual and panel['receipt_proofs']:
            choices.append(RECEIPT)
    elif not draft and can(f.actor, f.case, 'agent.rfp') and can(f.actor, f.case, 'evidence.add'):
        choices.append(DRAFT)
    elif draft and text:
        choices.append(REVIEW)
        if review and panel['routes'] and not any(r['review_id'] == review for r in panel['history']):
            choices.insert(0, SEND)
    if text:
        f.facts.append(('Reviewed text' if review else 'Draft', text))
    for row in panel['history'][:5]:
        f.facts.append((f"Dispatch #{row['id']}", f"Delivered · {flag(row['delivered'])} · {row['receipt_reference'] or 'No receipt'}"))
    if action == 'follow':
        return show(f, '\n'.join(f'{k} · {v}' for k, v in f.facts), status='Bid follow-up', suggestions=choices)
    body = dict(case_revision=panel['case_revision'], action=action.removeprefix('follow_'))
    if action == 'follow_draft' and DRAFT in choices:
        phrase, effect = 'Confirm follow-up draft', 'I’ll prepare a message for you to check. No message will be sent.'
        result = 'The follow-up draft is ready for your review.'
    elif action == 'follow_review' and REVIEW in choices:
        body.update(draft_id=draft, prior_review_id=review, message=f.field(
            'message', 'New wording', f'The current text is\n{text}\n\nEnter the exact wording to save, or say “keep wording”.',
            parse=lambda s: text if s.casefold() == 'keep wording' else s, max_len=4000))
        phrase, effect = 'Confirm follow-up review', 'You’re approving this wording only. Release needs a separate confirmation.'
        result = 'Your reviewed wording is saved.'
    elif action == 'follow_send' and SEND in choices:
        body.update(review_id=review, route=f.choose('route', 'Configured route', [
            (r['key'], f"{r['key']} · {r['mode'].replace('_', ' ')}") for r in panel['routes']], auto=False))
        phrase, effect = 'Confirm follow-up release', 'I’ll release this reviewed message to the configured project contact on the selected route.'
        result = 'The follow-up is reserved. Check the original receipt before requesting another message.'
    elif action == 'follow_confirm' and RECEIPT in choices:
        body.update(dispatch_id=f.choose('dispatch_id', 'Dispatch', [(r['id'], f"Dispatch #{r['id']}") for r in manual]),
                    evidence_id=f.choose('evidence_id', 'Original proof', [(r['id'], f"Receipt v{r['version']} · #{r['id']}")
                                                                         for r in panel['receipt_proofs']], auto=False),
                    reference=f.field('reference', 'Receipt reference', 'What is the original receipt reference?', max_len=160),
                    delivered=f.choose('result', 'Delivered', [(True, 'Yes'), (False, 'No')]))
        phrase, effect = 'Confirm follow-up receipt', 'You confirm this result against the original dispatch and its receipt.'
        result = 'I recorded the original message’s delivery result.'
    else:
        raise Unavailable('This step is not open. Check the current wording, release and original dispatch receipt.')
    f.confirm(phrase, body, effect)
    invoke(f.actor, bid_delivery.followup_command, pk, outcome_id, body=body)
    return recorded(f, result, suggestions=[FOLLOW])


def apply(f, action):
    if action in ('submission', 'portal', 'submit'):
        return submission(f, action)
    panel = f.read(bid_responses.outcomes, f.state['work_id'])
    if action == 'outcome':
        return outcome(f, panel)
    item = panel['outcome']
    f.facts.append(('Recorded submissions', panel['submission_count']))
    if item:
        f.facts.append(('Latest outcome', f"{item['result']} · submission #{item['submission_id']} · {item['observed_at']}"))
        f.facts.append(('Observation', item['note']))
        for key, label in (('customer_expected_on', 'Customer expects to decide'), ('followup_on', 'Follow up on'),
                           ('remind_at', 'Reminder'), ('award_amount', 'Award'), ('award_currency', 'Currency')):
            if item[key] is not None:
                f.facts.append((label, item[key]))
        if item['comparison']:
            f.facts.append(('Comparison', item['comparison']['finding']))
    if action.startswith('follow'):
        return followup(f, action, item)
    choices = []
    if panel['selection_finding']:
        f.facts.append(('Selection', panel['selection_finding']))
    if panel['handoff']:
        label = 'Conversion' if panel['handoff']['kind'] == 'route_a' else 'Loss archive'
        f.facts.append(('Verified handoff', f"{label} · #{panel['handoff']['id']}"))
    elif panel['submissions'] and panel['roles']:
        choices.append(OUTCOME)
    if item and item['result'] in ('pending', 'unknown'):
        try:
            current = rfp_followup.for_case(f.case, item['id'])
            rfp_followup.authorize(f.actor, f.case, current)
        except (PermissionDenied, ValidationError):
            pass
        else:
            choices.append(FOLLOW)
    return show(f, '\n'.join(f'{k} · {v}' for k, v in f.facts), status='Bid outcomes', suggestions=choices)
