"""Tola (PMO Lead) multi-turn project migration confirmation and commit handler."""
import re

from django.core.exceptions import PermissionDenied, ValidationError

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
    """Collect distinct private uploads attached across recent turns of this conversation."""
    turns = conversation.turns.filter(status='answered', operation__isnull=False).order_by('-created_at', '-pk')[:20]
    seen, ids = set(), []
    for turn in turns:
        op = turn.operation or {}
        for pk in op.get('files') or []:
            if isinstance(pk, int) and pk > 0 and pk not in seen:
                seen.add(pk)
                ids.append(pk)
        for item in (op.get('state') or {}).get('uploaded_docs') or []:
            pk = item.get('upload_id') if isinstance(item, dict) else None
            if isinstance(pk, int) and pk > 0 and pk not in seen:
                seen.add(pk)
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
            'case_id': str(found[pk].case_id),
            'name': found[pk].name,
            'size': found[pk].size,
            'sha256': found[pk].sha256,
        }
        for pk in ids if pk in found
    ]


def guide_payload(conversation, current_uploads=()):
    """Provide the native PSL Factory project slots, phase expectations, and accumulated files."""
    if not can_migrate(conversation):
        raise PermissionDenied('Only the PMO Lead can run a project migration.')
    by_id = {u['upload_id']: u for u in thread_uploads(conversation)}
    for u in current_uploads or ():
        by_id[u['upload_id']] = u
    return {
        'slots': {k: {'label': v[0], 'description': v[1]} for k, v in project_migration.SLOTS.items()},
        'phases': project_migration.PHASES,
        'expected_by_phase': project_migration.EXPECTED_BY_PHASE,
        'accumulated_uploads': list(by_id.values()),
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
                                'upload_id': {'type': 'integer', 'minimum': 1},
                                'slot': {'type': 'string', 'enum': list(project_migration.SLOTS)},
                                'note': {'type': 'string', 'maxLength': 240},
                            },
                            'required': ['upload_id', 'slot'],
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

    readable = file_workspaces(conversation.actor).filter(
        tenant=conversation.case.tenant, synthetic=conversation.case.synthetic,
    )
    verified = []
    seen = set()
    for item in files[:12]:
        uid = int(item['upload_id'])
        slot = str(item['slot']).strip()
        if slot not in project_migration.SLOTS:
            raise ValidationError(f'Unknown factory slot: {slot}')
        if uid in seen:
            continue
        seen.add(uid)
        upload = CaseUpload.objects.filter(pk=uid, actor_id=conversation.actor_id, case__in=readable).first()
        if upload is None:
            raise ValidationError(f'Uploaded file #{uid} was not found in your accessible workspace.')
        verified.append({
            'upload_id': upload.pk,
            'name': upload.name,
            'size': upload.size,
            'sha256': upload.sha256,
            'slot': slot,
            'slot_label': project_migration.SLOTS[slot][0],
            'note': str(item.get('note') or '').strip()[:240],
        })
    if not verified:
        raise ValidationError('Attach at least one valid project document.')

    clean_milestones = project_migration._clean_milestones(milestones)
    clean_missing = project_migration._clean_missing(missing_items)
    phase_label = project_migration.PHASES[current_phase]
    client = (client_name or '').strip()[:160]
    note_summary = (summary or '').strip()[:500]

    lines = [
        f'## Project Migration Preview: {title}',
        '',
        f'- **Project name:** {title}',
    ]
    if client:
        lines.append(f'- **Client:** {client}')
    lines.extend([
        f'- **Lifecycle phase:** {phase_label}',
        '- **Visibility:** Native project workspace for PMO Lead & Admin (audited on both the project and PSL · Organisation)',
        '',
        '### Classified Documents',
        '| Document | Native Factory Slot | Fingerprint |',
        '| --- | --- | --- |',
    ])
    for item in verified:
        lines.append(f"| `{item['name']}` | **{item['slot_label']}** | `{item['sha256'][:12]}…` |")

    if clean_milestones:
        lines.extend([
            '',
            '### Milestones Captured',
            '| Milestone | Status | Target Date |',
            '| --- | --- | --- |',
        ])
        for m in clean_milestones:
            status_label = m['status'].replace('_', ' ').title()
            lines.append(f"| {m['name']} | {status_label} | {m['target_date'] or 'Not stated'} |")

    if clean_missing:
        lines.extend(['', '### Open Gaps Recorded for Follow-Up'])
        for gap in clean_missing:
            lines.append(f'- {gap}')

    if note_summary:
        lines.extend(['', f'> {note_summary}'])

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
        return can_migrate(conversation)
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
                f"Provisioned the native project workspace with organisation rules, SOW templates, role visibility "
                f"(including Admin), and client signature rules applied.\n\n"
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
