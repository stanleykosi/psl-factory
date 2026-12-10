"""P44 communication coordination. Native decisions and issue truth remain separate."""
import hashlib,json
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from apps.core.models import Audit
from apps.core.services import lock_case,add_evidence,event
from apps.core.read_observation import read_observation
from apps.identity.services import require
from apps.identity.models import Grant
from apps.documents.contracts import digest,validate
from apps.documents.models import Template,Publication,PublicationJob,PublicationReceipt
from apps.documents.controlled import current_version,validate_review,publication_requirements
from apps.pmo import escalations as native
from apps.pmo.models import EscalationRequest,EscalationDocumentBinding
from .models import FactoryWork as Work,FactoryActivity as Activity,FactoryAttempt as Attempt,HumanTask
from .factory_delivery import investigation_key
from .factory_handover import pending_job

DEFINITION='pmo-escalation/v1'
KIND='agent_private_escalation_intake'
PROTOCOL='factory-escalation-intake/v1'
ID={'anyOf':[{'type':'integer','minimum':1},{'type':'null'}]}
SCHEMA={'type':'object','properties':{'protocol':{'const':PROTOCOL},'request_id':{'type':'integer','minimum':1},'profile_id':{'type':'integer','minimum':1},'template_id':ID},'required':['protocol','request_id','profile_id','template_id'],'additionalProperties':False}

def finding(exc):return '; '.join(exc.messages) if isinstance(exc,ValidationError) else str(exc)

def inputs(case,request_id,template_id,current=True):
    if type(request_id) is not int or template_id is not None and type(template_id) is not int:raise ValidationError('Exact integer native selections required')
    r=EscalationRequest.objects.select_related('profile__state__issue').filter(pk=request_id,profile__state__issue__case=case).first()
    if not r:raise ValidationError('Choose this case exact native escalation request')
    if current:native.current_request(case,r.pk)
    if template_id and not Template.objects.filter(pk=template_id,case=case,definition__document_type__in=['status_report','project_artifact']).exists():raise ValidationError('Choose this case controlled communication template')
    return r,{'protocol':PROTOCOL,'request_id':r.pk,'profile_id':r.profile_id,'template_id':template_id}

def source(work,actor=None,current=True):
    require(actor or work.actor,work.case,'issue.read');e=work.source_head
    if not e or e.case_id!=work.case_id or e.kind!=KIND or e.sha256!=hashlib.sha256(e.body.encode()).hexdigest():raise ValidationError('Exact escalation source required')
    try:data=json.loads(e.body)
    except (TypeError,ValueError):raise ValidationError('Typed native escalation intake required') from None
    validate(SCHEMA,data)
    audit=Audit.objects.filter(case=work.case,actor_id=e.created_by_id,action__in=['factory.escalation_intake','factory.escalation_source'],data={'evidence_id':e.pk,'sha256':e.sha256}).first()
    r,exact=inputs(work.case,data['request_id'],data['template_id'],current)
    if not audit or data!=exact or [r.profile.state.issue_id,r.direction,r.target]!=[work.request['issue'],work.request['direction'],work.request['target']]:raise ValidationError('Exact issue, direction, destination and source provenance required')
    if current:
        for action in ['case.read','issue.read','evidence.add','factory.start' if audit.action=='factory.escalation_intake' else 'factory.manage']:require(e.created_by,work.case,action)
    return r,data

def capture(actor,case,data,action):
    e=add_evidence(actor,case.pk,KIND,json.dumps(data,sort_keys=True),'psl:'+PROTOCOL)
    event(actor,case,action,evidence_id=e.pk,sha256=e.sha256);return e

@transaction.atomic
def start(actor,case_id,key,request_id,template_id,reference,expected=None):
    from .factory import access
    c=lock_case(actor,case_id,'factory.start',expected);access(actor,c,'factory.start',DEFINITION);require(actor,c,'evidence.add')
    if not isinstance(key,str) or not key.isascii() or not 1<=len(key)<=100 or not isinstance(reference,str) or not reference.strip() or len(reference)>160:raise ValidationError('Bounded work key and communication reference required')
    r,data=inputs(c,request_id,template_id)
    payload={'issue':r.profile.state.issue_id,'direction':r.direction,'target':r.target,'reference':reference}
    business=digest([str(c.pk),DEFINITION,r.profile.state.issue_id,r.direction,r.target]);sha=digest(payload)
    old=Work.objects.filter(case=c).filter(Q(key=key)|Q(definition=DEFINITION,business_key=business)).first()
    if old:
        if old.actor_id!=actor.pk or old.definition!=DEFINITION or old.request_hash!=sha or source(old,actor)[1]!=data:raise ValidationError('IDEMPOTENCY_CONFLICT: correct the existing escalation work')
        return old
    w=Work.objects.create(case=c,actor=actor,key=key,definition=DEFINITION,request=payload,request_hash=sha,business_key=business,source_head=capture(actor,c,data,'factory.escalation_intake'))
    event(actor,c,'factory.started',work=w.pk,definition=DEFINITION);return w

