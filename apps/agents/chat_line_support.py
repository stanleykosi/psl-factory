"""Contract choice before work starts, handover review, and distinct Support reply authority."""
import re

from django.core.exceptions import PermissionDenied
from django.http import Http404

from apps.core.factory_api import corrections, delivery, reviews, support_contract, support_replies
from apps.documents import design_review
from apps.documents.contracts import digest
from apps.identity.services import require
from apps.workflows import factory_handover
from apps.workflows.models import HumanTask

from .chat_line_inputs import date_input, source_rows
from .chat_line_tools import Unavailable, invoke
from .chat_types import Reply


CONTRACT = 'Show support terms'
TERMS = 'Set support terms'
RECEIVE = 'Confirm contractual support receipt'
PROJECT = {'support_contract': CONTRACT, 'support_terms': TERMS, 'support_receive': RECEIVE}
REPLIES = 'Show support replies'
RECORD = 'Record support reply'
CORRECT = 'Correct handover sources'


def command(q):
    match = re.search(r'\b(show|check|review|set|record|edit|update|save|choose) (?:the |this )?(?:contractual )?'
                      r'support (?:terms|contract|route)\b', q)
    if match:
        return 'support_contract' if match[1] in ('show', 'check', 'review') else 'support_terms'
    if re.search(r'\bconfirm (?:the )?(?:contractual |pm |project )?support (?:receipt|received|handover receipt)\b', q):
        return 'support_receive'
    return ''


def contract(f):
    cid = f.state['case_id']
    choices = f.read(delivery.overview, cid)['support_dossiers']
    dossier = f.choose('dossier_id', 'Project delivery', [(r['id'], r['reference']) for r in choices])
    data = f.read(support_contract.read, cid, dossier)
    action = f.state['action']
    terms, signed = data['terms'], data['contract']
    f.facts.append(('Route', data['state'].replace('_', ' ')))
    if signed:
        f.facts.append(('Signed contract', f"SOW #{signed['sow_id']} · signature #{signed['signed_id']}"))
    if terms:
        f.facts.append(('Current terms', 'Support required' if terms['required'] else 'Direct handover'))
        for key, label in (('timing', 'When'), ('starts_on', 'Starts'), ('duration', 'Duration')):
            if terms[key]:
                f.facts.append((label, terms[key]))
    if data['receipt']:
        f.facts.append(('Confirmed by', f"{data['receipt']['by']} · {data['receipt']['at']}"))
    if data['hold']:
        f.facts.append(('Hold', data['hold']))
    if action == 'support_contract':
        options = ([RECEIVE] if data['can_confirm'] else []) + ([TERMS] if data['can_edit'] else [])
        for tracker in data['trackers']:
            f.facts.append(('Tracker', tracker['state'] + (f" · {tracker['count']} recorded" if tracker['count'] is not None else '')))
            for issue in tracker['items'][:10]:
                f.facts.append((issue['reference'], f"{issue['status']} · {issue['description']}"))
        return Reply('\n'.join(f'{k} · {v}' for k, v in f.facts), state=f.state, title=f.title, status='Support terms',
                     suggestions=options, links=f.links)
    if action == 'support_terms':
        if not data['can_edit'] or not signed:
            raise Unavailable(data['hold'] or 'This step needs the assigned PM or PMO lead and a current signed contract.')
        needed = f.choose('required', 'Contractual support', [(True, 'Support required', 'yes'),
                                                              (False, 'Direct handover', 'no')],
                          prompt='What does the signed contract require after handover?')
        body = dict(action='terms', revision=data['revision'], **signed, required=needed)
        if needed:
            when = f.field('starts_on', 'Start date', 'When does Support begin? Say “skip” for a contractual trigger instead.',
                           parse=date_input, skip=True)
            timing = f.field('timing', 'Start terms', 'What event or timing is specified in the contract?' +
                             (' Say “skip” if the date is sufficient.' if when else ''), max_len=1000, skip=bool(when))
            duration = f.field('duration', 'Duration', 'How long does the contract provide for Support?', max_len=1000)
            body.update(starts_on=when, duration=duration)
            if timing:
                body['timing'] = timing
        phrase = 'Confirm support terms'
        effect = ('I’ll save this route against the signed contract. This may start or resume the related handover and closure '
                  'checks. Only confirm after reviewing the contract.')
    else:
        if not data['can_confirm'] or not terms:
            raise Unavailable(data['hold'] or 'No contractual Support receipt is ready for your confirmation.')
        body = dict(action='receive', revision=data['revision'], terms_id=terms['id'])
        phrase = 'Confirm actual support receipt'
        effect = 'As PMO you confirm that Support actually received this handover under these contract terms.'
    f.confirm(phrase, body, effect)
    result = invoke(f.actor, support_contract.change, cid, dossier, body=body)
    state = dict(flow='project', action=action, case_id=cid, values={'dossier_id': dossier},
                 pins={'dossier_id': f.pins['dossier_id']})
    return Reply('I recorded the contractual Support receipt.' if action == 'support_receive' else
                 'I saved the Support route. Check the handover to see which steps are now ready.',
                 state=state, title=f.title, status='Recorded', links=f.links,
                 suggestions=([RECEIVE] if result['can_confirm'] else []) + [CONTRACT])


