"""Review the actual project plan and prepare PM revisions, before a separate confirmation."""
import re

from django.core.exceptions import ValidationError

from apps.core.factory_api import planning
from apps.pmo import plan_split, planning_revision

from .chat_line_actions import recorded
from .chat_line_reviews import show
from .chat_line_tools import Unavailable, command_text, display, invoke


EDIT = [
    ('change', 'Change a phase', 'change', 'edit', 'rename', 'change weeks'),
    ('add', 'Add a phase', 'add'), ('remove', 'Remove a phase', 'remove', 'delete'),
    ('move', 'Reorder phases', 'reorder', 'move'),
    ('stage', 'Move a billing stage', 'billing', 'stage'), ('reset', 'Restore Tola’s plan', 'reset', 'restore'),
]


def seed(f):
    """Keep the initial request when the user also has to pick a work item."""
    question = command_text(f.text)
    command = re.search(r'\b(add|insert|remove|delete|move|reorder|restore|reset|rename|change|set)\s+'
                        r'(?:(?:a|the|new|this|my|plan|project|delivery|tola.s)\s+)*'
                        r'(billing stage|phases?|plan)\b(.*)', question, re.I)
    if not command:
        return
    verb, target, rest = command[1].lower(), command[2].lower(), command[3].strip()
    operation = {'add': 'add', 'insert': 'add', 'remove': 'remove', 'delete': 'remove', 'move': 'move',
                 'reorder': 'move', 'restore': 'reset', 'reset': 'reset', 'rename': 'change'}.get(verb)
    if target == 'billing stage':
        operation = 'stage'
    if operation:
        f.raw.setdefault('plan_edit', operation)
    if not rest or target != 'phase' or 'work' in rest.lower():
        return
    duration = re.fullmatch(r'(.+?)\s+(?:to|for)\s+(\d+)\s+weeks?[.!]?', rest, re.I)
    rename = re.fullmatch(r'(.+?)\s+to\s+(.+)', rest, re.I)
    if duration:
        f.raw.setdefault('phase_name' if operation == 'add' else 'phase', duration[1])
        f.raw.setdefault('weeks', duration[2])
    elif verb == 'rename' and rename:
        f.raw.setdefault('phase', rename[1])
        f.raw.setdefault('phase_name', rename[2])
    elif operation in ('remove', 'add'):
        f.raw.setdefault('phase_name' if operation == 'add' else 'phase', rest)


def standing(schedule):
    return (schedule.get('revision') or {}).get('phases', schedule.get('tola_phases', []))


def stage_text(stage):
    return (f"{display(stage['name'])} · {stage['percent']}% · {stage.get('amount') or 'amount unknown'}"
            f" · {display(stage['trigger'])}")


def schedule_lines(schedule, phases, *, reasons=False, proposed=False):
    """Use the same source order and cumulative weeks as record_milestones."""
    stages = schedule.get('billing_stages', [])
    revision, confirmation = schedule.get('revision'), schedule.get('confirmed')
    label = 'Proposed revision' if proposed else (f"Revision {revision['number']} by {revision['by']}" if revision else 'Tola’s draft')
    if confirmation and not proposed:
        label = f"Confirmed by {confirmation['by']} · {confirmation['at'][:10]}"
    if not phases:
        return ['The plan has no phases to review yet.']
    lines = [f"{label} · {sum(p['weeks'] for p in phases)} weeks · start {schedule.get('planned_start') or 'not set'}"]
    if stages:
        lines.append('SOW total · ' + (schedule.get('sow_total') or 'amount unknown'))
        initial = schedule.get('initial_stage')
        if initial is not None:
            lines.append('At signing · ' + stage_text(stages[initial]))
    else:
        lines.append('I can’t verify the billing stages from the current Costing records with your access.')
    start = 1
    for i, row in enumerate(phases, 1):
        end, stage = start + row['weeks'] - 1, row['stage']
        weeks = f'week {start}' if start == end else f'weeks {start}–{end}'
        line = f"{i}. {display(row['phase'])} · {weeks} · {display(row['milestone'])}"
        if stage is not None and 0 <= stage < len(stages):
            line += ' · ' + stage_text(stages[stage])
        lines.append(line)
        if reasons and row.get('why'):
            lines.append('   Original rationale · ' + display(row['why']))
        start = end + 1
    lines.extend('Unassigned · ' + stage_text(stage) for i, stage in enumerate(stages)
                 if i != schedule['initial_stage'] and all(p['stage'] != i for p in phases))
    return lines


def check(schedule, phases):
    stages = schedule.get('billing_stages', [])
    if not stages:
        raise Unavailable('I need to verify the current billing split in Costing before this plan can be saved or confirmed.')
    try:
        cleaned = planning_revision.clean(phases, len(schedule['tola_phases']), stages)
        plan_split.check(cleaned, stages)
    except ValidationError as exc:
        raise Unavailable(' '.join(exc.messages)) from exc
    return cleaned


def number(value, limit):
    match = re.fullmatch(r'(\d{1,2})(?:\s+weeks?)?', value.strip(), re.I)
    if not match or not 1 <= int(match[1]) <= limit:
        raise ValueError
    return int(match[1])


def phase_choices(phases, *, vacant=False):
    return [(i, f"{display(p['phase'])} · {display(p['milestone'])} · {p['weeks']} weeks",
             p['phase'], p['milestone'], str(i+1), f'phase {i+1}')
            for i, p in enumerate(phases) if not vacant or p['stage'] is None]


