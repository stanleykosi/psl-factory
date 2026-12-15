"""Source-backed project lessons, decisions and commitments in Tola's chat."""
import re

from django.core.exceptions import PermissionDenied
from django.utils.dateparse import parse_datetime

from apps.core.evidence_access import public_evidence
from apps.core.factory_api import meeting_records as api, project_operations
from apps.pmo.models import ActionItem, MeetingActionLink, MeetingVersion

from .chat_line_tools import SKIP, ZONE, Unavailable, cache_read, command_text, display, invoke, normal, parse_when, past
from .chat_types import Reply, metric


SHOW = 'retro_show'
RECORD = 'retro_record'
REVISE = 'retro_revise'
CREATE = 'action_create'
FOLLOW = 'retro_action'
LINK = 'retro_link'
HEADINGS = {SHOW: 'Show project retrospective', RECORD: 'Record a project retrospective',
            REVISE: 'Revise project retrospective', CREATE: 'Create a project action',
            FOLLOW: 'Create a retrospective action', LINK: 'Link an action to the retrospective'}
CLOSURE = 'delivery-closure/v1'
SECTIONS = (('retro_well', 'What went well'), ('retro_issues', "What didn't"), ('retro_lessons', 'Lessons for next projects'))


def command(q):
    if re.search(r'\b(?:link|connect|attach) (?:an? |the |existing |this |project )*action to (?:the |this |a |project )*retrospective\b', q):
        return LINK
    found = re.search(r'\b(?:add|record|create|log|capture|raise|open) (?:an? |the |my |new )*'
                      r'(?:(retrospective|retro|project|meeting) )?(?:action(?: item)?|commitment)\b', q)
    if found:
        return FOLLOW if found[1] in ('retro', 'retrospective') or 'retrospective' in q else CREATE
    if re.search(r'\b(?:emergency|closure) retrospective\b', q):
        return ''
    found = re.search(r'\b(record|capture|write|log|start|add|create|edit|update|revise|correct|show|read|review|open|check|list)'
                      r' (?:me |an? |the |our |my |this |new )*(project )?(retrospectives?|retro|lessons learned)\b', q)
    if not found:
        return ''
    if found[1] in ('edit', 'update', 'revise', 'correct'):
        return REVISE
    if found[1] in ('show', 'read', 'review', 'open', 'check', 'list'):
        # Leave “review retrospective” with the emergency authorisation workflow.
        return SHOW if found[2] or found[3] != 'retrospective' else ''
    return RECORD


def access(action):
    if action in (RECORD, REVISE, LINK):
        return ['meeting.read', 'meeting.record']
    if action in (CREATE, FOLLOW):
        return ['meeting.read', 'action.manage']
    return ['meeting.read']


def plan(f, previous):
    q = normal(command_text(f.text))
    if f.raw.get('project') and normal(f.raw['project']) in ('this retrospective', 'the retrospective'):
        f.raw.pop('project')
    if f.raw.get('project') or not previous.get('case_id') or re.search(r'\b(?:another|different|other) project\b', q):
        return
    if previous.get('line') == CLOSURE:
        f.state['case_id'] = previous['case_id']
        return
    if previous.get('flow') != 'project':
        return
    f.state['case_id'] = previous['case_id']
    if (f.state['action'] in (SHOW, FOLLOW, LINK, REVISE) and previous.get('meeting_id')
            and not f.raw.get('retrospective_id') and not re.search(r'\b(?:another|different|other|list)\b', q)):
        f.state['meeting_id'] = previous['meeting_id']


def current(conversation, state):
    """A saved receipt names the exact version even after its original form has gone."""
    if not state.get('meeting_id'):
        return True
    cid, pk = state['case_id'], state['meeting_id']
    record = cache_read(conversation, ('retrospective', cid, pk),
                        lambda: invoke(conversation.actor, api.detail, cid, pk))
    return record['kind'] == 'retrospective' and record['version_id'] == state.get('meeting_version')


def _stamp(value):
    return parse_datetime(value).astimezone(ZONE).strftime('%d %b %Y, %H:%M WAT')


