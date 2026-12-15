from django import forms
from apps.identity.models import Grant
from apps.finance.forms import CommandForm
from apps.policy.readiness_validators import SCHEMAS
from apps.finance.publication_readiness import visible_jobs
from .private_protection_readiness import visible_jobs as private_jobs
from .private_file_readiness import visible_jobs as file_jobs
from .accepted_protection_readiness import visible_jobs as accepted_jobs
from . import readiness as d
from .readiness_models import IntegrationProbe, IntegrationAssessment, IntegrationReview
class AcceptedProtectionJobChoice(forms.ModelChoiceField):
 def label_from_instance(self,j):return f"#{j.pk} {j.kind} / {j.plan.reference} v{j.plan.version} / {j.status}"

def commands(a,c,data=None):
 grants=set(Grant.objects.filter(case=c,user=a,active=True).values_list('action',flat=True));key=lambda:forms.CharField(max_length=100)
 def evidence(kind):return forms.ModelChoiceField(c.evidence.filter(kind=kind))
 def contract():return forms.ModelChoiceField(d.visible_contracts(a,c))
 def choice(values):return forms.ChoiceField(choices=[(v,v) for v in values])
 defs={
 'capture':('Capture versioned integration contract','integration.capture',{'native_accepted_protection_job':AcceptedProtectionJobChoice(accepted_jobs(a,c),required=False,label='AF13 protection operator job'),'native_file_job':forms.ModelChoiceField(file_jobs(a,c),required=False),'native_protection_job':forms.ModelChoiceField(private_jobs(a,c),required=False),'native_publication_job':forms.ModelChoiceField(visible_jobs(a,c),required=False), 'reference':key(),'payload':forms.JSONField(widget=forms.Textarea),'evidence':evidence('integration_contract'),'predecessor':forms.IntegerField(min_value=1,required=False)}),
 'supplied':('Capture supplied readiness report','integration.capture',{'contract':contract(),'operation_key':key(),'evidence':evidence('integration_report')}),
 'policy':('Draft typed adapter/provider readiness rules','policy.configure',{'component':choice(SCHEMAS),'content':forms.JSONField(widget=forms.Textarea),'evidence':evidence('policy_decision'),'effective_from':forms.DateTimeField()}),
 'probe':('Reserve authenticated bounded probe','integration.probe',{'contract':contract(),'operation_key':key(),'kind':choice(['health','receipt','evaluation']),'source_job':forms.IntegerField(min_value=1,required=False)}),
 'canary':('Evaluate enrolled provider using fixed public canary','integration.probe',{'operation_key':key()}),
 'assess':('Assess current authenticated capability evidence','integration.assess',{'contract':contract(),'operation_key':key()}),
 'review':('Review exact readiness assessment','integration.review',{'assessment':forms.ModelChoiceField(IntegrationAssessment.objects.filter(contract__in=d.visible_contracts(a,c))),'verdict':choice(['confirm','return','withdraw']),'operation_key':key(),'evidence':evidence('integration_review')}),
 'select':('Enroll source family in readiness dependency','integration.select',{'contract':contract(),'evidence':evidence('integration_selection')}),
 'operate':('Reconcile readiness probe','integration.operate',{'job':forms.ModelChoiceField(IntegrationProbe.objects.filter(contract__in=d.visible_contracts(a,c))),'operation':choice(['retry','cancel']),'reason':forms.CharField(max_length=400)}),
 'investigate':('Investigate integration readiness gaps','agent.integrations',{})}
 return [{'title':title,'form':type('Integration'+k,(CommandForm,),fields)(data if data is not None and data.get('action')==k else None,initial={'action':k,'revision':c.revision},auto_id='id_'+k+'_%s')} for k,(title,permission,fields) in defs.items() if permission in grants and (k=='investigate' or 'integration.source.read' in grants)]
