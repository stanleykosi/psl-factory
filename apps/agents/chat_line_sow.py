"""One delivered SOW, the PM's record and the client's witnessed answer."""
from apps.core.factory_api import commercial
from apps.identity.services import can, require
from apps.pmo.sow_sent import HOW

from .chat_line_actions import recorded
from .chat_line_inputs import date_input
from .chat_line_reviews import show
from .chat_line_tools import Unavailable, invoke, past
from .chat_types import link

SEND = 'Record SOW sent'
REPLY = 'Record SOW response'
STATUS = 'Show SOW delivery'
ACTIONS = {
    'sow_sent': r'(?:record|log|capture|mark|confirm) (?:that )?(?:the |my |this )?(?:sow|statement of work) '
                r'(?:(?:was |as |already )?sent|send|manual delivery)|i (?:have )?sent (?:the |this )?(?:sow|statement of work)',
    'sow_reply': r'(?:record|log|capture|correct|add) (?:the |a )?(?:client(?: s)? )?(?:(?:sow|statement of work) '
                 r'(?:response|answer|reply|signature)|(?:response|answer|reply) (?:to|on) (?:the |this )?(?:sow|statement of work))',
    'sow_status': r'(?:show|check|review|read) (?:me )?(?:the |this )?(?:sow|statement of work) '
                  r'(?:delivery|send|responses?|answer|reply|signatures?)|was (?:the |this )?sow sent',
}
CHANNELS = [('email', 'Email'), ('whatsapp', 'WhatsApp'), ('call', 'Call', 'Phone'),
            ('portal', 'Portal'), ('in_person', 'In person'), ('other', 'Other')]
OUTCOMES = [('signed', 'Signed'), ('changes_requested', 'Requested changes', 'changes requested', 'changes'),
            ('declined', 'Declined', 'rejected')]
FILES = ('.pdf', '.docx', '.xlsx', '.csv', '.txt')


def sent_record(f, send):
    sent_to = f.field('sent_to', 'Recipient', 'Who received this version of the SOW?', max_len=160)
    how = f.choose('how', 'Sent by', list(HOW.items()), prompt='How did you send the reviewed SOW?')
    where = f.field('where', 'Sent to', 'Which address or location did you send it to? You can say “skip”.',
                    max_len=300, skip=True)
    when = f.field('sent_on', 'Date sent', 'When did you send it? Give the date, or say “today”.', parse=date_input)
    proof = None
    if f.state.get('attachments') or f.choose(
            'include_proof', 'Send proof', [(True, 'Attach proof'), (False, 'Skip')],
            prompt='You can attach your copy of the send confirmation here, or say “skip”.', upload=True):
        proof = f.uploaded('delivery_file', 'Send proof', FILES, 'Attach the proof that this version was sent.').pk
    return dict(action='sow_sent', version_id=send['version_id'], sent_to=sent_to, how=how, where=where or '',
                sent_on=when, proof_id=proof)


def response(f, desk, sent):
    client = f.field('client_name', 'Client representative', 'Who gave you this answer?', max_len=160)
    title = f.field('client_title', 'Client title', 'What’s their title? You can say “skip”.', skip=True, max_len=160)
    outcome = f.choose('result', 'Client’s answer', OUTCOMES, prompt='How did the client respond to this exact SOW?')
    channel = f.choose('channel', 'Received via', CHANNELS, prompt='How did the client give you their answer?')
    when = f.field('responded_at', 'Response time', 'When did they respond? Give a date and time, such as “today at 9am”.',
                   parse=past)
    note = f.field('note', 'Response details', 'What did the client say? Include any changes they requested.', max_len=4000)
    party = None
    if outcome == 'signed' and desk['parties']:
        party = f.choose('signatory_ref', 'Eligible signer', [(r['reference'], r['label']) for r in desk['parties']],
                         prompt='Who signed? Say “skip” if their eligibility hasn’t been established.', optional=True)
    proof = f.uploaded('reply_file', 'Client proof', FILES, 'Attach the client’s signed copy or their actual reply.')
    previous = desk.get('witness')
    return dict(action='witness', revision_id=desk['current_revision_id'], receipt_id=sent['receipt_id'],
                sent_id=sent['record_id'], predecessor_id=previous['id'] if previous else None, party_ref=party,
                client_name=client, **({'client_title': title} if title else {}), outcome=outcome,
                received_via=channel, responded_at=when, genuine=True, proof_ids=[proof.pk], note=note)


