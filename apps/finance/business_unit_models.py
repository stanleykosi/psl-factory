from django.conf import settings
from django.db import models

from apps.core.models import AppendOnly


class BusinessUnitSetting(AppendOnly):
    """PSL Group's business units for one organisation, newest version last (design engineer decision, 15 Dec 2026). The units are fixed
    and set from Setup by an administrator; `units` is a list of {name, line}, where `line` is the Overview revenue source the unit
    is connected to (today only 'pm-projects', the SaaS line) or null for a unit whose line is not connected yet. A seeded first
    version has no actor."""
    tenant = models.CharField(max_length=100)
    synthetic = models.BooleanField(default=False)
    version = models.PositiveIntegerField()
    units = models.JSONField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'synthetic', 'version'], name='business_unit_setting_version')]
