import json
import os
import re
from uuid import UUID
from urllib.error import HTTPError, URLError

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from adapters import pmo_trackers
from apps.core.models import Case
from apps.documents.contracts import digest
from apps.pmo.activity_feeds import INTERVAL, ProjectActivityFeed, record


def bindings(raw):
    configs = json.loads(raw)
    if not isinstance(configs, list) or len(configs) > 100:
        raise ValueError('Expected a list of up to 100 project sources.')
    result, used = [], set()
    for config in configs:
        kind = config['kind']
        if kind != 'workbook':
            raise ValueError('Invalid project source configuration.')
        if config.get('mode') == 'project_workbook':
            allowed = {'kind', 'case', 'auth_env', 'mode', 'drive', 'item', 'sheets'}
            required = {'kind', 'case', 'auth_env', 'mode', 'drive', 'item'}
            if not required.issubset(config) or not set(config).issubset(allowed):
                raise ValueError('Invalid project workbook source configuration.')
            identity = {'mode': 'project_workbook', 'drive': config['drive'], 'item': config['item']}
            # A dedicated project workbook may only belong to one PSL project.
            source = digest(identity)
            feed_identity = {**identity, 'sheets': config.get('sheets')}
        else:
            required = {'drive', 'item', 'table', 'project_reference', 'columns'}
            if set(config) != required | {'kind', 'case', 'auth_env'}:
                raise ValueError('Invalid project source configuration.')
            identity = {key: config[key] for key in required}
            # Prevent the same upstream project from being accidentally exposed in two PSL workspaces.
            source = digest({key: value for key, value in identity.items() if key != 'columns'})
            feed_identity = identity
        if not isinstance(config['auth_env'], str) or not re.fullmatch(r'PSL_PMO_FEED_AUTH_[A-Z0-9_]+', config['auth_env']):
            raise ValueError('Select a configured tracker credential reference.')
        if (kind, source) in used:
            raise ValueError('A tracker project is assigned more than once.')
        used.add((kind, source))
        case = Case.objects.get(pk=UUID(config['case']), kind='project')
        result.append((case, kind, digest(feed_identity), config))
    return result


class Command(BaseCommand):
    help = 'Refresh approved read-only PMO trackers. Existing good snapshots survive an unavailable source.'

    def add_arguments(self, parser):
        parser.add_argument('--force', action='store_true', help='Refresh before the next scheduled check.')

    def handle(self, *args, **options):
        raw = os.environ.get('PSL_PMO_TRACKERS')
        from apps.pmo.jira_projects import connection_for
        try:
            settings = bindings(raw) if raw is not None else []
        except (KeyError, TypeError, ValueError, Case.DoesNotExist):
            self.stderr.write('Check the workbook tracker configuration and its case IDs. Existing bindings retained.')
            settings, raw = [], None
        active = []
        with transaction.atomic():
            if raw is not None:
                desired = {(case.pk, kind, source) for case, kind, source, _ in settings}
                for feed in ProjectActivityFeed.objects.select_for_update().filter(project={}, enabled=True):
                    if (feed.case_id, feed.kind, feed.source_key) not in desired:
                        feed.enabled = False
                        feed.save(update_fields=['enabled'])
            for case, kind, source, config in settings:
                feed, _ = ProjectActivityFeed.objects.get_or_create(case=case, kind=kind, source_key=source)
                if not feed.enabled:
                    feed.enabled = True
                    feed.available = False
                    feed.checked_at = None
                    feed.current = None
                    feed.last_success = None
                    feed.save(update_fields=['enabled', 'available', 'checked_at', 'current', 'last_success'])
                active.append((feed, config))
        for feed in ProjectActivityFeed.objects.filter(kind='jira', enabled=True).exclude(project={}).select_related('case'):
            connection = connection_for(feed.case)
            config = {**feed.project, 'auth_env': connection['auth_env']} if connection and connection['site'] == feed.project['site'] else None
            active.append((feed, config))
        for feed, config in active:
            started = timezone.now()
            version = feed.project.get('linked_at')
            if config is None:
                record(feed.pk, started, None, withdraw=True, link_version=version)
                continue
            if not options['force'] and feed.checked_at and started - feed.checked_at < INTERVAL:
                continue
            try:
                reader = pmo_trackers.jira if feed.kind == 'jira' else pmo_trackers.workbook
                record(feed.pk, started, reader(config), link_version=version)
            except pmo_trackers.TrackerAccessWithdrawn:
                record(feed.pk, started, None, withdraw=True, link_version=version)
                self.stderr.write(f'Project tracker {feed.pk} has no current credential.')
            except HTTPError as exc:
                record(feed.pk, started, None, withdraw=exc.code in (401, 403, 404), link_version=version)
                self.stderr.write(f'Project tracker {feed.pk} returned HTTP {exc.code}.')
            except (ValidationError, URLError, OSError, ValueError, TypeError, KeyError, AttributeError):
                record(feed.pk, started, None, link_version=version)
                self.stderr.write(f'Project tracker {feed.pk} unavailable. Previous observations retained.')
        from apps.pmo import issue_workbook_link
        from apps.pmo.issue_models import IssueWorkbookLink
        for linked in IssueWorkbookLink.objects.select_related('case', 'linked_by'):
            if options['force'] or issue_workbook_link.due(linked):
                if not issue_workbook_link.check(linked):
                    self.stderr.write(f'Issue workbook for project {linked.case_id} not read: {linked.last_message}')