def apply(f, panel, action):
    case_id = f.state['case_id']
    desk = f.read(commercial.desk, case_id)
    send = desk['sow_send']
    version = panel['document_version_id']
    if (not version or send['version_id'] != version or not panel['proposal_id']
            or desk['current_revision_id'] != panel['proposal_id'] or desk['case_revision'] != panel['case_revision']):
        raise Unavailable('I couldn’t match this work to the current SOW. Check the latest costing and document review.')
    if panel['pdf_url'] and can(f.actor, f.case, 'document.read'):
        f.links.append(link('Download SOW', panel['pdf_url'], download=True))
    sent, previous = send['sent'], desk.get('witness')
    f.facts.append(('SOW version', f'#{version}'))
    if f.state.get('signed_copy'):
        f.facts.append(('Signed copy', 'The generated SOW PDF is separate from the client’s signed evidence. '
                        'Check the recorded client response for signature evidence.'))
    if sent:
        channel = sent['how_label'] or 'Factory receipt'
        f.facts.append(('Delivered version', f"{sent['to']} · {channel} · {sent['sent_on']}"))
        f.facts.append(('Delivery record', f"#{sent['record_id'] or sent['receipt_id']}"))
    if previous:
        f.facts.append(('Last client response', f"{previous['client_name']} · "
                        f"{previous['outcome'].replace('_', ' ')} · {previous['responded_at']}"))
    if action == 'sow_status':
        if not sent:
            f.facts.append(('Send', send['record_reason'] or 'Ready for you to record'))
        choices = []
        if desk['can_record'] and can(f.actor, f.case, 'evidence.add') and not panel['closure']:
            if send['can_record']:
                choices.append(SEND)
            if sent:
                choices.append(REPLY)
        return show(f, '\n'.join(f'{k} · {v}' for k, v in f.facts), suggestions=choices + ['Show costing'],
                    status='SOW delivery')
    require(f.actor, f.case, 'evidence.add')
    if not desk['can_record']:
        raise Unavailable('This project needs its authorised PM to record the send or the client’s answer.')
    if action == 'sow_sent':
        if not send['can_record']:
            raise Unavailable(send['record_reason'] or 'Check the SOW delivery status first.')
        body = sent_record(f, send)
        phrase = 'Confirm SOW sent'
        effect = 'You’re confirming that you already sent this exact version. I’ll record the send without sending another copy.'
        success = 'I recorded the SOW send. The client’s response is a separate step.'
    else:
        if not sent:
            raise Unavailable(send['record_reason'] or 'Record the actual SOW send first.')
        body = response(f, desk, sent)
        phrase = 'Confirm witnessed response'
        effect = ('Confirm only if this is the genuine response you received from the named client for this delivery. '
                  'The attached proof stays private.')
        if previous:
            effect += ' This becomes the latest answer and preserves the earlier record.'
        if body['outcome'] == 'changes_requested':
            effect += ' This reopens Costing for changes.'
        elif body['outcome'] == 'signed':
            effect += ' Signature verification and baseline approval still apply.'
        success = 'I recorded the client’s answer against this exact SOW delivery.'
    body.update(operation_key=f.state['request_key'], case_revision=desk['case_revision'])
    f.confirm(phrase, body, effect, durable=action == 'sow_reply')
    invoke(f.actor, commercial.command, case_id, body=body)
    return recorded(f, success, suggestions=[REPLY, STATUS] if action == 'sow_sent' else ['Show costing', STATUS])
