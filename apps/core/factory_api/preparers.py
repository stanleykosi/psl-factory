"""Who prepares work its starter may not prepare: Finance for a PMO-started invoice, HR for a CEO-started payroll run
(design engineer decisions, 3 Dec 2026). The department takes it, or its team lead assigns it to a team member."""
from django.http import Http404

from apps.workflows import factory_preparers as domain

from .http import BOOLEAN, ID, REVISION, TEXT, array, endpoint, nullable, obj
from .work import STATE, bound_work, state


DETAIL = obj({'work_id': ID, 'revision': REVISION, 'team': TEXT, 'waiting': BOOLEAN, 'preparer': nullable(TEXT),
              'can_take': BOOLEAN, 'can_assign': BOOLEAN, 'members': array(obj({'membership_id': ID, 'name': TEXT}), limit=50)})


def handed_over(actor, work_id):
    work = bound_work(actor, work_id)
    current = domain.summary(actor, work)
    if current is None:
        raise Http404
    return work, current


@endpoint(response=DETAIL, summary='Read who prepares this work: waiting for the department, or the named preparer')
def detail(request, work_id):
    work, current = handed_over(request.user, work_id)
    team = domain.members(request.user, work) if current['can_assign'] else []
    return {'work_id': work.pk, 'revision': work.revision, 'team': current['team'], 'waiting': current['waiting'],
            'preparer': current['preparer'], 'can_take': current['can_take'], 'can_assign': current['can_assign'],
            'members': [{'membership_id': row.pk, 'name': row.user.get_full_name() or row.user.get_username()}
                        for row in team[:50]]}


@endpoint(method='POST', request=obj({'expected_revision': REVISION, 'membership_id': nullable(ID)},
                                     optional=('membership_id',)),
          response=obj({'work_id': ID, 'state': STATE, 'revision': REVISION, 'preparer': TEXT}),
          summary='Prepare this work yourself, or as the team lead assign it to a member of your own team')
def name(request, work_id, *, body):
    work, _ = handed_over(request.user, work_id)
    work = domain.name(request.user, work.pk, body['expected_revision'], body.get('membership_id'))
    return {'work_id': work.pk, 'state': state(work), 'revision': work.revision,
            'preparer': work.preparer.get_full_name() or work.preparer.get_username()}
