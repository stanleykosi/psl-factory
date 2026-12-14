"""Project archive index, exact file reservations and original-copy recovery."""
from apps.core.factory_api import archive_files
from apps.documents.contracts import digest
from apps.identity.services import can
from apps.pmo import archive_transfer
from apps.workflows import factory_archive

from .chat_line_actions import recorded
from .chat_line_inputs import source_rows
from .chat_line_reviews import show, versions
from .chat_line_tools import Unavailable, invoke

LINE = factory_archive.DEFINITION
ACTIONS = {
    'preview': r'(?:show|review|check|inspect) (?:me )?(?:the |my |this )?(?:project )?archive',
    'reserve': r'(?:reserve|queue|copy) (?:the |this )?(?:project )?archive (?:files|copies)',
    'correct': r'(?:correct|change|update) (?:the |this )?(?:project )?archive inventory',
    'lookup': r'(?:look up|verify|find) (?:the |this )?(?:original )?archive cop(?:y|ies)',
    'retry': r'retry (?:the |this )?(?:missing )?archive cop(?:y|ies)',
    'restart': r'restart (?:the |this )?archive',
    'reassess': r'reassess (?:the |this )?archive',
}
PROMPTS = {'correct': 'Update archive inventory', 'reserve': 'Reserve archive files', 'lookup': 'Look up archive copy',
           'retry': 'Retry missing archive copy', 'restart': 'Restart archive', 'reassess': 'Reassess archive'}


def reserve(f, row, panel):
    required = panel['required_source_ids']
    choices = {r['id']: r['label'] for r in panel['sources']}
    if not required or not set(required) <= choices.keys():
        raise Unavailable('I can’t identify all required archive sources. Check the approved inventory before copying.')
    for pk in required:
        f.facts.append(('Required', choices[pk]))
    optional = [(pk, label) for pk, label in choices.items() if pk not in required]
    extra = f.several('extras', 'Additional source documents', optional, limit=500-len(required)) if optional else []
    body = dict(**versions(panel), source_ids=[*required, *extra])
    config, rules, _ = archive_transfer.rules(f.case)
    files = archive_transfer.file_manifest(row, body['source_ids'], rules)
    f.facts.extend([('Store', 'Sample archive' if rules['adapter'] == 'synthetic_archive/v1' else 'Private file store'),
                    ('Files including attachments', len(files)), ('Bytes', sum(item['size'] for item in files))])
    f.confirm('Confirm archive copies', [body, config.pk, digest(files)],
              'I’ll reserve copies of these sources and their linked attachments. Each copy still needs a verified receipt.')
    invoke(f.actor, archive_files.reserve, row.pk, body=body)
    return 'The file reservation is on record. Check the archive for each copy receipt.'


def correct(f, row, panel):
    inventory = {entry['kind']: entry['evidence_id'] for entry in panel['declared_inventory']}
    kinds = [(key, key.replace('_', ' ')) for key in factory_archive.required_kinds(f.case)]
    kind = f.choose('kind', 'Document type', kinds, auto=False)
    choices = [(r['id'], r['label']) for r in source_rows(f, 'inventory.'+kind) if r['id'] != inventory.get(kind)]
    inventory[kind] = f.choose('evidence_id', 'Replacement source', choices, auto=False)
    body = dict(**versions(panel), inventory=inventory, reason=f.field('reason', 'Reason', 'Why should I update this archive entry?'))
    f.confirm('Confirm inventory update', body, 'I’ll replace this entry in the declared inventory. The archive index needs fresh checks.')
    invoke(f.actor, archive_files.update_inventory, row.pk, body=body)
    return 'I updated the declared inventory. Existing copies retain their own history.'


def recover(f, row, panel, action):
    jobs = {r['job']['id']: r for r in panel['files'] if r['job'] and action in r['actions']}
    key = f.choose('job', 'Original copy', [(key, f"{r['name']} · {r['status']} · #{key}", r['name']) for key, r in jobs.items()])
    body = dict(revision=jobs[key]['job']['revision'], action=action)
    if action == 'lookup':
        f.confirm('Confirm archive lookup', [body, key], 'I’ll check the original copy with the store. This step won’t request another copy.', durable=True)
    else:
        f.confirm('Confirm archive retry', [body, key], 'I’ll queue another attempt for the copy the store confirmed is missing.')
    result = invoke(f.actor, archive_files.recover, row.pk, key, body=body)
    return {'confirmed': 'The original copy has a store confirmation.',
            'missing': 'The store returned a missing result. Only an authorised retry can queue another attempt.',
            'pending': 'The copy is queued. A store receipt is still required.'}.get(
                result['state'], 'I can’t verify this copy yet. Check its current status before another attempt.')


def apply(f, action, row):
    panel = f.read(archive_files.inventory, row.pk)
    for item in panel['declared_inventory']:
        pk = item['evidence_id']
        f.facts.append((item['kind'].replace('_', ' ').capitalize(), f'Source #{pk}' if pk else 'Missing'))
    allowed = set()
    if panel['can_reserve'] and panel['required_source_ids']:
        allowed.add('reserve')
    if panel['can_correct_inventory'] and can(f.actor, f.case, 'factory.start'):
        allowed.add('correct')
    if row.status in ('cancelled', 'verified'):
        native = factory_archive.projection(f.actor, row)
        if native['can_restart']:
            allowed.add('restart')
        if native['readiness_changed'] and can(f.actor, f.case, 'factory.manage'):
            allowed.add('reassess')
    for item in panel['files']:
        allowed.update(item['actions'])
    if action == 'preview':
        lines = [f'{k} · {v}' for k, v in f.facts]
        lines.extend(f"{c['title']} · {c['finding'] or c['summary']}" for c in panel['checks'])
        if panel['finding']:
            lines.append(panel['finding'])
        if panel['files']:
            lines.append('Store · ' + (panel['store'] or 'Unspecified'))
            for file in panel['files'][:25]:
                suffix = f" · receipt #{file['receipt']['id']}" if file['receipt'] else ''
                lines.append(f"{file['name']} · {file['status']}" + suffix)
            if len(panel['files']) > 25:
                lines.append(f"Showing 25 of {len(panel['files'])} files. Open the work for the complete inventory.")
        if panel['limited']:
            lines.append('Source choices are limited to the current selection window.')
        return show(f, '\n'.join(lines), status='Copies verified' if panel['verified'] else 'Archive checks',
                    suggestions=[title for key, title in PROMPTS.items() if key in allowed])
    if action not in allowed:
        raise Unavailable(panel['finding'] or 'I can’t run that step on this inventory. Check the original copy and your archive permissions.')
    if action == 'reserve':
        message = reserve(f, row, panel)
    elif action == 'correct':
        message = correct(f, row, panel)
    elif action in ('lookup', 'retry'):
        message = recover(f, row, panel, action)
    else:
        reason = f.field('reason', 'Reason', 'What has changed since this archive was last checked?')
        f.confirm('Confirm archive ' + action, [versions(panel), reason], 'I’ll request fresh archive checks and preserve the original history.')
        if action == 'restart':
            factory_archive.restart(f.actor, row.pk, panel['expected_revision'], panel['case_revision'], reason)
        else:
            factory_archive.reassess(f.actor, row.pk, panel['expected_revision'], reason)
        message = 'The archive is ready for fresh checks.'
    return recorded(f, message, suggestions=['Show archive files'])
