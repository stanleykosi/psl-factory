"""Tola's phases for the plan, and where each billing stage sits (10 Dec 2026, design engineer decision, PSL to confirm).

Three separate things: a billing stage (Costing's: when the client pays, what share and the event that triggers it), a phase (Planning's: a block
of work with a length in weeks) and a milestone (the checkpoint at the end of a phase, which PMO marks complete). This module is the rule-based
split Tola falls back on when no model is configured, and the checks that a plan places every billing stage once.

The split is by role: the team days of Costing's estimate decide how the weeks are shared, and no share of the price is decided here.
The pilot and rollout phases carry no team days; Tola allows each one week and says so in her reason (PSL to confirm).
"""
import math
import re
from decimal import Decimal

from django.core.exceptions import ValidationError

from .commercial_stations import ASSUMED_WEEK_DAYS, role_rows

MAX_WEEKS = 52
FIXED_WEEKS = 1

# What a billing stage's trigger names: the phase that delivers it. "initial" is due at the SOW signing and sits above phase 1.
_UAT, _PILOT = re.compile(r'\buat\b|acceptance', re.I), re.compile(r'pilot', re.I)
_LIVE = re.compile(r'go[\s-]?live|roll[\s-]?out|completion|final|handover', re.I)
_INITIAL = re.compile(r'\bsow\b|contract|sign|upfront|advance|initial|mobili[sz]ation|kick[\s-]?off', re.I)
_INTEGRATION = re.compile(r'integrat|\bapi\b|payment|gateway|\berp\b|third[\s-]party|webhook', re.I)

NAMES = {'uat': _UAT, 'pilot': _PILOT}

_TEST = re.compile(r'\bqa\b|test|quality', re.I)
_INFRA = re.compile(r'infra|security|devops|cloud|\bsre\b', re.I)
_DESIGN = re.compile(r'\b(ui|ux|ba|pm)\b|design|analyst|project|product|manager', re.I)

# key, phase name, milestone name
PHASES = {
    'design': ('Design and setup', 'Designs approved'),
    'build': ('Core build', 'Core build complete'),
    'integrations': ('Integrations', 'Integrations working'),
    'uat': ('UAT', 'UAT passed'),
    'pilot': ('Pilot', 'Pilot live'),
    'rollout': ('Rollout', 'Full rollout'),
}


def kind_of(trigger):
    """Which phase delivers a billing stage's trigger: 'uat', 'pilot', 'last' (go-live or full rollout), 'initial' (SOW signing) or None."""
    for kind, pattern in (('uat', _UAT), ('pilot', _PILOT), ('last', _LIVE), ('initial', _INITIAL)):
        if pattern.search(trigger or ''):
            return kind
    return None


def initial_index(stages):
    """The billing stage due at SOW signing (the first one whose trigger says so), or None."""
    return next((i for i, s in enumerate(stages) if kind_of(s['trigger']) == 'initial'), None)


def _days(text):
    value = format(Decimal(text).normalize(), 'f')
    return value


def _names(roles):
    names = [r['role'] for r in roles]
    return names[0] if len(names) == 1 else f'{", ".join(names[:-1])} and {names[-1]}'


def _shares(days, total):
    """Whole weeks for each key, in proportion to its days, at least 1 each, adding to `total` (largest remainder)."""
    keys = list(days)
    total = max(total, len(keys))
    whole = sum(days.values())
    exact = {k: Decimal(total - len(keys)) * days[k] / whole for k in keys}
    out = {k: 1 + int(exact[k]) for k in keys}
    for k in sorted(keys, key=lambda k: exact[k] - int(exact[k]), reverse=True)[:total - sum(out.values())]:
        out[k] += 1
    return out


def _proportional(days, total):
    """Whole weeks for each key in plain proportion to its days (at least 1 each), adding to `total` where the minimums allow (largest remainder)."""
    whole = sum(days.values())
    exact = {k: Decimal(total) * days[k] / whole for k in days}
    out = {k: max(1, int(exact[k])) for k in days}
    for k in sorted(days, key=lambda k: exact[k] - int(exact[k]), reverse=True)[:max(total - sum(out.values()), 0)]:
        out[k] += 1
    return out