def document(work):
    pk=Attempt.objects.filter(activity__work=work,phase='observed',result__head=work.source_head_id,result__has_key='document_version').order_by('-pk').values_list('result__document_version',flat=True).first()
    b=EscalationDocumentBinding.objects.select_related('version__document','version__template').filter(version_id=pk,request__profile__state__issue_id=work.request['issue']).first()
    return b.version if b else None

def principal(work,value,name):
    u=get_user_model().objects.filter(pk=value[name],is_active=True).first()
    if not u:raise ValidationError('owner_needed: Configure current escalation '+name.replace('_id',''))
    actions=['case.read','issue.read','factory.execute']+(['issue.escalate','document.draft'] if name=='preparer_id' else ['document.publish'])
    try:
        for action in actions:require(u,work.case,action)
    except PermissionDenied:raise ValidationError('owner_needed: Escalation principal lacks current project permissions') from None
    return u

def exact_document(work, actor=None):
    r,data=source(work,actor);decision=native.approved_request(work.case,r);v=document(work)
    if not v:raise ValidationError('Await exact controlled communication')
    b=EscalationDocumentBinding.objects.get(version=v)
    if b.request_id!=r.pk or b.decision_id!=(decision.pk if decision else None) or v.template_id!=data['template_id'] or v.audience!=('client' if r.target=='Client' else 'internal'):raise ValidationError('Exact current request, decision, template and audience required')
    return r,decision,current_version(work.case,v.pk)


def published(work,actor=None):
    from .factory import profile
    r,decision,v=exact_document(work,actor)
    review=validate_review(work.case,v);policies,recipients,retention=publication_requirements(work.case,v)
    config,value=profile(work,recovery=True);principal(work,value,'preparer_id');user=principal(work,value,'executor_id')
    p=Publication.objects.filter(version=v,factory_work=work,factory_source=work.source_head,factory_policy=config,actor=user).first()
    if not p or p.review_id!=(review.pk if review else None) or p.policies!=policies or p.recipient_ids!=recipients or p.retention_days!=retention:raise ValidationError('Await current work-bound exact communication publication')
    receipts=list(PublicationReceipt.objects.filter(publication=p).order_by('pk'))
    if not PublicationJob.objects.filter(publication=p,status='confirmed').exists() or not receipts or len(receipts)!=len(recipients) or {x.recipient_id for x in receipts}!=set(recipients) or any(x.payload!=v.payload or x.payload_sha256!=v.payload_sha256 for x in receipts):raise ValidationError('Every exact recipient receipt and confirmed communication outcome is required')
    return r,decision,v,p,receipts

def delivered(work,actor=None):
    """The reviewed communication reached its readers: by the factory's own publication, or by the PM's record where sending is not set up."""
    from .factory_escalation_sent import uses_record,recorded
    if uses_record(work):return recorded(work,actor)
    return published(work,actor)


def verify(work,actor=None):
    from .factory_escalation_sent import uses_record,recorded
    if uses_record(work):
        r,d,v,review,row=recorded(work,actor)
        return {'verified':True,'verification_scope':'reviewed_escalation_communication','head':work.source_head_id,'request':r.pk,'profile':r.profile_id,'issue_state':r.profile.state_id,'decision':d.pk if d else None,'direction':r.direction,'target':r.target,'document_version':v.pk,'publication':None,'sent_record':row.pk,'receipt_ids':[],'issue_resolution_verified':False,'external_delivery_verified':False}
    r,d,v,p,receipts=published(work,actor)
    return {'verified':True,'verification_scope':'reviewed_escalation_communication','head':work.source_head_id,'request':r.pk,'profile':r.profile_id,'issue_state':r.profile.state_id,'decision':d.pk if d else None,'direction':r.direction,'target':r.target,'document_version':v.pk,'publication':p.pk,'receipt_ids':[x.pk for x in receipts],'issue_resolution_verified':False}

