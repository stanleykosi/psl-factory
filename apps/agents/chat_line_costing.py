"""The PM's Costing stations. Drafts are proposals until the person checks and confirms them."""
import re
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.factory_api import commercial_decisions, sow
from apps.documents.contracts import digest
from apps.identity.services import require
from apps.pmo import commercial_stations as stations
from apps.pmo.rate_card import RUNNING_COSTS

from . import chat_line_sow
from .chat_line_actions import VERDICTS, recorded
from .chat_line_inputs import date_input
from .chat_line_reviews import decision, show, versions
from .chat_line_tools import Unavailable, display, invoke, match_choice, normal
from .chat_types import link


ACTIONS = {
    **chat_line_sow.ACTIONS,
    'draft_scope': r'(?:propose|draft|suggest|write) (?:a |the |this )?(?:project |bid )?scope',
    'draft_estimates': r'(?:propose|draft|suggest|prepare) (?:the |an |this )?(?:team |project )?estimates?',
    'draft_milestones': r'(?:propose|draft|suggest) (?:the |some )?(?:project )?milestones',
    'draft_overview': r'(?:propose|draft|suggest|write|redraft) (?:the |an? )?(?:sow|statement of work)(?: overview)?',
    'scope': r'(?:save|record|enter|edit|update) (?:the |a )?(?:project |bid )?scope',
    'estimates': r'(?:save|record|enter|edit|update|adjust|revise) (?:the |an )?(?:team |project )?estimates?',
    'milestones': r'(?:save|record|enter|edit|update) (?:the |new )?(?:project )?milestones',
    'billing_split': r'(?:save|record|enter|edit|update|set|propose) (?:the |a )?billing (?:split|stages)',
    'overview': r'(?:save|record|enter|edit|update) (?:the |an? )?(?:sow|statement of work) overview',
    'bid_price': r'prepare (?:the |a )?bid price',
    'bid_outcome': r'record (?:the |a |this )?bid (?:outcome|result|decision)',
    'rates': r'(?:show|review|check) (?:the |my )?(?:project|role) rates?',
    'request_rate': r'(?:request|change) (?:the |a |an? new )?(?:project|role) rate',
    'approve_rate': r'approve (?:the |a )?(?:project |role )?rate(?: request)?',
    'return_rate': r'return (?:the |a )?(?:project |role )?rate(?: request)?',
    'withdraw_rate': r'withdraw (?:the |my )?(?:project |role )?rate(?: request)?',
    'discount': r'(?:show|review|check) (?:the )?(?:proposal (?:discount|price)|client discount|price breakdown)',
    'record_discount': r'(?:record|add|save) (?:the |a )?(?:proposal |client )?discount',
    'approve_discount': r'approve (?:the |a )?below floor discount',
    'approvals': r'(?:show|review|check) (?:the |my )?(?:proposal|commercial) approvals?',
    'approve': r'approve (?:the |this )?(?:proposal|sow|commercial terms)',
    'return': r'return (?:the |this )?(?:proposal|sow|commercial terms)',
    'reject': r'reject (?:the |this )?(?:proposal|sow|commercial terms)',
    'preview': r'(?:show|read|review|check|download) (?:me )?(?:the |my |this )?'
               r'(?:costing|proposal|sow|statement of work|project scope|estimates?|billing split)',
}
LABELS = {'scope': 'Scope', 'estimates': 'Estimates', 'milestones': 'Milestones', 'billing_split': 'Billing split',
          'overview': 'Overview', 'bid_price': 'Bid price', 'bid_outcome': 'Bid outcome'}
SCOPE_FIELDS = (('design_deliverables', 'Design deliverables'), ('development_deliverables', 'Development deliverables'),
                ('modules', 'Modules'), ('out_of_scope', 'Out of scope'))


def rows(text):
    return [s.strip() for s in re.split(r'[\n;]+', text) if s.strip()]


def titled(text):
    result = []
    for item in rows(text):
        title, description = re.split(r'\s*[:–—|]\s*|\s+-\s+', item, maxsplit=1)
        if not title.strip() or not description.strip():
            raise ValueError
        result.append(dict(title=title.strip(), description=description.strip()))
    return result


