"""Typed work console. Private rules and aggregates retain native authority."""
from uuid import uuid4
from django import forms
from django.core.exceptions import ValidationError,PermissionDenied
from django.utils import timezone
from apps.core.models import Evidence
from apps.finance.bu_models import BUWork, BUReceipt
from apps.finance.payroll_models import PayrollRun
from apps.finance.analysis_models import FinanceRun
from . import factory,factory_bu as bu
from .factory_progress import current_plan_step

STAGES = {
    'source_review': 'Source and exception review',
    'calculate': 'Checking the selected business-unit inputs',
    'result_review': 'Business-unit totals review',
    'historical_review': 'Historical treatment review',
    'disclosure_held': 'Publication held by disclosure rules',
    'publish': 'Ready for publication',
    'receipt': 'Waiting for recipient receipts',
}

class RefField(forms.ModelChoiceField):
    def label_from_instance(self,obj):
        labels = {'match': 'Payroll match', 'source': 'Accepted event source', 'allocation': 'Company allocation'}
        return f'{labels.get(obj.kind, "Source reference")} {obj.pk}'
class RefsField(forms.ModelMultipleChoiceField):
    def label_from_instance(self,obj):return f'Exception rule #{obj.pk} / version {obj.version}'

class InputsForm(forms.Form):
    mode=forms.ChoiceField(choices=[('staff','Payroll exceptions and staff aggregate'),('event','Supplied-event attribution reference')])
    def __init__(self,case,actor,*args,starting=False,**kwargs):
        super().__init__(*args,**kwargs)
        payroll=[];sources=[];rules=[]
        for p in PayrollRun.objects.defer('result').filter(request__case=case,kind='match').order_by('-pk')[:100]:
            try:bu.inputs_checked(actor,case,{'mode':'staff','payroll_id':p.pk,'source_id':None,'rule_ids':[],'comparison':None},starting);payroll.append(p.pk)
            except (PermissionDenied,ValidationError):pass
        for w in BUWork.objects.defer('payload').filter(case=case,kind__in=['rule','source']).order_by('-pk')[:200]:
            try:
                if w.kind=='rule':
                    if w.payroll_id in payroll:rules.append(w.pk)
                else:
                    bu.native.private_access(actor,w)
                    if starting:
                        bu.native.current(w)
                    sources.append(w.pk)
            except (PermissionDenied,ValidationError):pass
        self.fields['payroll_id']=RefField(PayrollRun.objects.defer('result').filter(pk__in=payroll),required=False,label='Exact payroll match')
        self.fields['rule_ids']=RefsField(BUWork.objects.defer('payload').filter(pk__in=rules),required=False,label='Exceptions to exclude from the standard pool',help_text='Explicitly select every exception. Selection declares each rule’s subject and component. It does not approve a ratio.')
        self.fields['source_id']=RefField(BUWork.objects.defer('payload').filter(pk__in=sources,metadata__accepted=True),required=False,label='Exact accepted supplied-event source')
        self.has_current_sources = bool(payroll or sources)
        from apps.identity.services import require
        try:require(actor,case,'finance.calculate');comparisons=FinanceRun.objects.defer('result','snapshot').filter(case=case,kind='allocation')
        except PermissionDenied:comparisons=FinanceRun.objects.none()
        self.fields['comparison_id']=RefField(comparisons,required=False,label='Existing Finance company comparison')
        self.fields['metric']=forms.ChoiceField(choices=[('','No comparison selected')]+[(v,v.replace('_',' ')) for v in ['revenue','direct_cost','staff_cost','opex','other']],required=False)
    def clean(self):
        d=super().clean()
        if bool(d.get('comparison_id'))!=bool(d.get('metric')):raise forms.ValidationError('Select both the existing allocation and its metric')
        return d
    def inputs(self):
        d=self.cleaned_data
        return {'mode':d['mode'],'payroll_id':d['payroll_id'].pk if d['payroll_id'] else None,'source_id':d['source_id'].pk if d['source_id'] else None,'rule_ids':sorted(x.pk for x in d['rule_ids']),'comparison':{'run_id':d['comparison_id'].pk,'metric':d['metric']} if d['comparison_id'] else None}


