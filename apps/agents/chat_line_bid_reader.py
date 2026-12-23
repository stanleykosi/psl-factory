"""A privately uploaded bid can be read once, then checked or corrected before intake."""
import re

from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.factory_api import received_bids
from apps.pmo import rfp_fresh_intake, rfp_intake_context as context

from .chat_line_tools import cases, command_text, display, file_for, invoke, normal, parse_when, past
from .chat_types import Reply, link

READ = 'Read this bid document'
PATTERN = (r'\b(?:read|extract|scan|analyse|analyze|summari[sz]e|parse) '
           r'(?:(?:the|a|an|this|my|new|attached|uploaded|incoming|details|from|for|in) )*'
           r'(?:bid|rfp)(?: (?:document|file|details))?\b')
FIELDS = {'project_name': 'Project', 'reference': 'Bid reference', 'prospect_name': 'Prospect',
          'deadline': 'Deadline', 'submission_method': 'Submit by', 'submission_target': 'Submit to',
          'contacts': 'Contacts', 'requirements': 'Requirements'}
INSTRUCTIONS = ('prospect_name', 'submission_method', 'submission_target')


def command(text):
    text = normal(command_text(text))
    return bool(re.search(PATTERN + r'(?:$| (?:please|for (?:me|intake)|to log|and log it)$)', text))


def may_open_link(conversation, state):
    """A project conversation keeps only the link to this actor’s exact new intake."""
    from apps.core.models import Audit
    return Audit.objects.filter(case_id=state['case_id'], actor=conversation.actor,
                                case__tenant=conversation.case.tenant, case__synthetic=conversation.case.synthetic,
                                action=rfp_fresh_intake.ACTION, data__intake=state['receipt_id']).exists()


def read(f, upload):
    """A reading can propose only bid facts, never an organisation, time received, grant or decision."""
    if 'bid_reading' not in f.state:
        f.confirm('Confirm bid reading', [upload.pk, upload.sha256, f.state['authority']],
                  'I’ll ask the configured model to extract bid details from this document and quote the source. '
                  'This step does not register a bid or contact anyone.', durable=True)
        data = invoke(f.actor, received_bids.read_document, body={}, files={'document': file_for(upload)})
        f.state['bid_reading'] = [upload.pk, upload.sha256, data]
        f.confirmation = ''
    pk, sha, data = f.state['bid_reading']
    if [pk, sha] != [upload.pk, upload.sha256]:
        raise PermissionDenied
    found = {key: data[key] for key in FIELDS if data.get(key)}
    if found:
        lines = ['Here’s what I found. Check the quoted words before using these suggestions.']
        for key, item in found.items():
            value = item['value']
            if key == 'deadline' and not item['time_stated']:
                value = value[:10] + ' · time missing'
            if key == 'submission_method':
                value = dict(context.METHODS)[value]
            lines.append(f"{FIELDS[key]} · {display(value)}\n“{display(item['quote'])}”")
        if 'contacts' in found or 'requirements' in found:
            lines.append('I can include the contacts and requirements in the intake note.')
        lines.append('Use these suggestions, enter the details yourself or cancel. Nothing has been registered.')
        answer = f.choose('bid_choice', 'Bid details',
                          [('use', 'Use these details', 'use suggestions'), ('type', 'Enter manually', 'manual')],
                          prompt='\n'.join(lines), auto=False)
        if answer == 'use' and not f.state.get('bid_applied'):
            f.state['bid_applied'] = True
            for key in ('reference', 'project_name', *INSTRUCTIONS, 'deadline'):
                if key not in found or key in f.values or key == 'deadline' and not found[key]['time_stated']:
                    continue
                f.raw.setdefault(key, found[key]['value'])
            notes = [f"{FIELDS[key]} · {found[key]['value']}" for key in ('contacts', 'requirements') if key in found]
            if notes and 'note' not in f.values:
                f.raw.setdefault('note', '\n'.join(notes))
    elif not f.state.get('manual_reader'):
        f.state['manual_reader'] = True
        issue = ('I couldn’t extract readable text from this file.' if data['status'] == 'unreadable' else
                 'The bid reader is unavailable.' if data['status'] == 'unavailable' else
                 'I couldn’t verify any details against the wording in this file.')
        f.ask('bid_continue', issue + ' You can enter the details yourself. I haven’t registered a bid.',
              suggestions=['Enter manually', 'Cancel'])


