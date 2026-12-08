"""Connect an existing Factory project to a read-only Jira Cloud project."""
import json
import os
import re
from collections import Counter
from urllib.error import URLError

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from adapters import pmo_trackers
from apps.core.models import Case
from apps.core.services import bump, event
from apps.documents.contracts import digest
from apps.identity.factory_access import department_cases, project_cases
from apps.identity.services import require
from .activity_feed_models import ProjectActivityFeed
from .activity_feeds import INTERVAL


def connection_for(case):
    try:
        config = json.loads(os.environ.get('PSL_JIRA_CONNECTIONS', '{}'))[case.tenant]
        if (not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', config['site'])
                or not re.fullmatch(r'PSL_PMO_FEED_AUTH_[A-Z0-9_]+', config['auth_env'])
                or case.synthetic != config.get('synthetic', False)):
            return None
        return config
    except (TypeError, KeyError, ValueError):
        return None


def can_link(actor, case):
    return actor.is_active and (actor.is_superuser or department_cases(actor, 'pmo-lead', heads_only=True).filter(pk=case.pk).exists())


def read_case(actor, case_id):
    from django.shortcuts import get_object_or_404
    cases = Case.objects.filter(kind='project') if actor.is_superuser else project_cases(actor)
    case = get_object_or_404(cases, pk=case_id)
    if not can_link(actor, case):
        require(actor, case, 'delivery.progress.read')
    return case


def change(actor, case_id, revision, *, identifier=None, feed_id=None):
    case = read_case(actor, case_id)
    if not can_link(actor, case):
        raise PermissionDenied('A PMO lead or administrator links engineering projects.')
    remote = None
    if identifier:
        connection = connection_for(case)
        if not connection:
            raise ValidationError('Set up the Jira connection for this organisation first.')
        try:
            remote = pmo_trackers.jira_project(connection['site'], identifier.strip().upper(), connection['auth_env'])
        except (URLError, OSError, KeyError, TypeError, ValueError):
            raise ValidationError('Jira could not confirm that project. Check its key and the connection.') from None
    with transaction.atomic():
        case = Case.objects.select_for_update().get(pk=case_id)
        if not can_link(actor, case):
            raise PermissionDenied
        if remote:
            if connection != connection_for(case):
                raise ValidationError('The Jira connection changed. Try the link again.')
            key = digest({k: remote[k] for k in ('site', 'project_id')})
            feed = ProjectActivityFeed.objects.filter(case=case, source_key=key, kind='jira').first()
            if feed and feed.enabled and all(feed.project.get(k) == v for k, v in remote.items()):
                return
        else:
            feed = ProjectActivityFeed.objects.filter(case=case, pk=feed_id, kind='jira').exclude(project={}).first()
            if not feed:
                raise ValidationError('This project link is unavailable.')
            if not feed.enabled:
                return
        if revision != case.revision:
            raise ValidationError('STALE_VERSION: The project changed. Refresh and check its links.')
        if remote:
            try:
                with transaction.atomic():
                    feed, _ = ProjectActivityFeed.objects.update_or_create(case=case, source_key=key, kind='jira',
                        defaults={'project': {**remote, 'linked_at': timezone.now().isoformat()}, 'enabled': True, 'checked_at': None, 'available': False,
                                  'last_success': None, 'current': None})
            except IntegrityError:
                raise ValidationError('That Jira project is already linked to a Factory project.') from None
        else:
            feed.enabled = False
            feed.save(update_fields=['enabled'])
        event(actor, case, 'jira.project_linked' if remote else 'jira.project_unlinked', feed=feed.pk, project=feed.project['project_id'])
        bump(case)


def status(feed):
    if not feed.checked_at:
        return 'waiting'
    if not feed.available:
        return 'unavailable'
    return 'stale' if timezone.now() - feed.last_success > 2 * INTERVAL else 'current'


