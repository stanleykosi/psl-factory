from django import forms
from django.core.exceptions import PermissionDenied
from apps.identity.models import Grant
from apps.finance.forms import CommandForm
from adapters.private_readiness import PrivateReadinessEvidenceAdapter as Adapter
from . import readiness_acceptance as d

def assessments(a,c):
 ids=[]
 for row in d.IntegrationAssessment.objects.filter(contract__case=c,contract__finance_publication_readiness__isnull=False).select_related('contract__case'):
  try:Adapter().access(a,row)
  except PermissionDenied:continue
  ids.append(row.pk)
 return d.IntegrationAssessment.objects.filter(pk__in=ids)

def commands(a,c,data=None):
 from .acceptance import visible_packages
 grants=set(Grant.objects.filter(case=c,user=a,active=True).values_list('action',flat=True));key=lambda:forms.CharField(max_length=100)
 defs={
 'prepare':('Prepare private readiness evidence packet','validation.package.prepare',{'assessment':forms.ModelChoiceField(assessments(a,c)),'package':forms.ModelChoiceField(visible_packages(a,c)),'reference':key(),'predecessor':forms.IntegerField(min_value=1,required=False)}),
 'review':('Record separate AF13 owner decision','validation.review' if 'validation.review' in grants else 'validation.accept',{'packet':forms.ModelChoiceField(d.visible(a,c)),'kind':forms.ChoiceField(choices=[(x,x) for x in ['meaning','expectations','acceptance'] if ('validation.accept' if x=='acceptance' else 'validation.review') in grants]),'verdict':forms.ChoiceField(choices=[(x,x) for x in ['approve','return','disputed','reject','revoke']]),'operation_key':key(),'reason':forms.CharField(max_length=4000,widget=forms.Textarea),'evidence':forms.ModelChoiceField(c.evidence.filter(kind='owner_validation'))}),
 'policy':('Draft private readiness acceptance criteria','policy.configure',{'content':forms.JSONField(widget=forms.Textarea),'evidence':forms.ModelChoiceField(c.evidence.filter(kind='policy_decision')),'effective_from':forms.DateTimeField()})}
 return [{'key':k,'title':title,'form':type('PrivateReadinessCommand',(CommandForm,),fields)(data if data is not None and data.get('action')==k else None,initial={'action':k,'revision':c.revision},auto_id='id_'+k+'_%s')} for k,(title,permission,fields) in defs.items() if permission in grants]
