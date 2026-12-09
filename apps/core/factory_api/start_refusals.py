"""Turn a refused Start work request into a coded problem with a next step.

`next` actions:
  start_line   {action, line, case_id}      an earlier step must be done first
  open_work    {action, work_id}            use or correct work that already exists
  ask_person   {action, name, role}         only another named person can act
  open_project {action, case_id}            reload the project, then try again
"""
from django.core.exceptions import ValidationError

from apps.core.design_views import discoverable_work
from apps.identity.primary_roles import role_head
from apps.pmo import rfp_fresh_intake
from apps.workflows.models import FactoryWork

from .http import Problem, validation_parts


EARLIER_STEP = {
    'rfp_intake_missing': rfp_fresh_intake.LINE,
    'engagement_missing': 'engagement/v1',
    'plan_not_agreed': 'planning/v1',
}
EXISTING_WORK = ('existing_work_changed',)


def existing_work(actor, line, case_id, key):
    """The caller's own work for this line on the project if there is one, else anyone's."""
    works = FactoryWork.objects.filter(case_id=case_id, definition=line).select_related('actor').order_by('-pk')
    own = [work for work in works if work.actor_id == actor.pk]
    pool = own or list(works[:1])
    return next((work for work in pool if work.key == key), pool[0] if pool else None)


def initiator_step(actor, work, case_id):
    seen = discoverable_work(actor, case_id=case_id).filter(pk=work.pk).exists()
    head = role_head(work.case, work.actor)
    role = head.role_name if head and head.role_name else None
    name = (work.actor.get_full_name() or work.actor.username) if seen else None
    if name is None and role is None:
        return None
    return {'action': 'ask_person', 'name': name, 'role': role}


def refusal(exc, actor, line, case_id, key):
    """Build the Problem for a ValidationError raised while starting `line` on a project."""
    status, code, message = validation_parts(exc)
    step = None
    if code == 'idempotency_conflict':
        work = existing_work(actor, line, case_id, key)
        if work is not None and work.actor_id == actor.pk:
            code = 'existing_work'
            visible = discoverable_work(actor, case_id=case_id).filter(pk=work.pk).exists()
            step = {'action': 'open_work', 'work_id': work.pk} if visible else None
        elif work is not None:
            code = 'other_initiator'
            step = initiator_step(actor, work, case_id)
    elif code in EARLIER_STEP:
        step = {'action': 'start_line', 'line': EARLIER_STEP[code], 'case_id': str(case_id)}
    elif code in EXISTING_WORK:
        work = existing_work(actor, line, case_id, key)
        if work is not None and discoverable_work(actor, case_id=case_id).filter(pk=work.pk).exists():
            step = {'action': 'open_work', 'work_id': work.pk}
    elif code == 'stale_version':
        step = {'action': 'open_project', 'case_id': str(case_id)}
    return Problem(status, code, message, next=step)


def run(actor, line, case_id, key, call):
    try:
        return call()
    except ValidationError as exc:
        raise refusal(exc, actor, line, case_id, key) from exc