def milestones(text):
    items = []
    for row in rows(text):
        match = re.fullmatch(r'(.+?)\s*[:|]\s*(?:weeks?\s+)?(\d{1,2})\s*(?:to|through|[-–])\s*(\d{1,2})', row, re.I)
        if not match:
            raise ValueError
        items.append(dict(name=match[1].strip(), start_week=int(match[2]), end_week=int(match[3])))
    return items


def split(text):
    items = []
    for row in rows(text):
        name, percent, trigger = re.split(r'\s*[:|]\s*', row, maxsplit=2)
        items.append(dict(name=name, percent=percent.rstrip('%'), trigger=trigger))
    return items


def estimate_rows(text, names):
    result = []
    for row in rows(text):
        parts = re.fullmatch(r'(.+?)(?:\s*[:|]\s*|\s+)(\d{1,3})\s*(?:people\s+)?(?:x|×|for|\*)\s*'
                             r'(\d{1,4}(?:\.\d{1,3})?)(?:\s+days?(?:\s+each)?)?(?:\s*[:|]\s*(.+))?', row, re.I)
        if not parts:
            raise ValueError
        role = match_choice(parts[1], [(k, name, k) for k, name in names.items()])
        if not role or int(parts[2]) < 1 or Decimal(parts[3]) <= 0 or any(r['role_key'] == role[0] for r in result):
            raise ValueError
        result.append(dict(role_key=role[0], people=int(parts[2]), days_each=parts[3],
                           proposed_by='person', reason=parts[4] or ''))
    if not result:
        raise ValueError
    return result


def costs(text, labels):
    amounts = [v.strip() for v in re.split(r'[,;\n]', text)]
    if normal(text) in ('all zero', 'no running costs'):
        amounts = ['0'] * len(labels)
    if len(amounts) != len(labels) or any(not stations.MONEY.fullmatch(v) for v in amounts):
        raise ValueError
    return dict(zip(labels, amounts))


def render(name, items, names=None):
    if not items:
        return 'None'
    if name == 'roles':
        return '\n'.join(f"{names[r['role_key']]} · {r['people']} × {r['days_each']} days each" +
                         (f" · {r['reason']}" if r.get('reason') else '') for r in items)
    if name == 'running_costs':
        return '\n'.join(f'{label} · {items.get(key) or "Missing"}' for key, label in names.items())
    if name == 'milestones':
        return '\n'.join(f"{r['name']} · weeks {r['start_week']}–{r['end_week']}" for r in items)
    if name == 'billing_stages':
        return '\n'.join(f"{r['name']} · {r['percent']}% · {r['trigger']}" for r in items)
    if name == 'out_of_scope':
        return ' · '.join(items)
    return '\n'.join(f"{r['title']} · {r['description']}" for r in items)


def series(f, base, name, title, parser, prompt, *, names=None, optional=False, suggested=()):
    """A submitted edit replaces just this named series, keeping other checked entries."""
    if name in base and name not in f.raw and name not in f.values and f.waiting != name:
        f.values[name] = base[name]
    entries = f.field(name, title, prompt, parse=parser, skip=optional, max_len=6000,
                      suggestions=list(suggested) + (['Skip'] if optional else [])) or []
    f.facts[-1] = (title, render(name, entries, names))
    return entries


def narrative(f, kind, base):
    result = dict(source_ids=base.get('source_ids', []), drafted_by_agent=bool(base.get('drafted_by_agent')))
    groups = SCOPE_FIELDS
    if kind == 'overview':
        for key, label, limit in (('brief', 'Cover brief', 300), ('overview', 'Overview', 3000)):
            if base.get(key) and key not in f.raw and key not in f.values:
                f.values[key] = base[key]
            result[key] = f.field(key, label, f'What should I put in the {label.lower()}?', max_len=limit)
        groups = (('objectives', 'Objectives'),)
    for key, label in groups:
        optional = key == 'design_deliverables' or key == 'development_deliverables' and bool(result['design_deliverables'])
        parser = rows if key == 'out_of_scope' else titled
        prompt = f'{label} · give one per line' + (' using “title: description”' if parser == titled else '') + '.'
        if optional:
            prompt += ' You can say “skip” if there are none.'
        result[key] = series(f, base, key, label, parser, prompt, optional=optional)
    return result


