"""A project's linked Microsoft 365 issue workbook: link it, read it on a schedule or on request, and keep the register in step.
The Microsoft credential stays in server configuration (auth_env); nothing here asks for or stores a secret."""
import json
import os
import re
from datetime import timedelta
from urllib.error import HTTPError, URLError

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from adapters import pmo_trackers
from apps.core.models import Case
from apps.core.services import add_evidence, bump, event, lock_case
from apps.identity.models import Grant
from apps.identity.services import require
from apps.policy.services import decision_authority
from .issue_models import IssueWorkbookLink
from .issue_workbook_import import apply_rows
from .jira_projects import can_link as pmo_lead_can_link

INTERVAL = timedelta(minutes=5)  # the same scheduled interval as the other project trackers (activity_feeds.INTERVAL)


def connection_for(case):
    """The organisation's Microsoft 365 connection (server configuration), or None when PSL has not set it up."""
    try:
        config = json.loads(os.environ.get('PSL_WORKBOOK_CONNECTIONS', '{}'))[case.tenant]
        if (not re.fullmatch(r'PSL_PMO_FEED_AUTH_[A-Z0-9_]+', config['auth_env']) or case.synthetic != config.get('synthetic', False)):
            return None
        return config
    except (TypeError, KeyError, ValueError):
        return None


def can_link(actor, case):
    """The project's PM (the PM decision authority) or its PMO lead."""
    if not actor.is_active:
        return False
    if actor.is_superuser or pmo_lead_can_link(actor, case):
        return True
    try:
        require(actor, case, 'issue.manage')
        decision_authority(actor, case, 'PM')
        return True
    except (PermissionDenied, ValidationError):
        return False


def link_for(case):
    return IssueWorkbookLink.objects.filter(case=case).select_related('linked_by').first()


def link(actor, case_id, revision, *, share_url=None, drive=None, item=None, name=None, sheets=None, get=None):
    case = Case.objects.get(pk=case_id, kind='project')
    require(actor, case, 'issue.read')
    if not can_link(actor, case):
        raise PermissionDenied('Only the project’s PM or a PMO lead links its issue workbook.')
    connection = connection_for(case)
    if not connection:
        raise ValidationError('PSL’s Microsoft 365 connection isn’t set up yet. Upload a copy meanwhile.')
    if share_url:
        try:
            found = pmo_trackers.workbook_share(share_url, connection['auth_env'], get)
        except (HTTPError, URLError, OSError, KeyError, TypeError, ValueError):
            raise ValidationError('Microsoft 365 could not open that link. Check it and that PSL has access to the workbook.') from None
    elif drive and item:
        found = {'drive': drive.strip(), 'item': item.strip(), 'name': (name or 'Issue workbook').strip()[:240]}
    else:
        raise ValidationError('Paste the workbook’s share link, or give its drive and item.')
    with transaction.atomic():
        case = lock_case(actor, case_id, 'issue.read', revision)
        if not can_link(actor, case):
            raise PermissionDenied
        row, _ = IssueWorkbookLink.objects.update_or_create(case=case, defaults={
            **found, 'sheets': sheets or None, 'linked_by': actor, 'checked_at': None, 'last_ok': False, 'last_message': ''})
        event(actor, case, 'issue.workbook_linked', name=row.name, drive=row.drive, item=row.item)
        bump(case)
    return row


def owner_resolver(case, fallback):
    """The engineer a workbook row names, when exactly one PSL user who may own issues matches; else the PM waits to assign one."""
    users = {}
    for grant in Grant.objects.filter(case=case, action='issue.own', active=True).select_related('user'):
        user = grant.user
        for label in (user.username, user.get_full_name()):
            if label.strip():
                users.setdefault(label.strip().lower(), set()).add(user.pk)
    by_id = {g.user_id: g.user for g in Grant.objects.filter(case=case, action='issue.own', active=True).select_related('user')}

    def resolve(row):
        first = re.split(r'\s*/\s*', (row.get('engineer_assigned') or '').strip())[0].lower()
        ids = users.get(first, set())
        if len(ids) == 1:
            return by_id[next(iter(ids))], True
        return fallback, False
    return resolve


def check(link_row, *, get=None, now=None):
    """Read the workbook now (the scheduled sync's own path) and bring the register in step. All or nothing: a failed read or a
    failure part-way leaves the register as it was and says so; the next run starts clean."""
    now = now or timezone.now()
    case = link_row.case
    connection = connection_for(case)
    ok, message = False, ''
    if not connection:
        message = 'PSL’s Microsoft 365 connection isn’t set up.'
    else:
        try:
            config = {'mode': 'project_workbook', 'drive': link_row.drive, 'item': link_row.item, 'sheets': link_row.sheets,
                      'auth_env': connection['auth_env']}
            rows = pmo_trackers.workbook(config, get)
            with transaction.atomic():
                actor = link_row.linked_by
                locked = lock_case(actor, case.pk, 'issue.manage')
                evidence = add_evidence(actor, case.pk, 'issue_workbook_sync', json.dumps(
                    {'name': link_row.name, 'row_count': len(rows), 'read_at': now.isoformat()}, sort_keys=True), f'm365-workbook:{link_row.name}'[:500])
                counts = apply_rows(actor, locked, rows, owner_for=owner_resolver(locked, actor), evidence=evidence,
                                    clean_name=link_row.name, track_removed=True)
                event(actor, locked, 'issue.workbook_synced', created=counts['created'], updated=counts['updated'], skipped=counts['skipped'])
                bump(locked)
            ok, message = True, f"{counts['created']} new, {counts['updated']} changed"
        except pmo_trackers.TrackerAccessWithdrawn:
            message = 'PSL’s Microsoft 365 credential is unavailable.'
        except HTTPError as exc:
            message = f'Microsoft 365 answered {exc.code}.'
        except (ValidationError, PermissionDenied) as exc:
            message = '; '.join(getattr(exc, 'messages', None) or [str(exc)])[:300]
        except (URLError, OSError, ValueError, TypeError, KeyError, AttributeError):
            message = 'The workbook could not be read. The register is as it was.'
    IssueWorkbookLink.objects.filter(pk=link_row.pk).update(checked_at=now, last_ok=ok, last_message=message[:300])
    link_row.refresh_from_db()
    return ok


def due(link_row, now=None):
    now = now or timezone.now()
    return link_row.checked_at is None or now - link_row.checked_at >= INTERVAL
