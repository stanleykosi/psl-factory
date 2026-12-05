"""The client statement of work in PSL's own layout (5 Dec 2026).

All append-only. `SowInputs` are the PM's entries on one commercial proposal version (billing stages, milestones, out of
scope and the narrative the agent drafted for the PM to check); a change is a new row naming the one it replaces.
`OrganisationDetails` holds the organisation's office address printed on every SOW; a change is a new row.
`SowDocument` pins the exact PSL-layout document a controlled SOW version was drafted from, so the PDF a client receives
is always rebuilt from the same values.
"""
from django.conf import settings
from django.db import models

from apps.core.models import AppendOnly


class SowInputs(AppendOnly):
    revision = models.ForeignKey('pmo.CommercialRevision', on_delete=models.PROTECT, related_name='sow_inputs')
    payload = models.JSONField()
    sha256 = models.CharField(max_length=64)
    evidence = models.ForeignKey('core.Evidence', on_delete=models.PROTECT, related_name='+')
    predecessor = models.OneToOneField('self', null=True, on_delete=models.PROTECT, related_name='successor')
    operation_key = models.UUIDField(unique=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['revision'], condition=models.Q(predecessor__isnull=True),
                                               name='sow_inputs_first_once')]


class OrganisationDetails(AppendOnly):
    tenant = models.CharField(max_length=100)
    synthetic = models.BooleanField()
    office_address = models.CharField(max_length=300)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)


class SowDocument(AppendOnly):
    version = models.OneToOneField('documents.Version', on_delete=models.PROTECT, related_name='psl_sow')
    inputs = models.ForeignKey(SowInputs, on_delete=models.PROTECT, related_name='documents')
    payload = models.JSONField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