def estimates(f, panel, base):
    names = {r['key']: r['name'] for r in panel['roles']}
    running = {r['key']: r['label'] for r in panel['running_cost_labels']}
    if not names:
        raise Unavailable(panel['roles_problem'] or 'There are no eligible rate-card roles on this project.')
    if any(row['role_key'] not in names for row in base.get('roles', [])):
        base.pop('roles')
    if any(not base.get('running_costs', {}).get(key) for key in running):
        base.pop('running_costs', None)
    role_rows = series(f, base, 'roles', 'Estimates', lambda text: estimate_rows(text, names),
                       'Which roles, people and days per person? Give one per line, such as “Developer: 2 x 10”.\n'
                       'Available roles · ' + ', '.join(names.values()), names=names)
    values = series(f, base, 'running_costs', 'Running costs', lambda text: costs(text, running),
                    'Give each cost as a number in this order, separated by commas. Use 0 only where confirmed.\n' +
                    '\n'.join(f'{n}. {label}' for n, label in enumerate(running.values(), 1)) +
                    '\nIf every amount is zero, say “all zero”.', names=running)
    parts = series(f, base, 'milestones', 'Milestones', milestones,
                   'Give one milestone per line with its start and end weeks, e.g. “Design: 1–3”. '
                   'Say “skip” to add milestones later.', optional=True)
    result = dict(roles=[{k: row[k] for k in ('role_key', 'people', 'days_each', 'reason', 'proposed_by') if k in row}
                         for row in role_rows],
                  running_costs={k: values.get(k, '') for k, _ in RUNNING_COSTS}, milestones=parts,
                  milestones_drafted_by_agent=bool(base.get('milestones_drafted_by_agent') and parts == base.get('milestones')))
    return result


def billing_split(f, panel):
    if panel['split_locked']:
        raise Unavailable('Approval has already started for this proposal. A revised proposal can carry a new split.')
    rows = panel['suggested_billing_stages']
    prompt = 'Give one stage per line in the form “name: percentage: trigger”. The percentages must add up to 100%.'
    if rows:
        prompt += '\nSuggested triggers, with percentages for you to supply\n' + '\n'.join(
            f"{r['name']} · {r['trigger']}" for r in rows)
    stages = series(f, {}, 'billing_stages', 'Billing stages', split, prompt)
    level = f.choose('price_level', 'Price level', [(p, p.title()) for p in stations.PRICE_LEVELS])
    return dict(billing_stages=stages, price_level=level)


def use_draft(f, panel, kind):
    """Draft once in the worker. Human edits and the eventual save use that exact proposal."""
    if 'proposal' not in f.state:
        body = dict(kind=kind, **versions(panel))
        f.confirm('Confirm draft', body, f'I’ll ask Tola to draft {LABELS[kind].lower()} using the authorised project records. '
                  'You’ll see the proposed text or figures before anything is saved to the project.', durable=True)
        data = invoke(f.actor, sow.draft, f.state['work_id'], body=body)
        f.state['proposal'] = data['draft']
        f.state['source_labels'] = [item['label'] for item in data['sources']]
        f.confirmation = ''
    if f.state['source_labels']:
        f.facts.append(('Draft sources', ', '.join(f.state['source_labels'])))
    return f.state['proposal']