def _select(f, index):
    cid = f.state['case_id']
    pk = f.state.get('meeting_id')
    if not pk:
        rows = list(index['items'])
        page = index['next_page']
        # Pull only enough of the native picker to support the next chat page.
        while page and (len(rows) < (f.page + 2) * 6 or f.raw.get('retrospective_id')):
            more = f.read(api.collection, cid, query={'kind': 'retrospective', 'page': page})
            rows.extend(more['items'])
            page = more['next_page']
            if len(rows) >= 125:
                break
        choices = [(r['id'], f"{r['reference']} · v{r['version']} · {_stamp(r['occurred_at'])}", r['reference']) for r in rows]
        if not choices:
            return None
        if f.waiting != 'retrospective_id' and not f.raw.get('retrospective_id'):
            q = ' ' + normal(command_text(f.text)) + ' '
            match = [ref for _, _, ref in choices if len(normal(ref)) >= 3 and ' ' + normal(ref) + ' ' in q]
            if len(match) == 1:
                f.raw['retrospective_id'] = match[0]
        pk = f.choose('retrospective_id', 'Retrospective', choices,
                      prompt='Which project retrospective? Give its reference or the number shown.')
        f.facts.pop()
    row = f.read(api.detail, cid, pk)
    if row['kind'] != 'retrospective' or not row['current']:
        raise PermissionDenied
    f.state.update(meeting_id=pk, meeting_version=row['version_id'])
    f.facts.append(('Retrospective', f"{row['reference']} · v{row['version']}"))
    return row


def _next(index):
    return ([HEADINGS[REVISE]] if index['can_record'] else []) + (
        [HEADINGS[FOLLOW]] if index['can_manage_actions'] else []) + ([HEADINGS[LINK]] if index['can_record'] else [])


def _show(f, index, row):
    decisions = row['decisions']
    names = ', '.join(p['label'] for p in row['participants']) or 'No visible participants'
    lines = [f"{row['reference']} · v{row['version']} · {_stamp(row['occurred_at'])}", names, row['summary'],
             f"Meeting proof #{row['evidence_id']}"]
    for i, decision in enumerate(decisions, 1):
        lines.append(f"{i}. {decision['text']} · Proof #{decision['evidence_id']}")
    if not decisions:
        lines.append('No decisions recorded.')
    for action in row['actions']:
        at = action['current']
        owner = (at['owner'] or {}).get('label') or at['client_owner'] or 'No owner'
        due = _stamp(at['deadline']) if at['deadline'] else 'No deadline set'
        lines.append(f"{action['reference']} · {at['description']}\n{owner} · {due} · {at['status'].replace('_', ' ')}")
    if row['next_page']:
        lines.append('Showing the first 25 linked actions.')
    return Reply('\n\n'.join(lines), title=f.title, links=f.links, state=f.state, status='Current version',
                 metrics=[metric('Decisions', len(decisions)),
                          metric('Linked actions', str(len(row['actions'])) + ('+' if row['next_page'] else ''))],
                 suggestions=_next(index) + (['Show project actions'] if row['actions'] else []))


def _options(f):
    groups = ('participants', 'owners', 'proofs')
    rows = {key: {} for key in groups}
    for page in range(1, 6):
        data = f.read(api.options, f.state['case_id'], query={'page': page})
        for key in groups:
            rows[key].update({r['id']: r['label'] for r in data[key]})
        if not any(data['more_' + key] for key in groups):
            break
    if not rows['proofs']:
        raise Unavailable('The project has no available supporting record yet. Save the meeting notes or action evidence first.')
    return rows


def _proof(f, options, key='evidence_id', label='Supporting record', *, default=None):
    rows = [(pk, f'{name} · #{pk}', name) for pk, name in options['proofs'].items()]
    if default:
        rows = [(pk, title, name, 'same notes' if pk == default else '') for pk, title, name in rows]
    return f.choose(key, label, rows, auto=bool(default), prompt=f'Which project record supports {label.lower()}?'
                    + (' Say “same notes” to use the meeting proof.' if default else ''))


def _decisions(f, options, proof, row):
    existing = row['decisions'] if row else []
    prompt = 'What decisions did the meeting record? Separate decisions with | or say “skip” for none.'
    if existing:
        prompt += ' Say “keep current” to carry over the existing decisions and their exact evidence.'
    text = f.field('decisions', 'Decisions', prompt, max_len=100050, suggestions=(['Keep current'] if existing else []) + ['Skip'])
    f.facts.pop()
    if existing and normal(text) == 'keep current':
        for i, decision in enumerate(existing, 1):
            note = f"{decision['text']} · Proof #{decision['evidence_id']}"
            if decision.get('change_evidence_id'):
                note += f" · Change proof #{decision['change_evidence_id']}"
            f.facts.append((f'Decision {i}', note))
        return existing
    rows = [] if normal(text) in SKIP else [r.strip() for r in text.split('|')]
    if len(rows) > 50 or any(not r or len(r) > 2000 for r in rows):
        f.clear('decisions')
        f.ask('decisions', 'Use up to 50 decisions, each between 1 and 2,000 characters. ' + prompt)
    # Editing the decision list discards earlier per-decision evidence choices.
    if f.state.get('decision_text') != text:
        for key in list(f.values):
            if key.startswith('decision_proof_'):
                f.clear(key)
        f.state['decision_text'] = text
    if existing:
        f.facts.append(('Decisions replaced', 'Earlier decisions and links remain in the previous version only.'))
    if not rows:
        f.facts.append(('Decisions', 'None recorded'))
    result = []
    for i, text in enumerate(rows, 1):
        f.facts.append((f'Decision {i}', text))
        evidence = _proof(f, options, f'decision_proof_{i}', f'Decision {i} evidence', default=proof)
        result.append({'text': text, 'evidence_id': evidence})
    return result


