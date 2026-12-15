"""Human replies and their consequences for the exact delivered go-live report."""
from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.core.factory_api import go_live_replies as api
from apps.identity.services import can
from apps.workflows import factory, factory_go_live

from .chat_line_actions import recorded
from .chat_line_inputs import source_rows
from .chat_line_reviews import evidence, show, versions
from .chat_line_tools import Unavailable, invoke, past

CHECK = 'Show go-live replies'
REPLY = 'Record go-live reply'
WITHDRAW = 'Withdraw go-live reply'
REVISE = 'Revise go-live report'
LINK = 'Link go-live decline issue'
CANDIDATE = 'Prepare new release candidate'
FIX = 'Review go-live remediation'
COMPLETE = 'Complete go-live milestone'
ACTIONS = {
    'replies': r'(?:show|review|check) (?:the |my |this )?go live (?:client )?(?:repl(?:y|ies)|responses?|decline|milestone)',
    'reply': r'(?:record|log|capture|correct) (?:the |a )?(?:client(?: s)? )?(?:go live (?:client )?(?:reply|response|decline)|'
             r'(?:reply|response) to (?:the )?go live)',
    'withdraw_reply': r'withdraw (?:the |a )?(?:client )?go live (?:client )?(?:reply|response|decline)',
    'successor': r'(?:revise|redraft|prepare (?:a )?(?:new|revised)) (?:the |a )?go live report|prepare go live (?:v2|successor)',
    'decline_issue': r'(?:link|log|create) (?:the |a |an )?(?:go live decline issue|issue (?:for|to) (?:the )?go live decline)',
    'candidate': r'prepare (?:the |a )?new (?:go live |release )?candidate',
    'remediation': r'(?:review|confirm) (?:the )?(?:go live remediation|remediation handoff|release fix handoff)',
    'complete': r'(?:complete|confirm|record) (?:the |this )?go live milestone',
}
OUTCOMES = [('changes_requested', 'Requested changes', 'changes requested', 'changes'), ('declined', 'Declined')]
DECLINES = {'decline_issue': 'issues', 'candidate': 'new_candidates', 'remediation': 'review_options'}


def witness(f, roles, channels):
    return dict(role=f.choose('role', 'Recording as', [(key, key) for key in roles]),
                party=f.field('party', 'Respondent', 'Who actually gave the reply?', max_len=160),
                channel=f.choose('channel', 'Received via', [(key, key.replace('_', ' ').capitalize()) for key in channels]),
                responded_at=f.field('responded_at', 'Reply time', 'When was this received? Give the date and time in WAT.', parse=past))


def record_reply(f, panel, withdraw):
    choices = panel['corrections' if withdraw else 'capture']
    if not choices:
        raise Unavailable('I can’t find a delivered version that you can correct here.' if withdraw else
                          'Check the current delivery receipt, your recording role and any prior acceptance.')
    receipt = f.choose('receipt_id', 'Delivery', [(r['receipt_id'], f"Receipt #{r['receipt_id']}") for r in choices])
    opening = next(r for r in choices if r['receipt_id'] == receipt)
    previous = opening['previous_id']
    if previous:
        reply = next((r for r in panel['replies'] if r['id'] == previous), None)
        if not reply:
            raise Unavailable('The response has changed. Review the latest answer first.')
        f.facts.append(('Previous reply', describe(reply)))
    body = dict(**versions(panel), action='record_reply', receipt_id=receipt, previous_id=previous, attested=True)
    if withdraw:
        body['outcome'] = 'withdrawn'
        effect = 'You confirm this earlier reply was recorded incorrectly and you received the correcting evidence.'
        phrase = 'Confirm reply withdrawal'
        question = 'What was recorded incorrectly, and what supports this correction?'
    else:
        body['outcome'] = f.choose('result', 'Client response', OUTCOMES,
                                   prompt='What did the client say? A signed acceptance is a separate step.')
        effect = 'You confirm you received the actual client reply and checked its evidence for this go-live delivery.'
        phrase = 'Confirm go-live reply'
        question = 'What did they say, including any specific changes?'
    body.update(witness(f, opening['roles'], panel['channels']))
    body['note'] = f.field('note', 'Details', question, max_len=4000)
    upload = None
    if can(f.actor, f.case, 'evidence.add') and (f.state.get('attachments') or not panel.get('proofs') or
            f.choose('proof_mode', 'Proof', [('existing', 'Existing evidence'), ('pdf', 'Attach PDF')],
                     prompt='Choose existing evidence or attach a PDF copy of the actual reply.', upload=True) == 'pdf'):
        upload = dict(case_revision=panel['case_revision'], checked=True, purpose='correction' if withdraw else 'response',
                      upload_id=f.uploaded('proof', 'Checked PDF', ('.pdf',), 'Attach the checked reply PDF.').pk)
        effect += ' I’ll retain the checked PDF as evidence.'
    else:
        body['evidence_id'] = evidence(f, panel.get('proofs', []))
    f.confirm(phrase, [body, upload], effect, durable=bool(upload))
    pk = f.state['work_id']
    with transaction.atomic():
        if upload:
            proof = invoke(f.actor, api.reply_proof, pk, body=upload)
            body.update(evidence_id=proof['evidence_id'], case_revision=proof['case_revision'])
        invoke(f.actor, api.command, pk, body=body)
    return recorded(f, 'I recorded the correction and retained the earlier reply.' if withdraw else
                    'I recorded the reply on this delivery. Sign-off still requires its own evidence.', suggestions=[CHECK])


