"""Bounded metadata selectors and plain-language registration controls."""
from django import forms
from django.db.models import Q
from apps.core.models import Evidence
from apps.core.evidence_access import public_evidence
from apps.core.presentation import role_name
from apps.policy.document_validators import ROLES

PROOFS=['engagement_source','engagement_assignment','engagement_registration','product_input','rfp_outcome','plan']


def bounded(query,selected=None,limit=50):
    ids=query.order_by('-pk').values('pk')[:limit]
    try:
        chosen=int(selected)
        if not 0<chosen<=9223372036854775807:chosen=None
    except (TypeError,ValueError):chosen=None
    return query.filter(Q(pk__in=ids)|Q(pk=chosen)).order_by('-pk')


def evidence_field(case,data=None,name='evidence_id',kinds=None,initial=None):
    query=public_evidence(case.evidence.filter(kind__in=kinds or PROOFS)).defer('body')
    return forms.ModelChoiceField(bounded(query,data.get(name) if data else initial),
        initial=initial,label='Planning document' if name=='plan_id' else 'Supporting document')


class RegistrationRulesForm(forms.Form):
    registration_roles=forms.MultipleChoiceField(label='Who may register a project',choices=[(r,role_name(r)) for r in ROLES],
        widget=forms.CheckboxSelectMultiple)
    namespace=forms.CharField(label='Project reference register',max_length=100)
    format=forms.ChoiceField(label='Allowed project references',choices=[('ascii_token','Letters, numbers and reference punctuation'),('bounded_text','Plain text')])
    max_length=forms.IntegerField(label='Maximum reference length',min_value=1,max_value=120)
    case_sensitive=forms.BooleanField(label='Upper and lower case identify different references',required=False)
    planned_start=forms.TypedChoiceField(label='Is an agreed start date required?',choices=[('','Awaiting owner decision'),('yes','Yes'),('no','No')],
        required=False,coerce=lambda x:{'':None,'yes':True,'no':False}[x],empty_value=None)
    client_contact=forms.TypedChoiceField(label='Is a client project contact required?',choices=[('','Awaiting owner decision'),('yes','Yes'),('no','No')],
        required=False,coerce=lambda x:{'':None,'yes':True,'no':False}[x],empty_value=None)
    evidence_id=forms.ModelChoiceField(Evidence.objects.none(),label='Decision evidence')

    def __init__(self,case,data=None):
        super().__init__(data,auto_id='registration_rules_%s')
        self.case=case
        self.fields['evidence_id']=evidence_field(case,data,kinds=['policy_decision'])

    def value(self):
        v=self.cleaned_data
        return {k:v[k] for k in ['registration_roles','namespace','format','max_length','case_sensitive']}|{
            'allow_synthetic':self.case.synthetic,'required_details':{k:v[k] for k in ['planned_start','client_contact']}}
