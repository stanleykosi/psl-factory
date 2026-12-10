"""The Costing line's records in PSL's way of working, and the client SOW in PSL's layout (5 Dec 2026).

All append-only; a change is a new row naming the one it replaces.

* `ProjectScope` (station 1): the deliverables, core modules and what is out of scope, versioned on the project.
* `ProjectEstimates` (station 2): days per role from the team leads' estimates (each with its proof), running costs and
  the milestones by week, for one scope version; it names the costing inputs record it produced.
* `BillingSplit` (station 4): the billing stages on one commercial proposal version.
* `SowNarrative` (station 7): the SOW's cover brief, overview and objectives, drafted by Tola and checked by the PM.
* `OrganisationDetails`: the organisation's office address printed on every SOW.
* `SowDocument`: the exact PSL-layout document a controlled SOW version was drafted from.
"""
from django.conf import settings
from django.db import models

from apps.core.models import AppendOnly


class _Versioned(AppendOnly):
    payload = models.JSONField()
    sha256 = models.CharField(max_length=64)
    operation_key = models.UUIDField(unique=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class ProjectScope(_Versioned):
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT, related_name='+')
    evidence = models.ForeignKey('core.Evidence', on_delete=models.PROTECT, related_name='+')
    predecessor = models.OneToOneField('self', null=True, on_delete=models.PROTECT, related_name='successor')


class ProjectEstimates(_Versioned):
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT, related_name='+')
    scope = models.ForeignKey(ProjectScope, on_delete=models.PROTECT, related_name='estimates')
    evidence = models.ForeignKey('core.Evidence', on_delete=models.PROTECT, related_name='+')
    # The declared costing inputs (p14_inputs) these estimates produced; the costing calculation reads them.
    inputs = models.ForeignKey('core.Evidence', on_delete=models.PROTECT, related_name='+')
    predecessor = models.OneToOneField('self', null=True, on_delete=models.PROTECT, related_name='successor')


class BillingSplit(_Versioned):
    revision = models.ForeignKey('pmo.CommercialRevision', on_delete=models.PROTECT, related_name='billing_splits')
    predecessor = models.OneToOneField('self', null=True, on_delete=models.PROTECT, related_name='successor')


class SowNarrative(_Versioned):
    revision = models.ForeignKey('pmo.CommercialRevision', on_delete=models.PROTECT, related_name='sow_narratives')
    evidence = models.ForeignKey('core.Evidence', on_delete=models.PROTECT, related_name='+')
    predecessor = models.OneToOneField('self', null=True, on_delete=models.PROTECT, related_name='successor')


class OrganisationDetails(AppendOnly):
    tenant = models.CharField(max_length=100)
    synthetic = models.BooleanField()
    office_address = models.CharField(max_length=300)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)


class SowDocument(AppendOnly):
    version = models.OneToOneField('documents.Version', on_delete=models.PROTECT, related_name='psl_sow')
    scope = models.ForeignKey(ProjectScope, on_delete=models.PROTECT, related_name='+')
    estimates = models.ForeignKey(ProjectEstimates, on_delete=models.PROTECT, related_name='+')
    split = models.ForeignKey(BillingSplit, on_delete=models.PROTECT, related_name='+')
    narrative = models.ForeignKey(SowNarrative, on_delete=models.PROTECT, related_name='+')
    payload = models.JSONField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)


class SowSentRecord(AppendOnly):
    """The project's PM recording that this exact SOW version was sent to the client (8 Dec 2026).

    Used only when the factory's own sending is not set up for the project. One record per SOW version; a new version
    after "Asked for changes" needs its own. It never stands in for the client's answer: the response is separate.
    """
    HOW = [('email', 'Email'), ('portal', 'Client portal'), ('by_hand', 'By hand'), ('whatsapp', 'WhatsApp'), ('other', 'Other')]
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT, related_name='+')
    revision = models.ForeignKey('pmo.CommercialRevision', on_delete=models.PROTECT, related_name='+')
    version = models.OneToOneField('documents.Version', on_delete=models.PROTECT, related_name='sow_sent')
    sent_to = models.CharField(max_length=160)
    how = models.CharField(max_length=20, choices=HOW)
    where = models.CharField(max_length=300, blank=True)
    sent_on = models.DateField()
    proof = models.ForeignKey('agents.CaseUpload', null=True, on_delete=models.PROTECT, related_name='+')
    proof_sha256 = models.CharField(max_length=64, blank=True)
    operation_key = models.UUIDField(unique=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)


class MinutesSentRecord(AppendOnly):
    """The project's PM recording that these exact client minutes were sent to the client (9 Dec 2026).

    Used only when the factory's own sending is not set up for the project (as SowSentRecord, D-233). One record per minutes
    version; a reworked version needs its own. The client's answer is separate and optional.
    """
    HOW = SowSentRecord.HOW
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT, related_name='+')
    version = models.OneToOneField('documents.Version', on_delete=models.PROTECT, related_name='minutes_sent')
    source_head = models.ForeignKey('core.Evidence', on_delete=models.PROTECT, related_name='+')
    sent_to = models.CharField(max_length=160)
    how = models.CharField(max_length=20, choices=HOW)
    where = models.CharField(max_length=300, blank=True)
    sent_on = models.DateField()
    operation_key = models.UUIDField(unique=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)


class WeeklySentRecord(AppendOnly):
    """The project's PM recording that this exact weekly client report was sent to the client (9 Dec 2026).

    Used only when the factory's own sending is not set up for the project (as SowSentRecord, D-233). One record per report
    version; a reworked version needs its own. The client's answer is separate and optional.
    """
    HOW = SowSentRecord.HOW
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT, related_name='+')
    version = models.OneToOneField('documents.Version', on_delete=models.PROTECT, related_name='weekly_sent')
    source_head = models.ForeignKey('core.Evidence', on_delete=models.PROTECT, related_name='+')
    sent_to = models.CharField(max_length=160)
    how = models.CharField(max_length=20, choices=HOW)
    where = models.CharField(max_length=300, blank=True)
    sent_on = models.DateField()
    operation_key = models.UUIDField(unique=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)


class EscalationSentRecord(AppendOnly):
    """The project's PM recording that this exact escalation communication was sent (9 Dec 2026).

    Used only when the factory's own sending is not set up for the project (as SowSentRecord, D-233). One record per communication
    version; a reworked version needs its own. The answer to the escalation is separate and optional.
    """
    HOW = SowSentRecord.HOW
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT, related_name='+')
    version = models.OneToOneField('documents.Version', on_delete=models.PROTECT, related_name='escalation_sent')
    source_head = models.ForeignKey('core.Evidence', on_delete=models.PROTECT, related_name='+')
    sent_to = models.CharField(max_length=160)
    how = models.CharField(max_length=20, choices=HOW)
    where = models.CharField(max_length=300, blank=True)
    sent_on = models.DateField()
    operation_key = models.UUIDField(unique=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