def split(estimates, scope, stages, milestones):
    """Tola's phases from Costing: the modules and the team days by role. Every phase has a name, a milestone, its weeks, the billing stage it
    carries (an index into Costing's stages, or None) and a reason with the numbers."""
    rows = role_rows(estimates)
    modules = ' '.join(f'{m.get("title", "")} {m.get("description", "")}' for m in (scope or {}).get('modules', []))
    named = ' '.join([s['trigger'] for s in stages] + [m['name'] for m in milestones])
    integrations = bool(_INTEGRATION.search(modules))
    groups = {key: [] for key in ('design', 'build', 'integrations', 'uat')}
    for row in rows:
        name = row['role']
        key = 'uat' if _TEST.search(name) else 'integrations' if _INFRA.search(name) and integrations else 'design' if _INFRA.search(name) or _DESIGN.search(name) else 'build'
        groups[key].append(row)
    if not groups['build'] and not any(groups.values()):
        raise ValidationError('Costing’s estimate has no team days for Tola to split into phases.')
    days = {key: sum(Decimal(r['total_days']) for r in members) for key, members in groups.items() if members}
    everyone = sum(days.values())
    fixed = ['uat'] if 'uat' not in days else []
    if _PILOT.search(named):
        fixed.append('pilot')
    fixed.append('rollout')
    length = max((m['end_week'] for m in milestones), default=0) or math.ceil(max(Decimal(r['days_each']) for r in rows) / ASSUMED_WEEK_DAYS)
    # The weeks left after the fixed one-week phases are shared by team days. A very short build leaves no room to share (every phase would get its
    # one-week minimum whatever its days), so the team phases then share the build length itself and the fixed weeks come on top (PSL to confirm).
    room = length - len(fixed)
    weeks = _shares(days, min(room, MAX_WEEKS - len(fixed))) if room > len(days) else _proportional(days, min(max(length, len(days)), MAX_WEEKS - len(fixed)))
    order = [k for k in ('design', 'build', 'integrations', 'uat') if k in days or k in fixed] + [k for k in ('pilot', 'rollout') if k in fixed]
    out = []
    for key in order:
        if key in days:
            members = sorted(groups[key], key=lambda r: -Decimal(r['total_days']))
            held = sum(Decimal(r['total_days']) for r in members)
            share = (held * 100 / everyone).quantize(Decimal(1))
            reason = f'{_names(members)} hold {_days(str(held))} of the {_days(str(everyone))} team days ({share}%), so Tola gave {PHASES[key][0].lower()} {weeks[key]} {"week" if weeks[key] == 1 else "weeks"} of the {length or sum(weeks.values())}-week build.'
        else:
            reason = f'No team days are tied to {PHASES[key][0].lower()}, so Tola allows {FIXED_WEEKS} week (PSL to confirm).'
        out.append({'origin': len(out), 'phase': PHASES[key][0], 'milestone': PHASES[key][1], 'weeks': weeks.get(key, FIXED_WEEKS), 'stage': None, 'why': reason})
    place(out, stages)
    return out


def place(phases, stages):
    """Put each billing stage on the phase that delivers its trigger (Tola's rule): UAT passed on UAT, Pilot live on Pilot, go-live or full
    rollout on the last phase. A stage that names nothing Tola can place stays unplaced for the PM; the first stage due at SOW signing is not placed."""
    first = initial_index(stages)
    for i, stage in enumerate(stages):
        kind = kind_of(stage['trigger'])
        if i == first or kind in (None, 'initial'):
            continue
        at = len(phases) - 1 if kind == 'last' else next((n for n, p in enumerate(phases) if NAMES[kind].search(f'{p["phase"]} {p["milestone"]}')), None)
        if at is None or phases[at]['stage'] is not None:
            continue
        phases[at]['stage'] = i
        phases[at]['why'] = f'{phases[at]["why"]} It carries “{stage["name"]}”: {stage["trigger"]}.'[:600]


def problems(phases, stages):
    """What stops the plan matching the SOW's billing stages: each one on exactly one milestone, the SOW-signing one on none, adding up to 100%."""
    if not stages:
        return ['Costing holds no billing stages for this project, so the plan cannot match the SOW.']
    first = initial_index(stages)
    held = {}
    out = []
    for p in phases:
        at = p.get('stage')
        if at is None:
            continue
        if type(at) is not int or not 0 <= at < len(stages):
            out.append(f'{p["milestone"]}: choose one of Costing’s billing stages.')
        elif at == first:
            out.append(f'“{stages[at]["name"]}” is due when the SOW is signed; it does not sit on a milestone.')
        else:
            held.setdefault(at, []).append(p['milestone'])
    for i, stage in enumerate(stages):
        if i == first:
            continue
        if i not in held:
            out.append(f'The billing stage “{stage["name"]}” is not on any milestone. Place it on the milestone that delivers “{stage["trigger"]}”.')
        elif len(held[i]) > 1:
            out.append(f'The billing stage “{stage["name"]}” is on two milestones ({" and ".join(held[i])}). Keep it on one.')
    total = sum(Decimal(s['percent']) for s in stages)
    if total != 100:
        out.append(f'Costing’s billing stages add up to {total.normalize():f}%, not 100% of the SOW.')
    return out


def check(phases, stages):
    found = problems(phases, stages)
    if found:
        raise ValidationError(found)