def describe(reply):
    parts = [f"Version #{reply['version_id']} · receipt #{reply['receipt_id']}", reply['outcome'].replace('_', ' ')]
    if reply['party']:
        parts.extend([reply['party'], reply['responded_at'], reply['note']])
    return ' · '.join(str(item) for item in parts if item)


def decline(f, action, panel, options):
    entries = options[DECLINES[action]]
    replies = {r['id']: r for r in panel['replies'] if r['outcome'] == 'declined'}
    pk = f.choose('reply_id', 'Client decline', [(r['reply_id'], describe(replies[r['reply_id']]))
                                                for r in entries if r['reply_id'] in replies],
                  empty='There’s no current client decline open to you for this step. Check the reply and your role.')
    item = next(r for r in entries if r['reply_id'] == pk)
    body = dict(**versions(panel), reply_id=pk)
    if action == 'decline_issue':
        rows = [(r['id'], r['label']) for r in item['existing_issues']]
        if item['owners']:
            rows.insert(0, (None, 'New linked record', 'new', 'create an issue'))
        existing = f.choose('issue_id', 'Issue', rows)
        body.update(action='link_decline_issue', existing_issue_id=existing, title=None, next_action=None, owner_id=None)
        if not existing:
            body.update(title=f.field('title', 'Issue title', 'What should the new issue be called?', max_len=240),
                        owner_id=f.choose('owner_id', 'Owner', [(r['id'], r['label']) for r in item['owners']], auto=False),
                        next_action=f.field('next_action', 'Next action', 'What should the owner investigate?', max_len=1000))
        question = 'How does this issue relate to the client’s decline?'
        phrase = 'Confirm issue link'
        effect = ('I’ll link this issue' if existing else 'I’ll create and link this assigned issue') + ' to the client’s decline.'
        success = 'I linked the issue to this decline. Resolution still needs actual fix evidence.'
    elif action == 'candidate':
        body.update(action='prepare_new_candidate', requirements_id=item['requirements_id'],
                    reference=f.field('reference', 'Candidate reference', 'What reference identifies the new release candidate?', max_len=160))
        f.facts.append(('Requirements', f"#{item['requirements_id']}"))
        question = 'Why is this new candidate needed?'
        phrase = 'Confirm new candidate'
        effect = 'I’ll prepare a separate release candidate. The issue fix, review and release checks still apply.'
        success = 'I prepared the new candidate for its own review and release checks.'
    else:
        body.update(action='review_remediation', previous_id=item['previous_id'],
                    destination_id=f.choose('destination_id', 'New candidate', [(r['id'], r['label']) for r in item['destinations']]),
                    role=f.choose('role', 'Reviewing as', [(r, r) for r in item['roles']]),
                    evidence_id=evidence(f, panel.get('proofs', [])))
        question = 'What fix did you check and why is the new candidate ready for release checks?'
        phrase = 'Confirm fix handoff'
        effect = 'You confirm reviewing the actual issue fix for this new candidate. Deployment needs separate authority.'
        success = 'I recorded your review of the issue fix and the handoff to the new candidate.'
    body['note'] = f.field('note', 'Reason', question, max_len=4000)
    f.confirm(phrase, body, effect)
    invoke(f.actor, api.command, f.state['work_id'], body=body)
    return recorded(f, success, suggestions=[CHECK])


