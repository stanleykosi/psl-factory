"""Tola (PMO Lead) multi-turn project migration confirmation and commit handler."""
import re

from django.core.exceptions import PermissionDenied, ValidationError

from apps.documents.contracts import digest
from apps.agents.models import CaseUpload
from apps.agents.upload_views import file_workspaces
from apps.pmo import project_migration
from .chat_types import Reply, link

_CONFIRM_RE = re.compile(
    r'^(?:confirm(?:\s+project)?\s+migration|yes,?\s*confirm(?:\s+migration)?|approve\s+project\s+migration)$',
    re.I,
)
_CANCEL_RE = re.compile(
    r'^(?:cancel|never\s*mind|no,?\s*cancel|cancel\s+migration|don\'t\s+migrate|do\s+not\s+migrate)$',
    re.I,
)


def can_migrate(conversation):
    return (
        conversation.persona == 'tola'
        and project_migration.can_migrate(
            conversation.actor,
            tenant=conversation.case.tenant,
            synthetic=conversation.case.synthetic,
        )
    )


def thread_uploads(conversation, *, limit=12):
    """Only direct attachments to document turns, never model or copied form state."""
    turns = conversation.turns.filter(
        status__in=['answered', 'running'], operation__tool__in=['guidance', 'books', 'documents', 'migration'],
    ).exclude(operation__files=[]).order_by('-created_at', '-pk')
    ids = []
    for op in turns.values_list('operation', flat=True)[:20]:
        if op.get('state', {}).get('stopped') or op.get('result', {}).get('status') == 'Interrupted':
            continue
        for pk in op.get('files', []):
            if type(pk) is int and pk > 0 and pk not in ids:
                ids.append(pk)
        if len(ids) >= limit:
            break
    if not ids:
        return []
    readable = file_workspaces(conversation.actor).filter(
        tenant=conversation.case.tenant, synthetic=conversation.case.synthetic,
    )
    found = CaseUpload.objects.filter(
        pk__in=ids[:limit], actor_id=conversation.actor_id, case__in=readable,
    ).in_bulk()
    return [
        {
            'upload_id': found[pk].pk,
            'handle': digest([str(conversation.pk), str(found[pk].case_id), pk, found[pk].sha256]),
            'synthetic': conversation.case.synthetic,
            'tenant': conversation.case.tenant,
            'case_id': str(found[pk].case_id),
            'name': found[pk].name,
            'size': found[pk].size,
            'sha256': found[pk].sha256,
        }
        for pk in ids if pk in found
    ]


def guide_payload(conversation):
    """Provide the native PSL Factory project slots, phase expectations, and accumulated files."""
    if not can_migrate(conversation):
        raise PermissionDenied('Only the PMO Lead can run a project migration.')
    return {
        'slots': {k: {'label': v[0], 'description': v[1]} for k, v in project_migration.SLOTS.items()},
        'phases': project_migration.PHASES,
        'expected_by_phase': project_migration.EXPECTED_BY_PHASE,
        'accumulated_uploads': [
            {key: row[key] for key in ('handle', 'name', 'size')} for row in thread_uploads(conversation)
        ],
    }


def propose_schema():
    return {
        'type': 'function',
        'function': {
            'name': 'propose_project_migration',
            'description': (
                'Open an explicit confirmation card for the PMO Lead to create a migrated project workspace and '
                'classify every uploaded document directly into its native PSL Factory slot. '
                'Only call once you have classified the uploaded files and resolved (or explicitly listed) any missing '
                'documents or milestones. Never creates a project until the PMO Lead confirms.'
            ),
            'parameters': {
                'type': 'object',
                'properties': {
                    'project_name': {'type': 'string', 'minLength': 2, 'maxLength': 200},
                    'client_name': {'type': 'string', 'maxLength': 160},
                    'current_phase': {'type': 'string', 'enum': list(project_migration.PHASES)},
                    'files': {
                        'type': 'array',
                        'minItems': 1,
                        'maxItems': 12,
                        'items': {
                            'type': 'object',
                            'properties': {
                                'handle': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'},
                                'slot': {'type': 'string', 'enum': list(project_migration.SLOTS)},
                                'note': {'type': 'string', 'maxLength': 240},
                            },
                            'required': ['handle', 'slot'],
                            'additionalProperties': False,
                        },
                    },
                    'milestones': {
                        'type': 'array',
                        'maxItems': 30,
                        'items': {
                            'type': 'object',
                            'properties': {
                                'name': {'type': 'string', 'minLength': 1, 'maxLength': 160},
                                'status': {
                                    'type': 'string',
                                    'enum': ['planned', 'in_progress', 'completed_pending_proof', 'completed_with_proof', 'at_risk'],
                                },
                                'target_date': {'type': 'string', 'maxLength': 32},
                                'note': {'type': 'string', 'maxLength': 240},
                            },
                            'required': ['name', 'status'],
                            'additionalProperties': False,
                        },
                    },
                    'missing_items': {
                        'type': 'array',
                        'maxItems': 20,
                        'items': {'type': 'string', 'maxLength': 240},
                    },
                    'summary': {'type': 'string', 'maxLength': 500},
                },
                'required': ['project_name', 'current_phase', 'files'],
                'additionalProperties': False,
            },
        },
    }


