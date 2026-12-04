"""A different rate for one role on one project, and its independent decision (4 Dec 2026).

Both are append-only. A request names the project, the exact costing rule whose card rate it replaces, the role and the
monthly rate; the decision approves, returns or withdraws that exact request. A later approved request for the same role
replaces the earlier one.
"""
from django.conf import settings
from django.db import models

from apps.core.models import AppendOnly


class ProjectRate(AppendOnly):
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT, related_name='+')
    rule = models.ForeignKey('pmo.CostingRule', on_delete=models.PROTECT, related_name='+')
    role_key = models.CharField(max_length=100)
    role_name = models.CharField(max_length=60)
    card_monthly = models.DecimalField(max_digits=30, decimal_places=2)
    monthly_rate = models.DecimalField(max_digits=30, decimal_places=2)
    working_days = models.PositiveSmallIntegerField()
    reason = models.TextField()
    evidence = models.ForeignKey('core.Evidence', on_delete=models.PROTECT, related_name='+')
    authority = models.JSONField()
    operation_key = models.UUIDField(unique=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)


class ProjectRateDecision(AppendOnly):
    rate = models.OneToOneField(ProjectRate, on_delete=models.PROTECT, related_name='decision')
    verdict = models.CharField(max_length=10)   # approve | return | withdraw
    note = models.TextField()
    authority = models.JSONField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
