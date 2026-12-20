"""Free-form in-chat document inspection and Lead-only domain-wide promotion with Admin visibility."""
from pathlib import PurePath
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from adapters import case_uploads, upload_text
from apps.core.presentation import workspace_name
from apps.core.services import add_evidence, event
from apps.identity.factory_access import department_memberships
from apps.identity.services import can, require
from apps.policy import organisation_rules
from .chat_types import Reply, link
from .models import CaseUpload
from .upload_views import file_workspaces

ALLOWED_SUFFIXES = {'.pdf', '.docx', '.xlsx', '.csv', '.txt'}
MAX_FILE_BYTES = 5 * 1024 * 1024
CHAT_EXCERPT_LIMIT = 10000
EVIDENCE_TEXT_LIMIT = 90000

DOMAIN_FOR_PERSONA = {
    'chidi': ('finance', 'Finance', 'finance-lead', 'finance_domain_document'),
    'tola': ('pmo', 'PMO', 'pmo-lead', 'pmo_domain_document'),
}


def domain_info(persona):
    return DOMAIN_FOR_PERSONA.get(persona)


def home_case(conversation):
    rule_set = organisation_rules.current_set(conversation.case.tenant, conversation.case.synthetic)
    if rule_set is not None and rule_set.home_id:
        return rule_set.home
    return conversation.case


def can_promote(actor, conversation):
    info = domain_info(conversation.persona)
    if not info or actor is None or not getattr(actor, 'is_active', False):
        return False
    _, _, role, _ = info
    is_lead = department_memberships(actor, role).filter(
        mode='lead',
        case__tenant=conversation.case.tenant,
        case__synthetic=conversation.case.synthetic,
    ).exists()
    if not is_lead:
        return False
    home = home_case(conversation)
    return can(actor, home, 'evidence.add')


def promote_chip(persona):
    info = domain_info(persona)
    return f'Save document across {info[1]}' if info else ''


def _extract_bounded(name, data, limit=CHAT_EXCERPT_LIMIT):
    """Extract readable text from an upload, gracefully truncating large files instead of failing."""
    suffix = PurePath(name).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise ValidationError('Choose a PDF, Word, Excel, CSV or text file.')
    try:
        return upload_text.extract(name, data, text_limit=limit), False
    except ValidationError as exc:
        if 'exceeds the agent text limit' not in str(exc):
            raise
    readers = {'.docx': upload_text.word, '.xlsx': upload_text.excel, '.pdf': upload_text.pdf}
    if suffix in ('.txt', '.csv'):
        text = upload_text._decode_text(data)
        if '\x00' in text or not text.strip():
            raise ValidationError('The file has no readable text.')
        return text[:limit], len(text) > limit
    lines, size, truncated = [], 0, False
    for line in readers[suffix](data):
        if size + len(line) + 1 > limit:
            remaining = max(0, limit - size)
            if remaining > 40:
                lines.append(line[:remaining])
            truncated = True
            break
        lines.append(line)
        size += len(line) + 1
    text = '\n'.join(lines)
    if not text.strip() or '\x00' in text:
        raise ValidationError('The file has no readable text. Scanned PDFs need text recognition first.')
    return text, truncated


def _resolve_uploads(conversation, file_ids, *, case_id=None):
    if (type(file_ids) is not list or not 1 <= len(file_ids) <= 3
            or any(type(pk) is not int or pk < 1 for pk in file_ids)
            or len(set(file_ids)) != len(file_ids)):
        raise ValidationError('Attach up to three distinct PDF, Word, Excel, CSV or text files.')
    target_id = case_id or conversation.case_id
    case = file_workspaces(conversation.actor).filter(
        pk=target_id, tenant=conversation.case.tenant, synthetic=conversation.case.synthetic,
    ).first()
    if case is None:
        raise PermissionDenied
    require(conversation.actor, case, 'evidence.add')
    found = CaseUpload.objects.filter(pk__in=file_ids, actor_id=conversation.actor_id, case=case).in_bulk()
    if len(found) != len(file_ids):
        raise ValidationError('Use a private PDF, Word, Excel, text or CSV file from this workspace, up to 5 MiB each.')
    ordered = [found[pk] for pk in file_ids]
    for upload in ordered:
        if PurePath(upload.name).suffix.lower() not in ALLOWED_SUFFIXES or not 0 < upload.size <= MAX_FILE_BYTES:
            raise ValidationError('Use a private PDF, Word, Excel, text or CSV file from this workspace, up to 5 MiB each.')
    return case, ordered


