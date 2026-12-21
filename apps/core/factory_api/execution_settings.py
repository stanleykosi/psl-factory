"""Setup: the organisation's execution settings, read only (6 Dec 2026, D-218).

One row per line and one for agent coordination: whether the organisation's setting is in force, the coordinator, the
limits and which role's person each line resolves from Who does what at each run. A row not yet in force shows the
engineering defaults `manage.py apply_execution_settings` would put in force. Editing the limits comes later.
"""
from apps.core.read_observation import read_observation
from apps.policy import execution_settings

from .http import BOOLEAN, TEXT, array, endpoint, nullable, obj
from .presale_setup import workspace

COUNT = {'type': 'integer', 'minimum': 1}
LIMITS = ('max_steps', 'max_tokens', 'tokens_per_call', 'max_children', 'max_depth', 'lease_seconds', 'max_age_seconds')
COORDINATORS = {'governed_factory_v1': 'Governed coordinator', 'synthetic_factory_v1': 'Test coordinator (synthetic only)',
                None: 'Not chosen'}
ITEM = obj({
    'component': TEXT, 'line': nullable(TEXT), 'title': TEXT, 'in_force': BOOLEAN, 'version': nullable(COUNT),
    'coordinator': TEXT, 'enabled': BOOLEAN,
    'limits': nullable(obj({name: COUNT for name in LIMITS})),
    'required_evidence': array(TEXT, limit=16),
    'people': array(obj({'field': TEXT, 'role': TEXT}), limit=3),
})
READ = obj({'organisation': TEXT, 'editable': BOOLEAN, 'note': TEXT,
            'items': array(ITEM, limit=len(execution_settings.COMPONENTS))})
NOTE = ('Engineering defaults, not PSL business policy: the governed coordinator and the platform\'s current limits. '
        'People are never named here; each line takes the person in its role from the project\'s Who does what at '
        'every run. Editing these settings comes later.')


def item(row):
    value = row['value'] or row['default']
    line = row['line'] is not None
    return {
        'component': row['component'], 'line': row['line'], 'title': row['title'], 'in_force': row['in_force'],
        'version': row['version'],
        'coordinator': COORDINATORS.get(value.get('provider'), 'Not chosen') if line else 'Governed coordinator',
        'enabled': value.get('enabled', True) if line else value.get('mode') is not None,
        'limits': {name: value[name] for name in LIMITS} if line else None,
        'required_evidence': list(value.get('required_evidence_kinds', [])) if line else [],
        'people': row['people'],
    }


@endpoint(response=READ, summary="Read the organisation's execution settings for every line (read only)")
@read_observation
def execution_settings_view(request, case_id):
    case = workspace(request.user, case_id)
    rows = execution_settings.summary(case.tenant, case.synthetic)
    return {'organisation': case.tenant, 'editable': False, 'note': NOTE, 'items': [item(row) for row in rows]}
