"""Read project-scoped Jira Cloud tasks and a named Excel table. No provider writes."""
from contextvars import ContextVar
from datetime import date
import json
import os
import re
from time import monotonic
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.core.exceptions import ValidationError


MAX_JIRA_BYTES = 32_000_000
_import_budget = ContextVar('jira_import_budget', default=None)
MAX_JIRA_PAGES = 100
MAX_JIRA_ROWS = 10_000
JIRA_TIMEOUT_SECONDS = 60
REQUEST_TIMEOUT_SECONDS = 15


class TrackerAccessWithdrawn(ValidationError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_json(url, auth_variable, *, timeout=REQUEST_TIMEOUT_SECONDS):
    if not re.fullmatch(r'PSL_PMO_FEED_AUTH_[A-Z0-9_]+', auth_variable or ''):
        raise ValidationError('Configure a tracker credential reference.')
    auth = os.environ.get(auth_variable, '')
    if not auth.startswith(('Bearer ', 'Basic ')) or '\r' in auth or '\n' in auth:
        raise TrackerAccessWithdrawn('The tracker credential is unavailable.')
    request = Request(url, headers={'Authorization': auth, 'Accept': 'application/json'})
    budget = _import_budget.get()
    deadline = budget['deadline'] if budget else monotonic() + timeout
    data = bytearray()
    opener = build_opener(NoRedirect())
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise ValidationError('Tracker exceeded the import time limit.')
    with opener.open(request, timeout=min(timeout, remaining)) as response:
        sock = getattr(getattr(getattr(response, 'fp', None), 'raw', None), '_sock', None)
        while True:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise ValidationError('Tracker exceeded the import time limit.')
            if sock is not None:
                sock.settimeout(min(timeout, remaining))
            cap = min(4_000_000 - len(data), budget['bytes'] if budget else 4_000_000)
            block = response.read1(min(65536, cap+1))
            if monotonic() >= deadline:
                raise ValidationError('Tracker exceeded the import time limit.')
            if not block:
                break
            if len(block) > cap:
                raise ValidationError('Tracker response exceeds the import limit.')
            if budget:
                budget['bytes'] -= len(block)
            data.extend(block)
    try:
        return json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise ValidationError('Invalid tracker response.') from exc


def text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValidationError('A tracker row has a missing or oversized field.')
    return value.strip()


def jira_project(site, identifier, auth_env):
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', site) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,59}|[1-9][0-9]{0,18}', identifier):
        raise ValidationError('Enter a Jira project key or numeric project ID.')
    info = read_json(f'https://{site}.atlassian.net/rest/api/3/project/{identifier}', auth_env)
    project_id = text(info['id'], 19)
    if not re.fullmatch(r'[1-9][0-9]{0,18}', project_id):
        raise ValidationError('Jira returned an invalid project.')
    return {'site': site, 'project_id': project_id, 'key': text(info['key'], 60), 'name': text(info['name'], 240)}


def jira(config, get=None):
    budget = {'deadline': monotonic() + JIRA_TIMEOUT_SECONDS, 'bytes': MAX_JIRA_BYTES}
    token = _import_budget.set(budget)
    try:
        return _jira(config, get, budget)
    except (ValueError, KeyError, AttributeError, TypeError, OverflowError) as exc:
        raise ValidationError('Jira returned an invalid project page.') from exc
    finally:
        _import_budget.reset(token)


def _jira(config, get, budget):
    site = config['site']
    project = str(config['project_id'])
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', site) or not re.fullmatch(r'[1-9][0-9]{0,18}', project):
        raise ValidationError('Select a Jira Cloud site and numeric project ID.')
    base = f'https://{site}.atlassian.net/rest/api/3/search/jql?'
    params = {'jql': f'project = {project} AND level IS EMPTY ORDER BY key', 'fields': 'project,summary,status,assignee,issuetype,priority,duedate,updated,security', 'maxResults': 100}
    rows, tokens = [], set()
    deadline = budget['deadline']
    received = 0

    def time_left():
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ValidationError('Jira exceeded the project import time limit.')
        return remaining

    for _ in range(MAX_JIRA_PAGES):
        url = base + urlencode(params)
        remaining = time_left()
        if get is None and remaining < REQUEST_TIMEOUT_SECONDS:
            page = read_json(url, config['auth_env'], timeout=remaining)
        else:
            page = (get or read_json)(url, config['auth_env'])
        time_left()
        if get is not None:
            budget['bytes'] -= len(json.dumps(page, ensure_ascii=False).encode())
            if budget['bytes'] < 0:
                raise ValidationError('Tracker response exceeds the import limit.')
        if not isinstance(page, dict) or not isinstance(page.get('issues'), list):
            raise ValidationError('Missing Jira issue page.')
        received += len(page['issues'])  # Restricted issues also consume the worker's budget.
        if received > MAX_JIRA_ROWS:
            raise ValidationError('Jira exceeded the project issue limit.')
        for issue in page['issues']:
            fields = issue['fields']
            if str(fields['project']['id']) != project:
                raise ValidationError('Jira returned a different project.')
            # A restricted issue must never inherit the wider Factory project's audience.
            if fields.get('security') is not None:
                continue
            assignee = fields['assignee']
            category = fields['status']['statusCategory']['key']
            due = fields.get('duedate')
            if due is not None:
                due = date.fromisoformat(text(due, 10)).isoformat()
            rows.append({'reference': text(issue['key'], 160), 'description': text(fields['summary'], 1000),
                         'status': text(fields['status']['name'], 120), 'category': text(category, 40),
                         'owner': text(assignee['displayName'], 240) if assignee else None,
                         'account': text(assignee['accountId'], 200) if assignee else None,
                         'issue_type': text(fields['issuetype']['name'], 120),
                         'priority': text(fields['priority']['name'], 120) if fields.get('priority') else None,
                         'due': due, 'updated': text(fields['updated'], 64)})
        time_left()
        token = page.get('nextPageToken')
        if not token and page.get('isLast') is True:
            return rows
        if not isinstance(token, str) or not token or len(token) > 4096 or token in tokens:
            break
        tokens.add(token)
        params['nextPageToken'] = token
    raise ValidationError('Jira did not return a complete project.')