def inspect_uploads(conversation, file_ids, *, case_id=None):
    """Read and return bounded metadata + excerpts for uploaded chat documents."""
    case, uploads = _resolve_uploads(conversation, file_ids, case_id=case_id)
    results = []
    for upload in uploads:
        raw = case_uploads.read(upload)
        try:
            excerpt, truncated = _extract_bounded(upload.name, raw, limit=CHAT_EXCERPT_LIMIT)
            error = ''
        except ValidationError as exc:
            excerpt, truncated, error = '', False, '; '.join(exc.messages)
        results.append({
            'upload_id': upload.pk,
            'case_id': str(case.pk),
            'name': upload.name,
            'format': PurePath(upload.name).suffix.lower().lstrip('.'),
            'size': upload.size,
            'sha256': upload.sha256,
            'excerpt': excerpt,
            'truncated': truncated,
            **({'read_error': error} if error else {}),
        })
    return results


def _actor_label(actor):
    return (actor.get_full_name() or actor.get_username() or f'user #{actor.pk}').strip()


def propose(conversation, upload_specs, *, summary=''):
    """Build an explicit Lead confirmation proposal before promoting documents domain-wide."""
    info = domain_info(conversation.persona)
    if not info:
        raise PermissionDenied('Domain-wide document saving is only available in Finance or PMO chats.')
    domain, label, _, kind = info
    if not can_promote(conversation.actor, conversation):
        raise PermissionDenied(f'Only the {label} Lead can approve saving documents across {label}.')
    if not upload_specs:
        raise ValidationError('Attach a document first before saving it across the domain.')
    case_id = upload_specs[0].get('case_id') or conversation.case_id
    ids = [int(item['upload_id']) for item in upload_specs]
    _, uploads = _resolve_uploads(conversation, ids, case_id=case_id)
    by_id = {u.pk: u for u in uploads}
    verified_specs = []
    for spec in upload_specs:
        upload = by_id[int(spec['upload_id'])]
        if spec.get('sha256') and upload.sha256 != spec['sha256']:
            raise ValidationError('The attached file changed. Upload the current file again.')
        verified_specs.append({
            'upload_id': upload.pk,
            'case_id': str(upload.case_id),
            'name': upload.name,
            'size': upload.size,
            'sha256': upload.sha256,
        })
    home = home_case(conversation)
    names = ', '.join(f'`{u["name"]}`' for u in verified_specs)
    lines = [
        f'Ready to save {names} as a **{label}-wide** reference document on **{workspace_name(home)}**.',
        '',
        f'- **Domain scope:** {label} only (available to {label} staff and {"Chidi" if domain == "finance" else "Tola"})',
        f'- **Admin visibility:** Visible to Admin in organisation records and the audit trail',
        f'- **File fingerprint:** `{verified_specs[0]["sha256"][:16]}…`' + (
            f' (+{len(verified_specs) - 1} more)' if len(verified_specs) > 1 else ''
        ),
    ]
    if summary.strip():
        lines.append(f'- **Note:** {summary.strip()[:280]}')
    lines.extend(['', 'Nothing has been saved yet. Confirm to make this document available across ' + label + '.'])
    state = {
        'stage': 'confirm',
        'domain': domain,
        'kind': kind,
        'home_id': str(home.pk),
        'uploads': verified_specs,
        'summary': summary.strip()[:280],
    }
    return Reply(
        '\n'.join(lines),
        title=f'Save across {label}',
        state=state,
        status='Check before I proceed',
        suggestions=['Confirm domain-wide save', 'Cancel'],
    )