def author(f, panel, action):
    if not panel['can_record']:
        raise Unavailable(panel['record_reason'] or 'Only the appointed project manager can record these details.')
    drafting = action.startswith('draft_')
    kind = action.removeprefix('draft_')
    if kind in ('overview', 'billing_split') and (not panel['proposal_id'] or
            panel['proposal_reason'] and not (kind == 'overview' and panel['changes_asked'])):
        raise Unavailable(panel['proposal_reason'] or 'There is no open proposal here yet.')
    if kind in ('estimates', 'milestones') and not panel['scope']:
        raise Unavailable('Confirm the project scope before estimating the work.')
    if kind == 'milestones' and not (panel['estimates'] or {}).get('for_current_scope'):
        raise Unavailable('Confirm the team estimate for this scope before recording milestones.')
    old = panel[{'billing_split': 'split', 'milestones': 'estimates'}.get(kind, kind)] or {}
    base = dict(old)
    if drafting:
        draft = use_draft(f, panel, kind)
        if kind == 'estimates':
            base.update(roles=[dict(r, proposed_by='tola') for r in draft['roles']],
                        running_costs=draft['running_costs'])
        elif kind == 'milestones':
            base.update(milestones=draft['milestones'], milestones_drafted_by_agent=True)
        else:
            base = draft
    elif kind == 'milestones':
        base.pop('milestones', None)
    if old:
        f.facts.append(('Revises', f"#{old['id']} · {old['recorded_by']}"))
    body = dict(action='estimates' if kind == 'milestones' else kind, **versions(panel),
                operation_key=f.state['request_key'], predecessor_id=old.get('id'))
    if kind in ('overview', 'billing_split'):
        body.update(proposal_id=panel['proposal_id'])
    if kind in ('scope', 'overview'):
        selected = narrative(f, kind, base)
        validate = stations.checked_scope if kind == 'scope' else stations.checked_narrative
        effect = 'I’ll save these details as a new version. Check the text against the project records.'
        if kind == 'scope' and old:
            effect += ' The revised scope requires fresh estimates.'
    elif kind == 'billing_split':
        selected = billing_split(f, panel)
        validate = stations.checked_split
        effect = 'I’ll record the selected price level and billing stages for commercial approval. No invoice is issued.'
    else:
        selected = estimates(f, panel, base)
        validate = lambda value: stations.checked_estimates(f.case, value, f.actor)
        effect = 'I’ll save this team estimate and its milestones under your name. Changes to effort or costs require fresh costing.'
    try:
        validate(selected)
    except ValidationError as exc:
        raise Unavailable(exc.messages[0] + ' Tell me what to change or cancel this draft.') from exc
    if kind in ('estimates', 'milestones'):
        effect += ' You can edit a section with “change estimates to …”, “change running costs to …” or “change milestones to …”.'
    body.update(selected)
    f.confirm('Confirm ' + LABELS[kind].lower(), [body, digest(panel)], effect)
    result = invoke(f.actor, sow.save, f.state['work_id'], body=body)
    return recorded(f, f"I saved the {LABELS[kind].lower()} as record #{result['record_id']}.",
                    suggestions=['Show costing'])


def bid(f, panel, action):
    body = dict(action=action, **versions(panel))
    if action == 'bid_price':
        if not panel['can_prepare_bid_price'] or not panel['total']:
            raise Unavailable('The project needs an approved price and an authorised PM before I can prepare bid terms.')
        phrase = 'Confirm bid price'
        effect = 'I’ll prepare the bid price from the approved proposal. This does not send it to the client.'
        success = 'I recorded the approved terms for the bid.'
    else:
        outcome = panel['bid_outcome'] or {}
        if not outcome.get('can_record'):
            raise Unavailable(outcome.get('record_reason') or 'There is no open bid decision for you on this proposal.')
        result = f.choose('result', 'Client decision', [('won', 'Won'), ('lost', 'Lost')])
        if result == 'won' or outcome['sent_at']:
            body['decided_on'] = f.field('decided_on', 'Client decision date', 'When did the client decide?', parse=date_input)
            body['upload_id'] = f.uploaded('proof', 'Decision proof', ('.pdf',),
                                           'Attach the client’s award letter or decision as a PDF.').pk
        body.update(result=result, note=f.field('note', 'Decision note',
                    'What reason did the client give?' if result == 'lost' else 'What should I note about the award? Say “skip” for none.',
                    max_len=4000, skip=result == 'won') or '')
        phrase = 'Confirm bid ' + result
        effect = ('I’ll record the award. The SOW still needs its own review and signature.' if result == 'won' else
                  'I’ll record the loss and close this bid with the client’s reason.')
        success = 'I recorded the client’s decision.'
    f.confirm(phrase, [body, digest(panel)], effect, durable='upload_id' in body)
    invoke(f.actor, sow.save, f.state['work_id'], body=body)
    return recorded(f, success, suggestions=['Show costing'])


