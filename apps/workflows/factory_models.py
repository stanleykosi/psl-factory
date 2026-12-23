"""Native coordination links; domain decisions and effects remain in their native tables."""
from django.conf import settings
from django.db import models
from django.db.models import Q,F
from apps.core.models import AppendOnly


class FactoryWork(models.Model):
    case=models.ForeignKey('core.Case',on_delete=models.PROTECT)
    actor=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    execution_binding=models.ForeignKey('workflows.FactoryExecutionBinding',null=True,on_delete=models.PROTECT,related_name='+')
    key=models.CharField(max_length=100)
    definition=models.CharField(max_length=80,default='pmo-finance/v1')
    request=models.JSONField()
    request_hash=models.CharField(max_length=64)
    business_key=models.CharField(max_length=64)
    status=models.CharField(max_length=32,default='ready')
    status_changed_at=models.DateTimeField(null=True,editable=False)
    finding=models.CharField(max_length=300,blank=True)
    revision=models.PositiveIntegerField(default=1)
    fence=models.PositiveIntegerField(default=0)
    lease_until=models.DateTimeField(null=True)
    cancel_requested=models.BooleanField(default=False)
    policy=models.ForeignKey('policy.Configuration',null=True,on_delete=models.PROTECT)
    budget_limit=models.PositiveIntegerField(default=0)
    budget_used=models.PositiveIntegerField(default=0)
    observation_hash=models.CharField(max_length=64,blank=True)
    plan_revision=models.PositiveIntegerField(default=0)
    preparation=models.ForeignKey('finance.BillingPreparation',null=True,on_delete=models.PROTECT)
    invoice=models.ForeignKey('finance.Invoice',null=True,on_delete=models.PROTECT)
    source_head=models.ForeignKey('core.Evidence',null=True,on_delete=models.PROTECT)
    # 3 Dec 2026: the department person who prepares work its starter may not prepare (factory_preparers).
    preparer=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.PROTECT,related_name='+')
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)
    def save(self,*args,**kwargs):
        if self._state.adding:
            # D-217: every start path (API, Django, Assistant drafts, change intake) records its work here, so the
            # person's base roles are checked once for all of them. Accounts with no staff role keep grant-only rules.
            from apps.identity.factory_access import require_line
            require_line(self.actor,self.definition)
        super().save(*args,**kwargs)
    @property
    def execution_actor(self):
        from .factory_execution import execution_actor
        return execution_actor(self)
    @property
    def execution_actor_id(self):return self.execution_actor.pk
    class Meta:
        constraints=[models.UniqueConstraint(fields=['case','key'],name='factory_work_identity'),models.UniqueConstraint(fields=['case','definition','business_key'],name='factory_business_identity'),models.CheckConstraint(condition=Q(budget_used__lte=F('budget_limit')),name='factory_shared_budget')]
        indexes=[
            models.Index(fields=['status','lease_until','id'],name='wf_fwork_queue_idx'),
            models.Index(fields=['case','definition','status','-id'],name='wf_fwork_case_def_st_idx'),
            models.Index(fields=['case','status','-id'],name='wf_fwork_case_st_idx'),
        ]


class FactoryProgress(models.Model):
    work = models.OneToOneField(FactoryWork, on_delete=models.PROTECT, related_name='background_progress')
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    status = models.CharField(max_length=12, default='queued')
    available_at = models.DateTimeField()
    token = models.UUIDField(null=True)
    observation = models.CharField(max_length=64, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=['status', 'available_at'], name='factory_progress_due')]


class FactoryActivity(models.Model):
    work=models.ForeignKey(FactoryWork,on_delete=models.PROTECT,related_name='activities')
    parent=models.ForeignKey('self',null=True,on_delete=models.PROTECT)
    kind=models.CharField(max_length=8)
    key=models.CharField(max_length=64)
    plan_revision=models.PositiveIntegerField()
    status=models.CharField(max_length=24,default='queued')
    class Meta:
        constraints=[models.UniqueConstraint(fields=['work','key'],name='factory_activity_identity')]


class FactoryAttempt(AppendOnly):
    activity=models.ForeignKey(FactoryActivity,on_delete=models.PROTECT,related_name='attempts')
    number=models.PositiveIntegerField()
    phase=models.CharField(max_length=20)
    fence=models.PositiveIntegerField()
    observation=models.JSONField()
    result=models.JSONField(default=dict)
    agent_run=models.ForeignKey('agents.AgentRun',null=True,on_delete=models.PROTECT)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[
            models.UniqueConstraint(fields=['activity','number','phase'],name='factory_attempt_event_identity'),
            models.UniqueConstraint(fields=['activity', 'number'], condition=models.Q(phase__in=['observed', 'failed']),
                                    name='factory_attempt_one_terminal'),
        ]
        indexes=[
            models.Index(fields=['activity','-id'],name='wf_fattempt_act_id_idx'),
            models.Index(fields=['phase','-created_at'],name='wf_fattempt_phase_ts_idx'),
        ]


class FactoryInvoicePreparationBinding(AppendOnly):
    """An explicit same-obligation successor, never a replacement of intake history."""
    work=models.ForeignKey(FactoryWork,on_delete=models.PROTECT,related_name='preparation_bindings')
    previous=models.ForeignKey('self',null=True,on_delete=models.PROTECT,related_name='+')
    preparation=models.ForeignKey('finance.BillingPreparation',on_delete=models.PROTECT)
    sequence=models.PositiveIntegerField()
    actor=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    payload=models.JSONField()
    reason=models.TextField()
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['work','sequence'],name='factory_invoice_binding_sequence')]