def _sections(base, edits):
    """Patch the same named sections as the project form. Keep unedited and free-form notes intact."""
    labels = {normal(label): label for _, label in SECTIONS}
    source = {}
    other = []
    active = other
    for line in base.splitlines():
        if line.startswith('## '):
            name = labels.get(normal(line[3:]))
            if name:
                active = source.setdefault(name, [])
                continue
            active = other
            if normal(line[3:]) == 'other notes':
                continue
        active.append(line)
    sections = []
    for _, label, edit in edits:
        text = edit or '\n'.join(source.get(label, [])).strip()
        if text:
            sections.append(f'## {label}\n{text}')
    free = '\n'.join(other).strip()
    if free:
        sections.append('## Other notes\n' + free)
    return '\n\n'.join(sections)


def _summary(f, row):
    parts = [(key, name, f.raw.pop(key, '').strip()) for key, name in SECTIONS]
    if any(text for _, _, text in parts):
        if f.raw.get('summary'):
            f.ask('summary', 'Give the complete summary or the individual sections in one message. Which text should I use?')
        if any(re.search(r'^##\s', text, re.M) for _, _, text in parts):
            f.ask('summary', 'Send the full summary with its own section headings, or leave the headings out of each box.')
        before = f.values.get('summary') or (row['summary'] if row else '')
        if row and normal(before) == 'keep current':
            before = row['summary']
        f.clear('summary')
        f.raw['summary'] = _sections(before, parts)
    prompt = 'What went well, what didn’t, and what should change next time? Send the summary in your own words.'
    if row:
        prompt += ' Send the complete revised summary or say “keep current”.'
    text = f.field('summary', 'Summary', prompt, max_len=16000, suggestions=['Keep current'] if row else [])
    if row and normal(text) == 'keep current':
        text = row['summary']
    f.facts[-1] = ('New summary' if row else 'Summary', text)
    return text


def _save(f, index, row, options):
    cid = f.state['case_id']
    if not index['can_record']:
        raise PermissionDenied
    if row:
        reference = row['reference']
        if 'reference' in f.raw and f.raw.pop('reference') != reference:
            raise Unavailable('The reference stays with this retrospective. Record a new retrospective to use another reference.')
        # The native picker omits inactive participants and does not edit client
        # attendees. Do not silently remove either in a new version.
        old = MeetingVersion.objects.only('participant_ids', 'client_attendees').get(
            pk=row['version_id'], meeting_id=row['id'], meeting__case=f.case)
        if old.client_attendees or set(old.participant_ids) != {p['id'] for p in row['participants']}:
            raise Unavailable('I can’t carry every attendee into the new version. Check the project meeting record first.')
    else:
        reference = f.field('reference', 'Reference', 'What reference should this retrospective use?', max_len=160)
        if any(r['reference'] == reference for r in index['items']):
            f.clear('reference')
            f.ask('reference', 'That reference is in use. Give a new reference, or cancel and ask “Revise project retrospective”.')
    if row and f.waiting != 'held_at' and 'held_at' not in f.raw and 'held_at' not in f.values:
        occurred = row['occurred_at']
        f.facts.append(('Held at', _stamp(occurred)))
    else:
        occurred = f.field('held_at', 'Held at', 'When was the retrospective held? For example, yesterday at 3 pm WAT.',
                           parse=past)
    summary = _summary(f, row)
    if row and f.waiting != 'participants' and 'participants' not in f.raw and 'participants' not in f.values:
        participants = [p['id'] for p in row['participants']]
        f.facts.append(('Participants', ', '.join(p['label'] for p in row['participants']) or 'None recorded'))
    else:
        participants = f.several('participants', 'Participants', options['participants'].items())
    if row and f.waiting != 'evidence_id' and 'evidence_id' not in f.raw and 'evidence_id' not in f.values:
        evidence = row['evidence_id']
        label = options['proofs'].get(evidence, 'Previous meeting proof')
        f.facts.append(('Meeting notes', f'{label} · #{evidence}'))
    else:
        evidence = _proof(f, options, label='Meeting notes')
    decisions = _decisions(f, options, evidence, row)
    body = dict(revision=index['revision'], reference=reference, kind='retrospective', occurred_at=occurred,
                purpose=row['purpose'] if row else 'Project retrospective', summary=summary, participant_ids=participants,
                decisions=decisions, evidence_id=evidence, meeting_id=row['id'] if row else None)
    effect = ('I’ll append this version and preserve every earlier one.' if row else 'I’ll save this project retrospective.')
    f.confirm('Confirm retrospective revision' if row else 'Confirm project retrospective', body,
              effect + ' This leaves project scope, action owners and the closure decision unchanged.')
    result = invoke(f.actor, api.record, cid, body=body)
    state = dict(flow='project', action=SHOW, case_id=cid, meeting_id=result['id'], meeting_version=result['version_id'])
    return Reply(f"I saved {result['reference']} · v{result['version']}. It now has {len(decisions)} recorded "
                 f"decision{'s' if len(decisions) != 1 else ''}. Check the closure inputs before using this version.",
                 title=f.title, status='Version saved', links=f.links, state=state,
                 suggestions=[HEADINGS[SHOW]] + ([HEADINGS[FOLLOW]] if index['can_manage_actions'] else []))


