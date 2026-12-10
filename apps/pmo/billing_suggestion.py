"""Tola's suggested billing stages (10 Dec 2026, design engineer decision, PSL to confirm).

A billing stage is when the client pays, what share, and the event that triggers it, in plain words. Tola suggests the shape from the project:
an initial payment when the SOW is signed, then UAT passed and/or Pilot live where the project has them, and Go-live / Full rollout. She never
suggests a share: there is no PSL billing template in the policy configuration (guide/10-POLICY-CONFIGURATION.md has none for shares), so each
share is left empty and shows "PSL to confirm" until the PM types it. The PM changes, adds and removes stages; they must add up to 100%.
"""
import re

from . import commercial_stations as stations

_PILOT, _UAT, _TEST = re.compile(r'pilot', re.I), re.compile(r'\buat\b|acceptance', re.I), re.compile(r'\bqa\b|test|quality', re.I)


def suggest(case):
    """[{name, percent: '', trigger}] for the project's estimate and scope, or [] before there is an estimate."""
    estimates, scope = stations.current_estimates(case), stations.current_scope(case)
    if estimates is None:
        return []
    text = ' '.join([m['name'] for m in estimates.payload.get('milestones') or []]
                    + [f'{m.get("title", "")} {m.get("description", "")}' for m in (scope.payload['modules'] if scope else [])]
                    + [r['role'] for r in stations.role_rows(estimates.payload)])
    pilot = bool(_PILOT.search(text))
    rows = [('Contract signed', 'SOW signed')]
    if _UAT.search(text) or _TEST.search(text) or not pilot:
        rows.append(('UAT passed', 'UAT passed'))
    if pilot:
        rows.append(('Pilot live', 'Pilot live'))
    rows.append(('Full rollout', 'Go-live / Full rollout'))
    return [{'name': name, 'percent': '', 'trigger': trigger} for name, trigger in rows]