def presentation(actor,work):
    from .factory_views import permitted
    factory.access(actor,work.case,'factory.read',bu.DEFINITION)
    row={'work':work,'title':work.request['reference'],'owner':work.actor.get_full_name() or work.actor.username,'state':work.status,'next_action':'Review BU work','blocker':'','needs_me':False,'can_advance':False,'jobs':[],'tasks':[],'readiness_changed':False,'bu':{}}
    try:p,rules,inputs=bu.source(work,actor,False)
    except (PermissionDenied,ValidationError):
        row.update(title='Received aggregate report', owner='')
        report=bu.publication(work);value=None
        if report:
            try:value=bu.native.read_report(actor,report.pk)
            except (PermissionDenied,ValidationError):pass
        if value is not None:
            receipt=BUReceipt.objects.filter(report=report,actor=actor).first()
            row.update(state='Receipt acknowledged' if receipt else 'Aggregate available',next_action='Your receipt is recorded.' if receipt else 'Inspect the aggregate and acknowledge receipt as yourself',needs_me=not bool(receipt))
            row['bu']={'publication':report.pk,'recipient_only':True,'receipt':receipt,
                       'totals':value['by_bu'],'currency':value['currency'],'period':value['period'],
                       'verified_at':work.updated_at if receipt and work.status=='verified' else None}
            return row
        row.update(state='Restricted BU work',next_action='Current source-reader or aggregate-recipient permission required');row['bu']={'restricted':True};return row
    try:
        selected = bu.source(work, actor)
        state = bu.report(work, actor, selected)
        row['bu_observation'] = state
        row['bu_selection'] = selected
    except (PermissionDenied,ValidationError):state={'stage':'source','finding':'Source or authority changed. Select an exact source-owned replacement.','subjects':[],'result':None}
    row.update(next_action=state.get('finding') or 'Verify exact aggregate and recipient receipts',blocker=state.get('finding',''),readiness_changed=work.status=='verified' and state['stage']!='complete',can_advance=permitted(actor,work,'factory.execute') and work.status not in ['cancelled','verified','followup_needed'])
    stage = state['stage']
    if work.status not in ('cancelled', 'followup_needed'):
        if state.get('result') and state['result']['status'] == 'held':
            row['state'] = 'Business-unit totals held'
        elif work.status != 'verified' or stage != 'complete':
            row['state'] = STAGES.get(stage, 'Ready for verification' if stage == 'complete' else work.status)
    row['bu']={**state,'inputs':inputs,'can_correct':permitted(actor,work,'factory.manage'),
               'can_review':permitted(actor,work,'bu.review') and not work.cancel_requested,
               'can_publish':stage=='publish' and not work.cancel_requested and permitted(actor,work,'bu.publish')}
    if row['bu']['can_publish']:
        try:bu.native.authority(actor,bu.result(work),'publish')
        except (ValidationError,PermissionDenied):row['bu']['can_publish']=False
    row['needs_me']=row['can_advance'] or row['bu']['can_review']
    from .finance_line_rows import add_bu
    add_bu(actor,work,row);return row


def investigation_progress(actor, work, *, state=None):
    if work.cancel_requested or work.status in factory.TERMINAL or not work.lease_until or work.lease_until <= timezone.now():
        return None
    try:
        _, profile = factory.profile(work)
        observation = bu.snapshot(work, profile, reader=actor, state=state)
        choices, _ = bu.eligible(work, profile, *observation)
        if current_plan_step(work, observation[0]['hash'], choices) == 'ACT04':
            return {'label': 'Investigating the selected business-unit sources and exception rules.', 'watching': True}
    except (PermissionDenied, ValidationError):
        pass
    return None


class RuleForm(forms.Form):
    """Exact private subject choices and explicit weights; no raw decision JSON."""
    reference=forms.RegexField(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$',label='Stable exception rule reference')
    operation_key=forms.CharField(max_length=100,widget=forms.HiddenInput)
    def __init__(self,work,actor,*args,**kwargs):
        super().__init__(*args,**kwargs);p,rules,inputs=bu.source(work,actor)
        if inputs['mode']!='staff':raise ValidationError('Payroll source required')
        self.payroll=p;self.scope={k:p.request.metadata[k] for k in ['entity','period','currency']}
        from apps.policy.bu_validators import STAFF
        _,self.policy=bu.native.config(STAFF,work.case,self.scope);_,self.bus=bu.native.catalog(work.case,self.scope)
        self.subjects=sorted({(row['employee_id'],row['component']) for row in p.result['rows'] if row['component'] in self.policy['components']})
        self.fields['subject']=forms.ChoiceField(choices=[(str(i),employee+' / '+component) for i,(employee,component) in enumerate(self.subjects)],label='Exact private employee and component')
        self.fields['rationale_evidence_id']=RefField(Evidence.objects.filter(case=work.case,kind='bu_review'),label='Rationale and review evidence')
        for i,b in enumerate(self.bus):self.fields['weight_'+str(i)]=forms.DecimalField(min_value=0,max_digits=24,decimal_places=8,required=False,label='Explicit weight for '+b,help_text='Leave blank only when this BU is not in the exception rule. No previous-period weight is assumed.')
        if not self.is_bound:self.fields['operation_key'].initial='rule-'+uuid4().hex
    def clean(self):
        d=super().clean()
        if not any(d.get('weight_'+str(i)) is not None and d['weight_'+str(i)]>0 for i in range(len(self.bus))):raise forms.ValidationError('Enter explicit positive weights; missing ratios are not zero')
        return d
    def values(self):
        d=self.cleaned_data;employee,component=self.subjects[int(d['subject'])]
        return {'reference':d['reference'],'operation_key':d['operation_key'],'payload':{'employee_id':employee,'component':component,'entity':self.scope['entity'],'period':self.scope['period'],'standard_pool_ref':self.policy['standard_pool_ref'],'weights':[{'bu':b,'weight':str(d['weight_'+str(i)])} for i,b in enumerate(self.bus) if d.get('weight_'+str(i)) is not None],'rationale_evidence_id':d['rationale_evidence_id'].pk}}
