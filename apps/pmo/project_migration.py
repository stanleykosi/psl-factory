"""Deterministic PMO Lead project migration: provision a native project and classify uploaded files into factory slots."""
import json
from pathlib import PurePath

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from adapters import case_uploads
from apps.agents.chat_doc_intake import ALLOWED_SUFFIXES, EVIDENCE_TEXT_LIMIT, MAX_FILE_BYTES, _extract_bounded
from apps.agents.models import CaseUpload
from apps.agents.upload_views import file_workspaces
from apps.core.models import Audit
from apps.core.services import add_evidence, event
from apps.documents.contracts import digest
from apps.identity import intake as identity
from apps.identity.services import require
from .models import ProjectMigrationReceipt
from apps.identity.factory_access import department_memberships
from apps.policy import organisation_rules

SLOTS = {
    'requirements': ('Requirements (PRD / BRD / RFP)', 'Business requirements, PRD, BRD or RFP scope specification'),
    'plan': ('Project Plan & Schedule', 'Project plan, WBS, timeline, milestone schedule or delivery roadmap'),
    'costing': ('Costing & Budget', 'Commercial costing sheet, pricing workbook or approved project budget'),
    'engineering_estimate': ('Engineering Estimate', 'Technical effort estimate, architecture or engineering sizing'),
    'security_estimate': ('Security Estimate', 'Security review, compliance sizing or infosec assessment'),
    'sow': ('Scope of Work (SOW)', 'Scope of Work, commercial contract or statement of deliverables'),
    'signature': ('Signed Approval / Contract', 'Signed SOW, client approval email, purchase order or formal sign-off'),
    'completion': ('Milestone / UAT Sign-off', 'Completed milestone proof, UAT sign-off or client acceptance certificate'),
    'meeting_minutes': ('Meeting Minutes', 'Kickoff notes, steering committee minutes or formal meeting log'),
    'change_request': ('Change Request', 'Formal scope change, variation order or CR assessment'),
    'issue': ('Risk & Issue Log', 'RAID log, issue tracker, defect list or escalation notes'),
    'weekly_report': ('Status / Weekly Report', 'Weekly client status update, progress deck or leadership summary'),
    'deployment_checklist': ('Release & Go-Live Checklist', 'Deployment checklist, rollback plan, handover or go-live readiness'),
    'project_brief': ('Project Reference Document', 'General project context or supporting document not matching a narrower slot'),
}

PHASES = {
    'pre_sale': 'Pre-sale / Bid',
    'planning': 'Planning & Costing',
    'delivery': 'Active Delivery',
    'uat_release': 'UAT & Release Readiness',
    'hypercare': 'Go-Live & Hypercare',
    'closure': 'Closure & Handover',
}

EXPECTED_BY_PHASE = {
    'pre_sale': ['requirements', 'costing'],
    'planning': ['requirements', 'plan', 'costing', 'sow'],
    'delivery': ['requirements', 'plan', 'costing', 'sow', 'signature'],
    'uat_release': ['requirements', 'plan', 'sow', 'signature', 'deployment_checklist'],
    'hypercare': ['requirements', 'plan', 'sow', 'signature', 'deployment_checklist', 'completion'],
    'closure': ['requirements', 'plan', 'sow', 'signature', 'completion'],
}

REQUIRED_INITIAL_GRANTS = frozenset({'case.read', 'evidence.add'})


def _actor_label(actor):
    return (actor.get_full_name() or actor.get_username() or f'user #{actor.pk}').strip()


def can_migrate(actor, *, tenant, synthetic):
    """True only for an active PMO Lead with valid technical case-creation authority for this tenant."""
    if actor is None or not getattr(actor, 'is_authenticated', False) or not getattr(actor, 'is_active', False):
        return False
    is_pmo_lead = department_memberships(actor, 'pmo-lead').filter(
        mode='lead', case__tenant=tenant, case__synthetic=synthetic,
    ).exists()
    if not is_pmo_lead:
        return False
    try:
        cfg = identity.current(actor, tenant, 'create_cases')
    except (PermissionDenied, ValidationError):
        return False
    return (
        'project' in cfg.value.get('kinds', [])
        and REQUIRED_INITIAL_GRANTS <= set(cfg.value.get('initial_actions', []))
        and (cfg.value.get('classification') == 'synthetic') == bool(synthetic)
    )


def _clean_milestones(raw_milestones):
    cleaned = []
    for item in (raw_milestones or [])[:30]:
        if not isinstance(item, dict):
            continue
        name = str(item.get('name') or '').strip()[:160]
        if not name:
            continue
        status = str(item.get('status') or 'planned').strip().lower()
        if status not in ('planned', 'in_progress', 'completed_pending_proof', 'completed_with_proof', 'at_risk'):
            status = 'planned'
        cleaned.append({
            'name': name,
            'status': status,
            'target_date': str(item.get('target_date') or '').strip()[:32],
            'note': str(item.get('note') or '').strip()[:240],
        })
    return cleaned