@transaction.atomic
def confirm(conversation, state):
    """Commit the Lead-approved document(s) as audited organisation Evidence visible to the domain and Admin."""
    info = domain_info(conversation.persona)
    if not info:
        raise PermissionDenied
    domain, label, _, kind = info
    if state.get('domain') != domain or state.get('kind') != kind:
        raise PermissionDenied(f'Only the {label} Lead can confirm {label} domain documents.')
    if not can_promote(conversation.actor, conversation):
        raise PermissionDenied(f'Only the {label} Lead can approve saving documents across {label}.')
    home = home_case(conversation)
    if str(home.pk) != str(state.get('home_id')):
        raise ValidationError('The organisation workspace changed. Request a fresh save confirmation.')
    specs = state.get('uploads') or []
    if not specs:
        raise ValidationError('No uploaded document is waiting for confirmation.')
    case_id = specs[0].get('case_id') or conversation.case_id
    ids = [int(item['upload_id']) for item in specs]
    _, uploads = _resolve_uploads(conversation, ids, case_id=case_id)
    by_id = {u.pk: u for u in uploads}
    actor_name = _actor_label(conversation.actor)
    summary = (state.get('summary') or '').strip()
    saved = []
    for spec in specs:
        upload = by_id[int(spec['upload_id'])]
        if upload.sha256 != spec.get('sha256'):
            raise ValidationError('The attached file changed before confirmation. Please re-attach it.')
        raw = case_uploads.read(upload)
        excerpt, truncated = _extract_bounded(upload.name, raw, limit=EVIDENCE_TEXT_LIMIT)
        header = [
            f'Document: {upload.name}',
            f'Domain: {label}',
            f'Approved by: {actor_name}',
            f'File SHA-256: {upload.sha256}',
            f'Size: {upload.size:,} bytes',
        ]
        if summary:
            header.append(f'Summary: {summary}')
        if truncated:
            header.append('Note: Content truncated to fit the evidence body limit.')
        body = '\n'.join(header) + '\n\n' + excerpt
        source = f'Domain document ({label}): {upload.name} · upload #{upload.pk} · approved by {actor_name}'[:255]
        ev = add_evidence(conversation.actor, home.pk, kind, body[:99000], source)
        event(
            conversation.actor,
            home,
            'assistant.domain_document_promoted',
            domain=domain,
            kind=kind,
            evidence_id=ev.pk,
            evidence_version=ev.version,
            upload_id=upload.pk,
            filename=upload.name,
            file_sha256=upload.sha256,
            approved_by=conversation.actor_id,
            summary=summary,
        )
        saved.append((upload.name, ev.pk, ev.version))
    bullets = '\n'.join(f'- `{name}` — saved as **Evidence #{pk}** (v{ver})' for name, pk, ver in saved)
    answer = (
        f'Saved to **{label}** on **{workspace_name(home)}**:\n\n'
        f'{bullets}\n\n'
        f'{"Chidi" if domain == "finance" else "Tola"} and your {label} team can now reference '
        f'{"this document" if len(saved) == 1 else "these documents"} in future conversations, '
        f'and Admin can inspect the record and audit entry on {workspace_name(home)}.'
    )
    next_chips = (['Generate a report', 'What can you see in QuickBooks?'] if domain == 'finance'
                  else ['What do I have left to do?', 'What can I start?'])
    return Reply(
        answer,
        title=f'{label} domain document',
        state={'saved_evidence_ids': [pk for _, pk, _ in saved]},
        status='Saved domain-wide',
        links=[link(f'Open {workspace_name(home)}', f'/projects/{home.pk}')],
        suggestions=next_chips,
    )


