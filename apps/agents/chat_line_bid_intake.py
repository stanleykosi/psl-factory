"""The current received bid lives on a project, even before Costing opens."""
import re

from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.factory_api import bid_responses, received_bids
from apps.identity.services import can
from apps.pmo import rfp

from .chat_line_tools import Unavailable, file_for, invoke, parse_when, past
from .chat_types import Reply, link

TEAMS = 'Show bid team inputs'
REQUEST = 'Record bid team request'
BLOCK = 'Record blocked bid input'
INPUT = 'Record bid team input'
DOCUMENT = 'Show received bid document'
REPLACE = 'Replace bid document'
HEADINGS = {'bid_teams': TEAMS, 'team_request': REQUEST, 'team_block': BLOCK, 'team_input': INPUT,
            'bid_document': DOCUMENT, 'replace_bid': REPLACE}
PATTERNS = {
    'bid_teams': r'(?:show|check|review|list) (?:the |my |this )?(?:bid|rfp) (?:team )?(?:inputs?|contributors|team requests|estimates)',
    'team_request': r'(?:record|log|capture) (?:a |the )?(?:bid|rfp) team (?:input )?request',
    'team_block': r'(?:record|log|capture) (?:a |the )?blocked (?:bid|rfp) (?:team )?input',
    'team_input': r'(?:record|log|add|capture|update) (?:a |the )?(?:bid|rfp) team (?:input|reply|estimate)',
    'bid_document': (r'(?:show|check|review|read|download|export) (?:the |this |my )?(?:received |original )?(?:bid|rfp) '
                     r'(?:document|file|receipt|instructions)|(?:download|export) (?:the |this )?(?:received|original) (?:bid|rfp)'),
    'replace_bid': r'(?:replace|correct|update) (?:the |this |my )?(?:received |original )?(?:bid|rfp) (?:document|file)',
}


def command(q):
    # A received bid lives on the project. Only an existing response can be
    # selected by a work number. More specific response commands stay separate.
    if not re.search(r'\bwork (?:item )?\d+\b', q) and re.search(
            r'\b(?:(?:show|check|review|inspect|list|find|view|open|where is|how is|what s|what is) '
            r'(?:me |the |this |my |our |all |current |received |pending |status of |progress of )*(?:bids?|rfps?)'
            r'(?: progress| status| details| going| overview)?|(?:bid|rfp) (?:progress|status))(?: (?:for|in|on) .+)?$', q):
        return 'bid_document'
    return next((key for key, pattern in PATTERNS.items() if re.search(r'\b(?:' + pattern + r')\b', q)), '')


def result(f, answer, *, options=(), read=False):
    state = f.state if read else dict(flow='project', action=f.state['action'], case_id=f.state['case_id'])
    return Reply(answer, title=f.title, status='Bid' if read else 'Recorded', state=state,
                 links=f.links, suggestions=list(options))


def document(f, replace):
    cid = f.state['case_id']
    info = f.read(received_bids.document, cid)
    receipt = f.read(received_bids.receipt, cid, info['intake_id'])
    if not receipt['current']:
        raise Unavailable('This intake has been superseded. Open the latest version of the bid.')
    f.facts.extend([('Bid', f"{receipt['reference']} · v{receipt['number']}"),
                    ('Original file', receipt['original']['filename']), ('Received', receipt['received_at']),
                    ('Deadline', receipt['deadline_at'] or receipt['deadline_status'].replace('_', ' '))])
    if not replace:
        instructions = receipt['customer_instructions'] or {}
        for key, label in (('prospect_name', 'Client'), ('submission_method', 'Submit via'), ('submission_target', 'Submit to')):
            if instructions.get(key):
                f.facts.append((label, instructions[key]))
        if receipt['note']:
            f.facts.append(('Intake note', receipt['note']))
        for event in receipt['replacements'][:5]:
            f.facts.append(('Replaced', f"{event['by']} · {event['replaced_at']} · {event['reason']}"))
        if info['reason']:
            f.facts.append(('Replacement', info['reason']))
        f.links.append(link('Original file', receipt['original']['download_url'], download=True))
        choices = ([REPLACE] if info['allowed'] else []) + [TEAMS]
        return result(f, '\n'.join(f'{k} · {v}' for k, v in f.facts), options=choices, read=True)
    if not info['allowed']:
        raise Unavailable(info['reason'] or 'I can’t replace this version now. Check the current bid and your assignment.')
    upload = f.uploaded('bid_file', 'New file', ('.docx', '.pdf'), 'Attach the correct bid as Word or PDF for this project.')
    body = dict(intake=str(receipt['id']), reason=f.field('reason', 'Reason', 'Why is the original document being replaced?', max_len=4000))
    deadline = f.field('deadline', 'New deadline', 'What is the new deadline in WAT? Say “skip” to retain the current deadline.',
                       skip=True, parse=parse_when)
    if deadline:
        body['deadline_at'] = deadline
    f.confirm('Confirm bid replacement', body, 'I’ll make this the current bid document. I’ll keep the earlier file and reason in history.',
              durable=True)
    updated = invoke(f.actor, received_bids.replace_document, cid, body=body, files={'document': file_for(upload)})
    return Reply('I recorded the replacement as a new version. The original remains in the bid history.',
                 state=dict(flow='bid_receipt', case_id=cid, receipt_id=updated['receipt_id']), title=f.title,
                 status='Recorded', links=f.links, suggestions=[DOCUMENT, TEAMS])


