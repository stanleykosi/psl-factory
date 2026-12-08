"""Read project-scoped Jira Cloud tasks and a named Excel table. No provider writes."""
from datetime import date
import json
import os
import re
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.core.exceptions import ValidationError


class TrackerAccessWithdrawn(ValidationError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_json(url, auth_variable):
    if not re.fullmatch(r'PSL_PMO_FEED_AUTH_[A-Z0-9_]+', auth_variable or ''):
        raise ValidationError('Configure a tracker credential reference.')
    auth = os.environ.get(auth_variable, '')
    if not auth.startswith(('Bearer ', 'Basic ')) or '\r' in auth or '\n' in auth:
        raise TrackerAccessWithdrawn('The tracker credential is unavailable.')
    request = Request(url, headers={'Authorization': auth, 'Accept': 'application/json'})
    with build_opener(NoRedirect()).open(request, timeout=15) as response:
        data = response.read(4_000_001)
    if len(data) > 4_000_000:
        raise ValidationError('Tracker response exceeds the import limit.')
    return json.loads(data)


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
    get = get or read_json
    site = config['site']
    project = str(config['project_id'])
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', site) or not re.fullmatch(r'[1-9][0-9]{0,18}', project):
        raise ValidationError('Select a Jira Cloud site and numeric project ID.')
    base = f'https://{site}.atlassian.net/rest/api/3/search/jql?'
    params = {'jql': f'project = {project} AND level IS EMPTY ORDER BY key', 'fields': 'project,summary,status,assignee,issuetype,priority,duedate,updated,security', 'maxResults': 100}
    rows, tokens = [], set()
    while True:
        page = get(base + urlencode(params), config['auth_env'])
        if not isinstance(page.get('issues'), list):
            raise ValidationError('Missing Jira issue page.')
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
        token = page.get('nextPageToken')
        if not token and page.get('isLast') is True:
            return rows
        if not isinstance(token, str) or not token or token in tokens:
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


def workbook(config, get=None):
    get = get or read_json
    # Mapping the project column is compulsory even when the workbook serves only one client.
    drive, item, table = (quote(text(config[key], 200), safe='') for key in ('drive', 'item', 'table'))
    url = f'https://graph.microsoft.com/v1.0/drives/{drive}/items/{item}/workbook/tables/{table}/range'
    values = get(url, config['auth_env']).get('values')
    if not isinstance(values, list) or not values or not isinstance(values[0], list):
        raise ValidationError('The support table has no readable header.')
    columns = config['columns']
    keys = ('project', 'reference', 'description', 'status')
    if (set(columns) not in (set(keys), {*keys, 'jira_issue'})
            or len(set(columns.values())) != len(columns)):
        raise ValidationError('Select distinct project, issue reference, description and status columns, and optionally a Jira ticket column.')
    headers = values[0]
    if any(headers.count(header) != 1 for header in columns.values()):
        raise ValidationError('The support tracker headers changed.')
    indices = [headers.index(columns[key]) for key in keys]
    ticket_column = headers.index(columns['jira_issue']) if 'jira_issue' in columns else None
    expected = text(config['project_reference'], 160)
    rows = []
    for row in values[1:]:
        if not isinstance(row, list) or len(row) <= max(indices):
            raise ValidationError('The support tracker has an incomplete row.')
        project, ref, description, status = (row[i] for i in indices)
        if str(project).strip() == expected:
            issue = {'reference': text(str(ref) if type(ref) is int else ref, 160),
                     'description': text(description, 1000), 'status': text(status, 120)}
            if ticket_column is not None and ticket_column < len(row):
                ticket = workbook_ticket(row[ticket_column])
                if ticket:
                    issue['jira'] = ticket
            rows.append(issue)
    return rows
