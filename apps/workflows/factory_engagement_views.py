"""Work-centric intake and exact native human decisions; GET never progresses work."""
from uuid import uuid4
from django import forms
from django.core.exceptions import ValidationError,PermissionDenied
from apps.core.presentation import role_name
from apps.identity.models import Grant
from apps.pmo import engagement
from apps.pmo import engagement_forms as ef, engagement_details as ed
from apps.policy.engagement_validators import ASSIGN,REGISTER
from apps.policy.services import active_component,reference_values
from . import factory_engagement as d

ACTIONS=['factory.start','engagement.read','engagement.capture']


def human_forms(actor,work,data=None):
    from .factory_views import permitted
    if work.cancel_requested or work.status in ['verified','cancelled','followup_needed']:return []
    forms_out=[]
    if permitted(actor,work,'engagement.capture'):
        forms_out.append({'operation':'details','title':'Save project details','form':ef.DetailsForm(work.case,
            data if data and data.get('operation')=='details' else None)})
    for operation,component,role_key,title in [('assign',ASSIGN,'assignment_roles','Confirm project manager'),('register',REGISTER,'registration_roles','Register the project during Planning')]:
        if not permitted(actor,work,'engagement.'+operation):continue
        roles=d.human_roles(actor,work.case,operation)
        if not roles:continue
        fields={'operation':forms.CharField(initial=operation,widget=forms.HiddenInput),
            'key':forms.CharField(initial=uuid4().hex,max_length=100,widget=forms.HiddenInput),
            'role':forms.ChoiceField(label='Your decision role',choices=[(r,role_name(r)) for r in roles]),
            'evidence_id':ef.evidence_field(work.case,data,initial=engagement.current_capture(work.case).evidence_id)}
        if operation=='assign':
            fields['pm_id']=forms.ModelChoiceField(engagement.pm_candidates(work.case),label='Appointed project manager')
            try:carried=engagement.won_rfp_manager(actor,work.case)
            except (ValidationError,PermissionDenied):carried=None
            if carried:
                fields['pm_id'].initial=carried['pm_id']
                fields['pm_id'].help_text='Carried from the winning proposal. Confirm this manager or choose another currently appointed manager.'
        else:
            latest=ed.Details.objects.filter(case=work.case,capture=engagement.current_capture(work.case)).order_by('-pk').first()
            fields.update(value=forms.CharField(max_length=120,label='Supplied project reference',initial=latest.reference if latest else None),
                plan_id=ef.evidence_field(work.case,data,'plan_id',['plan'],latest.plan_id if latest else None),
                details_id=ef.details_field(work.case,data,latest.pk if latest else None))
            if latest:fields['evidence_id']=ef.evidence_field(work.case,data,initial=latest.evidence_id)
        form=type('Engagement'+operation,(forms.Form,),fields)(data if data and data.get('operation')==operation else None,auto_id='engagement_'+operation+'_%s')
        forms_out.append({'operation':operation,'title':title,'form':form})
    return forms_out