def place(f, phases, stages, stage, key):
    f.facts.append(('Billing stage to place', stage_text(stages[stage])))
    destination = f.choose(key, 'New checkpoint', phase_choices(phases, vacant=True), auto=False,
                           prompt=f"Which unassigned milestone should carry {stages[stage]['name']}?",
                           empty='All remaining milestones carry a billing stage. Cancel and add a phase first.')
    phases[destination]['stage'] = stage


def update(f, schedule, source):
    phases = [dict(row) for row in source]
    stages = schedule['billing_stages']
    provided = set(f.raw) | set(f.values)
    if 'plan_edit' not in provided:
        if 'billing_stage' in provided:
            f.raw['plan_edit'] = 'stage'
        elif provided & {'phase_name', 'weeks', 'milestone_id'}:
            f.raw['plan_edit'] = 'change'
        elif 'position' in provided:
            f.raw['plan_edit'] = 'move'
    op = f.choose('plan_edit', 'Revision', EDIT, prompt='What would you like to change before confirming the plan?')
    if op == 'reset':
        return [dict(item) for item in schedule['tola_phases']]
    if op == 'stage':
        stage = f.choose('billing_stage', 'Move billing stage',
                         [(i, stage_text(row), row['name'], row['trigger']) for i, row in enumerate(stages)
                          if i != schedule['initial_stage']], auto=False,
                         empty='There is no milestone billing stage to move. The signing stage stays at signing.')
        for phase in phases:
            if phase['stage'] == stage:
                f.facts.append(('Currently on', display(phase['milestone'])))
                phase['stage'] = None
        target = f.choose('phase', 'Move to', phase_choices(phases), auto=False,
                          prompt='Which milestone should now carry that billing stage?')
        displaced = phases[target]['stage']
        phases[target]['stage'] = stage
        if displaced is not None:
            place(f, phases, stages, displaced, 'other_phase')
        return phases

    if op == 'add':
        if len(phases) >= planning_revision.MAX_PHASES:
            raise Unavailable('The plan is already at its limit of 14 phases.')
        row = dict(origin=None, stage=None, why='')
    else:
        index = f.choose('phase', 'Current phase', phase_choices(phases), auto=False,
                         prompt='Which phase? You can name the phase or its milestone.')
        row = phases[index]
        if op in ('remove', 'move'):
            phases.pop(index)
        if op == 'remove':
            if row['stage'] is not None:
                place(f, phases, stages, row['stage'], 'other_phase')
            return phases

    if op in ('add', 'change'):
        fields = {'phase_name', 'milestone_id', 'weeks'}
        if op == 'change' and (not provided & fields or 'plan_field' in provided):
            f.choose('plan_field', 'Change', [('weeks', 'Duration', 'weeks'), ('phase_name', 'Phase name', 'name'),
                                             ('milestone_id', 'Milestone name', 'milestone')], auto=False)
        selected = fields if op == 'add' else (provided & fields) | {f.values.get('plan_field')}
        if 'phase_name' in selected:
            row['phase'] = f.field('phase_name', 'Phase name', 'What should this phase be called?', max_len=160)
        if 'milestone_id' in selected:
            row['milestone'] = f.field('milestone_id', 'Milestone', 'What marks completion of this phase?', max_len=160)
        if 'weeks' in selected:
            limit = planning_revision.MAX_WEEKS - sum(p['weeks'] for p in phases if p is not row)
            if limit <= 0:
                raise Unavailable('The plan uses all 52 weeks. Shorten another phase before adding one.')
            row['weeks'] = f.field('weeks', 'Duration in weeks', f'How many weeks? Enter a whole number from 1 to {limit}.',
                                   parse=lambda text: number(text, limit))
    if op in ('move', 'add'):
        last = len(phases) + 1
        at = f.field('position', 'Position', f'Where should it go in the new sequence? Enter 1 to {last} or say “last”.',
                     parse=lambda text: last if text.casefold() == 'last' else number(text, last))
        phases.insert(at - 1, row)
    return phases


def revise(f, panel):
    schedule = panel.get('schedule') or {}
    if not (panel.get('plan_confirmation') or {}).get('can_confirm'):
        raise Unavailable('Only the assigned PM can edit an unconfirmed plan. After confirmation, use Request a change.')
    if not schedule.get('billing_stages') or not standing(schedule):
        raise Unavailable('I need a draft with visible Costing stages before I can prepare a revision.')
    source = standing(schedule)
    phases = update(f, schedule, source)
    stages = schedule['billing_stages']
    for i, stage in enumerate(stages):
        if i != schedule['initial_stage'] and all(p['stage'] != i for p in phases):
            place(f, phases, stages, i, f'place_{i}')
    phases = check(schedule, phases)
    if phases == source:
        return show(f, 'That’s already the current plan. I haven’t saved a new revision.',
                    suggestions=['Edit project plan', 'Show project plan'])
    body = dict(action='save_plan', revision=panel['revision'], packet_id=panel['packet_id'], phases=phases)
    f.facts.append(('Proposed plan', '\n' + '\n'.join(schedule_lines(schedule, phases, proposed=True))))
    f.confirm('Confirm plan revision', body, 'I’ll save this version under your name. '
              'Costing and the billing amounts stay unchanged. Confirming the plan is a separate step.')
    invoke(f.actor, planning.command, f.state['case_id'], body=body)
    return recorded(f, 'I saved the revised plan. You can check it again before confirming its delivery milestones.',
                    suggestions=['Show project plan', 'Edit project plan', 'Confirm project plan'])
