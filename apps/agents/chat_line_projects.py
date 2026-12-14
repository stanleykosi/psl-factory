"""Project records that are actionable even before a production work item exists."""
import re

from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.factory_api import bid_assignments, project_operations as api
from apps.core.workbench import granted
from apps.identity.factory_access import project_cases
from apps.identity.services import visible_cases
from apps.pmo import rfp_assignment_queue
from apps.pmo.models import ActionItem

from . import chat_line_bid_intake, chat_line_bid_prices, chat_line_retrospective, chat_line_support, chat_line_workbook
from .chat_line_closure import FINANCE, FINANCE_CHECK, FINANCE_TITLE
from .chat_line_inputs import project
from .chat_line_tools import Unavailable, cache_read, cases, command_text, invoke, normal, parse_when
from .chat_types import Reply, metric


OPTIONS = {'start': 'Start action', 'assign': 'Assign action', 'complete': 'Complete action',
           'reassign': 'Reassign action', 'cancel': 'Cancel action', 'reopen': 'Reopen action'}
MILESTONE = 'milestone'
ASSIGN_BID = 'assign_bid'
HEADINGS = {ASSIGN_BID: 'Assign a bid manager', MILESTONE: 'Complete a milestone', 'details': 'Project actions', **OPTIONS, **FINANCE_TITLE,
            **chat_line_support.PROJECT, **chat_line_bid_intake.HEADINGS, **chat_line_bid_prices.TITLE,
            **chat_line_workbook.HEADINGS, **chat_line_retrospective.HEADINGS}
FINANCE_ACTIONS = set(FINANCE_TITLE) | set(chat_line_bid_prices.TITLE)


def command(q, persona='tola'):
    if persona == 'chidi':
        price = chat_line_bid_prices.finance_command(q)
        if price:
            return price
    if persona == 'tola':
        retro = chat_line_retrospective.command(q)
        if retro:
            return retro
        tracker = chat_line_workbook.command(q)
        if tracker:
            return tracker
    bid = chat_line_bid_intake.command(q)
    if bid:
        return bid
    support = chat_line_support.command(q)
    if support:
        return support
    finance = re.search(r'\b(confirm|check|review|show) (?:the |this )?(?:complete |finance |project )*'
                        r'(?:milestone (?:notifications|inventory)|finance closure|closure inventory)\b', q)
    if finance:
        return FINANCE if finance[1] == 'confirm' else FINANCE_CHECK
    if re.search(r'\b(?:assign (?:the |a |this )?(?:received )?(?:bid|rfp)|assign (?:the |a )?(?:pm|project manager) '
                 r'(?:to|for) (?:the |a |this )?(?:bid|rfp)|bids (?:waiting for|needing) (?:assignment|a manager))\b', q):
        return ASSIGN_BID
    if re.search(r'\b(?:complete|finish|record|mark|close)\s+(?:(?:the|a|this|project|completed) )*milestone\b', q):
        return MILESTONE
    found = re.search(r'\b(start|assign|complete|reassign|cancel|reopen|show|check|list|review|find)\s+'
                      r'(?:(?:the|me|an|my|a|this|project|meeting|open) )*actions?(?: item)?\b', q)
    if found:
        return found[1] if found[1] in OPTIONS else 'details'
    return ''


def candidates(conversation, action, *, exact=None):
    if action in chat_line_bid_prices.TITLE:
        if conversation.persona != 'chidi':
            raise PermissionDenied
        return chat_line_bid_prices.finance_cases(conversation)
    if action == ASSIGN_BID:
        actor = conversation.actor
        possible = cases(conversation).filter(pk__in=project_cases(actor).values('pk'))
        if exact:
            possible = possible.filter(pk__in=exact)
        authorised = []
        bids = rfp_assignment_queue.bids().filter(case__in=possible).order_by('-pk')
        for bid in bids[:rfp_assignment_queue.PAGE_SIZE]:
            try:
                rfp_assignment_queue.assignment_scope(actor, bid.case)
            except (PermissionDenied, ValidationError):
                continue
            if exact or not rfp_assignment_queue.assignment_state(bid)[0]:
                authorised.append(bid.case_id)
        return possible.filter(pk__in=authorised).order_by('title', 'pk')
    permission = 'milestone.complete' if action == MILESTONE else 'meeting.read'
    if action in chat_line_support.PROJECT:
        permission = 'delivery.read'
    permissions = ['delivery.finance_confirm', 'delivery.read'] if action in FINANCE_TITLE else [permission]
    if action in chat_line_bid_intake.HEADINGS:
        possible = cases(conversation).filter(pk__in=granted(conversation.actor, ['rfp.read']).values('pk'))
        return possible.filter(rfpcase__current_intake__isnull=False).order_by('title', 'pk')
    if action in chat_line_workbook.HEADINGS:
        permissions = chat_line_workbook.access(action)
    if action in chat_line_retrospective.HEADINGS:
        permissions = chat_line_retrospective.access(action)
    permitted = granted(conversation.actor, permissions)
    return cases(conversation).filter(pk__in=visible_cases(conversation.actor).values('pk')).filter(
        pk__in=permitted.values('pk')).order_by('title', 'pk')


