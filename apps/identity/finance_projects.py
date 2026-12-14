"""The projects a Finance Lead runs the invoice line on (14 Dec 2026): her own project grants count there, for it only.

The design engineer decided, on PSL's behalf (apps/finance/psl_invoice_rules.py): the Finance Lead approves invoices and
corrections, her own too; Finance owns the invoice line from the completed billing milestone; Finance records payments.
Her staff role (factory_access.LEAD_ACTIONS) prepares and drafts an invoice on every project of the organisation, and a
staff membership switches off stored per-project grants (`role_managed`), so on production she stopped at the line's
agent step. As for a project's PM (pm_projects): on the projects whose current role assignment (D05, Who does what) names
a current Finance Lead as Finance (role sync puts her there, apps/policy/role_sync.py), she holds the invoice line's
actions below as stored grants, and they count there, as the database guards already count them. Each new Who does what
version stores them for the Finance Lead it names (`store_named`); one that no longer names her stops them counting.

The role assignment never grants anything by itself: another project, a Finance member and every other action stay
closed, and every decision keeps its own policy (the D05 matrix, D08, D14) and independence checks.
"""
from apps.core.models import Case

from .team_models import StaffMembership

FINANCE_ROLE = 'Finance'
FINANCE_PROJECT_ACTIONS = frozenset({
    # The line's agent step (ACT03 plans with it): "agent work on billing".
    'agent.billing',
    # Rule 1: she approves, returns or rejects the invoice; rule 2: it is issued and sent (by email or recorded by hand).
    'finance.invoice.review', 'finance.invoice.issue', 'finance.invoice.deliver',
    # Rule 4: Finance records the payment (receipt, its check, the signed record and the invoice it pays).
    'finance.cash.record', 'finance.cash.verify', 'finance.cash.assign', 'finance.cash.allocate',
    # Rule 3: a correction she asks for or approves voids the invoice; the replacement is drafted and issued as above.
    'finance.invoice.correction.draft', 'finance.correction.review', 'finance.invoice.correct',
})


def within(actions):
    # A plain listing (no actions, `visible_cases`) is not the invoice line: she finds the projects through her role.
    return bool(actions) and all(action in FINANCE_PROJECT_ACTIONS for action in actions)


def finance_cases(actor):
    """The projects whose current role assignment names this Finance Lead as Finance (primary keys).

    Kept on the actor object, which a request loads afresh, and for the length of one read, as for the PM's projects.
    """
    named = getattr(actor, '_finance_projects', None)
    if named is None:
        from apps.core.read_observation import observed_value

        named = [] if not getattr(actor, 'pk', None) else observed_value(('finance_projects', actor.pk), lambda: _named(actor))
        actor._finance_projects = named
    return named


def _named(actor):
    from .pm_projects import role_named

    memberships = StaffMembership.objects.filter(user=actor, user__is_active=True, active=True, role='finance-lead',
                                                 mode='lead', case__kind='project')
    return role_named(actor, memberships, FINANCE_ROLE)


def store_missing_grants(case, actor):
    """A project's Finance Lead holds the invoice line's grants on it (`FINANCE_PROJECT_ACTIONS`).

    Nothing is stored for a person the project's current role assignment does not name Finance, or who is not a current
    Finance Lead, or on the staff workspace that holds her membership.
    """
    from .models import Grant

    if case.pk not in finance_cases(actor):
        return []
    if StaffMembership.objects.filter(case=case, user=actor).exists():
        return []
    held = dict(Grant.objects.filter(case=case, user=actor, action__in=FINANCE_PROJECT_ACTIONS).values_list('action', 'active'))
    missing = sorted(FINANCE_PROJECT_ACTIONS - set(held))
    revive = sorted(action for action, on in held.items() if not on)
    if missing:
        Grant.objects.bulk_create([Grant(case=case, user=actor, action=action) for action in missing])
    if revive:
        Grant.objects.filter(case=case, user=actor, action__in=revive).update(active=True)
    if missing or revive:
        from apps.core.services import event
        event(actor, case, 'identity.finance_access_completed', actions=[*missing, *revive],
              reason='The project’s current role assignment names this Finance Lead as Finance.')
        actor.__dict__.pop('_finance_projects', None)
    return [*missing, *revive]


def store_named(case):
    """After a role assignment version is put in force here: the current Finance Leads it names Finance get the grants."""
    from django.contrib.auth import get_user_model

    from apps.policy.role_assignments import COMPONENT
    from apps.policy.services import reference_values, resolve

    if case.kind != 'project':
        return {}
    leads = StaffMembership.objects.filter(active=True, role='finance-lead', mode='lead', user__is_active=True,
                                           case__tenant=case.tenant, case__synthetic=case.synthetic, case__kind='project')
    if not leads.exists():
        return {}
    result = resolve(COMPONENT, Case.objects.get(pk=case.pk))
    if result.status != 'ACTIVE':
        return {}
    named = {value['user_id'] for value in reference_values(result.configuration) if value['role'] == FINANCE_ROLE}
    stored = {}
    for person in get_user_model().objects.filter(pk__in=leads.filter(user_id__in=named).values('user_id')):
        actions = store_missing_grants(case, person)
        if actions:
            stored[person.pk] = actions
    return stored
