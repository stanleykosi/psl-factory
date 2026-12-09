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


def _update_existing(actor, case, issue, current, values, evidence, note):
    save_state(actor, case, issue, {
        **{key: values[key] for key in ('title', 'kind', 'module', 'description', 'assigned_engineer', 'date_opened', 'date_opened_text',
                                        'date_closed', 'date_closed_text', 'jira_ticket', 'status')},
        'screenshot': values['screenshot'] or current.screenshot,
        'severity': current.severity, 'owner': current.owner, 'next_action': current.next_action,
        'acknowledged_at': current.acknowledged_at, 'resolved_at': current.resolved_at, 'evidence': evidence,
        'fix': current.fix, 'root_cause': current.root_cause, 'external_links': current.external_links, 'note': note,
    })


def apply_rows(actor, case, rows, *, owner_for, evidence, clean_name, track_removed):
    """Bring the register in line with workbook rows (an upload, or the linked workbook's scheduled read).
    A new row becomes an issue and its follow-up starts; a changed row adds a new state with its history; a row that left the
    workbook is flagged, never deleted. One workbook ID is one issue and so never starts two follow-ups."""
    created, updated, skipped, screenshots_imported = 0, 0, 0, 0
    issue_ids = []
    project_prefix = str(case.pk).split('-')[0].upper()
    seen = set()
    from .issue_follow_up import start as start_follow_up
    from .issue_models import IssueFollowUp
    for row in rows:
        status = row['status'] if row['status'] in ISSUE_STATUSES else 'Open'
        ref = row['reference'] if row.get('has_explicit_reference', True) else f'{project_prefix}-{row["reference"]}'[:160]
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
            'title': (row.get('title') or row['description'])[:240],
            'kind': (row.get('issue_type') or 'Bug')[:100],
            'module': (row.get('module') or '')[:120],
            'description': (row.get('description') or '')[:4000],
            'assigned_engineer': (row.get('engineer_assigned') or '')[:240],
            'date_opened': _parse_iso(row.get('date_opened')),
            'date_opened_text': (row.get('date_opened_text') or '')[:80],
            'date_closed': _parse_iso(row.get('date_closed')),
            'date_closed_text': (row.get('date_closed_text') or '')[:80],
            'jira_ticket': _jira_display(row),
            'screenshot': screenshot,
            'status': status,
        }
        note = f'Imported from {clean_name} (sheet: {row.get("module") or "-"})'

        seen.add(ref)
        owner, known = owner_for(row)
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
            IssueFollowUp.objects.update_or_create(issue=issue, defaults={'from_workbook': True, 'state': 'held'})
            start_follow_up(actor, case, issue, owner_known=known)
        else:
            current = existing.current
            changed = not (current is None or current.status == 'Closed' or _same_template_state(current, values))
            if changed:
                _update_existing(actor, case, existing, current, values, evidence, note)
                event(actor, case, 'issue.workbook_row_changed', issue=existing.pk, reference=ref)
                updated += 1
            else:
                skipped += 1
            issue_ids.append(existing.pk)
            follow = IssueFollowUp.objects.filter(issue=existing).first()
            if follow is None or not follow.from_workbook:
                IssueFollowUp.objects.update_or_create(issue=existing, defaults={'from_workbook': True, **({} if follow else {'state': 'held'})})
            start_follow_up(actor, case, Issue.objects.select_related('current').get(pk=existing.pk), owner_known=known)

    if track_removed:
        for follow in IssueFollowUp.objects.filter(issue__case=case, from_workbook=True).select_related('issue'):
            gone = follow.issue.reference not in seen
            if follow.removed_from_workbook != gone:
                follow.removed_from_workbook = gone
                follow.save(update_fields=['removed_from_workbook', 'updated_at'])
                event(actor, case, 'issue.removed_from_workbook' if gone else 'issue.back_in_workbook', issue=follow.issue_id)
    return {'created': created, 'updated': updated, 'skipped': skipped, 'screenshots': screenshots_imported, 'issue_ids': issue_ids}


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

    counts = apply_rows(actor, case, rows, owner_for=lambda row: (owner, True), evidence=evidence, clean_name=clean_name,
                        track_removed=True)
    created, updated, skipped, screenshots_imported = (counts[k] for k in ('created', 'updated', 'skipped', 'screenshots'))
    issue_ids = counts['issue_ids']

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
