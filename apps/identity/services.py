from contextlib import contextmanager
from contextvars import ContextVar

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import connection
from apps.core.models import Case
from apps.core.read_observation import is_observing, observed_check, observed_value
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


def subject_scope():
    """The one-decision scope in force, for a memo key: an answer found inside it is not an answer outside it."""
    return _subject_actions.get()


def require(actor, case, action):
    scope = _subject_actions.get()
    return observed_check(('require', actor.pk, case.pk, action, scope), lambda: _require(actor, case, action))


def can(actor, case, action):
    """Boolean wrapper around require() with identical 6-role, legacy-grant, PM and preparer semantics."""
    if actor is None or case is None or not getattr(actor, 'is_authenticated', False) or not getattr(actor, 'is_active', False):
        return False
    try:
        require(actor, case, action)
        return True
    except PermissionDenied:
        return False


def effective_actions(actor, case, actions):
    """Project only requested capabilities through the same check used at execution."""
    return {action for action in set(actions) if can(actor, case, action)}


def _legacy_actions(actor, case):
    # Keep managed projects, role grants and protected payroll reads on their
    # individual action paths. Only plain grants for this one case are shared.
    allowed = legacy_projects(actor, Case.objects.filter(pk=case.pk), None)
    return frozenset(Grant.objects.filter(user=actor, user__is_active=True, active=True, case__in=allowed)
                     .values_list('action', flat=True))


def _has_direct_grant(actor, case, action):
    """Single action equivalent of _legacy_actions, re-read on every command."""
    # Membership history is intentionally global for this user. A historic
    # membership on another project still disables plain project grants.
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT 1 FROM identity_grant g
            JOIN auth_user u ON u.id = g.user_id AND u.is_active
            JOIN core_case c ON c.id = g.case_id
            WHERE g.user_id = %s AND g.case_id = %s AND g.action = %s AND g.active
              AND (c.kind <> 'project'
                   OR NOT EXISTS (SELECT 1 FROM identity_staffmembership WHERE user_id = g.user_id)
                   OR EXISTS (SELECT 1 FROM identity_staffmembership m
                              WHERE m.user_id = g.user_id AND m.case_id = g.case_id
                                AND m.active AND m.role IN ('admin', 'cto', 'ceo')))
            LIMIT 1
        """, [actor.pk, case.pk, action])
        return cursor.fetchone() is not None


def _require(actor, case, action):
    if not actor.is_authenticated or not actor.is_active:
        raise PermissionDenied('This record/action has no active grant')
    scope = _subject_actions.get()
    if scope and scope[:2] == (actor.pk, case.pk) and action in scope[2]:
        if get_user_model().objects.filter(pk=actor.pk, is_active=True).exists():
            return
        raise PermissionDenied('This record/action has no active grant')
    if is_observing():
        granted = observed_value(('legacy-actions', actor.pk, case.pk), lambda: _legacy_actions(actor, case))
        if action in granted:
            return
    elif _has_direct_grant(actor, case, action):
        return
    from .factory_access import role_cases

    if not role_cases(actor, [action]).filter(pk=case.pk).exists():
        # Then, only for payroll reads: an HR staff member the project's payroll access rule names as a reader.
        from .factory_access import PAYROLL_READ, payroll_reader_cases

        if action in PAYROLL_READ and payroll_reader_cases(actor, [action]).filter(pk=case.pk).exists():
            return
        from .pm_projects import managed_cases, within

        cases_with_grant = Case.objects.filter(pk=case.pk, grant__user=actor, grant__action=action,
                                              grant__user__is_active=True, grant__active=True)
        # And a project a PMO member manages (pm_projects), for PMO work, with the grant stored.
        if within([action]) and cases_with_grant.exists() and case.pk in managed_cases(actor, case.pk):
            return
        from . import finance_projects

        # And a project whose Finance Lead this is (finance_projects), for the invoice line, with the grant stored.
        if (finance_projects.within([action]) and cases_with_grant.exists()
                and case.pk in finance_projects.finance_cases(actor, case.pk)):
            return
        from apps.workflows.factory_preparers import INVOICE_PREPARATION, assigned
        from .factory_access import department_memberships

        # Check department scope before looking up any assigned invoice work.
        if action in INVOICE_PREPARATION and case.kind == 'project':
            members = department_memberships(actor, 'finance-lead').filter(
                case__tenant=case.tenant, case__synthetic=case.synthetic)
            if members.exists() and assigned(actor, case, action):
                return
        raise MissingGrant(action)


def visible_cases(actor, actions=()):
    return legacy_projects(actor, Case.objects.filter(grant__user=actor, grant__user__is_active=True,
                           grant__active=True, grant__action='case.read'), actions).distinct()


def legacy_projects(actor, cases, actions=()):
    """The cases where the person's stored grants count.

    A project's grants stop counting once the person holds a staff membership, except under a standalone or admin
    role, except on a project a PMO member manages when every action is one of the PMO's (`pm_projects`), and except
    on a project a Finance Lead runs the invoice line on when every action is one of its (`finance_projects`).
    `actions=None` leaves out the managed and Finance projects; the caller then limits their actions itself.
    """
    from . import finance_projects
    from .pm_projects import managed_cases, within
    from .team_models import StaffMembership

    history = StaffMembership.objects.filter(user=actor)
    scope = (~Q(kind='project') | ~Q(Exists(history)) |
             Q(pk__in=history.filter(active=True, role__in=['admin', 'cto', 'ceo']).values('case_id')))
    if actions is not None and within(actions):
        managed = managed_cases(actor)
        if managed:
            scope |= Q(pk__in=managed)
    if actions is not None and finance_projects.within(actions):
        finance = finance_projects.finance_cases(actor)
        if finance:
            scope |= Q(pk__in=finance)
    return cases.filter(scope)


def counted_grants(actor, case_ids, *, actions=None):
    """Current (case, action) pairs that still count (`legacy_projects`), managed projects for PMO actions only and
    Finance Lead projects for the invoice line's actions only."""
    from . import finance_projects
    from .pm_projects import managed_cases, within

    pairs = active_case_grants(actor, case_ids, actions=actions)
    if not pairs:
        return pairs
    full = set(legacy_projects(actor, Case.objects.filter(pk__in={pk for pk, _ in pairs}), None)
               .values_list('pk', flat=True))
    if all(pk in full for pk, _ in pairs):
        return pairs
    managed = set(managed_cases(actor))
    finance = set(finance_projects.finance_cases(actor))
    return {(pk, action) for pk, action in pairs
            if pk in full or pk in managed and within([action]) or pk in finance and finance_projects.within([action])}


def active_case_grants(actor, case_ids, *, actions=None):
    """Current (case, action) pairs for the selected cases only."""
    if not actor.is_authenticated or not actor.is_active or not case_ids:
        return set()
    grants = Grant.objects.filter(user=actor, user__is_active=True, case_id__in=case_ids, active=True)
    if actions is not None:
        grants = grants.filter(action__in=actions)
    return set(grants.values_list('case_id', 'action'))