def plan(f, previous):
    action = command(normal(command_text(f.text)), f.conversation.persona)
    f.state.update(action=action)
    if action in chat_line_retrospective.HEADINGS:
        return chat_line_retrospective.plan(f, previous)
    if action in chat_line_bid_prices.TITLE:
        return chat_line_bid_prices.plan(f, previous)
    if action in chat_line_workbook.HEADINGS:
        if (previous.get('case_id') and not f.raw.get('project') and (
                previous.get('action') in chat_line_workbook.HEADINGS or previous.get('line') == 'pmo-issues/v1')):
            f.state['case_id'] = previous['case_id']
        return
    same_dossier = ((action in FINANCE_TITLE and previous.get('action') in FINANCE_TITLE) or
                    (action in chat_line_support.PROJECT and (previous.get('action') in chat_line_support.PROJECT
                                                            or previous.get('line') == 'delivery-handover/v1')))
    if (action in chat_line_bid_intake.HEADINGS and previous.get('case_id') and not f.raw.get('project')
            and (previous.get('flow') == 'bid_receipt' or previous.get('action') in chat_line_bid_intake.HEADINGS
                 or previous.get('line') in ('commercial/v1', 'rfp-response/v1'))):
        f.state['case_id'] = previous['case_id']
    elif same_dossier and not f.raw.get('project'):
        if previous.get('case_id'):
            f.state['case_id'] = previous['case_id']
        if previous.get('values', {}).get('dossier_id'):
            f.values['dossier_id'] = previous['values']['dossier_id']
            f.pins['dossier_id'] = previous['pins']['dossier_id']
    elif action == ASSIGN_BID:
        if previous.get('flow') == 'bid_receipt' and not f.raw.get('project'):
            f.state['case_id'] = previous['case_id']
        if normal(f.raw.get('project')) in ('bid', 'the bid', 'this bid', 'the rfp', 'this rfp'):
            f.raw.pop('project')
    elif action == MILESTONE:
        name = re.search(r'\bmilestone\s+([^;\n]+?)(?:\s+for\s+|$|;)', f.text, re.I)
        if name and not re.match(r'(?:for|complete|as|on|now|today|please)\b', name[1], re.I):
            f.raw.setdefault('name', name[1].strip(' .“”"'))
    elif previous.get('flow') == 'project' and previous.get('item_id') and not f.raw.get('project'):
        f.state.update(item_id=previous['item_id'], case_id=previous['case_id'])


def item_rows(case):
    return ActionItem.objects.filter(case=case, current__isnull=False).select_related('current').order_by('-pk')


def current(conversation, state):
    if state.get('action') not in HEADINGS or (conversation.persona != 'tola' and state['action'] not in FINANCE_ACTIONS):
        return False
    cid = state.get('case_id')
    keys = [cid] if cid else state.get('option_cases', [])
    if not keys:
        return False
    rows = cache_read(conversation, ('project', state['action'], tuple(keys)),
                      lambda: list(candidates(conversation, state['action'], exact=keys).filter(pk__in=keys)))
    if len(rows) != len(keys):
        return False
    if state.get('bid_id'):
        from apps.core.factory_api import bid_pricing
        bid = bid_pricing.finance_work(conversation.actor, state['bid_id'])
        if not bid or str(bid.case_id) != cid or state['action'] not in chat_line_bid_prices.TITLE:
            return False
    if state.get('assignment_id'):
        record = invoke(conversation.actor, bid_assignments.detail, cid)
        if (record['assignment'] or {}).get('id') != state['assignment_id']:
            return False
    if state.get('milestone_id'):
        data = invoke(conversation.actor, api.milestone, cid, state['milestone_id'])
        if data['name'] != state['name']:
            return False
    if state.get('items'):
        records = item_rows(rows[0]).filter(pk__in=[r[0] for r in state['items']])
        if sorted([r.pk, r.current_id] for r in records) != sorted(state['items']):
            return False
    if state.get('meeting_id') and not chat_line_retrospective.current(conversation, state):
        return False
    if state.get('item_id'):
        api.load_action(conversation.actor, cid, state['item_id'])
    return rows[0]