def report(work,actor=None):
    r,data=source(work,actor);clock=native.timing(r.profile)
    # Observation equality includes threshold changes, not the passage of microseconds.
    for key in ['as_of','elapsed_hours']:clock.pop(key,None)
    n={'request':r.pk,'profile':r.profile_id,'issue_state':r.profile.state_id,'timing':clock,'stage':'decision','finding':'','issue_resolution_verified':False}
    decision = r.decisions.order_by('-pk').values('pk', 'verdict').first()
    if decision and decision['verdict'] in ('return', 'reject'):
        returned = decision['verdict'] == 'return'
        return dict(n, decision=decision['pk'], stage='returned' if returned else 'not_escalated',
                    finding='The decision sent this back. Raise the escalation again with the changes.' if returned else 'The decision was not to escalate. The issue stays open; you can raise it again later.')
    try:
        d=native.approved_request(work.case,r);n.update(decision=d.pk if d else None,stage='communication')
        delivered(work,actor);n['stage']='complete'
    except (ValidationError,PermissionDenied) as exc:n['finding']=finding(exc)
    if n['stage']=='decision' and not r.decisions.exists():n['finding']='Waiting for the project’s PM or a PMO Lead to decide whether to escalate this to the client.'
    return n

@read_observation
def snapshot(work,value,reader=None):
    from .factory import access
    actor=reader or work.execution_actor;access(actor,work.case,'factory.read' if reader is not None else 'factory.execute',DEFINITION)
    r,data=source(work,actor);n=report(work,actor);latest={KIND:work.source_head}
    for e in [r.profile.state.evidence,r.profile.evidence,r.evidence]:latest[e.kind]=e
    missing=[k for k in value['required_evidence_kinds'] if k not in latest]
    stale=[k for k in value['required_evidence_kinds'] if k in latest and latest[k].created_at<timezone.now()-timedelta(seconds=value['max_age_seconds'])]
    jobs=list(PublicationJob.objects.filter(publication__factory_work=work).order_by('pk'));v=document(work);review={'status':'unprepared'}
    if v:
        try:
            current_version(work.case,v.pk)
            if requires_review(v) and not HumanTask.objects.filter(version=v).exists():
                review={'status':'request_needed'}
            else:
                d=validate_review(work.case,v);review={'status':'ready','id':d.pk if d else None}
        except (ValidationError,PermissionDenied) as exc:
            review={'status':'held','finding':finding(exc)}
            last=v.reviews.order_by('-pk').first()
            # 9 Dec 2026 (D-230 pattern): a returned note goes back to Tola, who writes a new version; the old one stays in the history.
            if last and last.verdict=='return':review={'status':'returned','note':last.note,'review':last.pk,'redraft':redraft_reason(work,v,last)}
    state={'case_revision':work.case.revision,'profile':work.policy_id,'sources':[(e.pk,e.sha256) for e in latest.values()],'native':n,'checks':{'request':r.pk,'decisions':list(r.decisions.values_list('pk',flat=True))},'document':v.pk if v else None,'review':review,'publication':Publication.objects.filter(version=v,factory_work=work).values_list('pk',flat=True).first() if v else None,'sent':_sent_id(work,v),'jobs':[(j.pk,j.status) for j in jobs]}
    state['hash']=digest(state);state['work_revision']=work.revision
    return state,latest,missing,stale,[],jobs

def redraft_reason(work,version,review):
    """The wording the PM gave after this return (their request to write the note again), or None while they have not."""
    row=Audit.objects.filter(case=work.case,action='factory.escalation_redraft',data__work=work.pk,data__version=version.pk,data__review=review.pk).order_by('-pk').first()
    return row.data['reason'] if row else None


@transaction.atomic
def request_redraft(actor,work_id,expected,case_expected,reason):
    """After the PMO Lead returned the note: the PM changes the wording and asks Tola to write it again."""
    from .factory import access
    from .factory_progress import wake_waiting
    w=Work.objects.select_for_update(of=('self',)).select_related('case','actor','source_head').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.read',DEFINITION);w.case=lock_case(actor,w.case_id,'document.draft',case_expected)
    if type(expected) is not int or w.revision!=expected or w.cancel_requested or w.status in ('verified','cancelled','followup_needed'):raise ValidationError('Refresh the escalation before asking Tola to write it again.')
    settled(w);_,_,v=exact_document(w,actor)
    last=v.reviews.order_by('-pk').first()
    if not last or last.verdict!='return':raise ValidationError('The PMO Lead has not sent this note back.')
    if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:raise ValidationError('Say what the note should now say (up to 2000 characters).')
    _,value=profile_for(w);require_review_preparer_draft(actor,w,value)
    row=event(actor,w.case,'factory.escalation_redraft',work=w.pk,version=v.pk,review=last.pk,reason=reason.strip())
    from apps.core.services import bump
    bump(w.case);w.status='ready';w.finding='';w.observation_hash='';w.revision+=1;w.save();wake_waiting(w.pk)
    return row


