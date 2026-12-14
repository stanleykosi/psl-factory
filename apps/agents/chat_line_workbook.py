"""Issue trackers. A read-only status, a confirmed import, and the native Microsoft 365 link and check."""
import re
from urllib.parse import urlsplit

from django.core.exceptions import PermissionDenied, ValidationError

from adapters import pmo_issue_workbook, pmo_trackers
from apps.core.factory_api import issues
from apps.documents.contracts import digest
from apps.identity.services import can
from apps.pmo import issue_workbook_link as linked

from .chat_line_tools import Unavailable, display, file_for, invoke
from .chat_types import Reply, link, metric

IMPORT = 'Import issue workbook'
LINK = 'Link issue workbook'
SYNC = 'Sync issue workbook'
STATUS = 'Show issue workbook'
HEADINGS = {'tracker_import': IMPORT, 'tracker_link': LINK, 'tracker_sync': SYNC, 'tracker_status': STATUS}
TRACKER = r'(?:the |a |an |this |my |new |project |excel |linked |microsoft 365 )*issues? (?:workbook|spreadsheet|tracker|template|file)'
PATTERNS = {
    'tracker_import': r'(?:import|upload|load) ' + TRACKER + r'|import (?:the |project )?issues(?: from excel)?',
    'tracker_link': r'(?:link|connect|replace|change) ' + TRACKER,
    'tracker_sync': r'(?:sync|synchroni[sz]e|refresh|recheck) ' + TRACKER + r'|check ' + TRACKER + ' now',
    'tracker_status': r'(?:show|review|check|read|download|export|get|open) (?:me )?' + TRACKER,
}


def command(q):
    return next((key for key, pattern in PATTERNS.items() if re.search(r'\b(?:' + pattern + r')\b', q)), '')


def access(action):
    permissions = ['issue.read']
    if action in ('tracker_import', 'tracker_sync'):
        permissions.append('issue.manage')
    if action == 'tracker_import':
        permissions.append('evidence.add')
    return permissions


def summary(f, panel, *, status='Workbook', message=''):
    current = panel['link']
    options = []
    lines = [message] if message else []
    if current:
        lines.append('Linked workbook · ' + display(current['name']))
        if current['checked_at']:
            last = 'Last successful sync' if current['ok'] else 'Last check failed'
            lines.append(f'{last} · {current["checked_at"]} · {current["message"]}')
        else:
            lines.append('No workbook check has been recorded yet.')
    else:
        lines.append('No workbook is linked to this project.')
    manage = can(f.actor, f.case, 'issue.manage')
    if panel['connection'] == 'ready':
        if current:
            lines.append(f'The scheduled check runs every {panel["interval_minutes"]} minutes.')
            if manage:
                options.append(SYNC)
        if panel['can_link']:
            options.append(LINK)
    else:
        lines.append('Microsoft 365 isn’t connected for this organisation.')
    if manage and can(f.actor, f.case, 'evidence.add'):
        options.append(IMPORT)
    return Reply('\n'.join(lines), state=f.state, title=f.title, status=status, links=f.links, suggestions=options)


def share_link(value):
    parsed = urlsplit(value)
    host = parsed.hostname or ''
    if (parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port or not parsed.path
            or not any(host == item.lstrip('.') or host.endswith(item if item.startswith('.') else '.' + item)
                       for item in pmo_trackers.SHARE_HOSTS)):
        raise ValueError
    return value


def sheet_info(f, upload, reference):
    """Store a few counts, never spreadsheet cells. The confirmed import rereads the exact bytes."""
    signature = digest([upload.pk, upload.sha256, reference])
    cached = f.state.get('sheet_info', {})
    if cached.get('digest') == signature:
        return cached
    try:
        parsed = pmo_issue_workbook.parse_xlsx(file_for(upload).read(), project_reference=reference)
    except (ValidationError, OSError, ValueError, KeyError, IndexError, OverflowError):
        f.clear('tracker')
        f.state.pop('attachments', None)
        f.state.pop('files', None)
        f.ask('tracker', 'I couldn’t read that as a PSL issue tracker. Attach a valid Excel copy using the linked template.',
              upload=True)
    rows = parsed['rows']
    if not rows:
        f.clear('project_reference')
        f.state.pop('attachments', None)
        f.state.pop('files', None)
        f.ask('project_reference', 'No issues matched. Give me the correct project reference, or say “skip” for a '
              'single-project workbook. I’ll ask you for a fresh copy.', suggestions=['Skip', 'Cancel'])
    info = {'digest': signature, 'rows': len(rows), 'sheets': parsed['sheets'],
            'closed': sum(r['status'] in ('Closed', 'Resolved') for r in rows),
            'screenshots': sum('screenshot_bytes' in r for r in rows)}
    f.state['sheet_info'] = info
    return info


