"""Private reporting inputs from PSL's existing project trackers."""
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .activity_feed_models import ActivitySnapshot, ProjectActivityFeed
from apps.documents.contracts import digest
from apps.identity.services import require


KINDS = {'jira': ('Engineering tasks', 'delivery.progress.read'), 'workbook': ('Support tracker', 'issue.read')}
INTERVAL = timedelta(minutes=5)


@transaction.atomic
def record(feed_id, started, rows, *, withdraw=False, link_version=None):
    """A later attempt wins, including a failed one. Preserve the last good data."""
    feed = ProjectActivityFeed.objects.select_for_update().get(pk=feed_id)
    if link_version is not None and feed.project.get('linked_at') != link_version:
        return
    if not feed.enabled or (feed.checked_at and started <= feed.checked_at):
        return
    if rows is not None:
        if len({row['reference'] for row in rows}) != len(rows):
            raise ValidationError('The tracker repeats an issue reference.')
        rows = sorted(rows, key=lambda row: row['reference'])
        fingerprint = digest(rows)
        if not feed.current_id or feed.current.fingerprint != fingerprint:
            feed.current = ActivitySnapshot.objects.create(feed=feed, captured_at=started, fingerprint=fingerprint, rows=rows)
        feed.last_success = started
    if withdraw:
        feed.current = None
        feed.last_success = None
    feed.checked_at = started
    feed.available = rows is not None
    feed.save(update_fields=['checked_at', 'last_success', 'available', 'current'])


def review_sources(actor, case):
    try:
        require(actor, case, 'report.read')
    except PermissionDenied:
        return []
    return _sources(actor, case, KINDS)


def visible_jira_tickets(actor, case):
    """Map Jira issue key -> verified Jira Cloud site for current visible tickets on this project."""
    from .jira_projects import connection_for, status
    connection = connection_for(case)
    tickets = {}
    if not connection:
        return tickets
    try:
        require(actor, case, 'delivery.progress.read')
    except PermissionDenied:
        return tickets
    site = connection['site']
    feeds = ProjectActivityFeed.objects.filter(case=case, kind='jira', enabled=True,
                                              project__site=site).select_related('current')
    for feed in feeds:
        if feed.current_id and feed.current.feed_id == feed.pk and status(feed) == 'current':
            for row in feed.current.rows:
                tickets[row['reference']] = site
    return tickets


def resolve_jira_ticket(ticket_or_raw, tickets):
    """Return {'key', 'url'} where url is populated only when verified in this project's synced Jira feed."""
    if not ticket_or_raw:
        return None
    if isinstance(ticket_or_raw, str):
        from adapters.pmo_trackers import workbook_ticket
        parsed = workbook_ticket(ticket_or_raw)
        if not parsed:
            cleaned = ticket_or_raw.strip()
            return {'key': cleaned[:160], 'url': None} if cleaned else None
        ticket = parsed
    else:
        ticket = ticket_or_raw
    key = ticket['key']
    site = tickets.get(key)
    confirmed = site and (ticket.get('site') is None or ticket.get('site') == site)
    return {'key': key, 'url': f'https://{site}.atlassian.net/browse/{key}' if confirmed else None}


def support_sources(actor, case):
    return _sources(actor, case, ('workbook',), tickets=visible_jira_tickets(actor, case))


def _sources(actor, case, kinds, *, tickets=None):
    try:
        require(actor, case, 'case.read')
    except PermissionDenied:
        return []
    permitted = []
    for kind in kinds:
        try:
            require(actor, case, KINDS[kind][1])
        except PermissionDenied:
            continue
        permitted.append(kind)
    result = []
    for feed in ProjectActivityFeed.objects.filter(case=case, kind__in=permitted, enabled=True).select_related('current').order_by('pk'):
        if feed.project:
            from .jira_projects import connection_for
            connection = connection_for(case)
            if not connection or connection['site'] != feed.project['site']:
                continue
        if feed.current_id and feed.current.feed_id != feed.pk:
            continue
        rows = feed.current.rows if feed.current_id else []
        state = 'current' if feed.available else 'unavailable'
        if feed.available and timezone.now() - feed.last_success > 2 * INTERVAL:
            state = 'stale'
        items = []
        for row in rows[:25]:
            item = {key: row[key] for key in ('reference', 'description', 'status')}
            if tickets is not None:
                for extra in ('title', 'module', 'issue_type', 'engineer_assigned',
                              'date_opened', 'date_opened_text', 'date_closed', 'date_closed_text', 'has_screenshot'):
                    if row.get(extra) not in (None, ''):
                        item[extra] = row[extra]
            if tickets is not None and row.get('jira'):
                ticket = row['jira']
                key = ticket['key']
                site = tickets.get(key)
                confirmed = site and (ticket['site'] is None or ticket['site'] == site)
                item['jira'] = {'key': key, 'url': f'https://{site}.atlassian.net/browse/{key}' if confirmed else None}
            items.append(item)
        result.append({'id': feed.pk, 'kind': feed.kind, 'label': KINDS[feed.kind][0], 'state': state,
                       'last_checked': feed.checked_at, 'last_success': feed.last_success,
                       'snapshot_id': feed.current_id, 'count': len(rows) if feed.current_id else None,
                       'items': items})
    return result