def replies(f, record):
    from .chat_line_actions import recorded
    from .chat_line_responses import witness
    from .chat_line_reviews import evidence, show, versions

    pk = f.state['work_id']
    panel = f.read(support_replies.options, pk)
    rows = panel['receipts']
    if not record:
        lines = []
        for item in rows:
            status = item['status'] or 'No reply recorded'
            lines.append(f"{item['recipient']} · {item['recorded_at']} · {status}")
            reply = item['reply']
            if reply:
                lines.append(f"{reply['party']} · {reply['channel']} · {reply['responded_at']}\n{reply['note']}")
                lines.extend('Gap · ' + detail for detail in reply['gaps'])
        return show(f, '\n'.join(lines) or 'I found no delivered handover open to you for recording a reply.',
                    suggestions=[RECORD] if panel['can_record'] and panel['proofs'] else [], status='Support replies')
    if not panel['can_record'] or not panel['proofs']:
        raise Unavailable('I need a current Support delivery, an authorised recording role and visible reply evidence.')
    selected = f.choose('receipt_id', 'Support receipt', [(r['id'], f"{r['recipient']} · {r['recorded_at']} · #{r['id']}")
                                                          for r in rows])
    receipt = next(r for r in rows if r['id'] == selected)
    if receipt['previous_id']:
        f.facts.append(('Earlier reply', f"{receipt['status']} · #{receipt['previous_id']}"))
    status = f.choose('result', 'Support response', [('received', 'Received'), ('gaps', 'Gaps remain', 'gaps')],
                      prompt='Did Support confirm receipt, or report gaps?')
    body = dict(**versions(panel), receipt_id=selected, previous_id=receipt['previous_id'], status=status,
                **witness(f, panel['roles'], panel['channels']))
    if status == 'gaps':
        body['gaps'] = f.field('gaps', 'Gaps', 'List each gap on its own line, up to 10 items of 400 characters each.',
                               parse=gaps, max_len=4010).splitlines()
    body.update(evidence_id=evidence(f, panel['proofs']),
                note=f.field('note', 'Reply details', 'What did Support actually tell you?', max_len=4000))
    f.confirm('Confirm support reply', body, 'You’re recording a verifiable reply from Support as its authorised recorder. '
              'The earlier receipt and any previous replies are retained.')
    invoke(f.actor, support_replies.record_reply, pk, body=body)
    return recorded(f, 'I recorded the reply against the exact Support delivery.', suggestions=[REPLIES])


