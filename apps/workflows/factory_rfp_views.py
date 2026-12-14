"""Structured RFP operating settings; native RFP records retain business authority."""

from django import forms
from django.core.exceptions import ValidationError,PermissionDenied
from apps.policy.services import active_component,reference_values,resolve
from django.db import transaction
from django.forms import formset_factory
from django.utils import timezone
from apps.core.models import Evidence
from apps.core.services import lock_case
from apps.core.read_observation import read_observation
from apps.core.evidence_access import public_evidence
from apps.identity.services import require
from apps.policy.services import decision_authority
from apps.pmo import rfp,commercial
from apps.pmo.models import RFPSubmission, RFPOutcome, RFPDisposition
from apps.documents.models import Publication, PublicationJob
from apps.documents import controlled
from .models import FactoryWork, HumanTask
from . import factory as runtime

OUTCOME_CHOICES = {'won': 'Won', 'lost': 'Lost', 'pending': 'Pending', 'unknown': 'Unconfirmed'}


class MappingForm(forms.Form):
    key=forms.CharField(required=False,max_length=100,label='Requirement reference')
    evidence_id=forms.ModelChoiceField(queryset=Evidence.objects.none(),required=False,label='Requirement source')
    response=forms.CharField(required=False,max_length=4000,widget=forms.Textarea(attrs={'rows':2}),label='Proposed response')
    disposition=forms.ChoiceField(required=False,choices=[('','Choose coverage'),('addressed','Addressed'),('clarification','Needs clarification'),('out_of_scope','Outside scope')],label='Coverage')
    def __init__(self,*args,case,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['evidence_id'].queryset=public_evidence(Evidence.objects.filter(case=case,kind__in=['requirements','rfp_intake'])).order_by('-pk')
        self.fields['evidence_id'].label_from_instance=lambda e:e.kind.replace('_',' ')+' · '+e.source+' · version '+str(e.version)
    def clean(self):
        data=super().clean()
        if data.get('DELETE'):return data
        if any(data.get(key) for key in ['key','evidence_id','response','disposition']):
            for key in ['key','evidence_id','response','disposition']:
                if not data.get(key):self.add_error(key,'Complete this requirement row or leave it empty.')
        return data


Mappings=formset_factory(MappingForm,extra=2,max_num=100,validate_max=True,can_delete=True)


def allowed(actor,case,action):
    try:require(actor,case,action);return True
    except PermissionDenied:return False


def decision_options(actor,work,current,document,submission):
    """Offer native permitted actions; command services recheck the exact current target."""
    result=[];case=work.case
    if work.cancel_requested or work.status in ['verified','cancelled','followup_needed']:return result,[]
    valid=False
    if current:
        try:rfp.current_response(case,current.pk);valid=True
        except (ValidationError,PermissionDenied):pass
    def verdicts(action,role):
        if not allowed(actor,case,action):return []
        options=[]
        for verdict in ['approve','return','reject']:
            try:decision_authority(actor,case,role,verdict);options.append(verdict)
            except (ValidationError,PermissionDenied):pass
        return options
    if valid:
        try:rfp.reviewed(current);reviewed=True
        except (ValidationError,PermissionDenied):reviewed=False
        outstanding_reviews = [] if reviewed else rfp.REVIEW_ROLES
        for role in outstanding_reviews:
            last=current.reviews.filter(role=role).order_by('-pk').first()
            choices=verdicts('rfp.review',role)
            if last and last.verdict=='approve':
                try:
                    require(last.actor,case,'rfp.review')
                    if last.authority==decision_authority(last.actor,case,role):continue
                except (ValidationError,PermissionDenied):pass
            if choices:result.append({'kind':'response','target':current.pk,'role':role,'verdicts':choices,'title':role+' response review'})
        if reviewed:
            commercial_roles = list(commercial.RFP_ROLES)
            try:
                commercial.valid_approvals(current.commercial, commercial_roles)
                commercial_roles = []
            except (ValidationError,PermissionDenied):pass
            for index,role in enumerate(commercial_roles):
                try:commercial.valid_approvals(current.commercial,commercial.RFP_ROLES[:index+1],legacy=False);continue
                except (ValidationError,PermissionDenied):pass
                choices=verdicts('commercial.decide',role)
                if 'approve' in choices:
                    try:commercial.valid_approvals(current.commercial,commercial.RFP_ROLES[:index],legacy=False)
                    except (ValidationError,PermissionDenied):choices.remove('approve')
                if choices:result.append({'kind':'commercial','target':current.commercial_id,'role':role,'verdicts':choices,'title':role+' commercial decision'})
        if document and allowed(actor,case,'document.review_controlled'):
            try:
                controlled.current_version(case,document.pk)
                from apps.pmo.rfp_submission_pack import require_independent_review
                require_independent_review(actor, document)
                if HumanTask.objects.filter(version=document,status='open').exists():
                    choices=verdicts('document.review_controlled','PMO Lead')
                    if 'approve' in choices:
                        try:require_independent_review(actor, document, verdict='approve')
                        except ValidationError:choices.remove('approve')
                    if choices:result.append({'kind':'document','target':document.pk,'role':'PMO Lead','verdicts':choices,'title':'Final client response review'})
            except (ValidationError,PermissionDenied):pass
    outcome_roles=[]
    if submission and allowed(actor,case,'rfp.outcome'):
        try:
            config=active_component('D05.decision_action_matrix',case)
            for role in reference_values(config)[0].get('rfp',{}).get('outcome_roles',[]):
                try:rfp.authority(actor,case,'outcome',role);outcome_roles.append(role)
                except (ValidationError,PermissionDenied):pass
        except (ValidationError,PermissionDenied):pass
    return result,outcome_roles


@read_observation
def presentation(actor,work,submission_id=None):
    from . import factory_rfp as service
    from .factory_execution import available_actor,can_control
    from apps.agents.factory_coordinator import decorate
    runtime.access(actor,work.case,envelope=service.DEFINITION)
    value=None;state=None;finding='';options=[];jobs=[];missing=[];stale=[];planning_ready=False
    try:_,value=runtime.profile(work,recovery=True)
    except (ValidationError,PermissionDenied):finding='Review execution settings before further agent work. Existing human decisions remain available.'
    if value:
        try:
            state,latest,missing,stale,tasks,jobs=service.snapshot(work,value,reader=actor)
            options,finding=service.eligible(work,value,state,latest,missing,stale,tasks,jobs)
        except (ValidationError,PermissionDenied):finding='Source evidence or authority needs review before further agent work.'
        try:runtime.profile(work);planning_ready=True
        except (ValidationError,PermissionDenied):pass
    root=service.subject(work);current=service.response_for(work)
    document=service.review_document(work)
    actual_submissions=RFPSubmission.objects.filter(response__rfp=root).select_related('response','version')
    submission=actual_submissions.filter(pk=submission_id).first() if submission_id is not None else service.submission_for(work)
    outcome=RFPOutcome.objects.filter(submission=submission).order_by('-pk').first() if submission else None
    from apps.pmo.rfp_outcomes import outcome_selection_state
    selection=outcome_selection_state(work.case)
    disposition=RFPDisposition.objects.filter(rfp=root).first()
    if not jobs:jobs=list(PublicationJob.objects.filter(publication__factory_work=work).select_related('publication').order_by('pk'))
    decisions,outcome_roles=decision_options(actor,work,current,document,actual_submissions.exists())
    owner=available_actor(work)
    busy=bool(work.lease_until and work.lease_until>timezone.now())
    stopped=work.cancel_requested or work.status in ['verified','cancelled','followup_needed']
    can_advance=bool(planning_ready and options and owner and can_control(actor,work) and not busy and not stopped and work.status not in ['blocked','owner_needed','configuration_needed','waiting_effect'])
    can_correct=not stopped and allowed(actor,work.case,'factory.start') and allowed(actor,work.case,'evidence.add') and allowed(actor,work.case,'factory.manage')
    outcome_selection_needed=bool(selection['required'] and submission and outcome and outcome.result in ['won','lost'] and not options and not stopped)
    source_followup=False
    if state and not options and not stopped and not busy:
        data=service.inputs(work)
        source_followup=bool(missing or stale or not state.get('instruction_current',True) or data['intake']!=state['intake'] or not state['native_sources'] or
            any(data[key] is None for key in ['response_evidence','public_terms']) or
            any(value is None for value in data['sources'].values()) or not data['matrix'] or
            outcome and outcome.result=='lost' and data['lessons'] is None)
        if current and not submission:
            try:rfp.current_response(work.case,current.pk)
            except (ValidationError,PermissionDenied):source_followup=True
    final_reviewed=False
    if document:
        try:controlled.validate_review(work.case,document);final_reviewed=True
        except (ValidationError,PermissionDenied):pass
    operation_followup=bool(value and final_reviewed and not submission and not options and not stopped and not busy and not source_followup)
    can_configure=allowed(actor,work.case,'policy.configure')
    can_operate_documents=allowed(actor,work.case,'document.read') and allowed(actor,work.case,'document.operate')
    held=next((job for job in jobs if job.status=='held' and job.publication.factory_work_id==work.pk),None)
    if held and held.error:finding=held.error
    changed=False
    if work.status=='verified':
        try:service.verify(work)
        except (ValidationError,PermissionDenied):changed=True
    label={'ready':'Ready to continue','waiting':'Work in progress','verified':'Verified outcome','waiting_effect':'Submission result uncertain',
        'blocked':'Source or permission needs review','configuration_needed':'Execution setup needed','owner_needed':'Execution owner needed',
        'cancelled':'Cancelled','followup_needed':'Stopped; source follow-up needed'}.get(work.status,'Review required')
    if decisions or outcome_roles:label='Awaiting human decision'
    next_action=finding or ('Continue permitted response work' if can_advance else 'Inspect current sources and recorded decisions')
    if decisions:next_action=decisions[0]['title']
    elif outcome_roles:next_action='Record the actual customer outcome'
    if outcome and outcome.result in ['pending', 'unknown'] and not disposition:
        from apps.pmo.rfp_followup import reminder_time_label
        label = 'Customer decision pending' if outcome.result == 'pending' else 'Customer outcome unconfirmed'
        due = reminder_time_label(outcome)
        next_action = ('Check customer response on ' + due) if due else 'Check for a confirmed customer response'
    if outcome and outcome.result in ['won', 'lost'] and not disposition and options:
        label = 'Customer win recorded' if outcome.result == 'won' else 'Customer loss recorded'
        next_action = 'Verify the project handoff' if outcome.result == 'won' else 'Verify the loss archive'
    if source_followup:
        label='Response inputs need follow-up';next_action='Review the response sources and required team inputs'
    elif operation_followup:
        label='Submission controls need review';next_action='Review the current submission deadline, publisher and destination controls'
    elif outcome_selection_needed:
        label='Customer outcome needs reconciliation';next_action='Identify the submitted response covered by the customer result'
    if disposition:next_action='Inspect the verified Route A handoff' if disposition.kind=='route_a' else 'Inspect the recorded loss lessons and archive'
    if changed:label='Recorded outcome needs review';next_action='Review changed source references; retain the original outcome'
    adoption=None
    if not stopped and not busy and work.policy_id and allowed(actor,work.case,'factory.manage') and allowed(actor,work.case,'policy.activate'):
        resolved=resolve('OPS.factory_rfp_execution',work.case)
        if resolved.status=='ACTIVE' and resolved.configuration.pk!=work.policy_id:
            selected=reference_values(resolved.configuration)[0]
            if selected['enabled']:
                adoption={'id':resolved.configuration.pk,'revision':resolved.configuration.revision,
                    'effective_allowance':min(work.budget_limit,selected['max_tokens'])}
    if adoption and not decisions and not outcome_roles:
        label='Execution settings changed';next_action='Review the changed execution settings before continuing'
    row={'work':work,'state':label,'next_action':next_action,'owner':actor.get_full_name() or actor.username if decisions or outcome_roles else (owner.get_full_name() or owner.username if owner else 'Unassigned'),
        'needs_me':bool(decisions or outcome_roles or can_advance or adoption or outcome_selection_needed and can_configure or source_followup and can_correct or operation_followup and (can_configure or can_correct or can_operate_documents) or held and can_operate_documents and not busy),'department_wait':bool(decisions or outcome_roles),'tasks':[],'jobs':jobs,'can_advance':can_advance,
        'can_cancel':allowed(actor,work.case,'factory.manage') and not stopped,'can_correct':can_correct,'can_reassess':False,
        'can_reconcile':can_control(actor,work) and not busy and any(j.status=='unknown' or j.status=='leased' and j.lease_until and j.lease_until<=timezone.now() for j in jobs),
        'blocker':finding or work.finding,'evidence_as_of':work.updated_at,'profile_available':value is not None,'readiness_changed':changed,
        'can_configure':can_configure,
        'can_view_outcome_settings':allowed(actor,work.case,'policy.read'),
        'adoption':adoption,
        'held_publication_needs_operator':held is not None,
        'can_review_document_operations':can_operate_documents,
        'operation_followup_needed':operation_followup,
        'source_followup_needed':source_followup,
        'outcome_selection_needed':outcome_selection_needed,
        'coordination_needed':bool(value and not planning_ready),'execution_owner_needed':owner is None and not stopped,
        'rfp':{'root':root,'response':current,'document':document,'submission':submission,'outcome':outcome,'disposition':disposition,
               'decisions':decisions,'outcome_roles':outcome_roles,'value':value,'state':state,'selection':selection,
               'submitted_versions':list(actual_submissions.filter(pk__in=[item['id'] for item in selection['inventory']['submissions']]).order_by('pk'))}}
    if work.status == 'verified' and not changed:
        row['owner'] = 'No action required'
        row['blocker'] = ''
    return decorate(actor,work,row)


@transaction.atomic
def human_command(actor,work_id,revision,case_revision,kind,target,role,verdict,evidence,note,observed_at=None,
                  selection_context=None,*,followup_on=None,award_amount=None,award_currency=None,
                  customer_expected_on=None,remind_at=None,loss_reason_key='',loss_catalog_id=None,debrief_version_id=None):
    from . import factory_rfp as service
    work=FactoryWork.objects.select_for_update().select_related('case').get(pk=work_id,definition=service.DEFINITION)
    runtime.access(actor,work.case,envelope=service.DEFINITION)
    if work.revision!=revision:raise ValidationError('STALE_VERSION: refresh the work item')
    if work.cancel_requested or work.status in ['verified','cancelled','followup_needed']:raise ValidationError('This work is stopped')
    if work.lease_until and work.lease_until>timezone.now():raise ValidationError('CONFLICT: a worker owns the current action')
    case=lock_case(actor,work.case_id,'case.read',case_revision)
    current=service.response_for(work)
    if kind=='response':
        if not current or target!=current.pk:raise ValidationError('Review the exact current response')
        rfp.review(actor,case.pk,target,role,verdict,evidence,note,case.revision)
    elif kind=='commercial':
        if not current or target!=current.commercial_id:raise ValidationError('Decide the exact current response costing')
        commercial.decide_proposal(actor,case.pk,target,role,verdict,note,case.revision)
    elif kind=='document':
        intended=service.review_document(work)
        if not intended or intended.pk!=target:raise ValidationError('Review the exact response document')
        controlled.review_version(actor,case.pk,target,verdict,note,case.revision)
    elif kind=='outcome':
        submission=RFPSubmission.objects.filter(pk=target,response__rfp=service.subject(work)).first()
        if not submission:raise ValidationError('Choose an actual submission from this RFP workspace')
        rfp.outcome(actor,case.pk,submission.pk,verdict,observed_at,role,evidence,note,case.revision,
                    selection_context=selection_context,followup_on=followup_on,
                    award_amount=award_amount,award_currency=award_currency,customer_expected_on=customer_expected_on,
                    remind_at=remind_at,loss_reason_key=loss_reason_key,loss_catalog_id=loss_catalog_id,
                    debrief_version_id=debrief_version_id)
    else:raise ValidationError('Choose a current human decision')
    work.status='ready';work.finding='';work.revision+=1;work.save(update_fields=['status','finding','revision','updated_at'])
    from .factory_progress import wake_waiting
    wake_waiting(work.pk)
