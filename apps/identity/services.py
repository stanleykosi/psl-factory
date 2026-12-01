from contextlib import contextmanager
from contextvars import ContextVar

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from apps.core.models import Case
from .models import Grant
from django.db.models import Exists, Q


_subject_actions = ContextVar('subject_actions', default=None)


class MissingGrant(PermissionDenied):
    """The refusal for an action the actor does not hold; it names the action so a stopped run can say what is missing."""

    def __init__(self, action, message='This record/action has no active grant'):
        super().__init__(message)
        self.action = action


@contextmanager
def subject_actions(actor, case, actions):
    """Let a checked adapter call a native service on its already-bound subject.

    Do not wrap a view or a service that accepts a caller-selected subject.
    Workspace discovery always uses persisted workspace grants.
    """
    token = _subject_actions.set((actor.pk, case.pk, frozenset(actions)))
    try:
        yield
    finally:
        _subject_actions.reset(token)


def require(actor, case, action):
    from apps.core.read_observation import observed_check

    scope = _subject_actions.get()
    return observed_check(('require', actor.pk, case.pk, action, scope), lambda: _require(actor, case, action))


def _require(actor, case, action):
    if not actor.is_authenticated or not actor.is_active:
        raise PermissionDenied('This record/action has no active grant')
    scope = _subject_actions.get()
    if scope and scope[:2] == (actor.pk, case.pk) and action in scope[2]:
        if get_user_model().objects.filter(pk=actor.pk, is_active=True).exists():
            return
        raise PermissionDenied('This record/action has no active grant')
    cases_with_grant = Case.objects.filter(pk=case.pk, grant__user=actor, grant__action=action,
                                         grant__user__is_active=True, grant__active=True)
    if legacy_projects(actor, cases_with_grant).exists():
        return
    from .factory_access import role_cases

    if not role_cases(actor, [action]).filter(pk=case.pk).exists():
        # Last, and only for payroll reads: an HR staff member the project's payroll access rule names as a reader.
        from .factory_access import PAYROLL_READ, payroll_reader_cases

        if action in PAYROLL_READ and payroll_reader_cases(actor, [action]).filter(pk=case.pk).exists():
            return
        raise MissingGrant(action)


def visible_cases(actor):
    return legacy_projects(actor, Case.objects.filter(grant__user=actor, grant__user__is_active=True,
                           grant__active=True, grant__action='case.read')).distinct()


def legacy_projects(actor, cases):
    from .team_models import StaffMembership

    history = StaffMembership.objects.filter(user=actor)
    return cases.filter(~Q(kind='project') | ~Q(Exists(history)) |
                        Q(pk__in=history.filter(active=True, role__in=['admin', 'cto', 'ceo']).values('case_id')))


def active_case_grants(actor, case_ids, *, actions=None):
    """Current (case, action) pairs for the selected cases only."""
    if not actor.is_authenticated or not actor.is_active or not case_ids:
        return set()
    grants = Grant.objects.filter(user=actor, user__is_active=True, case_id__in=case_ids, active=True)
    if actions is not None:
        grants = grants.filter(action__in=actions)
    return set(grants.values_list('case_id', 'action'))