def workbook_ticket(value):
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r'(?:(?:https://([a-z0-9][a-z0-9-]{0,62})\.atlassian\.net/browse/))?'
                         r'([A-Z][A-Z0-9_]{0,59}-[1-9][0-9]{0,18})', value.strip())
    if match:
        return {'site': match[1], 'key': match[2]}


OPTIONAL_TABLE_COLUMNS = (
    'jira_issue',
    'title',
    'module',
    'issue_type',
    'engineer_assigned',
    'date_opened',
    'date_closed',
    'screenshot',
)


def _workbook_project_sheets(config, get):
    """Read a project-dedicated multi-tab Excel workbook (no Project column or Excel Table required)."""
    from adapters import pmo_issue_workbook as template

    drive, item = (quote(text(config[key], 200), safe='') for key in ('drive', 'item'))
    sheets = config.get('sheets')
    if sheets is None:
        listing = get(f'https://graph.microsoft.com/v1.0/drives/{drive}/items/{item}/workbook/worksheets', config['auth_env'])
        values = listing.get('value')
        if not isinstance(values, list) or not values:
            raise ValidationError('The support workbook has no readable worksheets.')
        sheets = [entry['name'] for entry in values if isinstance(entry, dict) and isinstance(entry.get('name'), str) and entry['name'].strip()]
    if not isinstance(sheets, list) or not sheets or len(sheets) > template.MAX_SHEETS:
        raise ValidationError('Select between 1 and 30 worksheets for the project workbook.')

    rows, seen, matched_sheets = [], set(), 0
    for sheet_name in sheets:
        name = text(sheet_name, 120)
        sheet_ref = quote(name, safe='')
        url = f"https://graph.microsoft.com/v1.0/drives/{drive}/items/{item}/workbook/worksheets/{sheet_ref}/usedRange(valuesOnly=true)"
        grid = get(url, config['auth_env']).get('values')
        if not isinstance(grid, list) or not grid or not isinstance(grid[0], list):
            continue
        header_map = template.map_headers(grid[0])
        if ('title' not in header_map and 'description' not in header_map) or 'status' not in header_map:
            if config.get('sheets') is not None:
                raise ValidationError(f'Worksheet "{name}" headers do not match the PSL issue tracker template.')
            continue
        matched_sheets += 1
        for parsed in template.parse_sheet_values(name, grid):
            if parsed['reference'] in seen:
                raise ValidationError(f'The workbook repeats issue reference "{parsed["reference"]}".')
            seen.add(parsed['reference'])
            issue = {
                'reference': parsed['reference'],
                'title': parsed['title'],
                'description': parsed['description'][:1000],
                'status': parsed['status'],
                'module': parsed['module'],
                'issue_type': parsed['issue_type'],
                'engineer_assigned': parsed['engineer_assigned'],
                'date_opened': parsed['date_opened'],
                'date_opened_text': parsed['date_opened_text'],
                'date_closed': parsed['date_closed'],
                'date_closed_text': parsed['date_closed_text'],
                'has_screenshot': parsed['has_screenshot'],
                'has_explicit_reference': parsed.get('has_explicit_reference', True),
            }
            if parsed.get('jira'):
                issue['jira'] = parsed['jira']
            rows.append(issue)
    if matched_sheets == 0:
        raise ValidationError('No worksheet matched the PSL issue tracker headers.')
    return rows