def days(value):
    if not re.fullmatch(r'\d{1,9}(?:\.\d{1,3})?', value):
        raise ValueError
    return value


def requests_allowed(f):
    try:
        current = rfp.root(f.case)
        rfp.ensure_open(current)
        return (can(f.actor, f.case, 'rfp.prepare')
                and rfp.current_assignment(current, metadata_only=True).pm_id == f.actor.pk)
    except (PermissionDenied, ValidationError):
        return False


def apply(f):
    action = f.state['action']
    if action in ('bid_document', 'replace_bid'):
        return document(f, action == 'replace_bid')
    cid = f.state['case_id']
    rows = f.read(bid_responses.team_inputs, cid)
    current = {row['team']: row for row in rows['items']}
    available = [(r['team'], r['team']) for r in rows['team_status'] if r['status'] != 'received']
    contribute = {row['team']: row['proofs'] for row in rows['choices']}
    request = requests_allowed(f)
    if action == 'bid_teams':
        choices = [REQUEST, BLOCK] if request and available else []
        if contribute:
            choices.append(INPUT)
        for team in rows['team_status']:
            name = team['team']
            item = current.get(name)
            note = (team['request'] or {}).get('summary')
            line = team['status'].replace('_', ' ')
            if item:
                estimate = item['person_days']
                line += ' · ' + (f'{estimate} person-days' if estimate is not None else 'person-days unknown')
                note = item['summary']
            f.facts.append((name, line + (' · ' + note if note else '')))
        return result(f, '\n'.join(f'{k} · {v}' for k, v in f.facts), read=True, options=choices)
    if action in ('team_request', 'team_block'):
        if not request or not available:
            raise Unavailable('The assigned project manager can record requests for teams still missing from this intake.')
        blocked = action == 'team_block'
        body = dict(revision=rows['revision'], intake_id=rows['intake_id'], team=f.choose('team_key', 'Team', available),
                    blocked=blocked, summary=f.field('summary', 'Block' if blocked else 'Request',
                    'What is blocking the reply?' if blocked else 'What did you request from the team?', max_len=4000))
        f.confirm('Confirm team block' if blocked else 'Confirm team request', body,
                  'I’ll record what already happened. This step does not contact the team.')
        invoke(f.actor, bid_responses.request_team_input, cid, body=body)
        return result(f, 'I recorded the block.' if blocked else 'I recorded the request. The team’s reply is still outstanding.',
                      options=[TEAMS])
    if not contribute:
        raise Unavailable('Your current role doesn’t include recording a team estimate on this bid.')
    name = f.choose('team_key', 'Team', [(key, key) for key in contribute])
    body = dict(revision=rows['revision'], team=name, attested=True,
                source_party=f.field('party', 'Source', 'Who provided the actual contribution?', max_len=160),
                received_at=f.field('received_at', 'Received at', 'When did it arrive? Give a date and time in WAT.', parse=past),
                summary=f.field('summary', 'Contribution', 'What did the team report?', max_len=4000),
                person_days=f.field('effort_person_days', 'Person-days', 'How many person-days were reported? '
                                    'Say “unknown” if absent, or enter the actual value including zero.', skip=True, parse=days))
    if f.state.get('attachments'):
        body['upload_id'] = f.uploaded('proof', 'Team proof', ('.pdf',), 'Attach the team’s actual PDF.').pk
    else:
        body['evidence_id'] = f.choose('evidence_id', 'Proof', [
            (r['id'], f"{r['kind'].replace('_', ' ')} · v{r['version']} · #{r['id']}") for r in contribute[name]
        ], prompt='Choose the original evidence or attach the actual team PDF.', auto=False, upload=can(f.actor, f.case, 'evidence.add'),
            empty='I need original evidence for this team. Attach the received PDF if available.')
    f.confirm('Confirm team input', body, 'You confirm this matches the team’s actual contribution to this bid. '
              'The new entry becomes current and retains earlier versions.', durable='upload_id' in body)
    invoke(f.actor, bid_responses.record_team_input, cid, body=body)
    return result(f, 'I recorded the team contribution and its source.', options=[TEAMS])
