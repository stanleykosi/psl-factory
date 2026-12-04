from apps.pmo import jira_projects
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, array, choice, endpoint, nullable, obj

COUNT = {'type': 'integer', 'minimum': 0}
ISSUE = obj({**dict.fromkeys(('reference','description','status'), TEXT),
             **dict.fromkeys(('owner','issue_type','priority','due','updated'), nullable(TEXT))})
PANEL = obj({'title': TEXT, 'revision': REVISION, 'can_link': BOOLEAN, 'configured': BOOLEAN,
             'links': array(obj({'id': ID, 'key': {'type':'string'}, 'name': TEXT, 'state': choice('waiting','unavailable','current','stale'), 'last_success': nullable(DATETIME)})),
             **dict.fromkeys(('total','to_do','in_progress','done','other'), nullable(COUNT)),
             'people': array(obj({'name': nullable(TEXT), 'total': COUNT, 'done': COUNT})),
             'attention': nullable(obj({'date': {'type':'string','format':'date'}, 'overdue': COUNT, 'unassigned_open': COUNT,
                                       'by_type': array(obj({'name': TEXT, 'count': COUNT}))})),
             'matching': COUNT, 'items': array(ISSUE, limit=50), 'more': BOOLEAN}, optional=('attention',))


@endpoint(response=PANEL, query={'q': {'type': 'string','maxLength':120}, 'page': ID},
          summary='View engineering progress and Jira issues for an authorised Factory project')
def detail(request, case_id):
    case = jira_projects.read_case(request.user, case_id)
    from .intake_sources import positive_id
    from django.core.exceptions import ValidationError
    search = request.GET.get('q', '').strip()
    if len(search) > 120:
        raise ValidationError('Use up to 120 characters to filter issues.')
    return jira_projects.view(request.user, case, search=search, page=positive_id(request, 'page') or 1)


@endpoint(method='POST', request={'oneOf': [
    obj({'action': choice('link'), 'project': {**TEXT, 'maxLength':60}, 'revision': REVISION}),
    obj({'action': choice('unlink'), 'link_id': ID, 'revision': REVISION})]}, response=PANEL,
    summary='Link or unlink a Jira project after checking PMO lead or administrator authority')
def change(request, case_id, *, body):
    jira_projects.change(request.user, case_id, body['revision'], identifier=body.get('project'), feed_id=body.get('link_id'))
    return jira_projects.view(request.user, jira_projects.read_case(request.user, case_id))