def describe(f, panel):
    facts = f.facts
    row = panel['scope']
    if row:
        for name, label in SCOPE_FIELDS:
            if row[name]:
                facts.append((label, render(name, row[name])))
    estimate = panel['estimates']
    if estimate:
        names = {r['role_key']: r['role'] for r in estimate['roles']}
        running = {r['key']: r['label'] for r in panel['running_cost_labels']}
        if not estimate['for_current_scope']:
            facts.append(('Earlier estimate', 'The current scope still needs a new estimate.'))
        facts.append(('Team', render('roles', estimate['roles'], names)))
        facts.append(('Running costs', render('running_costs', estimate['running_costs'], running)))
        facts.append(('Milestones', render('milestones', estimate['milestones'])))
    if panel['split']:
        facts.append(('Price level', panel['split']['price_level'].capitalize()))
        facts.append(('Billing split', render('billing_stages', panel['split']['billing_stages'])))
    if panel['overview']:
        entry = panel['overview']
        facts.extend([('Brief', entry['brief']), ('Overview', entry['overview']),
                      ('Objectives', render('objectives', entry['objectives']))])
    if panel['changes_asked'] and panel['changes_asked']['notes']:
        facts.append(('Client requested', panel['changes_asked']['notes']))


def finance_proposal(f, action):
    """Only the Finance seat on a current proposal, with its exact pricing and split."""
    from apps.core.factory_api import proposal_discount
    from .chat_line_prices import prices

    if action not in ('preview', *VERDICTS):
        raise Unavailable('Finance can inspect the proposal and decide when its turn is open.')
    pk = f.state['work_id']
    panel = f.read(sow.detail, pk)
    if not panel['proposal_id']:
        raise Unavailable('I can’t see a current proposal for Finance to review on this item.')
    snapshot = f.read(proposal_discount.detail, pk)
    if (not snapshot['figures_visible'] or snapshot['proposal_id'] != panel['proposal_id'] or
            versions(snapshot) != versions(panel)):
        raise Unavailable('I couldn’t match an authorised price to this proposal. Open the latest costing again.')
    f.facts.append(('Proposal', f"#{panel['proposal_number']}"))
    discount = snapshot['discount']
    figures = discount['figures'] if discount else snapshot['standard']
    prices(f, figures)
    if discount:
        f.facts.append(('Discount requested', discount['reason']))
    if snapshot['hold']:
        f.facts.append(('Hold', snapshot['hold']))
    describe(f, panel)
    if action in VERDICTS:
        return approvals(f, panel, action)
    choices = approvals(f, panel, action)
    return show(f, '\n'.join(f'{label} · {value}' for label, value in f.facts), status='Commercial review',
                suggestions=choices)


