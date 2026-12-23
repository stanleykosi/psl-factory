import uuid

from django.conf import settings
from django.db import models
from apps.core.models import AppendOnly


class AssistantConversation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT)
    persona = models.CharField(max_length=12)
    scope = models.CharField(max_length=12, choices=[('project', 'Project'), ('department', 'Department')],
                             default='project')
    updated_at = models.DateTimeField(auto_now=True)
    # Personal labels and ordering never change the conversation's actor, work or last-message time.
    custom_title = models.CharField(max_length=88, null=True, blank=True)
    pinned_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=['actor', '-updated_at'], name='assistant_owner_activity')]


class AssistantTurn(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(AssistantConversation, related_name='turns', on_delete=models.PROTECT)
    question = models.TextField(max_length=4000)
    focus = models.CharField(max_length=64, blank=True)
    selected_sources = models.JSONField(default=list, blank=True)
    image_upload_ids = models.JSONField(default=list, blank=True)
    # Structured, server-only tool state. Old workers may still insert plain turns during a rolling release.
    operation = models.JSONField(null=True, blank=True)
    status = models.CharField(max_length=12, default='queued', db_index=True)
    answer = models.TextField(blank=True)
    sources = models.JSONField(default=list)
    context_hash = models.CharField(max_length=64, blank=True)
    next_work = models.CharField(max_length=80, blank=True)
    started_work = models.ForeignKey('workflows.FactoryWork', null=True, on_delete=models.PROTECT)
    started_draft = models.ForeignKey('AssistantDraftVersion', null=True, related_name='+', on_delete=models.PROTECT)
    transferred_to = models.ForeignKey(AssistantConversation, null=True, related_name='+', on_delete=models.PROTECT)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)


class AssistantStop(AppendOnly):
    """A retry targets the same turn and claim even after the thread moves on."""
    id = models.UUIDField(primary_key=True)
    turn = models.ForeignKey(AssistantTurn, on_delete=models.PROTECT)
    claimed_at = models.DateTimeField(null=True)
    requested_at = models.DateTimeField(auto_now_add=True)


class AssistantBookCache(models.Model):
    """Short-lived, encrypted read projections. The cache never grants access to the company."""
    key = models.CharField(max_length=64, primary_key=True)
    sealed = models.TextField()
    expires_at = models.DateTimeField(db_index=True)


class AssistantDraftVersion(AppendOnly):
    turn = models.ForeignKey(AssistantTurn, on_delete=models.PROTECT, related_name='draft_versions')
    number = models.PositiveIntegerField()
    case_revision = models.PositiveIntegerField()
    payload = models.JSONField()
    saved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    saved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['turn', 'number'], name='assistant_draft_version')]


class AssistantReservation(AppendOnly):
    turn = models.ForeignKey(AssistantTurn, on_delete=models.PROTECT, related_name='reservations')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    tenant = models.CharField(max_length=100)
    synthetic = models.BooleanField()
    day = models.DateField()
    model = models.CharField(max_length=240)
    tokens = models.PositiveBigIntegerField()
    cost = models.DecimalField(max_digits=30, decimal_places=12, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['day', 'actor']), models.Index(fields=['day', 'tenant', 'synthetic'])]


class AssistantSettlement(AppendOnly):
    reservation = models.OneToOneField(AssistantReservation, on_delete=models.PROTECT, related_name='settlement')
    generation = models.CharField(max_length=240, null=True)
    model = models.CharField(max_length=240)
    prompt_tokens = models.PositiveBigIntegerField(null=True)
    completion_tokens = models.PositiveBigIntegerField(null=True)
    total_tokens = models.PositiveBigIntegerField(null=True)
    cost = models.DecimalField(max_digits=30, decimal_places=12, null=True)
    created_at = models.DateTimeField(auto_now_add=True)


class AssistantExecution(AppendOnly):
    turn = models.OneToOneField(AssistantTurn, on_delete=models.PROTECT, related_name='execution')
    elapsed_ms = models.PositiveBigIntegerField(null=True)
    failure_category = models.CharField(max_length=40, null=True)
    usage = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
