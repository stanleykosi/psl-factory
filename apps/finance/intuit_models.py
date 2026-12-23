import uuid

from django.conf import settings
from django.db import models


class IntuitConnection(models.Model):
    """One accounting grant and one pending consent per organisation home."""
    home = models.OneToOneField('core.Case', on_delete=models.PROTECT)
    status = models.CharField(max_length=24, default='disconnected')
    generation = models.UUIDField(default=uuid.uuid4)
    configuration = models.CharField(max_length=64, blank=True)
    sealed_tokens = models.TextField(blank=True)
    access_until = models.DateTimeField(null=True)
    refresh_until = models.DateTimeField(null=True)
    state_hash = models.CharField(max_length=64, blank=True)
    session_hash = models.CharField(max_length=64, blank=True)
    pending_actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    pending_until = models.DateTimeField(null=True)
    pending_configuration = models.CharField(max_length=64, blank=True)
    company_name = models.CharField(max_length=200, blank=True)


class QuickBooksReadBudget(models.Model):
    company = models.CharField(primary_key=True, max_length=128)
    window_start = models.DateTimeField()
    requests = models.PositiveIntegerField(default=0)
    blocked_until = models.DateTimeField(null=True)