def domain_documents(conversation, *, query='', limit=8):
    """Read Lead-approved domain-wide documents for the conversation's department."""
    info = domain_info(conversation.persona)
    if not info:
        raise PermissionDenied
    domain, label, role, kind = info
    home = home_case(conversation)
    has_access = (
        can(conversation.actor, home, 'case.read')
        or department_memberships(conversation.actor, role).filter(
            case__tenant=conversation.case.tenant,
            case__synthetic=conversation.case.synthetic,
        ).exists()
    )
    if not has_access:
        raise PermissionDenied
    qs = home.evidence.filter(kind=kind).select_related('created_by').order_by('-created_at', '-pk')
    q = (query or '').strip()
    if q:
        from django.db.models import Q
        qs = qs.filter(Q(source__icontains=q) | Q(body__icontains=q))
    rows = list(qs[:max(1, min(limit, 12))])
    return {
        'domain': label,
        'workspace': workspace_name(home),
        'workspace_url': f'/projects/{home.pk}',
        'count': len(rows),
        'documents': [
            {
                'evidence_id': ev.pk,
                'version': ev.version,
                'source': ev.source,
                'approved_by': _actor_label(ev.created_by) if ev.created_by else '',
                'recorded_at': ev.created_at.isoformat(),
                'excerpt': ev.body[:3000],
            }
            for ev in rows
        ],
    }


_CONFIRM_RE = re.compile(r'^(?:confirm(?:\s+domain[- ]wide)?\s+save|yes,?\s*confirm|approve\s+domain[- ]wide\s+save)$', re.I)
_CANCEL_RE = re.compile(r'^(?:cancel|never\s*mind|no,?\s*cancel|don\'t\s+save|do\s+not\s+save)$', re.I)
_PROMOTE_RE = re.compile(
    r'^(?:save\s+(?:this\s+|the\s+)?document(?:s)?\s+(?:across|for|to)\s+(?:finance|pmo|the\s+(?:domain|department))|'
    r'make\s+(?:this|it|the\s+document)\s+(?:system|domain)[- ]wide)$',
    re.I,
)


def matches(question, state):
    q = question.strip().rstrip('.!?')
    if not q:
        return False
    if state.get('stage') == 'confirm':
        return bool(_CONFIRM_RE.match(q) or _CANCEL_RE.match(q))
    if state.get('uploaded_docs') and _PROMOTE_RE.match(q):
        return True
    return False


def current(conversation, state):
    if not state:
        return True
    if state.get('stage') == 'confirm':
        return can_promote(conversation.actor, conversation)
    return True


def needs_worker(conversation, question, state):
    return bool(state.get('attachments'))


def handle(conversation, question, state, key, hint=None):
    q = question.strip().rstrip('.!?')
    if state.get('stage') == 'confirm':
        if _CANCEL_RE.match(q):
            return Reply('Cancelled. Your uploaded file stays private to you and was not saved across the domain.',
                         title='Cancelled', state={}, status='Cancelled',
                         suggestions=['What do I have left to do?', 'What can I start?'])
        if _CONFIRM_RE.match(q):
            return confirm(conversation, state)
        return Reply('Choose “Confirm domain-wide save” to save this document across your domain, or “Cancel” to keep it private.',
                     title='Check before I proceed', state=state, status='Check before I proceed',
                     suggestions=['Confirm domain-wide save', 'Cancel'])
    if state.get('uploaded_docs') and _PROMOTE_RE.match(q):
        return propose(conversation, state['uploaded_docs'])
    files = state.get('attachments') or []
    if files:
        inspected = inspect_uploads(conversation, files)
        info = domain_info(conversation.persona)
        label = info[1] if info else 'your department'
        lines = []
        for item in inspected:
            if item.get('read_error'):
                lines.append(f'- `{item["name"]}`: could not read text ({item["read_error"]})')
            else:
                preview = item['excerpt'][:600].strip()
                lines.append(f'**{item["name"]}** ({item["size"]:,} bytes)\n\n> {preview.replace(chr(10), chr(10) + "> ")}')
        is_lead = can_promote(conversation.actor, conversation)
        uploaded_specs = [
            {k: item[k] for k in ('upload_id', 'case_id', 'name', 'size', 'sha256')}
            for item in inspected if not item.get('read_error')
        ]
        suggestions = ([promote_chip(conversation.persona)] if is_lead and uploaded_specs else []) + [
            'What do I have left to do?', 'What can I start?',
        ]
        return Reply(
            'I read your attached file:\n\n' + '\n\n'.join(lines),
            title='Attached document',
            state={'uploaded_docs': uploaded_specs, 'can_promote_domain': is_lead},
            status='Document reviewed',
            suggestions=suggestions[:3],
        )
    return None