def proof(f, choices, can_upload, *, milestone=False):
    if f.state.get('attachments'):
        if not can_upload:
            raise PermissionDenied
        upload = f.uploaded('proof', 'Evidence', ('.pdf',), 'Attach the exact PDF supporting this change.')
        return {'upload_id': upload.pk, 'checked': True}
    prompt = 'Which project record supports this?'
    if can_upload:
        prompt += ' You can also attach the original PDF.'
    selected = f.choose('evidence_id', 'Evidence', [(r['id'], r['label']) for r in choices],
                        auto=False, prompt=prompt, upload=can_upload,
                        empty='Attach the original supporting PDF.' if can_upload else 'Add a supporting project record before continuing.')
    return {'evidence_id' if milestone else 'evidence': selected}


def complete_milestone(f):
    cid = f.state['case_id']
    name = f.field('name', 'Milestone', 'Which exact milestone was completed? Use the name on the agreed project plan.', max_len=200)
    panel = f.read(api.milestone_options, cid, query={'name': name})
    if not panel['can_complete']:
        holds = {'baseline_required': 'I can’t confirm the signed baseline for this project. Check the agreement before recording completion.',
                 'proof_required': 'This milestone needs a completion record or an authorised PDF upload.',
                 'name_in_use': 'That milestone is already on record. Give me another name or ask Finance to check its handoff.'}
        raise Unavailable(holds.get(panel['hold'], 'This project is not ready for milestone completion.'))
    body = dict(name=name, revision=panel['revision'], **proof(f, panel['proofs'], panel['can_attach_pdf'], milestone=True))
    f.confirm('Confirm completion', body, 'Confirm only if you checked this milestone against its supporting evidence. '
              'I’ll record completion and queue the handoff to Finance. Invoicing remains separate.', durable='upload_id' in body)
    row = invoke(f.actor, api.record_milestone, cid, body=body)
    return Reply(f'I recorded {row["name"]} and queued its handoff to Finance. '
                 'Invoice preparation can begin once Finance receives the handoff.',
                 state=dict(flow='project', action=MILESTONE, case_id=cid, name=row['name'], milestone_id=row['id']),
                 title=f.title, status='Handoff queued', links=f.links, suggestions=['Show my work'])


def item(f, operation):
    cid = f.state['case_id']
    pk = f.state.get('item_id')
    if not pk:
        records = list(item_rows(f.case)[:120])
        f.state['items'] = [[row.pk, row.current_id] for row in records]
        choices = [(r.pk, f'{r.reference} · {r.current.description[:100]}', r.reference) for r in records]
        if f.waiting != 'item':
            text = ' ' + normal(f.text) + ' '
            found = [c for c in choices if c[2] and ' '+normal(c[2])+' ' in text]
            if len(found) == 1:
                f.raw['item'] = found[0][1]
        pk = f.choose('item', 'Action', choices, prompt='Which project action? Give the reference or its number below.')
        f.facts.pop()
        f.state['item_id'] = pk
        f.state.pop('items', None)
    panel = f.read(api.action, cid, pk)
    row = panel['current']
    owner = (row['owner'] or {}).get('label') or row['client_owner'] or 'Unassigned'
    label = f"{panel['reference']} · {row['description']}"
    f.facts.extend([('Action', label), ('Current owner', owner)])
    if operation == 'details':
        due = row['deadline'] or 'No deadline recorded'
        return Reply(f'{label}\n{owner} · {due}', title=f.title, state=f.state, status=row['status'].replace('_', ' ').title(),
                     links=f.links, metrics=[metric('Timing', row['timing'].replace('_', ' ').title())],
                     suggestions=[OPTIONS[action] for action in panel['operations'] if action in OPTIONS])
    if operation not in panel['operations']:
        raise Unavailable('This transition is not available for this action, current owner and status.')
    body = dict(operation=operation, revision=panel['revision'], action_revision=row['revision'])
    if operation in ('assign', 'reassign'):
        body['owner'] = f.choose('owner_id', 'New owner', [(p['id'], p['label']) for p in panel['owners']
                                 if operation != 'reassign' or p['id'] != (row['owner'] or {}).get('id')], auto=False)
    if operation == 'assign':
        body['due_at'] = f.field('due_date', 'Deadline', 'When is it due? Give the date and time or say “skip”.',
                                 parse=parse_when, skip=True, suggestions=['Skip'])
    body['reason'] = f.field('reason', 'Reason', 'Why are you making this change?', max_len=4000)
    body.update(proof(f, panel['evidence'], panel['can_attach_pdf']))
    f.confirm('Confirm action', [pk, body], f'I’ll record “{OPTIONS[operation]}” on this action. '
              'Confirm only if you’ve checked the supporting record.', durable='upload_id' in body)
    result = invoke(f.actor, api.update_action, cid, pk, body=body)
    return Reply(f"I updated {result['reference']}. The action is now {result['current']['status'].replace('_', ' ')}.",
                 title=f.title, status='Recorded', links=f.links,
                 state=dict(flow='project', action='details', case_id=cid, item_id=pk),
                 suggestions=['Show this action'])