def profile_for(work):
    from .factory import profile
    return profile(work,recovery=True)


def require_review_preparer_draft(actor,work,value):
    require(actor,work.case,'document.draft')
    if actor.pk!=principal(work,value,'preparer_id').pk:raise PermissionDenied('The current preparer of this note asks Tola to write it again.')


def _sent_id(work,v):
    from .factory_escalation_sent import sent_record
    row=sent_record(work,v) if v else None
    return row.pk if row else None


def eligible(work,value,state,latest,missing,stale,tasks,jobs):
    job=pending_job(jobs)
    if job:return ['ACT11' if job.status=='pending' else 'ACT12'],'Deliver or reconcile the original communication'
    if any(j.status in ['held','leased'] for j in jobs):return [],'Resolve the original communication delivery before continuing'
    if not Activity.objects.filter(work=work,key=investigation_key(work,state),status='succeeded').exists():return ['ACT04'],('The factory is checking the issue again before the note goes on.' if state['document'] else 'Tola is reading the issue and who needs to decide.')
    if missing or stale:return [],'Current configured intake evidence required: '+', '.join(missing+stale)
    if state['native']['stage'] in ('decision', 'returned', 'not_escalated'):return [],state['native']['finding']
    if state['native']['stage']=='complete':return ['ACT13'],'The factory is checking the note and its send. This does not resolve the issue.'
    if not state['document']:return ['ACT09'],'Tola is drafting the note from the issue’s record.'
    if state['review']['status']=='returned':
        if state['review']['redraft'] is not None:return ['ACT09'],'Tola is writing the note again with your changes.'
        return [],'The PMO Lead sent the note back: '+(state['review']['note'] or 'no comment given').rstrip('. ')+'. Change the wording and ask Tola to write it again.'
    if state['review']['status']=='request_needed':return [],'Send the note to the PMO Lead for review.'
    if state['review']['status']!='ready':return [],'Waiting for the PMO Lead to review the note.'
    from .factory_escalation_sent import uses_record
    if uses_record(work):return [],'Waiting for the project’s PM to record that the note was sent.'
    if not state['publication']:return ['ACT11'],'The note is approved. The factory is getting it ready to send.'
    return [],state['native']['finding']

def act(work,choice,value,latest,missing,tasks,jobs):
    from .factory import access
    c=lock_case(work.execution_actor,work.case_id,'factory.execute');access(work.execution_actor,c,'factory.execute',DEFINITION)
    list(Grant.objects.select_for_update().filter(case=c).order_by('pk'))
    if c.revision!=work.case.revision:raise ValidationError('STALE_VERSION: escalation sources changed')
    r,data=source(work,work.execution_actor);kind=choice['activity']
    if kind=='ACT04':
        from apps.agents.escalations import investigate_escalations
        run=investigate_escalations(work.execution_actor,c.pk,c.revision,profile_ids=[r.profile_id])
        return {'head':work.source_head_id,'investigation_run':run.pk,'investigation':run.result,'native':report(work,work.execution_actor),'approval_granted':False,'communications_dispatched':False}
    if kind=='ACT09':
        native.approved_request(c,r);u=principal(work,value,'preparer_id');v=document(work)
        if not data['template_id']:raise ValidationError('Select the controlled communication template')
        last=v.reviews.order_by('-pk').first() if v else None
        if v and last and last.verdict=='return':
            reason=redraft_reason(work,v,last)
            if reason is None:raise ValidationError('The PMO Lead sent the note back. Change the wording and ask Tola to write it again.')
            v=native.draft_escalation(u,c.pk,r.pk,data['template_id'],c.revision,previous=v,reason=reason)
        elif not v:v=native.draft_escalation(u,c.pk,r.pk,data['template_id'],c.revision)
        return {'head':work.source_head_id,'request':r.pk,'document_version':v.pk}
    if kind in ['ACT11','ACT12']:
        job=pending_job(jobs)
        if job:return {'head':work.source_head_id,'publication_job':job.pk,'publication_lookup_only':kind=='ACT12'}
        if kind=='ACT12':raise ValidationError('No original uncertain communication exists')
        from apps.documents.controlled import reserve_publication
        u=principal(work,value,'executor_id');v=document(work)
        if not v:raise ValidationError('Exact observed communication required')
        p=reserve_publication(u,c.pk,v.pk,c.revision,factory_work_id=work.pk)
        return {'head':work.source_head_id,'publication':p.pk}
    if kind=='ACT13':result=verify(work,work.execution_actor);work.status='verified';return result
    raise ValidationError('Native request, client decision and document review remain human commands')

