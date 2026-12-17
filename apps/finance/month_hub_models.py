from django.conf import settings
from django.db import models

from apps.core.models import AppendOnly


class FinanceMonthWork(AppendOnly):
    """The one work item of a Finance line that serves a workspace's month on the monthly reports page (the hub).

    Written when the hub starts a line for a month, or first finds the line's existing work for it; a month and an input then
    always open the same work, so starting twice never makes a second one."""
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT, related_name='+')
    period = models.CharField(max_length=7)
    input = models.CharField(max_length=20)
    work = models.ForeignKey('workflows.FactoryWork', on_delete=models.PROTECT, related_name='+')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['case', 'period', 'input'], name='finance_month_work_once')]