def view(actor, case, *, search='', page=1, per_page=50):
    connection = connection_for(case)
    feeds = ProjectActivityFeed.objects.filter(case=case, kind='jira', enabled=True).select_related('current').order_by('pk')
    results, links, people = [], [], {}
    counts, issue_types = Counter(), Counter()
    overdue, unassigned_open = 0, 0
    today = timezone.localdate().isoformat()
    observed = False
    for feed in feeds:
        link = feed.project
        if link and (not connection or connection['site'] != link['site']):
            links.append({'id': feed.pk, 'key': link['key'], 'name': link['name'], 'state': 'unavailable', 'last_success': None})
            continue
        links.append({'id': feed.pk, 'key': link.get('key', ''), 'name': link.get('name', 'Engineering tasks'),
                      'state': status(feed), 'last_success': feed.last_success})
        if not feed.current_id or feed.current.feed_id != feed.pk:
            continue
        observed = True
        for row in feed.current.rows:
            owner = row.get('account')
            person = people.setdefault((link.get('site', ''), owner), {'name': row.get('owner'), 'total': 0, 'done': 0})
            person['total'] += 1
            category = row.get('category') or 'unknown'
            counts[category] += 1
            issue_types[row.get('issue_type') or 'Unknown type'] += 1
            if category in ('new', 'indeterminate'):
                unassigned_open += int(not owner)
                overdue += int(bool(row.get('due') and row['due'] < today))
            if category == 'done':
                person['done'] += 1
            if search and not any(search.casefold() in str(row.get(field) or '').casefold()
                                  for field in ('reference', 'description', 'owner', 'priority', 'issue_type', 'status')):
                continue
            results.append({field: row.get(field) for field in
                            ('reference', 'description', 'status', 'owner', 'issue_type', 'priority', 'due', 'updated')})
    results.sort(key=lambda row: (row['updated'] or '', row['reference']), reverse=True)
    return {'title': case.title, 'revision': case.revision, 'can_link': can_link(actor, case),
            'configured': connection is not None, 'links': links, 'total': sum(counts.values()) if observed else None,
            'to_do': counts['new'] if observed else None, 'in_progress': counts['indeterminate'] if observed else None,
            'done': counts['done'] if observed else None, 'other': sum(v for k,v in counts.items() if k not in ('new','indeterminate','done')) if observed else None,
            'attention': {'date': today, 'overdue': overdue, 'unassigned_open': unassigned_open,
                          'by_type': [{'name': name, 'count': n} for name, n in issue_types.most_common()]} if observed else None,
            'people': sorted(people.values(), key=lambda person: (person['name'] or '').casefold()),
            'matching': len(results), 'items': results if per_page is None else results[(page-1)*per_page:page*per_page],
            'more': False if per_page is None else len(results) > page * per_page}


def assistant_sources(actor, cases, question):
    """Use the same project permissions and issue totals shown to staff."""
    from django.http import Http404
    feeds = ProjectActivityFeed.objects.filter(enabled=True, kind='jira', case__in=cases)
    result = []
    words = {word for word in re.findall(r'[\w-]+', question.casefold()) if len(word) > 2}
    for case_id in feeds.order_by('case_id').values_list('case_id', flat=True).distinct()[:20]:
        try:
            case = read_case(actor, case_id)
        except (PermissionDenied, Http404):
            continue
        data = view(actor, case, per_page=None)
        url = f'/projects/{case.pk}/engineering'
        states = ', '.join(link['name'] + ' ' + link['state'] + ' (last read ' +
                           (link['last_success'].isoformat() if link['last_success'] else 'pending') + ')'
                           for link in data['links'])
        fact = (f"{data['total']} visible issues, {data['in_progress']} in progress, {data['done']} done."
                if data['total'] is not None else 'No usable Jira observation yet.')
        if data['attention']:
            attention = data['attention']
            types = ', '.join(f"{item['name']}: {item['count']}" for item in attention['by_type'][:12])
            fact += (f" As of {attention['date']}, {attention['overdue']} open issues are past due and "
                     f"{attention['unassigned_open']} open issues have no owner. Issue types: {types}.")
        owners = sorted(data['people'], key=lambda row: (not any(w in (row['name'] or '').casefold() for w in words), -row['total']))
        counts = ', '.join(f"{row['name'] or 'Unassigned'}: {row['total']} issues, {row['done']} done" for row in owners[:12])
        result.append({'label': case.title + ' · Jira progress', 'fact': f'{fact} {states}. {counts}', 'url': url})
        def relevance(row):
            value = ' '.join(str(row.get(k) or '').casefold() for k in ('description','reference','owner','priority','issue_type','status'))
            return sum(word in value for word in words)
        for row in sorted(data['items'], key=relevance, reverse=True)[:6]:
            result.append({'label': case.title + ' · ' + row['reference'], 'url': url + '?q=' + row['reference'],
                           'fact': f"{row['issue_type'] or 'Issue'}: {row['description']}. Status: {row['status']}. "
                                   f"Assigned to {row['owner'] or 'nobody'}. Priority: {row['priority'] or 'unknown'}. "
                                   f"Due: {row['due'] or 'unknown'}. Last updated: {row['updated'] or 'unknown'}."})
    return result

