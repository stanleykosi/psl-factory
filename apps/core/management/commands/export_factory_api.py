"""Export the live contract or expand its cutover map against the accepted inventory."""
import csv
import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.factory_api.urls import contract
from apps.workflows.process_directory import definitions, process_url


def screen_map():
    return json.loads((settings.BASE_DIR / 'contracts/factory-api-screen-map.json').read_text(encoding='utf-8'))


def expand_screen_map():
    root = settings.BASE_DIR
    mapping = screen_map()
    with (root / mapping['inventory']).open(encoding='utf-8', newline='') as source:
        inventory = list(csv.DictReader(source))
    routes = contract()['paths']
    pages = root / "frontend/src/app"
    known = {"/" + "/".join(part for part in path.relative_to(pages).parts[:-1] if not part.startswith("("))
             for path in pages.rglob("page.tsx")} if pages.is_dir() else None
    groups = mapping['screens']
    ids = [row['state_id'] for row in inventory]
    if len(ids) != len(set(ids)) or len(ids) != 262:
        raise CommandError('Expected 262 distinct accepted design states.')
    if set(groups) != {key[:6] for key in ids}:
        raise CommandError('The API screen groups do not match the inventory.')
    for group, entry in groups.items():
        for label in entry['json']:
            method, path = label.split(' ', 1)
            if method.lower() not in routes.get(mapping['api_prefix'] + path, {}):
                raise CommandError(f'{group} references an unknown API operation: {label}.')
        if not entry.get('frontend'):
            raise CommandError(f'{group} needs a staff screen.')
        for name in entry['frontend']:
            if not name.startswith('/') or (known is not None and name not in known):
                raise CommandError(f'{group} references an unknown staff screen: {name}.')
    states = [{'state_id': row['state_id'], 'board_paths': row['board_paths'].split('|'), **groups[row['state_id'][:6]]}
              for row in inventory]
    return {'inventory': len(states), 'screen_groups': len(groups), 'states': states}


def operations(spec):
    methods = {'get', 'post', 'put', 'patch', 'delete', 'head', 'options', 'trace'}
    return {(method.upper(), path) for path, entry in spec['paths'].items() for method in entry if method in methods}


def unmapped():
    mapping = screen_map()
    prefix = mapping['api_prefix']
    mapped = set()
    for screen in mapping['screens'].values():
        for label in screen['json']:
            method, path = label.split(' ', 1)
            mapped.add((method.upper(), prefix + path))

    missing = operations(contract()) - mapped
    groups = {}
    for method, path in sorted(missing):
        # Group by the first resource after the API version, retaining full paths.
        base = prefix if path.startswith(prefix + '/') else ''
        resource = path.removeprefix(base).lstrip('/').partition('/')[0]
        groups.setdefault(method, {}).setdefault(f'{base}/{resource}', []).append(path)
    return {'unmapped_operations': len(missing), 'by_method_and_prefix': groups}


def coverage():
    expanded = expand_screen_map()
    document = contract()

    native = operations(document)
    design_path = settings.BASE_DIR / 'architecture/packages/v7/openapi.json'
    prototype = operations(json.loads(design_path.read_text(encoding='utf-8')))
    groups = {row['state_id'][:6]: row for row in expanded['states']}
    processes = []
    for process, department, title, line, automatic in definitions():
        start = '/api/v1/received-bids' if automatic and line else '/api/v1/work' if line else None
        processes.append({
            'process': process, 'department': department, 'title': title, 'start_line': line,
            'intake_api': start,
            'source_guide': process_url(process) if automatic else None,
            'tracking_api': ('/api/v1/projects/{case_id}/department-handoffs?process=' + process if automatic
                             else '/api/v1/work/{work_id}'),
            'execution': 'native_source_event' if automatic else 'start_work',
        })
    return {
        'live_paths': len(document['paths']), 'live_operations': len(native),
        'prototype_operations': len(prototype), 'shared_method_and_path_count': len(native & prototype),
        'prototype_without_exact_live_route': [f'{method} {path}' for method, path in sorted(prototype - native)],
        'screen_groups_with_native_steps': sum(bool(row['remaining']) for row in groups.values()),
        'states_in_groups_with_native_steps': sum(bool(row['remaining']) for row in expanded['states']),
        'processes': processes, **expanded,
    }


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        selection = parser.add_mutually_exclusive_group()
        selection.add_argument('--screen-map', action='store_true', help='Expand and validate the 262 accepted states.')
        selection.add_argument('--coverage', action='store_true', help='Compare prototype and live routes, screens and release processes.')
        selection.add_argument('--unmapped', action='store_true', help='List live operations absent from the screen map by method and path prefix.')
        parser.add_argument('--output', type=str, help='Write the result to the supplied path as UTF-8 JSON.')

    def handle(self, *args, **options):
        from pathlib import Path

        if options['unmapped']:
            value = unmapped()
        elif options['coverage']:
            value = coverage()
        elif options['screen_map']:
            value = expand_screen_map()
        else:
            value = contract()
        output = json.dumps(value, indent=2, ensure_ascii=True)
        if options['output']:
            Path(options['output']).write_text(output + '\n', encoding='utf-8', newline='\n')
        else:
            self.stdout.write(output)
