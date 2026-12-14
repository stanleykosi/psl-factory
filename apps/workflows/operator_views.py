from django import forms
from django.core.exceptions import PermissionDenied
from apps.identity.models import Grant
from apps.finance.forms import CommandForm
from apps.policy.operator_validators import SCHEMAS
from .operator_inventory import ROUTES, readable_manifest, can_private, PRIVATE_FAMILY, PRIVATE_FAMILIES
from .operator_models import RecoveryPlan, RecoveryJob, RecoveryArtifact, RecoveryAssessment
from . import protection as d, private_readiness_operations as private

def commands(a,c,data=None):
    grants=set(Grant.objects.filter(case=c,user=a,active=True).values_list('action',flat=True))
    def ev(kind):return forms.ModelChoiceField(c.evidence.filter(kind=kind))
    def plans():return forms.ModelChoiceField(visible_plans(a,c))
    from apps.finance.readiness_acceptance import visible as visible_packets,Packet
    packet_query=visible_packets(a,c) if 'validation.export' in grants else Packet.objects.none()
    from apps.documents.protection_acceptance import visible as protection_visible,Packet as ProtectionPacket
    protection_query=protection_visible(a,c) if 'validation.export' in grants else ProtectionPacket.objects.none()
    key=lambda:forms.CharField(max_length=100)
    def choice(values):return forms.ChoiceField(choices=[(k,k) for k in values])
    defs={
      'snapshot':('Record scoped workflow inventory','ops.snapshot',{'operation_key':key()}),
      'recover':('Use source workflow recovery controls','ops.recover',{'family':choice([k for k,v in ROUTES.items() if v[2] in grants and v[3] in grants and (k not in PRIVATE_FAMILIES or can_private(a,c,k))]),'job_id':forms.IntegerField(min_value=1),'operation':choice(['cancel','retry','replace_intent']),'reason':forms.CharField(max_length=400)}),
      'plan':('Capture or revise recovery evidence plan','ops.capture',{'reference':key(),'payload':forms.JSONField(widget=forms.Textarea),'evidence':ev('ops_plan'),'predecessor':forms.IntegerField(required=False,min_value=1),'private_readiness_packets':forms.ModelMultipleChoiceField(packet_query,required=False),'private_protection_packets':forms.ModelMultipleChoiceField(protection_query,required=False)}),
      'proof':('Capture supplied export/backup/restore report','ops.capture',{'plan':plans(),'evidence':ev('ops_proof')}),
      'policy':('Draft supplemental operator/protection configuration','policy.configure',{'component':choice(SCHEMAS),'content':forms.JSONField(widget=forms.Textarea),'evidence':ev('policy_decision'),'effective_from':forms.DateTimeField()}),
      'export':('Reserve scoped metadata export','ops.export',{'plan':plans()}),
      'backup':('Reserve sealed metadata file copy','ops.backup',{'plan':plans(),'artifact':forms.ModelChoiceField(RecoveryArtifact.objects.filter(job__plan__in=visible_plans(a,c),job__kind='export'))}),
      'restore':('Reserve isolated metadata restore drill','ops.restore',{'plan':plans(),'artifact':forms.ModelChoiceField(RecoveryArtifact.objects.filter(job__plan__in=visible_plans(a,c),job__kind='backup'))}),
      'operate':('Reconcile protection job intent','ops.operate',{'job':forms.ModelChoiceField(RecoveryJob.objects.filter(plan__in=visible_plans(a,c))),'operation':choice(['cancel','retry','replace_intent']),'reason':forms.CharField(max_length=400)}),
      'assess':('Assess current protection evidence','ops.assess',{'plan':plans(),'operation_key':key()}),
      'review':('Review exact protection evidence assessment','ops.review',{'assessment':forms.ModelChoiceField(RecoveryAssessment.objects.filter(plan__in=visible_plans(a,c))),'verdict':choice(['confirm','return','withdraw']),'operation_key':key(),'evidence':ev('ops_review')}),
      'investigate':('Investigate recovery and protection gaps','agent.operations',{})}
    private={'plan','proof','assess','review'}
    return [{'title':title,'form':type('OPS'+k,(CommandForm,),fields)(data if data is not None and data.get('action')==k else None,initial={'action':k,'revision':c.revision},auto_id='id_'+k+'_%s')} for k,(title,permission,fields) in defs.items() if permission in grants and (k not in private or 'ops.proof.read' in grants)]


def visible_plans(a,c):
    q=RecoveryPlan.objects.filter(case=c)
    hidden=set()
    for p in q:
        try:private.plan_access(a,p)
        except PermissionDenied:hidden.add(p.pk)
    for r in RecoveryArtifact.objects.filter(job__plan__case=c):
        try:readable_manifest(a,c,r.manifest)
        except PermissionDenied:hidden.add(r.job.plan_id)
    return q.exclude(pk__in=hidden)