def _preview(value):
    """Keep untrusted text visible inside a single Markdown field."""
    return re.sub(r'([\\|*_~\x60<>\[\]])', r'\\\1', ' '.join(value.splitlines()))


def _setup_summary(outcome):
    applied = []
    pending = []
    if outcome['rules_applied']:
        applied.append(f"organisation rules ({outcome['rules_applied']})")
    if outcome['rules_pending']:
        pending.append(f"rules needing project values ({outcome['rules_pending']})")
    elif not outcome['rules_applied']:
        pending.append('organisation rules')
    if outcome['templates_copied']:
        applied.append(f"templates ({outcome['templates_copied']})")
    else:
        pending.append('templates')
    (applied if outcome['roles_synced'] else pending).append('staff roles')
    (applied if outcome['signature_applied'] else pending).append('client signature rule')
    lines = []
    if applied:
        lines.append('Applied — ' + ', '.join(applied) + '.')
    if pending:
        lines.append('Skipped or pending setup — ' + ', '.join(pending) + '.')
    return '\n'.join(lines)


def propose(conversation, *, project_name, current_phase, files, client_name='', milestones=(), missing_items=(), summary=''):
    """Validate the proposed classification and render an explicit Lead confirmation card."""
    if not can_migrate(conversation):
        raise PermissionDenied('Only the PMO Lead with project creation authority can migrate a project.')
    title = (project_name or '').strip()
    if not title or len(title) > 200 or not title.isprintable():
        raise ValidationError('Enter a valid project name (up to 200 characters).')
    if current_phase not in project_migration.PHASES:
        raise ValidationError('Choose a valid project lifecycle phase.')
    if not files:
        raise ValidationError('Attach at least one project document before proposing a migration.')

    available = {row['handle']: row for row in thread_uploads(conversation)}
    if len(files) > 12:
        raise ValidationError('Choose at most twelve files.')
    verified = []
    for item in files:
        if not isinstance(item, dict) or set(item) - {'handle', 'slot', 'note'}:
            raise ValidationError('Choose a file handle and classification from the migration guide.')
        handle = item.get('handle')
        if not isinstance(handle, str) or handle not in available:
            raise ValidationError('Choose distinct files attached to this conversation.')
        slot = item.get('slot')
        if not isinstance(slot, str) or slot not in project_migration.SLOTS:
            raise ValidationError('Choose a valid factory slot.')
        verified.append(dict(available.pop(handle), slot=slot, slot_label=project_migration.SLOTS[slot][0],
                             note=str(item.get('note') or '').strip()[:240]))

    clean_milestones = project_migration._clean_milestones(milestones)
    clean_missing = project_migration._clean_missing(missing_items)
    phase_label = project_migration.PHASES[current_phase]
    client = (client_name or '').strip()[:160]
    note_summary = (summary or '').strip()[:500]

    lines = [
        f'## Project Migration Preview: {_preview(title)}',
        '',
        f'- **Project name:** {_preview(title)}',
    ]
    if client:
        lines.append(f'- **Client:** {_preview(client)}')
    lines.extend([
        f'- **Lifecycle phase:** {phase_label} (`{current_phase}`)',
        '',
        '### Classified Documents',
        '| Document | Native Factory Slot | Fingerprint | Classification note |',
        '| --- | --- | --- | --- |',
    ])
    for item in verified:
        lines.append(f"| {_preview(item['name'])} | **{item['slot_label']}** (`{item['slot']}`) "
                     f"| `{item['sha256'][:12]}…` | {_preview(item['note'])} |")

    if clean_milestones:
        lines.extend([
            '',
            '### Milestones Captured',
            '| Milestone | Status | Target Date | Milestone note |',
            '| --- | --- | --- | --- |',
        ])
        for m in clean_milestones:
            status_label = m['status'].replace('_', ' ').title()
            lines.append(f"| {_preview(m['name'])} | {status_label} (`{m['status']}`) "
                         f"| {_preview(m['target_date']) or 'Not stated'} | {_preview(m['note'])} |")

    if clean_missing:
        lines.extend(['', '### Open Gaps Recorded for Follow-Up'])
        for gap in clean_missing:
            lines.append(f'- {_preview(gap)}')

    if note_summary:
        lines.extend(['', f'**Summary:** {_preview(note_summary)}'])

    lines.extend([
        '',
        'Nothing has been created yet. Click **Confirm project migration** to provision the project and file all '
        'classified documents directly into the factory, or reply with corrections / attach any missing files.',
    ])

    state = {
        'stage': 'confirm',
        'project_name': title,
        'client_name': client,
        'current_phase': current_phase,
        'files': verified,
        'milestones': clean_milestones,
        'missing_items': clean_missing,
        'summary': note_summary,
        'uploaded_docs': [
            {'upload_id': u['upload_id'], 'name': u['name'], 'size': u['size'], 'sha256': u['sha256']}
            for u in verified
        ],
    }
    return Reply(
        '\n'.join(lines),
        title=f'Migrate project · {title}',
        state=state,
        status='Check before I proceed',
        suggestions=['Confirm project migration', 'Cancel'],
    )


