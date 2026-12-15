from django.conf import settings
from .specialist_models import SpecialistPacket, SpecialistReading
from django.db import models
from apps.core.models import AppendOnly
from .boundary_models import EvidenceProjection,EvidenceProjectionReview,EvidenceExtraction,EvidenceExtractionReceipt,EvidenceExtractionReview
from .assistant_models import AssistantBookCache, AssistantConversation, AssistantDraftVersion, AssistantTurn
from .rfp_answer_models import RFPAnswerSuggestion, RFPAnswerReview

class AgentRun(AppendOnly):
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    evidence = models.ForeignKey('core.Evidence', on_delete=models.PROTECT)
    provider = models.CharField(max_length=100)
    process_id = models.CharField(max_length=10)
    result = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)


class CaseUpload(AppendOnly):
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    name = models.CharField(max_length=160)
    key = models.CharField(max_length=100, unique=True)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()


class AgentJob(models.Model):
    upload = models.ForeignKey(CaseUpload, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    role = models.CharField(max_length=3)
    status = models.CharField(max_length=12, default='queued', db_index=True)
    result = models.JSONField(default=dict)
    started_at = models.DateTimeField(null=True)
    attempt = models.PositiveIntegerField(default=0)
    claim_token = models.UUIDField(null=True, unique=True)
    settled_token = models.UUIDField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['upload', 'actor', 'role'], name='unique_upload_agent_job')]


class FileDraftReview(AppendOnly):
    job = models.OneToOneField(AgentJob, on_delete=models.PROTECT, related_name='file_review')
    evidence = models.OneToOneField('core.Evidence', on_delete=models.PROTECT)
    draft_sha256 = models.CharField(max_length=64)
    summary = models.TextField()
    gaps = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)


class PMODocumentCheck(models.Model):
    """An advisory comparison tied to one private file and one native record."""

    upload = models.ForeignKey(CaseUpload, on_delete=models.PROTECT)
    witness = models.ForeignKey('core.Evidence', null=True, on_delete=models.PROTECT)
    change_version = models.ForeignKey('pmo.ChangeVersion', null=True, on_delete=models.PROTECT)
    status = models.CharField(max_length=16, default='queued', db_index=True)
    result = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=(
                models.Q(witness__isnull=False, change_version__isnull=True)
                | models.Q(witness__isnull=True, change_version__isnull=False)
            ), name='pmo_doc_check_one_subject'),
            models.UniqueConstraint(fields=['witness', 'upload'], name='pmo_doc_check_witness_file'),
            models.UniqueConstraint(fields=['change_version', 'upload'], name='pmo_doc_check_change_file'),
        ]
