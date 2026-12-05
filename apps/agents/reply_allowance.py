"""Reserve the model's reply allowance within the existing whole-work budget."""
from django.core.exceptions import ValidationError
from django.db import transaction

from adapters.openrouter import REPLY_TOKENS


def per_call(case, configured):
    return min(configured, REPLY_TOKENS) if case.synthetic else REPLY_TOKENS


class InsufficientReplyBudget(ValidationError):
    pass


def for_claim(work, reserved):
    """An already-claimed legacy call may have been booked under a smaller allowance."""
    limit = per_call(work.case, reserved)
    if reserved >= limit:
        return limit
    from apps.workflows.factory import profile
    from apps.workflows.models import FactoryWork

    with transaction.atomic():
        current = FactoryWork.objects.select_for_update(of=('self',)).get(pk=work.pk)
        _, rules = profile(current)
        extra = limit - reserved
        if current.budget_used + extra > min(current.budget_limit, rules['max_tokens']):
            raise InsufficientReplyBudget('The remaining work budget cannot cover a 5,000-token reply.')
        current.budget_used += extra
        current.save(update_fields=['budget_used'])
    return limit