def gaps(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not 1 <= len(lines) <= 10 or any(len(line) > 400 for line in lines):
        raise ValueError
    return '\n'.join(lines)


def review_packet(actor, work):
    """A draft reader is distinct from a recipient who can see only their own delivery."""
    panel = factory_handover.projection(actor, work)
    report = {'contract': panel['contract_state'], 'replies': bool(panel['reply_roles'] and panel['receipts']),
              'can_correct': bool(panel['can_correct'] and not panel['contract_state']),
              'source_id': work.source_head_id,
              'document': None, 'choices': []}
    version = panel['document']
    if not version:
        return report
    try:
        require(actor, work.case, 'document.read')
        design_review.sources_for(work.case, version)
    except (PermissionDenied, Http404):
        return report
    report['document'] = {'id': version.pk, 'title': version.document.title, 'version': version.number,
                          'sections': version.payload['sections'], 'sha256': version.payload_sha256}
    if panel['can_review']:
        task = HumanTask.objects.filter(version=version, status='open').first()
        if task:
            report['choices'] = [key.split(':')[0] for key, _ in design_review.possible_verdicts(actor, work.case, task)
                                 if key.endswith(':0')]
    return report


def review(f, action, work):
    from .chat_line_actions import VERDICTS, recorded
    from .chat_line_reviews import decision, show, versions

    packet = review_packet(f.actor, work)
    f.state['handover_preview'] = digest(packet)
    doc = packet['document']
    publication = f.read(delivery.support_publication, work.pk)
    if action == 'support_sources':
        if not packet['can_correct']:
            raise Unavailable('Resolve any outstanding publication or check the Support contract before correcting the package.')
        inputs = {}
        for key in factory_handover.FIELDS:
            title = 'Document template' if key == 'template_id' else key.replace('_', ' ').capitalize()
            options = [(r['id'], r['label']) for r in source_rows(f, 'inputs.' + key)]
            inputs[key] = f.choose(key, title, options, auto=False)
        body = dict(**versions(publication), line=work.definition, source={'inputs': inputs},
                    reason=f.field('reason', 'Reason', 'What changed in this handover and why?'))
        f.confirm('Confirm handover correction', body, 'I’ll save these reviewed sources for a new handover check. '
                  'Any prior receipts stay with their original version.')
        invoke(f.actor, corrections.correct, work.pk, body=body)
        return recorded(f, 'I saved the corrected sources for a fresh handover check.', suggestions=['Continue work', 'Review handover'])
    if action in VERDICTS:
        if not doc or action not in packet['choices']:
            raise Unavailable('This exact handover needs an open review assigned to your current role.')
        f.facts.append(('Document', f"{doc['title']} · v{doc['version']} · #{doc['id']}"))
        f.facts.extend((s['heading'], s['text']) for s in doc['sections'])
        body = dict(**versions(publication), kind='document', version_id=doc['id'], verdict=action,
                    note=f.field('note', 'Review note', 'What did you check on this exact handover?'))
        decision(f, action, body, packet)
        invoke(f.actor, reviews.review, work.pk, body=body)
        return recorded(f, 'I recorded your decision on the exact handover draft.', suggestions=['Review handover'])
    lines, choices = [], []
    if packet['contract']:
        lines.append('Contract route · ' + packet['contract'].replace('_', ' '))
        choices.append(CONTRACT)
    receipt = f.read(delivery.support_receipt, work.pk)
    if receipt['document']:
        doc = receipt['document']
    if doc:
        lines.append(f"{doc['title']} · v{doc['version']}")
        lines.extend(s['heading'] + '\n' + s['text'] for s in doc['sections'])
    choices.extend(v.title() + ' handover' for v in packet['choices'])
    if publication['can_publish']:
        choices.append('Publish support handover')
    if not packet['contract'] and any(r['can_acknowledge'] for r in receipt['receipts']):
        choices.append('Acknowledge handover')
    if packet['replies']:
        choices.append(REPLIES)
    if packet['can_correct']:
        choices.append(CORRECT)
    return show(f, '\n\n'.join(lines) or 'No current handover document is available for your review.',
                suggestions=choices, status='Support handover')