def _create(f, index, row, options):
    if not index['can_manage_actions']:
        raise PermissionDenied
    cid = f.state['case_id']
    reference = f.field('reference', 'Action reference', 'What reference should I use for this new action?', max_len=160)
    description = f.field('description', 'Action', 'What exactly needs doing?', max_len=1000)
    owner = f.choose('owner_id', 'Owner', list(options['owners'].items()), optional=True, auto=False,
                     prompt='Who will own the action? Say “skip” to leave it unassigned.')
    due = f.field('due_date', 'Deadline', 'When is it due? Give a date and time, or say “skip” for no deadline.',
                  parse=parse_when, skip=True, suggestions=['Skip'])
    why = f.field('reason', 'Reason', 'What is the reason for this commitment?', max_len=4000)
    proof = _proof(f, options, label='Action evidence', default=row['evidence_id'] if row else None)
    body = dict(revision=index['revision'], reference=reference, description=description, owner_id=owner,
                due_at=due, evidence_id=proof, reason=why, meeting_id=row['id'] if row else None)
    f.confirm('Confirm new action', body, 'I’ll create an open project action' +
              (' linked to this retrospective.' if row else ' without a meeting link.') +
              ' The owner still needs to complete it.')
    item = invoke(f.actor, api.create_action, cid, body=body)
    state = dict(flow='project', action='details', case_id=cid, item_id=item['id'])
    return Reply(f"I recorded {item['reference']} as an open action." +
                 (' It is linked to the retrospective.' if row else ''),
                 title=f.title, status='Action created', links=f.links, state=state, suggestions=['Show this action'])


def _link(f, index, row, options):
    if not index['can_record']:
        raise PermissionDenied
    cid = f.state['case_id']
    linked = MeetingActionLink.objects.filter(meeting_id=row['id']).values('item_id')
    public = public_evidence(f.case.evidence.all()).values('pk')
    actions = ActionItem.objects.filter(case=f.case, current__evidence_id__in=public).exclude(pk__in=linked)
    items = list(actions.select_related('current').order_by('-pk')[:120])
    f.state['items'] = [[item.pk, item.current_id] for item in items]
    choices = [(item.pk, f'{item.reference} · {item.current.description[:120]}', item.reference) for item in items]
    pk = f.choose('item', 'Action', choices, auto=False,
                  empty='I couldn’t find an available unlinked action. Create the action first.')
    item = f.read(project_operations.action, cid, pk)
    f.facts[-1] = ('Action', f"{item['reference']} · {item['current']['description']}")
    body = dict(revision=index['revision'], action_id=pk, evidence_id=_proof(f, options, label='Link evidence',
                                                                            default=row['evidence_id']))
    f.confirm('Confirm action link', body, 'I’ll link this existing action to the retrospective. Its owner and deadline stay unchanged.')
    invoke(f.actor, api.link_action, cid, row['id'], body=body)
    return Reply('I linked the existing action. Its owner, deadline and status are unchanged.', title=f.title,
                 status='Action linked', state=dict(flow='project', action=SHOW, case_id=cid, meeting_id=row['id'],
                                                    meeting_version=row['version_id'], item_id=pk),
                 links=f.links, suggestions=[HEADINGS[SHOW], 'Show this action'])


def apply(f):
    action = f.state['action']
    index = f.read(api.collection, f.state['case_id'], query={'kind': 'retrospective'})
    row = None
    if action not in (RECORD, CREATE):
        row = _select(f, index)
        if not row:
            return Reply('I couldn’t find a project retrospective with visible meeting notes.', title=f.title,
                         status='No retrospective', state=f.state, links=f.links,
                         suggestions=[HEADINGS[RECORD]] if index['can_record'] else [])
    if action == SHOW:
        return _show(f, index, row)
    options = _options(f)
    if action in (RECORD, REVISE):
        return _save(f, index, row, options)
    if action == LINK:
        return _link(f, index, row, options)
    if action in (CREATE, FOLLOW):
        return _create(f, index, row, options)
    raise PermissionDenied