def revise(f, row, panel, replies):
    if not replies:
        raise Unavailable('I need a current request for changes or reviewed withdrawal on the delivered report.')
    factory.access(f.actor, row.case, 'factory.manage', row.definition)
    _, data, _ = factory_go_live.source(row, f.actor, current=False)
    inputs = dict(data['inputs'])
    for reply in replies:
        f.facts.append(('Reply', describe(reply)))
    if inputs['template_id']:
        f.facts.append(('Retained template', f"#{inputs['template_id']}"))
    for key, kind in factory_go_live.KINDS.items():
        choices = source_rows(f, 'inputs.' + key)
        rows = [(r['id'], r['label']) for r in choices]
        if not inputs[key]:
            rows.append((None, 'Leave unspecified'))
        name = kind.replace('_', ' ')
        inputs[key] = f.choose(key, name.capitalize(), rows, auto=False,
                               prompt=f'Which version of the {name} should the revised report use?')
    body = dict(**versions(panel), inputs=inputs,
                reason=f.field('reason', 'Reason', 'What changed in these sources after the client reply?'))
    f.confirm('Confirm revised report', body, 'I’ll request a new version from these sources. It needs a fresh review and delivery.')
    invoke(f.actor, api.prepare_successor, row.pk, body=body)
    return recorded(f, 'The revised report was requested. I’ll keep this item open for its own review.', suggestions=[CHECK])


def complete(f, panel):
    row = panel['milestone']
    if row['recorded_id'] or not (row['acceptance_id'] and row['proof_ids'] and (row['configuration_id'] or row['can_confirm'])):
        raise Unavailable('This needs the current acceptance, independent completion evidence and a PMO decision or approved mapping.')
    body = dict(**versions(panel), acceptance_id=row['acceptance_id'])
    f.facts.append(('Accepted delivery', f"#{row['acceptance_id']}"))
    if row['configuration_id']:
        body.update(action='record_completion', configuration_id=row['configuration_id'])
        f.facts.append(('Mapped milestone', row['name']))
    else:
        body.update(action='confirm_and_complete',
                    name=f.field('name', 'Milestone', 'Which exact milestone was completed?', max_len=200),
                    note=f.field('note', 'PMO lead check', 'How did you verify that this milestone is complete?', max_len=4000))
    body['evidence_id'] = f.choose('evidence_id', 'Completion evidence',
                                   [(pk, f'Independent completion evidence #{pk}') for pk in row['proof_ids']], auto=False)
    f.confirm('Confirm go-live milestone', body, 'You confirm completion against this acceptance and independent proof. '
              'I’ll record the milestone and request its Finance handoff. Invoicing remains with Finance.')
    invoke(f.actor, api.milestone, f.state['work_id'], body=body)
    return recorded(f, 'I recorded the milestone. Finance handoff delivery still needs verification.', suggestions=[CHECK])


def apply(f, action, row):
    panel = f.read(api.detail, row.pk)
    if action in ('reply', 'withdraw_reply'):
        return record_reply(f, panel, action == 'withdraw_reply')
    if action == 'complete':
        return complete(f, panel)
    latest = factory_go_live.document(row)
    current = [r for r in panel['replies'] if latest and r['version_id'] == latest.pk and r['outcome'] in ('changes_requested', 'withdrawn')]
    if action == 'successor':
        return revise(f, row, panel, current)
    options = {}
    if any(r['outcome'] == 'declined' for r in panel['replies']):
        options = f.read(api.decline_options, row.pk)
        if versions(options) != versions(panel):
            raise Unavailable('The recorded decline changed during review. Open the latest replies again.')
    if action in DECLINES:
        if not options:
            raise Unavailable('There’s no current decline for this release.')
        return decline(f, action, panel, options)
    lines = [describe(r) for r in panel['replies']] or ['I found no current reply on this release.']
    suggestions = []
    if panel['finding']:
        lines.append(panel['finding'])
    if panel['capture']:
        suggestions.append(REPLY)
    if panel['corrections']:
        suggestions.append(WITHDRAW)
    if current and not panel['finding'] and can(f.actor, f.case, 'evidence.add'):
        try:
            factory.access(f.actor, f.case, 'factory.manage', row.definition)
        except PermissionDenied:
            pass
        else:
            suggestions.append(REVISE)
    if options.get('issues'):
        suggestions.append(LINK)
    if options.get('new_candidates'):
        suggestions.append(CANDIDATE)
    if panel['linked_issues'] and panel.get('proofs') and any(r['destinations'] for r in options.get('review_options', [])):
        suggestions.append(FIX)
    lines.extend(f"Decline #{r['reply_id']} · issue #{r['issue_id']}" for r in panel['linked_issues'])
    lines.extend(f"Fix reviewed · release record #{r['dossier_id']}" for r in panel['reviewed_handoffs'])
    milestone = panel['milestone']
    if milestone['recorded_id']:
        lines.append(f"Milestone recorded · {milestone['name']} · #{milestone['recorded_id']}")
    elif milestone['proof_ids'] and (milestone['can_confirm'] or milestone['configuration_id']):
        suggestions.append(COMPLETE)
    return show(f, '\n'.join(lines), suggestions=suggestions, status='Go-live replies')
