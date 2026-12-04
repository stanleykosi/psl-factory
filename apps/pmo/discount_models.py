"""A client discount on a commercial proposal and the CEO's separate approval of a below-floor one (4 Dec 2026).

Both are append-only. A discount names the exact proposal version and the costing calculation its price comes from; a
changed discount is a new row that names the one it replaces. The CEO's below-floor approval names the exact discount.
"""
from django.conf import settings
from django.db import models

from apps.core.models import AppendOnly


class ProposalDiscount(AppendOnly):
    revision = models.ForeignKey('pmo.CommercialRevision', on_delete=models.PROTECT, related_name='discounts')
    run = models.ForeignKey('pmo.CostingRun', on_delete=models.PROTECT, related_name='+')
    kind = models.CharField(max_length=10)   # percent | amount
    value = models.DecimalField(max_digits=30, decimal_places=4)
    reason = models.TextField()
    evidence = models.ForeignKey('core.Evidence', on_delete=models.PROTECT, related_name='+')
    figures = models.JSONField()
    authority = models.JSONField()
    # Approvals recorded on the proposal before this discount do not cover its price.
    after_decision = models.BigIntegerField(default=0)
    predecessor = models.OneToOneField('self', null=True, on_delete=models.PROTECT, related_name='successor')
    operation_key = models.UUIDField(unique=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['revision'], condition=models.Q(predecessor__isnull=True),
                                               name='proposal_discount_first_once')]


class BelowFloorApproval(AppendOnly):
    discount = models.OneToOneField(ProposalDiscount, on_delete=models.PROTECT, related_name='below_floor_approval')
    note = models.TextField()
    figures = models.JSONField()
    authority = models.JSONField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