def approvals(f, panel, action):
    data = f.read(commercial_decisions.detail, f.state['work_id'])
    for row in data['approvals']:
        status = row['status'].replace('_', ' ')
        if row['by']:
            status += ' · ' + row['by']
        f.facts.append((row['role'], status))
    roles = [r['role'] for r in data['approvals'] if r['can_decide']]
    document = data['can_review_document'] and data['document_version_id']
    if f.conversation.persona == 'chidi':
        if data['proposal_number'] != panel['proposal_number'] or versions(data) != versions(panel):
            raise Unavailable('The proposal changed during review. Check the current price and billing stages again.')
        roles = [role for role in roles if role == 'Finance']
        document = None
        if action in VERDICTS and not roles:
            raise Unavailable('The Finance decision isn’t open to you on this version. Check the commercial approvals.')
    if action in VERDICTS:
        if not (document or roles) or action not in data['verdicts']:
            raise Unavailable((panel['next_step'] or {}).get('text') or 'No current commercial decision is assigned to you.')
        if document:
            f.facts.append(('SOW version', f'#{document}'))
            body = dict(action='review_document', version_id=document)
        else:
            role = f.choose('role', 'Deciding as', [(role, role) for role in roles])
            body = dict(action='decide', role=role)
        body.update(**versions(data), verdict=action,
                    note=f.field('note', 'Decision note', 'What did you check, and why are you making this decision?'))
        decision(f, action, body, digest([data, panel]))
        invoke(f.actor, commercial_decisions.decide, f.state['work_id'], body=body)
        return recorded(f, 'Your commercial decision is recorded for this exact version.', suggestions=['Show costing'])
    return [v.title() for v in data['verdicts'] if v in VERDICTS] if document or roles else []


def apply(f, action):
    if action in ('rates', 'discount') or action.endswith(('_rate', '_discount')):
        from .chat_line_prices import price_action
        return price_action(f, action)
    panel = f.read(sow.detail, f.state['work_id'])
    current = next((s['label'] for s in panel['stations'] if s['status'] == 'current'), '')
    f.facts.append(('Path', panel['path_label']))
    if panel['proposal_number']:
        f.facts.append(('Proposal', f"#{panel['proposal_number']}"))
    if panel['total']:
        f.facts.append(('Total', panel['total']))
    if panel['closure']:
        f.facts.append(('Closed', panel['closure']['reason']))
        if action not in ('preview', 'approvals', 'sow_status'):
            raise Unavailable('This line is closed. ' + panel['closure']['reason'])
    if action in chat_line_sow.ACTIONS:
        return chat_line_sow.apply(f, panel, action)
    if action in ('bid_price', 'bid_outcome'):
        return bid(f, panel, action)
    if action.removeprefix('draft_') in LABELS:
        return author(f, panel, action)
    if action not in ('preview', 'approvals', *VERDICTS):
        raise Unavailable('Check the current costing station to see which step is available to you.')
    if panel['pdf_url']:
        try:
            if panel['document_version_id']:
                require(f.actor, f.case, 'document.read')
            f.links.append(link('Download SOW' if panel['document_version_id'] else 'Download SOW preview',
                                panel['pdf_url'], download=True))
        except PermissionDenied:
            pass
    if f.state.get('export') and not any(x['download'] for x in f.links):
        f.facts.append(('Download', 'No current SOW PDF is available to you for this version.'))
    describe(f, panel)
    if action in VERDICTS:
        return approvals(f, panel, action)
    suggestions = approvals(f, panel, action) if panel['proposal_id'] or action == 'approvals' else []
    step = panel['next_step'] or {}
    if panel['can_record'] and not panel['closure']:
        next_actions = {'scope': ['Draft scope', 'Record scope'], 'estimates': ['Draft estimates', 'Record estimates'],
                        'split': ['Record billing split', 'Show price breakdown'], 'overview': ['Draft SOW overview']}
        if panel['estimates'] and panel['estimates']['for_current_scope'] and not panel['estimates']['milestones']:
            suggestions.extend(['Draft milestones', 'Record milestones'])
        suggestions.extend(next_actions.get(step.get('target'), []))
        if panel['can_prepare_bid_price']:
            suggestions.append('Prepare bid price')
    if panel['document_version_id'] and step.get('for_you') and not panel['closure']:
        suggestions.append(chat_line_sow.STATUS)
    if (panel['bid_outcome'] or {}).get('can_record'):
        suggestions.append('Record bid outcome')
    bits = [step.get('text') or panel['waiting'] or panel['path_label']]
    bits.extend(f'{k} · {v}' for k, v in f.facts)
    bits.extend(display(v) for v in panel['blockers'])
    return show(f, '\n'.join(bits), suggestions=list(dict.fromkeys(suggestions)), status=current or 'Costing')
