"""The Finance Lead assigns a Finance review to a member of her own team (2 Dec 2026)."""
from django.shortcuts import get_object_or_404

from apps.identity import finance_review_assignment as domain
from apps.identity.factory_access import project_cases

from .http import ID, REVISION, TEXT, array, choice, endpoint, nullable, obj


KIND = choice(*domain.KINDS)
REVIEW = obj({'kind': KIND, 'work_id': nullable(ID), 'target_id': ID, 'title': TEXT, 'prepared_by': nullable(TEXT),
              'assigned_to': array(TEXT, limit=50)})


def project(actor, case_id):
    return get_object_or_404(project_cases(actor), pk=case_id)


@endpoint(response=obj({'revision': REVISION, 'team': TEXT, 'members': array(obj({'membership_id': ID, 'name': TEXT}), limit=50),
                        'reviews': array(REVIEW, limit=100)}),
          summary='Read the open Finance reviews on a project the Finance Lead may assign to her own team')
def options(request, case_id):
    return domain.options(request.user, project(request.user, case_id))


@endpoint(method='POST', request=obj({'membership_id': ID, 'kind': KIND, 'target_id': ID, 'work_id': nullable(ID),
                                      'expected': REVISION}, optional=('work_id',)),
          response=obj({'assignment_id': ID}), status=201,
          summary='Assign one exact Finance review to a current member of the Finance Lead’s own team, never its preparer')
def assign(request, case_id, *, body):
    case = project(request.user, case_id)
    row = domain.assign(request.user, case.pk, body['membership_id'], body['kind'], body['target_id'], body.get('work_id'),
                        body['expected'])
    return {'assignment_id': row.pk}
