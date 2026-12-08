"""Import a PSL Issue & Incident Tracker .xlsx workbook directly into a project's native Issue register."""
from datetime import date
import hashlib
import json

from django.core.exceptions import ValidationError
from django.db import transaction

from adapters import case_uploads
from adapters.pmo_issue_workbook import ISSUE_STATUSES, parse_xlsx
from apps.agents.models import CaseUpload
from apps.core.services import add_evidence, bump, event, lock_case
from apps.identity.services import require
from apps.pmo.issue_models import Issue, IssueState
from apps.pmo.issues import owned, save_state


def _store_screenshot(actor, case, row):
    raw = row.get('screenshot_bytes')
    if not raw:
        return None
    ext = row.get('screenshot_ext') or '.png'
    sha = hashlib.sha256(raw).hexdigest()
    key = hashlib.sha256(f'{case.pk}:{actor.pk}:{sha}'.encode()).hexdigest()
    case_uploads.put(key, raw)
    safe_ref = ''.join(ch if ch.isalnum() or ch in '-_' else '_' for ch in row['reference'])[:80] or 'issue'
    upload, _ = CaseUpload.objects.get_or_create(
        key=key,
        defaults={
            'case': case,
            'actor': actor,
            'sha256': sha,
            'size': len(raw),
            'name': f'{safe_ref}-screenshot{ext}'[:160],
        },
    )
    return upload


def _parse_iso(value):
    if not value:
        return None
    return date.fromisoformat(value)


def _jira_display(row):
    if row.get('jira'):
        ticket = row['jira']
        if ticket.get('site'):
            return f"https://{ticket['site']}.atlassian.net/browse/{ticket['key']}"
        return ticket['key']
    return (row.get('jira_raw') or '').strip()[:240]


def _default_next_action(row):
    status = row['status']
    if status == 'Closed':
        return 'Imported as closed from PSL issue tracker workbook'
    if status == 'Resolved':
        return 'Confirm QA and PM closure on imported resolution'
    if row.get('engineer_assigned'):
        return f"Follow up with {row['engineer_assigned']}"[:1000]
    return 'Review imported issue and confirm next step'


def _same_template_state(current, values):
    return all(getattr(current, key) == values[key] for key in (
        'title', 'kind', 'module', 'description', 'assigned_engineer',
        'date_opened', 'date_opened_text', 'date_closed', 'date_closed_text',
        'jira_ticket', 'status',
    )) and (values['screenshot'] is None or current.screenshot_id == values['screenshot'].pk)


@transaction.atomic
def import_issue_workbook(actor, case_id, data, filename, owner_id, expected, *, project_reference=None):
    """Parse and import a PSL issue tracker .xlsx into the project's native Issue register."""
    case = lock_case(actor, case_id, 'issue.manage', expected)
    require(actor, case, 'evidence.add')
    if case.kind != 'project':
        raise ValidationError('Issue workbooks can only be imported into a project workspace.')
    owner = owned(case, owner_id)
    parsed = parse_xlsx(data, project_reference=project_reference)
    rows = parsed['rows']
    if not rows:
        raise ValidationError('No issue rows matched this project in the uploaded workbook.')

    clean_name = (filename or 'issue-tracker.xlsx').strip()[:160]
    workbook_sha = hashlib.sha256(data).hexdigest()
    evidence = add_evidence(
        actor,
        case.pk,
        'issue_workbook_import',
        json.dumps({
            'filename': clean_name,
            'sha256': workbook_sha,
            'sheets': parsed['sheets'],
            'row_count': len(rows),
            'project_reference': project_reference or None,
        }, sort_keys=True),
        f'psl-issue-workbook:{clean_name}',
    )

    created, updated, skipped, screenshots_imported = 0, 0, 0, 0
    issue_ids = []
    project_prefix = str(case.pk).split('-')[0].upper()

    for row in rows:
        status = row['status'] if row['status'] in ISSUE_STATUSES else 'Open'
        ref = row['reference'] if row.get('has_explicit_reference') else f'{project_prefix}-{row["reference"]}'[:160]
        existing = Issue.objects.select_related('current').filter(tenant=case.tenant, reference=ref).first()
        if existing is not None and existing.case_id != case.pk:
            raise ValidationError(
                f'Issue reference "{ref}" already belongs to another project in this organisation. '
                'Add a unique ISSUE ID column before importing.'
            )

        screenshot = _store_screenshot(actor, case, {**row, 'reference': ref})
        if screenshot is not None:
            screenshots_imported += 1

        values = {
            'title': row['title'][:240],
            'kind': row['issue_type'][:100],
            'module': row['module'][:120],
            'description': row['description'][:4000],
            'assigned_engineer': row['engineer_assigned'][:240],
            'date_opened': _parse_iso(row['date_opened']),
            'date_opened_text': row['date_opened_text'][:80],
            'date_closed': _parse_iso(row['date_closed']),
            'date_closed_text': row['date_closed_text'][:80],
            'jira_ticket': _jira_display(row),
            'screenshot': screenshot,
            'status': status,
        }
        note = f'Imported from {clean_name} (sheet: {row["module"]})'

        if existing is None:
            issue = Issue.objects.create(case=case, tenant=case.tenant, reference=ref)
            save_state(actor, case, issue, {
                **values,
                'severity': None,
                'owner': owner,
                'next_action': _default_next_action(row),
                'acknowledged_at': None,
                'resolved_at': None,
                'evidence': evidence,
                'fix': None,
                'root_cause': None,
                'external_links': [],
                'note': note,
            })
            created += 1
            issue_ids.append(issue.pk)
        else:
            current = existing.current
            if current is None or current.status == 'Closed' or _same_template_state(current, values):
                skipped += 1
                issue_ids.append(existing.pk)
                continue
            save_state(actor, case, existing, {
                'title': values['title'],
                'kind': values['kind'],
                'module': values['module'],
                'description': values['description'],
                'assigned_engineer': values['assigned_engineer'],
                'date_opened': values['date_opened'],
                'date_opened_text': values['date_opened_text'],
                'date_closed': values['date_closed'],
                'date_closed_text': values['date_closed_text'],
                'jira_ticket': values['jira_ticket'],
                'screenshot': values['screenshot'] or current.screenshot,
                'severity': current.severity,
                'owner': current.owner,
                'next_action': current.next_action,
                'status': values['status'],
                'acknowledged_at': current.acknowledged_at,
                'resolved_at': current.resolved_at,
                'evidence': evidence,
                'fix': current.fix,
                'root_cause': current.root_cause,
                'external_links': current.external_links,
                'note': note,
            })
            updated += 1
            issue_ids.append(existing.pk)

    event(
        actor,
        case,
        'issue.workbook_imported',
        filename=clean_name,
        sha256=workbook_sha,
        evidence_id=evidence.pk,
        created=created,
        updated=updated,
        skipped=skipped,
        screenshots_imported=screenshots_imported,
        sheets=parsed['sheets'],
    )
    bump(case)
    case.refresh_from_db(fields=['revision'])
    return {
        'case_revision': case.revision,
        'filename': clean_name,
        'evidence_id': evidence.pk,
        'created': created,
        'updated': updated,
        'skipped': skipped,
        'screenshots_imported': screenshots_imported,
        'sheets': parsed['sheets'],
        'issue_ids': issue_ids,
    }