def _clean_missing(raw_missing):
    cleaned = []
    for item in (raw_missing or [])[:20]:
        text = str(item or '').strip()[:240]
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned


def _provisioning(case):
    """Report only setup confirmed by the native project intake receipts."""
    rules = 'policy.organisation_rules_applied'
    template = 'organisation.template_copied'
    roles = 'policy.staff_roles_synced'
    signature = 'policy.client_signature_rules_in_force'
    events = Audit.objects.filter(case=case, action__in=[rules, template, roles, signature]).order_by('pk')
    rows = list(events.values_list('action', 'data'))
    receipts = dict(rows)
    rule_data = receipts.get(rules, {})
    role_data = receipts.get(roles, {})
    return {
        'rules_applied': len(rule_data.get('applied', [])),
        'rules_pending': len(rule_data.get('needing_values', [])),
        'templates_copied': sum(action == template for action, _ in rows),
        'roles_synced': bool(role_data.get('configuration') and not role_data.get('revoked')),
        'signature_applied': signature in receipts,
    }


def migrate_project(
    actor,
    *,
    tenant,
    synthetic,
    operation_key,
    project_name,
    current_phase,
    uploads_with_slots,
    client_name='',
    milestones=(),
    missing_items=(),
    summary='',
):
    """Provision a real project workspace and file every classified upload into its native factory Evidence slot."""
    if not can_migrate(actor, tenant=tenant, synthetic=synthetic):
        raise PermissionDenied('Only the PMO Lead with project creation authority can migrate a project.')

    title = (project_name or '').strip()
    if not title or len(title) > 200 or not title.isprintable():
        raise ValidationError('Enter a valid project name (up to 200 characters).')
    if current_phase not in PHASES:
        raise ValidationError('Choose a valid project lifecycle phase.')
    if not uploads_with_slots or len(uploads_with_slots) > 12:
        raise ValidationError('Attach between 1 and 12 project documents to migrate.')

    if not operation_key or len(str(operation_key)) > 200:
        raise ValidationError('A migration operation key is required.')
    key = dict(actor=actor, tenant=tenant, operation_key=str(operation_key))
    fingerprint = digest(dict(synthetic=synthetic, project_name=project_name, current_phase=current_phase,
                              client_name=client_name, milestones=milestones, missing_items=missing_items,
                              summary=summary, uploads=uploads_with_slots))
    existing = _replay(key, fingerprint)
    if existing is not None:
        return existing

    readable = file_workspaces(actor).filter(tenant=tenant, synthetic=synthetic)
    resolved = []
    seen_ids = set()
    for entry in uploads_with_slots:
        upload_id = int(entry['upload_id'])
        slot = str(entry.get('slot') or '').strip()
        if slot not in SLOTS:
            raise ValidationError(f'Unknown project document slot: {slot}')
        if upload_id in seen_ids:
            raise ValidationError('Classify each upload once.')
        seen_ids.add(upload_id)
        upload = CaseUpload.objects.select_related('case').filter(
            pk=upload_id, actor_id=actor.pk, case__in=readable,
        ).first()
        if upload is None:
            raise ValidationError(f'Uploaded file #{upload_id} is unavailable. Re-attach the file and try again.')
        if entry.get('sha256') and upload.sha256 != entry['sha256']:
            raise ValidationError(f'File {upload.name} changed before confirmation. Re-attach the file and try again.')
        if PurePath(upload.name).suffix.lower() not in ALLOWED_SUFFIXES or not 0 < upload.size <= MAX_FILE_BYTES:
            raise ValidationError(f'File {upload.name} is not an allowed PDF, Word, Excel, CSV or text document.')
        resolved.append((upload, slot, str(entry.get('note') or '').strip()[:240]))

    if not resolved:
        raise ValidationError('At least one verified document is required for project migration.')

    prepared = {upload.pk: _extract_bounded(upload.name, case_uploads.read(upload), limit=EVIDENCE_TEXT_LIMIT)
                for upload, _, _ in resolved}
    return _commit(key, fingerprint, synthetic, title, current_phase, resolved, prepared,
                   client_name, milestones, missing_items, summary)


def _replay(key, fingerprint):
    receipt = ProjectMigrationReceipt.objects.select_related('project').filter(**key).first()
    if receipt is None:
        return None
    if receipt.input_digest != fingerprint:
        raise ValidationError('IDEMPOTENCY_CONFLICT: This key already identifies a different migration.')
    require(key['actor'], receipt.project, 'case.read')
    return receipt.result