def publication_scope(actor,case,version,work_id):
    from .factory import access,profile
    w=Work.objects.select_related('case','actor','source_head').get(pk=work_id,case=case,definition=DEFINITION)
    access(actor,case,'factory.execute',DEFINITION);config,value=profile(w)
    if w.policy_id!=config.pk or principal(w,value,'executor_id').pk!=actor.pk:raise PermissionDenied('Exact current communication publisher and policy required')
    principal(w,value,'preparer_id')
    if w.cancel_requested or w.status in ['verified','cancelled','followup_needed']:raise ValidationError('Escalation publication is stopped')
    r,data=source(w);decision=native.approved_request(case,r)
    b=EscalationDocumentBinding.objects.filter(version=version,request=r,decision=decision).first()
    if not b or document(w)!=version or version.template_id!=data['template_id']:raise ValidationError('Exact observed current escalation document required')
    return {'factory_work_id':w.pk,'factory_policy_id':config.pk,'factory_source_id':w.source_head_id}

def settled(w):
    from apps.agents.factory_coordinator import pending,has_receipt
    if w.lease_until and w.lease_until>timezone.now() or PublicationJob.objects.filter(publication__factory_work=w,status__in=['pending','unknown','leased','held']).exists():raise ValidationError('Resolve original effects before changing this communication')
    planning=pending(w)
    if planning and not has_receipt(planning):raise ValidationError('Resolve original planning response first')


def requires_review(version):
    return version.audience == 'client' or version.template.definition.get('internal_review_required') is not False


def require_review_preparer(actor, work, version, value):
    require(actor, work.case, 'document.request_review')
    if actor.pk != version.created_by_id or actor.pk != principal(work, value, 'preparer_id').pk:
        raise PermissionDenied('The current preparer of this exact communication can send it for review.')


@transaction.atomic
def request_communication_review(actor, work_id, expected, case_expected, version_id):
    from apps.documents.controlled import request_review
    from .factory import access, profile
    from .factory_progress import wake_waiting

    if any(type(number) is not int or number < 1 for number in (expected, case_expected, version_id)):
        raise ValidationError('Select the current work, project and draft versions.')
    work = Work.objects.select_for_update(of=('self',)).select_related('case', 'actor', 'source_head').get(pk=work_id, definition=DEFINITION)
    access(actor, work.case, 'factory.read', DEFINITION)
    work.case = lock_case(actor, work.case_id, 'document.request_review', case_expected)
    list(Grant.objects.select_for_update().filter(case=work.case).order_by('pk'))
    if work.revision != expected or work.cancel_requested or work.status in ('verified', 'cancelled', 'followup_needed'):
        raise ValidationError('Refresh the current escalation before sending it for review.')
    settled(work)
    _, _, version = exact_document(work, actor)
    if version.pk != version_id or not requires_review(version):
        raise ValidationError('Select the exact current communication draft that requires review.')
    _, value = profile(work, recovery=True)
    require_review_preparer(actor, work, version, value)
    task = request_review(actor, work.case_id, version.pk, case_expected)
    wake_waiting(work.pk)
    return task