def import_tracker(f):
    cid = f.state['case_id']
    register = f.read(issues.register, cid)
    owner = f.choose('owner_id', 'Default owner', [(r['id'], r['name']) for r in register['owners']],
                     prompt='Who should own the new issues from this copy?', empty='No eligible owner is set up here yet.')
    reference = f.field('project_reference', 'Workbook project reference',
                        'If the workbook covers multiple projects, give me the exact value in its Project column. '
                        'For a dedicated workbook say “skip” to include all rows.', max_len=160, skip=True,
                        suggestions=['Skip'])
    if not reference:
        f.facts[-1] = ('Workbook scope', 'All rows from the supplied workbook')
    upload = f.uploaded('tracker', 'Workbook', ('.xlsx',), 'Attach the PSL issue tracker as an Excel workbook (.xlsx, up to 5 MiB).')
    info = sheet_info(f, upload, reference)
    f.facts.append(('Rows', f'{info["rows"]} matched · {info["closed"]} resolved or closed · {info["screenshots"]} screenshots'))
    f.facts.append(('Worksheets', ', '.join(f'{display(s["sheet"])} ({s["rows"]})' for s in info['sheets'])))
    body = dict(case_revision=register['case_revision'], owner_id=owner, project_reference=reference)
    f.confirm('Confirm issue import', [body, info],
              'I’ll add new issues, update changed open records and start eligible follow-ups. '
              'Previously imported rows missing from this copy will be flagged. Closed records stay closed.', durable=True)
    result = invoke(f.actor, issues.import_workbook, cid, body=body, files={'file': file_for(upload)})
    return Reply(f'I imported {result["filename"]} into the project register. '
                 f'{result["created"]} new, {result["updated"]} changed, {result["skipped"]} unchanged. '
                 'The register shows which issues have started follow-up and which need attention.',
                 state=dict(flow='project', action='tracker_import', case_id=cid), title=f.title, status='Imported',
                 links=f.links, suggestions=['Show my issues', STATUS],
                 metrics=[metric('New issues', result['created']), metric('Changed', result['updated']),
                          metric('Screenshots', result['screenshots_imported'])])


def apply(f):
    action, cid = f.state['action'], f.state['case_id']
    f.links = [link('Issue register', f'/projects/{cid}/registers'),
               link('Download Excel template', f'/api/v1/projects/{cid}/issues/template', True)]
    if action == 'tracker_import':
        return import_tracker(f)
    panel = f.read(issues.workbook, cid)
    if action == 'tracker_status':
        return summary(f, panel)
    if panel['connection'] != 'ready':
        return summary(f, panel, status='Connection required')
    current = panel['link']
    body = dict(case_revision=f.case.revision)
    if current:
        f.facts.append(('Current workbook', display(current['name'])))
    if action == 'tracker_link':
        if not panel['can_link']:
            raise PermissionDenied
        url = f.field('share_url', 'Share link', 'Paste the SharePoint or OneDrive HTTPS link for this project’s workbook. '
                      'Use a link that requires organisation access. Never include a password or access token.',
                      parse=share_link)
        # The original message is private. Keep the link out of the assistant's response.
        f.facts[-1] = ('Microsoft 365 site', urlsplit(url).hostname)
        body['share_url'] = url
        effect = 'replace the existing link' if current else 'link this workbook'
        f.confirm('Confirm workbook link', body, f'I’ll {effect} using the organisation’s Microsoft 365 connection. '
                  'Scheduled checks will update the project register and start eligible follow-ups. '
                  'PSL only reads the workbook.', durable=True)
        operation = issues.link_workbook
    else:
        if not current:
            return summary(f, panel, status='Workbook required')
        row = linked.link_for(f.case)
        if not row or row.name != current['name']:
            raise Unavailable('The workbook link changed. Check the current project before syncing.')
        target = digest([row.pk, row.drive, row.item, row.sheets, row.linked_by_id])
        f.confirm('Confirm workbook sync', [body, target],
                  'I’ll check Microsoft 365 now, update the issue register and start eligible follow-ups. '
                  'Removed rows will be flagged. This won’t write back to the workbook.', durable=True)
        operation = issues.check_workbook
    updated = invoke(f.actor, operation, cid, body=body)
    f.state = dict(flow='project', action='tracker_status', case_id=cid)
    if action == 'tracker_link':
        return summary(f, updated, status='Linked')
    if not (updated.get('link') or {}).get('ok'):
        return summary(f, updated, status='Check failed')
    return summary(f, updated, status='Synced')