@transaction.atomic
def _commit(key, fingerprint, synthetic, title, current_phase, resolved, prepared,
            client_name, milestones, missing_items, summary):
    actor, tenant, operation_key = key['actor'], key['tenant'], key['operation_key']
    # Match native intake lock ordering, including the first concurrent insert.
    identity.lock_users([actor.pk])
    if not can_migrate(actor, tenant=tenant, synthetic=synthetic):
        raise PermissionDenied
    existing = _replay(key, fingerprint)
    if existing is not None:
        return existing
    readable = file_workspaces(actor).filter(tenant=tenant, synthetic=synthetic)
    for upload, _, _ in resolved:
        if not CaseUpload.objects.select_for_update().filter(
                pk=upload.pk, actor=actor, case_id=upload.case_id, case__in=readable,
                name=upload.name, size=upload.size, sha256=upload.sha256).first():
            raise ValidationError('Migration source changed. Review the files again.')
    start_reference = 'pmo-migration:' + digest([actor.pk, str(operation_key)])[:40]
    case = identity.create_case(actor, tenant, start_reference, title, 'project')
    if case.evidence.filter(kind='project_migration_manifest').exists():
        raise ValidationError('An earlier migration has no execution receipt. Reconcile the original manifest.')
    provisioning = _provisioning(case)
    actor_name = _actor_label(actor)
    client = (client_name or '').strip()[:160]
    clean_milestones = _clean_milestones(milestones)
    clean_missing = _clean_missing(missing_items)
    clean_summary = (summary or '').strip()[:500]

    filed = []
    for upload, slot, note in resolved:
        excerpt, truncated = prepared[upload.pk]
        slot_label = SLOTS[slot][0]
        header = [
            f'Migrated Document: {upload.name}',
            f'Factory Slot: {slot_label} ({slot})',
            f'Project: {title}',
            f'Migrated by: {actor_name}',
            f'File SHA-256: {upload.sha256}',
            f'Size: {upload.size:,} bytes',
        ]
        if client:
            header.append(f'Client: {client}')
        if note:
            header.append(f'Classification Note: {note}')
        if truncated:
            header.append('Note: Content truncated to fit the evidence body limit.')
        body = '\n'.join(header) + '\n\n' + excerpt
        source = f'Project migration ({slot_label}): {upload.name} · upload #{upload.pk} · approved by {actor_name}'[:255]
        ev = add_evidence(actor, case.pk, slot, body[:99000], source)
        filed.append({
            'upload_id': upload.pk,
            'filename': upload.name,
            'sha256': upload.sha256,
            'slot': slot,
            'slot_label': slot_label,
            'evidence_id': ev.pk,
            'version': ev.version,
        })

    manifest_payload = {
        'schema': 'psl.pmo-project-migration/v1',
        'project_name': title,
        'client_name': client,
        'current_phase': current_phase,
        'current_phase_label': PHASES[current_phase],
        'migrated_by': actor_name,
        'summary': clean_summary,
        'filed_documents': filed,
        'milestones': clean_milestones,
        'missing_items': clean_missing,
    }
    manifest_source = f'Project migration manifest · {title} · approved by {actor_name}'[:255]
    manifest_ev = add_evidence(
        actor,
        case.pk,
        'project_migration_manifest',
        json.dumps(manifest_payload, indent=2, sort_keys=True),
        manifest_source,
    )

    audit_data = {
        'project_case_id': str(case.pk),
        'project_name': title,
        'client_name': client,
        'current_phase': current_phase,
        'manifest_evidence_id': manifest_ev.pk,
        'filed_count': len(filed),
        'slots': sorted({item['slot'] for item in filed}),
        'milestones_count': len(clean_milestones),
        'missing_count': len(clean_missing),
        'migrated_by': actor.pk,
    }
    event(actor, case, 'pmo.project_migrated', **audit_data)

    # Also record an audit entry on PSL · Organisation so Admin sees every migrated project centrally.
    rule_set = organisation_rules.current_set(tenant, synthetic)
    if rule_set is not None and rule_set.home_id and rule_set.home_id != case.pk:
        event(actor, rule_set.home, 'pmo.project_migrated', **audit_data)

    result = {
        'case_id': str(case.pk),
        'title': case.title,
        'provisioning': provisioning,
        'url': f'/projects/{case.pk}',
        'current_phase': current_phase,
        'current_phase_label': PHASES[current_phase],
        'client_name': client,
        'filed': filed,
        'manifest_evidence_id': manifest_ev.pk,
        'milestones': clean_milestones,
        'missing_items': clean_missing,
    }
    ProjectMigrationReceipt.objects.create(**key, synthetic=synthetic, input_digest=fingerprint,
                                           project=case, manifest=manifest_ev, result=result)
    return result