def assign_bid(f):
    from .chat_line_actions import scope

    cid = f.state['case_id']
    data = f.read(bid_assignments.detail, cid)
    bid = data['bid']
    if data['assignment']:
        raise Unavailable('A project manager is already assigned to this bid. Check costing for the next step.')
    if not data['nominees']:
        raise Unavailable('The bid needs an eligible project manager. Check the current PMO team and appointments.')
    f.facts.append(('Bid', bid['reference']))
    if bid['deadline']:
        f.facts.append(('Deadline', bid['deadline']))
    role = f.choose('role', 'Assigning as', [(r, r) for r in data['roles']])
    nominees = []
    for person in data['nominees']:
        load = person['open_projects']
        label = person['label'] + (f" · {load} open project{'s' if load != 1 else ''}" if load is not None else '')
        nominees.append((person['id'], label, person['label']))
    candidate = f.choose('owner_id', 'Project manager', nominees, auto=False,
                         prompt='Who should take responsibility for this bid and its costing?')
    body = dict(intake=bid['intake_id'], revision=bid['revision'], role=role, candidate=candidate,
                reason=f.field('reason', 'Reason', 'Why are you making this assignment?', max_len=4000))
    f.confirm('Confirm assignment', body,
              'I’ll assign this bid, grant the project access that comes with the appointment and request costing in their name.')
    assignment = invoke(f.actor, bid_assignments.assign, cid, body=body)
    work = scope(f.conversation).filter(case=f.case, definition='commercial/v1', actor_id=candidate).order_by('-pk').first()
    if work:
        return Reply('The project manager is assigned. I found the costing work for this project.',
                     state=dict(flow='track', work_id=work.pk, line=work.definition, case_id=cid),
                     status='Manager assigned', title=f.title, work_id=work.pk, refresh=True, links=f.links,
                     suggestions=['Check progress'])
    return Reply('The manager is assigned. I can’t verify an open costing item for them yet. Check the assignment and costing inputs.',
                 state=dict(flow='project', action=ASSIGN_BID, case_id=cid, assignment_id=assignment['id']),
                 status='Manager assigned', title=f.title, links=f.links, suggestions=['Show my work'])


def apply(f):
    action = f.state['action']
    if action not in HEADINGS or (f.conversation.persona != 'tola' and action not in FINANCE_ACTIONS):
        raise PermissionDenied
    f.title = HEADINGS[action]
    cid = f.state.get('case_id')
    options = candidates(f.conversation, action, exact=[cid] if cid else None)
    if action == ASSIGN_BID and not options.exists():
        return Reply('I couldn’t find a bid waiting for an assignment in your current PMO scope.',
                     title=f.title, status='No bid to assign', suggestions=['Log a received bid', 'Show my work'])
    project(f, None, rows=options)
    if action in chat_line_retrospective.HEADINGS:
        return chat_line_retrospective.apply(f)
    if action in chat_line_workbook.HEADINGS:
        return chat_line_workbook.apply(f)
    if action in chat_line_bid_prices.TITLE:
        return chat_line_bid_prices.finance(f)
    if action in chat_line_bid_intake.HEADINGS:
        return chat_line_bid_intake.apply(f)
    if action in chat_line_support.PROJECT:
        return chat_line_support.contract(f)
    if action in FINANCE_TITLE:
        from .chat_line_closure import finance
        return finance(f)
    if action == ASSIGN_BID:
        return assign_bid(f)
    if action == MILESTONE:
        return complete_milestone(f)
    return item(f, action)
