"""Who decides a change: the project's PM, or any PMO Lead (design engineer decision, 9 Dec 2026; PSL to confirm).

One company-wide rule, no per-project set-up. There are no separate Product or Engineering deciders and no CTO step: the Decide
station needs one decision by the project's PM (the person Who does what names as PM) or by any PMO Lead, who has access to every
project. That one decision stands for each role the change needs (Product and Engineering, and the client or lead roles when
the impact calls for them), so one person holding two roles needs no eligibility window. A project that names a person for a
role in Who does what keeps that exact assignment: the company rule only applies where the person has no such assignment.
Each decision still records who made it and under which rule, and the permission to decide is still checked per project.
Refusing a change still needs PSL's decision action matrix to list `reject` for the role; the company rule covers approving and returning.
"""
from django.core.exceptions import PermissionDenied, ValidationError

RULE = 'change-decider/v1'


def is_project_pm(actor, case):
    from apps.core.read_observation import observed_value
    from apps.policy.services import active_component, reference_values
    try:
        values = observed_value(('d05-assignment-list', case.pk),
                                lambda: reference_values(active_component('D05.role_principal_assignments', case)))
        return any(row['role'] == 'PM' and row['user_id'] == actor.pk for row in values)
    except Exception:  # an unset assignment list is "not the PM"
        return False


def is_pmo_lead(actor, case):
    from apps.core.read_observation import observed_value
    from apps.identity.factory_access import leads
    return observed_value(('pmo-lead', actor.pk, case.tenant, case.synthetic), lambda: leads(actor).filter(
        role='pmo-lead', case__tenant=case.tenant, case__synthetic=case.synthetic).exists())


def decide_grants(actor, case, grants):
    """The stored grants, plus `change.decide` for a PMO Lead, who holds it through the role on every project (not stored).

    Reads of who may decide (the API) start from stored grants; this keeps them in step with `require`, which also
    counts the role. Only the PMO Lead role is added: nobody else gains the action here.
    """
    from apps.identity.services import can
    if 'change.decide' not in grants and is_pmo_lead(actor, case) and can(actor, case, 'change.decide'):
        return {*grants, 'change.decide'}
    return grants


def qualifies(actor, case):
    """The project's PM or any PMO Lead who holds the permission to decide changes on this project."""
    from apps.identity.services import can
    return can(actor, case, 'change.decide') and (is_project_pm(actor, case) or is_pmo_lead(actor, case))


def authority(actor, case, role, verdict):
    """The authority a decision is recorded under: the exact D05 assignment where there is one, else the company rule."""
    from apps.policy.services import decision_authority
    try:
        return decision_authority(actor, case, role, verdict)
    except (PermissionDenied, ValidationError):
        if verdict in ('approve', 'return') and qualifies(actor, case):
            return {'rule': RULE, 'as': 'PM' if is_project_pm(actor, case) else 'PMO Lead', 'user': actor.pk}
        raise


def explicit(actor, case, role, verdict):
    """True when the project names this person for this role (the company rule is not needed)."""
    from apps.policy.services import decision_authority
    try:
        decision_authority(actor, case, role, verdict)
        return True
    except (PermissionDenied, ValidationError):
        return False


def roles_to_record(actor, case, role, verdict, required):
    """The roles one decision stands for: just `role` where the person holds it by assignment, else every role still needed."""
    if verdict not in ('approve', 'return') or explicit(actor, case, role, verdict) or not qualifies(actor, case):
        return [role]
    return list(required) if role in required else [role]
