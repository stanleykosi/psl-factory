from django.conf import settings
from django.db import models

from apps.core.models import AppendOnly


class PlanRevision(AppendOnly):
    """10 Dec 2026 (L05): the PM's version of Tola's plan. Every save is a new numbered row (who and when); Costing's estimate is never changed
    and stays the "was" baseline. A phase is {origin: index of the Costing milestone it came from or null, phase, milestone, weeks}."""
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT, related_name='+')
    packet = models.ForeignKey('core.Evidence', on_delete=models.PROTECT, related_name='+')
    number = models.PositiveIntegerField()
    phases = models.JSONField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['packet', 'number'], name='plan_revision_number')]


class PlannedMilestone(AppendOnly):
    """10 Dec 2026 (L05): a milestone of the plan the PM confirmed, made for delivery and PMO when the plan is confirmed. PMO marks each one
    complete; `billing_stage` is the Costing stage it carries ({name, percent, trigger}) or null, which Finance invoices when it is complete."""
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT, related_name='+')
    packet = models.ForeignKey('core.Evidence', on_delete=models.PROTECT, related_name='+')
    position = models.PositiveIntegerField()
    phase = models.CharField(max_length=160)
    name = models.CharField(max_length=160)
    weeks = models.PositiveIntegerField()
    start_week = models.PositiveIntegerField()
    end_week = models.PositiveIntegerField()
    billing_stage = models.JSONField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['packet', 'position'], name='planned_milestone_position')]