@transaction.atomic
def correct(actor,work_id,expected,case_expected,request_id,template_id,reason):
    from .factory import access
    w=Work.objects.select_for_update(of=('self',)).select_related('case','actor','source_head').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.manage',DEFINITION);c=lock_case(actor,w.case_id,'evidence.add',case_expected);w.case=c
    if type(expected) is not int or w.revision!=expected or w.cancel_requested or w.status in ['cancelled','followup_needed']:raise ValidationError('Refresh active escalation work')
    settled(w)
    if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:raise ValidationError('Explain the explicit source-owned correction')
    old,data=source(w,actor,False);r,new=inputs(c,request_id,template_id)
    if [r.profile.state.issue_id,r.direction,r.target]!=[old.profile.state.issue_id,old.direction,old.target]:raise ValidationError('Successor must retain this exact issue, direction and destination')
    if new==data:
        v=document(w)
        if not v:raise ValidationError('Select a current successor request or changed template')
        cancelled=PublicationJob.objects.filter(publication__version=v,publication__factory_work=w,status='cancelled').exists() and not PublicationReceipt.objects.filter(publication__version=v).exists()
        if not cancelled:
            awaiting_submission = False
            try:
                current_version(c,v.pk)
                awaiting_submission = requires_review(v) and not HumanTask.objects.filter(version=v).exists()
                validate_review(c,v)
            except (ValidationError,PermissionDenied):
                if awaiting_submission:raise ValidationError('Send the current draft for review or select a genuine source successor.')
                # A pending human review is not permission to reset the work.
                if HumanTask.objects.filter(version=v,status='open').exists() and not native.binding_findings(EscalationDocumentBinding.objects.get(version=v)):raise ValidationError('Current native review is pending; preserve that wait')
            else:
                try:published(w,actor)
                except (ValidationError,PermissionDenied):
                    if not Publication.objects.filter(version=v,factory_work=w).exists():raise ValidationError('Current reviewed communication awaits publication, not replacement')
                else:raise ValidationError('Current communication remains verified; select a genuine successor')
    before=w.source_head_id;w.source_head=capture(actor,c,new,'factory.escalation_source');w.status='ready';w.finding='';w.revision+=1;w.save()
    event(actor,c,'factory.escalation_corrected',work=w.pk,previous=before,current=w.source_head_id,reason=reason,spent=w.budget_used);return w

@transaction.atomic
def decide(actor,work_id,expected,case_expected,request_id,role,verdict,note,delegated=False):
    from .factory import access
    w=Work.objects.select_for_update(of=('self',)).select_related('case','source_head','actor').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.read',DEFINITION);r,_=source(w,actor);settled(w)
    if type(expected) is not int or w.revision!=expected or w.cancel_requested or r.pk!=request_id or w.status=='verified':raise ValidationError('Choose exact current native client decision wait')
    from apps.identity.factory_access import role_managed
    if role_managed(actor) and actor.pk==r.actor_id:
        names=', '.join(u.get_full_name() or u.username for u,_ in native_deciders(w.case,r))
        raise ValidationError('You raised this escalation, so someone else decides it'+(': '+names if names else '')+'.')
    native.store_decision_access(w.case,actor)
    return native.decide_escalation(actor,w.case_id,r.pk,role,verdict,note,case_expected,delegated)


def native_deciders(case, request):
    """Who may decide this client escalation now: the project's PM and any PMO Lead named in its Who does what (D05).

    Company-wide rule (9 Dec 2026, design engineer decision, PSL to confirm). Someone who raised the request does not decide it.
    """
    from apps.identity.factory_access import role_managed
    from apps.policy.services import active_component, reference_values
    try:
        rows = reference_values(active_component('D05.role_principal_assignments', case))
    except (ValidationError, PermissionDenied):
        return []
    seen, found = set(), []
    for row in sorted(rows, key=lambda item: native.DECIDER_ROLES.index(item['role']) if item['role'] in native.DECIDER_ROLES else 9):
        if row['role'] not in native.DECIDER_ROLES or row['user_id'] in seen:
            continue
        user = get_user_model().objects.filter(pk=row['user_id'], is_active=True).first()
        if not user or (role_managed(user) and user.pk == request.actor_id):
            continue
        try:
            native.decision_power(user, case, row['role'], 'approve')
        except (ValidationError, PermissionDenied):
            continue
        seen.add(user.pk)
        found.append((user, row['role']))
    return found


def decision_controls(actor, case, roles):
    controls = []
    for role in roles:
        verdicts = []
        for verdict in ('approve', 'return', 'reject'):
            try:
                native.decision_power(actor, case, role, verdict)
            except (ValidationError, PermissionDenied):
                continue
            verdicts.append(verdict)
        if verdicts:
            controls.append({'role': role, 'verdicts': verdicts})
    return controls

