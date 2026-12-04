from django.db import models
from apps.core.models import AppendOnly, Case


class ProjectActivityFeed(models.Model):
    case = models.ForeignKey(Case, on_delete=models.PROTECT)
    kind = models.CharField(max_length=16)
    source_key = models.CharField(max_length=200)
    project = models.JSONField(default=dict, blank=True)
    enabled = models.BooleanField(default=True)
    checked_at = models.DateTimeField(null=True)
    last_success = models.DateTimeField(null=True)
    available = models.BooleanField(default=False)
    current = models.ForeignKey('ActivitySnapshot', null=True, on_delete=models.PROTECT, related_name='+')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['case', 'kind', 'source_key'], name='pmo_project_feed_identity'),
            models.UniqueConstraint(fields=['kind', 'source_key'], condition=models.Q(enabled=True),
                                    name='pmo_active_feed_owner'),
        ]


class ActivitySnapshot(AppendOnly):
    feed = models.ForeignKey(ProjectActivityFeed, on_delete=models.PROTECT)
    captured_at = models.DateTimeField()
    fingerprint = models.CharField(max_length=64)
    rows = models.JSONField()
