"""The PMO Lead's stored review grant on a project, from their role (9 Dec 2026, company-wide rule).

The PMO Lead reviews weekly client reports through the role (`LEAD_ACTIONS`), which holds no stored grant on a project. The
database guard that lets a report be verified reads the stored grant of the person who approved it, so a report a Lead approved on
a real project could never be verified. Reviewing stores the grant the role already gives, once, and records it. Nothing is stored
for a person whose role does not give them the review on that project.
"""
from apps.core.services import event

from .models import Grant

ACTION = 'document.review_controlled'


def store_review_grant(case, actor):
    held = Grant.objects.filter(case=case, user=actor, action=ACTION).first()
    if held is not None and held.active:
        return False
    from .factory_access import role_cases
    if not role_cases(actor, [ACTION]).filter(pk=case.pk).exists():
        return False
    if held is None:
        Grant.objects.create(case=case, user=actor, action=ACTION)
    else:
        held.active = True
        held.save(update_fields=['active'])
    event(actor, case, 'identity.review_access_stored', granted=ACTION, reason='The PMO Lead role gives this review on the project.')
    return True