def optional_details(f, body):
    entered = set(f.raw) | set(f.values)
    if 'note' in entered:
        body['note'] = f.field('note', 'Intake note', 'What note belongs on this intake? Say “skip” to omit it.',
                               skip=True, max_len=4000) or ''
    if not entered.intersection(INSTRUCTIONS):
        return
    name = f.field('prospect_name', 'Prospect', 'What prospect name appears in the source? Or say “skip”.',
                   skip=True, max_len=160) if 'prospect_name' in entered else None
    method = target = None
    if 'submission_method' in entered or 'submission_target' in entered:
        method = f.choose('submission_method', 'Submit via', context.METHODS, auto=False, optional=True,
                          prompt='How does the source say to submit? Choose Skip if this is unknown.')
        if method and method != 'not_stated':
            target = f.field('submission_target', 'Submit to', 'What destination does the source give? Or say “skip”.',
                             skip=True, max_len=320, suggestions=['Skip'])
        elif 'submission_target' in f.raw or f.values.get('submission_target'):
            f.clear('submission_target')
            f.facts.append(('Destination', 'Omitted because the method is unknown or not stated'))
    try:
        fields = context.validate(context.SourceContext(name, method, target), True)
    except ValidationError as exc:
        key = 'submission_target' if target else 'prospect_name'
        f.clear(key)
        f.ask(key, ' '.join(exc.messages) + ' Type the corrected source detail or say “skip”.', suggestions=['Skip'])
    if fields.recorded:
        body.update({key: getattr(fields, key) for key in INSTRUCTIONS if getattr(fields, key)})
        body['context_attested'] = 'on'


def capture(f, authority):
    if f.state.get('authority', authority.pk) != authority.pk:
        raise PermissionDenied
    f.case = f.conversation.case
    f.state.update(case_id=str(f.case.pk), authority=authority.pk)
    f.facts.append(('Organisation', authority.tenant))
    if (not f.waiting or f.waiting in ('bid', 'reference', 'line')) and command(f.text):
        f.state['read_bid'] = True
    upload = f.uploaded('bid', 'Original bid', ('.docx', '.pdf'),
                        'Attach the original Word or PDF bid. Say “Read this bid document” if you want me to suggest details.')
    if f.state.get('read_bid'):
        read(f, upload)
    reference = f.field('reference', 'Bid reference', 'What reference appears on this bid?', max_len=160,
                        suggestions=[] if f.state.get('read_bid') else [READ])
    name = f.field('project_name', 'Project name', 'What should I call the new project?', max_len=160)
    received = f.field('received_at', 'Received (WAT)', 'When did it arrive? For example, “today at 09:15” or “now”.',
                       parse=past)

    def deadline(raw):
        return {'unknown': 'unknown', 'not stated': 'not_stated'}.get(normal(raw)) or parse_when(raw)

    prompt = 'When is the bid due? Give its date and time in Lagos, or say “not stated” or “unknown”.'
    if f.state.get('bid_applied'):
        draft = f.state['bid_reading'][2].get('deadline')
        if draft and not draft['time_stated']:
            prompt = (f"The bid gives {draft['value'][:10]} without a time. What exact date and time can you verify? "
                      'Say “unknown” to leave this open.')
    due = f.field('deadline', 'Deadline (WAT)', prompt, parse=deadline, suggestions=['Not stated', 'Unknown'])
    body = dict(authority=authority.pk, start_key=f.state['request_key'], reference=reference, project_name=name,
                received_at=received, deadline_status=due if due in ('unknown', 'not_stated') else 'stated')
    if body['deadline_status'] == 'stated':
        body['deadline_at'] = due
    optional_details(f, body)
    phrase = 'Confirm bid'
    effect = 'I’ll create a separate project and keep the original as a private bid receipt.'
    if body.get('context_attested'):
        phrase = 'Confirm bid and instructions'
        effect += ' Confirm only if the customer name and submission instructions shown below appear in this exact source.'
    else:
        effect += ' You may add a prospect, submission method, submission target or note before confirming.'
    f.confirm(phrase, body, effect, durable=True)
    from .chat_operations import EXTERNAL_RESERVATION, begin_effect
    original = file_for(upload)
    begin_effect(EXTERNAL_RESERVATION, f.conversation.case_id)
    receipt = invoke(f.actor, received_bids.record, body=body, files={'document': original})
    case_id = receipt['case_id']
    if f.conversation.scope != 'department' or not cases(f.conversation).filter(pk=case_id).exists():
        return Reply('I registered the bid in a separate project. Open the receipt there to continue with PM assignment.',
                     state={'flow': 'bid_link', 'case_id': case_id, 'receipt_id': receipt['receipt_id']},
                     title='Bid received', status='Recorded', links=[link('Open bid receipt', f'/received-bids/{case_id}')])
    return Reply(f'I recorded {reference} in {name}. The next step is to assign the project manager for costing.',
                 state={'flow': 'bid_receipt', 'case_id': case_id, 'receipt_id': receipt['receipt_id']},
                 title='Bid received', status='Recorded', links=[link('Open bid', f'/received-bids/{case_id}')],
                 suggestions=['Assign a bid manager', 'Show received bid document'])
