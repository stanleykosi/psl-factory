"""Typed selected P40/P42 intake and explicit owner configuration drafts."""
import json
from django import forms
from django.core.exceptions import ValidationError
from apps.core.models import Evidence
from apps.core.evidence_access import forecast_private_query
from apps.core.services import add_evidence
from apps.pmo import leadership_reporting as native
from apps.pmo.leadership_report_views import LeadershipReportForm
from . import factory_leadership as reporting
from .factory_reporting_views import ReportingProfileForm as WeeklyProfile

class ReportingProfileForm(WeeklyProfile):
    def __init__(self,case,*args,**kwargs):
        super().__init__(case,*args,**kwargs)
        from django.contrib.auth import get_user_model
        users=get_user_model().objects.filter(is_active=True)
        for action in ['case.read','report.read','factory.execute','report.draft','document.draft','evidence.add']:
            users=users.filter(grant__case=case,grant__active=True,grant__action=action)
        self.fields['preparer_id'].queryset=users.distinct()
        self.fields['preparer_id'].label='Existing internal report preparer'
        self.fields['executor_id'].label='Authorized internal publisher'
        self.fields['required_evidence_kinds'].initial=reporting.KIND


class InputsForm(LeadershipReportForm):
    def __init__(self,case,*args,actor,kind='internal_tuesday',**kwargs):
        initial=dict(kwargs.pop('initial',{}) or {});kind=initial.get('kind',kind)
        initial.update({'source_'+key:ids for key,ids in initial.get('selections',{}).items()});initial['template']=initial.get('template_id')
        super().__init__(actor,case,kind,*args,initial=initial,**kwargs)
        self.fields.pop('revision')
        self.fields['kind']=forms.ChoiceField(choices=[(key,key) for key in native.THEMES],initial=kind,widget=forms.HiddenInput)
        self.fields['template'].required=False
        self.fields['content_id']=forms.ModelChoiceField(queryset=Evidence.objects.filter(case=case,kind=native.CONTENT).exclude(forecast_private_query()),required=False,label='Existing cited narrative, or enter all themes below')
        for key in native.THEMES[kind]:
            for field in [key,key+'_coverage',key+'_citations']:self.fields[field].required=False
    def inputs(self,actor,case):
        d=self.cleaned_data
        if d['kind']!=self.kind:raise ValidationError('Different report purpose requires separate work')
        pk=d['content_id'].pk if d['content_id'] else None
        if any(d[key].strip() or d[key+'_coverage'] or d[key+'_citations'] for key in native.THEMES[self.kind]):
            if pk or any(not d[key].strip() or not d[key+'_coverage'] or not d[key+'_citations'] for key in native.THEMES[self.kind]):raise ValidationError('Select existing narrative or supply every cited theme')
            body=json.dumps(self.narrative(),sort_keys=True)
            pk=(Evidence.objects.filter(case=case,kind=native.CONTENT,body=body,created_by=actor).order_by('-pk').first() or add_evidence(actor,case.pk,native.CONTENT,body,'Human-supplied leadership narrative')).pk
        return {'kind':self.kind,'audience':d['audience'],'start_at':d['start_at'].isoformat(),'end_at':d['end_at'].isoformat(),'template_id':d['template'].pk if d['template'] else None,'content_id':pk,'selections':self.selections()}
