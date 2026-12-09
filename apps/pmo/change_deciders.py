"""Who decides a change is a PSL decision, held (9 Dec 2026, design engineer decision).

A change needs a Product decision and an Engineering decision. Who holds those two roles on a project is set by the PMO Lead in
Who does what; nothing here invents a decider, and one person holding both needs the owner's eligibility window. When it is not
set the Decide station stops with these plain words instead of a policy message.
"""
from django.core.exceptions import PermissionDenied, ValidationError

ROLES = ('Product', 'Engineering')
NOT_SET = ('Who decides changes isn’t set for this project yet. The PMO Lead sets the Product and Engineering deciders in '
           'Who does what.')
TWO_ROLES = ('One person can’t decide both Product and Engineering for this project yet. The PMO Lead sets who holds each '
             'role in Who does what.')
LINK = '/setup/who-does-what'


def missing(case):
    """The change deciding roles nobody holds on this project."""
    from apps.policy.services import active_component, reference_values
    try:
        held = {row['role'] for row in reference_values(active_component('D05.role_principal_assignments', case))}
    except Exception:  # an unset policy raises PolicyHold, which is also "not set"
        held = set()
    return [role for role in ROLES if role not in held]


def note(case):
    return NOT_SET if missing(case) else None


def plain(exc):
    """The plain sentence for a deciding refusal that is really "who decides is not set", else None."""
    message = ' '.join(getattr(exc, 'messages', [str(exc)]))
    if 'dual-role eligibility' in message or 'role-bundle eligibility' in message:
        return TWO_ROLES
    return None