@transaction.atomic
def review(actor,work_id,expected,case_expected,version_id,verdict,note):
    from .factory import access
    from .factory_progress import wake_waiting
    from apps.documents.controlled import review_version
    w=Work.objects.select_for_update(of=('self',)).select_related('case','source_head','actor').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.read',DEFINITION);source(w,actor);v=document(w);settled(w)
    if type(expected) is not int or w.revision!=expected or w.cancel_requested or not v or v.pk!=version_id:raise ValidationError('Review exact current native communication')
    # The database guard reads the reviewer's stored grant; the PMO Lead role already gives it (as on the weekly report).
    from apps.identity import lead_review
    lead_review.store_review_grant(w.case,actor)
    result = review_version(actor,w.case_id,v.pk,verdict,note,case_expected)
    wake_waiting(w.pk)
    return result

def projection(actor,work,*,include_progress=False):
    from .factory import profile
    from .factory_progress import current_plan_step
    from .factory_escalation_sent import sending as sending_state
    from apps.policy.services import decision_authority
    r,data=source(work,actor,False);v=document(work);issue='';options=[];next_action='Review current escalation source';n={};changed=False;value=None
    progress = None; review_request_needed = can_request_review = False
    try:
        _,value=profile(work,recovery=True);state,*args=snapshot(work,value,reader=actor);n=state['native'];options,next_action=eligible(work,value,state,*args)
        review_request_needed = n['stage'] == 'communication' and state['review']['status'] == 'request_needed'
        if include_progress and current_plan_step(work, state['hash'], options) == 'ACT04':
            progress = {'label': 'Investigating the blocker and who needs to decide.', 'watching': True}
        if work.status=='verified':
            result=verify(work,actor);next_action='The note’s send is recorded. Issue resolution is tracked separately.' if result.get('sent_record') else 'Inspect the communication receipts. Issue resolution is tracked separately.'
    except (ValidationError,PermissionDenied) as exc:issue=finding(exc);next_action=issue;changed=work.status=='verified'
    owners=[];roles=[];verdicts=[]
    live=not work.cancel_requested and work.status not in ['verified','cancelled','followup_needed'] and not (work.lease_until and work.lease_until>timezone.now())
    review_request_needed = bool(live and v and review_request_needed)
    review_pending = False
    if review_request_needed:
        try:
            settled(work)
            require_review_preparer(actor, work, v, value)
            can_request_review = True
        except (ValidationError, PermissionDenied):pass
    if live and n.get('stage')=='decision':
        for user,role in native_deciders(work.case,r):
            name=user.get_full_name() or user.username
            if name not in owners:owners.append(name)
            if user.pk==actor.pk:roles.append(role)
    if live and v and HumanTask.objects.filter(version=v,status='open').exists():
        try:
            current_version(work.case,v.pk);review_pending=True;require(actor,work.case,'document.review_controlled')
            for verdict in ['approve','return','reject']:
                try:decision_authority(actor,work.case,'PMO Lead',verdict);verdicts.append(verdict)
                except (ValidationError,PermissionDenied):pass
        except (ValidationError,PermissionDenied):pass
    rework=None
    last=v.reviews.order_by('-pk').first() if v and live else None
    if last and last.verdict=='return':
        asked=redraft_reason(work,v,last) is not None;can=False
        if value is not None and not asked:
            try:settled(work);require_review_preparer_draft(actor,work,value);can=True
            except (ValidationError,PermissionDenied):pass
        rework={'note':last.note,'by':last.actor.get_full_name() or last.actor.username,'can_write_again':can,'asked':asked}
    jobs=list(PublicationJob.objects.filter(publication__factory_work=work).order_by('pk'))
    for job in jobs:
        job.can_operate=False;job.can_retry=False
        try:
            require(actor,work.case,'document.operate')
            job.can_operate=not (work.lease_until and work.lease_until>timezone.now()) and job.status in ['pending','held'] and not PublicationReceipt.objects.filter(publication=job.publication).exists()
            job.can_retry=job.can_operate and job.status=='held' and not work.cancel_requested
        except PermissionDenied:pass
    heads={work.source_head_id}
    for change in Audit.objects.filter(case=work.case,action='factory.escalation_corrected',data__work=work.pk):heads.update([change.data['previous'],change.data['current']])
    from apps.core.models import Evidence
    requests=[]
    for head in Evidence.objects.filter(case=work.case,kind=KIND,pk__in=heads).order_by('pk'):
        requests.append(json.loads(head.body)['request_id'])
    from apps.pmo.models import EscalationDecision
    return {'request':r,'data':data,'native':n,'document':v,'jobs':jobs,'receipts':list(PublicationReceipt.objects.filter(publication__factory_work=work).order_by('pk')),'decision_history':list(EscalationDecision.objects.filter(request_id__in=requests).order_by('pk')),'finding':issue,'readiness_changed':changed,'next_options':options,'next_action':next_action,'owner_names':sorted(set(owners)),'decision_roles':roles,'review_verdicts':verdicts,'progress':progress,'sending':sending_state(actor,work,v),'rework':rework,
        'review_request_needed':review_request_needed,'can_request_review':can_request_review,'review_pending':review_pending}