def matches(question, state):
    if state.get('stage') != 'confirm':
        return False
    q = question.strip().rstrip('.!?')
    return bool(_CONFIRM_RE.match(q) or _CANCEL_RE.match(q))


def current(conversation, state):
    if not state:
        return True
    if state.get('stage') == 'confirm':
        available = {row['handle']: row for row in thread_uploads(conversation)}
        if not can_migrate(conversation) or not 1 <= len(state.get('files', [])) <= 12:
            return False
        for item in state['files']:
            row = available.pop(item.get('handle'), None)
            if (not row or any(item.get(k) != v for k, v in row.items())
                    or item.get('slot') not in project_migration.SLOTS):
                return False
    return True


def needs_worker(conversation, question, state):
    return False


def handle(conversation, question, state, key, hint=None):
    q = question.strip().rstrip('.!?')
    if state.get('stage') == 'confirm':
        if _CANCEL_RE.match(q):
            return Reply(
                'Project migration cancelled. No project workspace was created and your uploaded files remain private.',
                title='Migration cancelled',
                state={},
                status='Cancelled',
                suggestions=['What do I have left to do?', 'What can I start?'],
            )
        if _CONFIRM_RE.match(q):
            if not current(conversation, state):
                raise ValidationError('The migration files changed. Review the attachments again.')
            result = project_migration.migrate_project(
                conversation.actor,
                tenant=conversation.case.tenant,
                synthetic=conversation.case.synthetic,
                operation_key=key,
                project_name=state['project_name'],
                current_phase=state['current_phase'],
                uploads_with_slots=state['files'],
                client_name=state.get('client_name', ''),
                milestones=state.get('milestones', []),
                missing_items=state.get('missing_items', []),
                summary=state.get('summary', ''),
            )
            filed_lines = '\n'.join(
                f"- `{item['filename']}` → **{item['slot_label']}** (Evidence #{item['evidence_id']} v{item['version']})"
                for item in result['filed']
            )
            answer = (
                f"## Project Migrated: {result['title']}\n\n"
                f"The workspace was created.\n\n{_setup_summary(result['provisioning'])}\n\n"
                f"### Filed Factory Inputs\n"
                f"{filed_lines}\n"
                f"- Migration manifest recorded as **Evidence #{result['manifest_evidence_id']}**\n\n"
                f"Open **{result['title']}** below to see every classified document and detail inside the factory."
            )
            return Reply(
                answer,
                title=f"Migrated · {result['title']}",
                state={'migrated_case_id': result['case_id']},
                status='Project migrated',
                links=[link(f"Open {result['title']}", result['url'])],
                suggestions=['Start planning', 'What do I have left to do?', 'Show my active work'],
            )
    return None