def workbook(config, get=None):
    get = get or read_json
    if config.get('mode') == 'project_workbook':
        return _workbook_project_sheets(config, get)
    from adapters import pmo_issue_workbook as template

    # Mapping the project column is compulsory when reading a shared multi-project Excel table.
    drive, item, table = (quote(text(config[key], 200), safe='') for key in ('drive', 'item', 'table'))
    url = f'https://graph.microsoft.com/v1.0/drives/{drive}/items/{item}/workbook/tables/{table}/range'
    values = get(url, config['auth_env']).get('values')
    if not isinstance(values, list) or not values or not isinstance(values[0], list):
        raise ValidationError('The support table has no readable header.')
    columns = config['columns']
    keys = ('project', 'reference', 'description', 'status')
    allowed = set(keys) | set(OPTIONAL_TABLE_COLUMNS)
    if (not set(keys).issubset(columns) or not set(columns).issubset(allowed)
            or len(set(columns.values())) != len(columns)):
        raise ValidationError('Select distinct project, issue reference, description and status columns, and optionally PSL template or Jira columns.')
    headers = values[0]
    if any(headers.count(header) != 1 for header in columns.values()):
        raise ValidationError('The support tracker headers changed.')
    indices = [headers.index(columns[key]) for key in keys]
    optional_idx = {key: headers.index(columns[key]) for key in OPTIONAL_TABLE_COLUMNS if key in columns}
    expected = text(config['project_reference'], 160)
    rows = []
    for row in values[1:]:
        if not isinstance(row, list) or len(row) <= max(indices):
            raise ValidationError('The support tracker has an incomplete row.')
        project, ref, description, status = (row[i] for i in indices)
        if str(project).strip() == expected:
            clean_status = template.normalize_status(text(status, 120))
            issue = {'reference': text(str(ref) if type(ref) is int else ref, 160),
                     'description': text(description, 1000), 'status': clean_status}
            if 'jira_issue' in optional_idx and optional_idx['jira_issue'] < len(row):
                ticket = workbook_ticket(row[optional_idx['jira_issue']])
                if ticket:
                    issue['jira'] = ticket
            if 'title' in optional_idx and optional_idx['title'] < len(row) and str(row[optional_idx['title']] or '').strip():
                issue['title'] = str(row[optional_idx['title']]).strip()[:240]
            if 'module' in optional_idx and optional_idx['module'] < len(row) and str(row[optional_idx['module']] or '').strip():
                issue['module'] = str(row[optional_idx['module']]).strip()[:120]
            if 'issue_type' in optional_idx and optional_idx['issue_type'] < len(row):
                norm_type = template.normalize_type(row[optional_idx['issue_type']])
                if norm_type:
                    issue['issue_type'] = norm_type
            if 'engineer_assigned' in optional_idx and optional_idx['engineer_assigned'] < len(row):
                eng_text, _ = template.parse_engineers(row[optional_idx['engineer_assigned']])
                if eng_text:
                    issue['engineer_assigned'] = eng_text
            if 'date_opened' in optional_idx and optional_idx['date_opened'] < len(row):
                iso, raw_text = template.parse_date_cell(row[optional_idx['date_opened']])
                if iso:
                    issue['date_opened'] = iso
                if raw_text:
                    issue['date_opened_text'] = raw_text
            if 'date_closed' in optional_idx and optional_idx['date_closed'] < len(row):
                iso, raw_text = template.parse_date_cell(row[optional_idx['date_closed']])
                if iso:
                    issue['date_closed'] = iso
                if raw_text:
                    issue['date_closed_text'] = raw_text
            if 'screenshot' in optional_idx and optional_idx['screenshot'] < len(row):
                issue['has_screenshot'] = not template.is_no_screenshot_text(row[optional_idx['screenshot']])
            rows.append(issue)
    return rows


SHARE_HOSTS = ('.sharepoint.com', '.sharepoint.us', '1drv.ms', 'onedrive.live.com', 'office.com', '.office.com')


def workbook_share(url, auth_env, get=None):
    """Resolve a pasted Microsoft 365 share link to the workbook's drive, item and name. A read; nothing is written."""
    import base64
    from urllib.parse import urlparse
    get = get or read_json
    parsed = urlparse((url or '').strip())
    host = parsed.hostname or ''
    if parsed.scheme != 'https' or not any(host == h.lstrip('.') or host.endswith(h) for h in SHARE_HOSTS):
        raise ValidationError('Paste the Microsoft 365 share link of the workbook (it starts with https:// and is a SharePoint or OneDrive link).')
    token = 'u!' + base64.urlsafe_b64encode(url.strip().encode()).decode().rstrip('=')
    info = get(f'https://graph.microsoft.com/v1.0/shares/{quote(token, safe="!")}/driveItem?$select=id,name,parentReference', auth_env)
    try:
        return {'drive': text(info['parentReference']['driveId'], 200), 'item': text(info['id'], 200), 'name': text(info['name'], 240)}
    except (KeyError, TypeError):
        raise ValidationError('Microsoft 365 did not recognise that link as a workbook.') from None
