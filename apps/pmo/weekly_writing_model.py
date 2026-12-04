from django.conf import settings
from django.db import models


class WeeklyWritingRequest(models.Model):
    work = models.ForeignKey('workflows.FactoryWork', on_delete=models.PROTECT, related_name='weekly_writing')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    source_head = models.ForeignKey('core.Evidence', on_delete=models.PROTECT, related_name='+')
    signature = models.CharField(max_length=64)
    options = models.JSONField()
    model = models.CharField(max_length=200)
    status = models.CharField(max_length=12, default='queued')
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    message = models.CharField(max_length=300, blank=True)
    generation_id = models.CharField(max_length=240, blank=True)
    evidence = models.ForeignKey('core.Evidence', null=True, on_delete=models.PROTECT, related_name='+')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['work'], condition=models.Q(status__in=['queued','writing']),
                                               name='weekly_one_active_writer')]
