"""The project's current module list: the Costing scope plus every change closed with signatures and verified (8 Dec 2026).

A derived read, never a rewrite. The approved scope (and the signed SOW made from it) stays exactly as it was; each change
that was closed with signatures and verified by its factory work adds a module or replaces one, in the order the closures
were recorded. A change that is still open, was refused or was stopped leaves the list as it is.
"""
from .change_models import ChangeClosure

# (type key, scope key in the Costing scope, the words people see)
TYPES = (('design', 'design_deliverables', 'Design deliverable'),
         ('development', 'development_deliverables', 'Development deliverable'),
         ('core', 'modules', 'Core functional module'))
TYPE_LABELS = {key: label for key, _, label in TYPES}


def base_modules(case):
    from .commercial_stations import current_scope
    scope = current_scope(case)
    rows = []
    if scope is None:
        return rows
    for kind, scope_key, label in TYPES:
        for number, item in enumerate(scope.payload.get(scope_key) or [], 1):
            rows.append({'key': f'{kind}:{number}', 'type': kind, 'type_label': label, 'name': item['title'],
                         'description': item['description'], 'origin': None, 'history': []})
    return rows


def closed_versions(case):
    """The change versions closed with signatures and verified, oldest closure first."""
    from apps.workflows.models import FactoryWork
    verified = set(FactoryWork.objects.filter(case=case, definition='pmo-change/v1', status='verified')
                   .values_list('request__change', flat=True))
    closures = (ChangeClosure.objects.filter(authorization__version__change__case=case)
                .select_related('authorization__version__change').order_by('pk'))
    return [row.authorization.version for row in closures if row.authorization.version.change_id in verified]


def current_modules(case):
    rows = base_modules(case)
    for version in closed_versions(case):
        reference = version.change.reference
        if version.change_kind == 'add':
            rows.append({'key': version.module_key, 'type': version.module_type, 'type_label': TYPE_LABELS.get(version.module_type, ''),
                         'name': version.module, 'description': version.description, 'history': [],
                         'origin': {'kind': 'added', 'reference': reference, 'change_id': version.change_id}})
        elif version.change_kind == 'change':
            row = next((item for item in rows if item['key'] == version.module_key), None)
            if row is None:
                continue
            row['history'] = [*row['history'], {'name': row['name'], 'description': row['description'],
                                                'by': row['origin']['reference'] if row['origin'] else None}]
            row.update(name=version.module, description=version.description,
                       origin={'kind': 'changed', 'reference': reference, 'change_id': version.change_id})
    for position, row in enumerate(rows, 1):
        row['id'] = position
    return rows


def marker(row):
    """'Added by CR-003' or 'Changed by CR-003', or '' for a module from the approved scope."""
    origin = row['origin']
    return f"{'Added' if origin['kind'] == 'added' else 'Changed'} by {origin['reference']}" if origin else ''


def label(row):
    text = f"{row['name']} ({row['type_label']})"
    return f'{text} · {marker(row)}' if row['origin'] else text