def reconcile(actor,work_id,expected,adapter=None):
    from .factory import access,cancellation_status
    from apps.documents.delivery import run_publication_once
    with transaction.atomic():
        w=Work.objects.select_for_update(of=('self',)).select_related('case').get(pk=work_id,definition=DEFINITION)
        access(actor,w.case,'factory.execute',DEFINITION)
        if actor.pk!=w.actor_id:require(actor,w.case,'factory.manage')
        if type(expected) is not int or w.revision!=expected or w.lease_until and w.lease_until>timezone.now():raise ValidationError('STALE_VERSION: refresh original escalation delivery')
        job=PublicationJob.objects.filter(publication__factory_work=w).filter(Q(status='unknown')|Q(status='leased',lease_until__lte=timezone.now())).order_by('pk').first()
        if not job:raise ValidationError('No original uncertain escalation delivery needs reconciliation')
        event(actor,w.case,'factory.reconciliation_requested',work=w.pk,publication_job=job.pk)
    run_publication_once(adapter,case_id=w.case_id,job_id=job.pk,lookup_only=True)
    with transaction.atomic():
        w=Work.objects.select_for_update().get(pk=work_id);job.refresh_from_db()
        w.status=cancellation_status(w) if w.cancel_requested else 'waiting_effect' if job.status=='unknown' else 'blocked' if job.status=='held' else 'ready'
        w.finding=job.error if job.status in ['held','unknown'] else '';w.observation_hash='';w.revision+=1;w.save()
    return w

@transaction.atomic
def operate(actor,work_id,expected,case_expected,job_id,action,reason):
    from .factory import access,cancellation_status
    from apps.documents.delivery import operate_publication
    w=Work.objects.select_for_update(of=('self',)).select_related('case').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.read',DEFINITION);require(actor,w.case,'document.operate')
    if any(type(pk) is not int or pk<1 for pk in [expected,case_expected,job_id]) or w.revision!=expected:raise ValidationError('STALE_VERSION: refresh exact escalation and project versions')
    if w.lease_until and w.lease_until>timezone.now():raise ValidationError('Wait for the current worker before operating delivery')
    if not PublicationJob.objects.filter(pk=job_id,publication__factory_work=w).exists():raise ValidationError('Choose this work original delivery')
    if action not in ['cancel','retry'] or not isinstance(reason,str):raise ValidationError('Choose a native recovery action and explain it')
    if PublicationJob.objects.filter(pk=job_id).exclude(status__in=['pending','held']).exists():raise ValidationError('Uncertain original communication requires receipt-only reconciliation; cancellation cannot authorise a replacement')
    operate_publication(actor,w.case_id,job_id,action,reason,case_expected)
    w.status=cancellation_status(w) if w.cancel_requested else 'ready' if action=='retry' else 'blocked'
    w.finding='' if action=='retry' else 'Delivery cancelled. Review a current source package before another publication.'
    w.observation_hash='';w.revision+=1;w.save();return w

@transaction.atomic
def cancel(actor,work_id,expected):
    from .factory import access,manage,cancellation_status
    if type(expected) is not int or expected<1:raise ValidationError('Exact rendered work version required')
    w=Work.objects.select_for_update(of=('self',)).select_related('case').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.manage',DEFINITION)
    if w.revision!=expected:raise ValidationError('STALE_VERSION: refresh current escalation work')
    if w.status in ['verified','followup_needed']:raise ValidationError('Delivered or accepted work requires native follow-up')
    if w.status=='cancelled':return w
    if not w.cancel_requested:w=manage(actor,w.pk,w.revision,'cancel')
    if w.lease_until and w.lease_until>timezone.now():return w
    w.status=cancellation_status(w);w.finding='Stopping work cannot undo an already delivered document or recorded communication evidence.'
    w.lease_until=None;w.revision+=1;w.save();return w



