"""Read-only discovery over current record grants and source-owned workflow facts."""
import uuid
from datetime import datetime
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.exceptions import PermissionDenied,ValidationError
from django.db.models import Exists,Q,F,OuterRef,Subquery
from django.db import transaction
from apps.identity.models import Grant
from apps.identity.services import visible_cases
from apps.policy.services import decision_authority
from .models import Case

CURSOR_SALT='psl.workbench.cases.v1'

def active(actor):
    from apps.core.read_observation import observed_check

    return observed_check(('active', actor.pk), lambda: _active(actor))

def _active(actor):
    if not actor.is_authenticated or not get_user_model().objects.filter(pk=actor.pk,is_active=True).exists():raise PermissionDenied('Current authenticated principal required')

def granted(actor,actions,*,include_roles=True):
    query=visible_cases(actor,actions)
    for action in actions:query=query.filter(pk__in=Grant.objects.filter(user=actor,active=True,action=action).values('case_id'))
    if include_roles:
        from apps.identity.factory_access import role_cases

        query = query | role_cases(actor, actions)
    return query

def source_workspaces(actor, action):
    from apps.identity.factory_access import management_cases

    # A management workspace can open a native source only with its existing
    # department read permission. Legacy workbenches retain their explicit grants.
    return granted(actor, [action]).filter(
        Q(pk__in=visible_cases(actor).values('pk')) | Q(pk__in=management_cases(actor).values('pk')))

def project_listing(actor, query):
    """Add the shared status fields after the caller has established project visibility."""
    from apps.policy.models import OrganisationRuleSet
    from apps.pmo.models import DeliveryDossier, DeliveryRecord

    query = query.exclude(pk__in=OrganisationRuleSet.objects.values('home_id'))
    closures = DeliveryRecord.objects.filter(dossier_id=OuterRef('pk'), kind='closure')
    dossiers = DeliveryDossier.objects.filter(case_id=OuterRef('pk')).annotate(closed=Exists(closures))
    can_read = granted(actor, ['delivery.read']).filter(pk=OuterRef('pk'))
    return query.annotate(project_status_visible=Exists(can_read),
                          has_closed_dossier=Exists(dossiers.filter(closed=True)),
                          has_open_dossier=Exists(dossiers.filter(closed=False)))


def discover(actor,q='',tenant='',kind='',cursor=None,page_size=25,area='',lifecycle='',include_counts=False):
    from apps.core.read_observation import observation_scope

    with observation_scope():
        return _discover(actor,q=q,tenant=tenant,kind=kind,cursor=cursor,page_size=page_size,area=area,lifecycle=lifecycle,include_counts=include_counts)


def _discover(actor,q='',tenant='',kind='',cursor=None,page_size=25,area='',lifecycle='',include_counts=False):
    active(actor)
    if not all(isinstance(x,str) for x in [q,tenant,kind,area]) or len(q)>120 or len(tenant)>100 or kind not in ['', 'project','support'] or area not in ['', 'finance'] or type(page_size) is not int or not 1<=page_size<=50:raise ValidationError('Valid workspace search, organization, type, area and page size required')
    from apps.identity.factory_access import project_cases

    filters={'q':q.strip(),'tenant':tenant.strip(),'kind':kind,'area':area}
    query=granted(actor,['finance.read']) if area=='finance' else visible_cases(actor) | project_cases(actor)
    if lifecycle not in ['', 'active', 'closed'] or lifecycle and kind != 'project':
        raise ValidationError('Choose a lifecycle filter for projects')
    if filters['tenant']:query=query.filter(tenant=filters['tenant'])
    if kind:query=query.filter(kind=kind)
    if kind == 'project':
        query = project_listing(actor, query)
        closed = Q(has_closed_dossier=True, has_open_dossier=False)
        if lifecycle:
            filters['lifecycle'] = lifecycle
    if filters['q']:
        from apps.pmo.engagement_models import ProjectIdentifier,EngagementRecord
        permitted=granted(actor,['engagement.read']).values('pk')
        from django.db.models import Case as DisplayCase,When,Value,CharField
        from .presentation import SAMPLE_LABELS
        sample=Q(synthetic=True)&(Q(title__istartswith='Synthetic')|Q(title='Test engagement')|Q(title__istartswith='AF13 synthetic ')|Q(title__istartswith='D13 synthetic '))
        aliases=[]
        for terms,label in SAMPLE_LABELS:
            matches=Q()
            for term in terms:matches|=Q(title__icontains=term)
            aliases.append(When(sample&matches,then=Value(label)))
        aliases += [When(sample&Q(kind='support'),then=Value('Customer support')),When(sample,then=Value('Project workspace'))]
        query=query.annotate(_display_title=DisplayCase(*aliases,default=F('title'),output_field=CharField()))
        term=filters['q'];match=Q(title__icontains=term)|Q(_display_title__icontains=term)
        try:match|=Q(pk=uuid.UUID(term))
        except (ValueError,AttributeError):pass
        match|=Q(pk__in=ProjectIdentifier.objects.filter(case_id__in=permitted,value__icontains=term).values('case_id'))
        match|=Q(pk__in=EngagementRecord.objects.filter(case_id__in=permitted,kind='capture',data__reference__icontains=term).values('case_id'))
        query=query.filter(match)
    totals = None
    if kind == 'project':
        if include_counts:
            from django.db.models import Count

            known = Q(project_status_visible=True)
            totals = query.aggregate(all=Count('pk', distinct=True),
                active=Count('pk', distinct=True, filter=known & ~closed),
                closed=Count('pk', distinct=True, filter=known & closed))
        if lifecycle:
            query = query.filter(project_status_visible=True).filter(closed if lifecycle == 'closed' else ~closed)
    if cursor:
        try:
            if not isinstance(cursor,str) or len(cursor)>4096:raise ValueError
            value=signing.loads(cursor,salt=CURSOR_SALT,max_age=3600)
            if set(value)!={'actor','filters','size','last'} or value['actor']!=actor.pk or value['filters']!=filters or value['size']!=page_size:raise ValueError
            when=datetime.fromisoformat(value['last'][0]);pk=uuid.UUID(value['last'][1])
            if when.tzinfo is None:raise ValueError
        except (signing.BadSignature,ValueError,KeyError,TypeError,IndexError):raise ValidationError('This page link is invalid or expired. Restart the search.') from None
        query=query.filter(Q(created_at__lt=when)|Q(created_at=when,id__lt=pk))
    rows=list(query.order_by('-created_at','-id')[:page_size+1]);more=len(rows)>page_size;rows=rows[:page_size]
    next_cursor=None
    if more:
        last=rows[-1];next_cursor=signing.dumps({'actor':actor.pk,'filters':filters,'size':page_size,'last':[last.created_at.isoformat(),str(last.pk)]},salt=CURSOR_SALT,compress=True)
    result = {'cases': rows, 'next_cursor': next_cursor, 'filters': filters}
    if totals is not None:
        result['totals'] = totals
    if kind == 'project' and not area:
        from .project_list import summaries
        result['project_rows'] = summaries(actor, rows)
    return result

def _row(kind,case,pk,reference,status,url,**extra):
    labels={'assigned_action':'Assigned action','owned_support':'Recorded Support ownership','eligible_document_review':'Available document review','initiated_finance_intent':'Your financial intent','eligible_summary_review':'Available complaint summary review','received_department_request':'Received department request','assigned_rfp':'Assigned RFP coordination'}
    return {'kind':kind,'label':labels[kind],'case_id':str(case.pk),'case_title':case.title,'synthetic':case.synthetic,'record_id':pk,'reference':reference,'status':status,'display_status':status.replace('_',' '),'url':url if case.kind == 'project' else '/my-work',**extra}

@transaction.atomic
def work(actor,limit=25):
    active(actor)
    if type(limit) is not int or not 1<=limit<=50:raise ValidationError('Bounded work limit required')
    rows=[]
    from apps.pmo.models import ActionItem
    actions=ActionItem.objects.filter(case_id__in=granted(actor,['meeting.read','action.own']).values('pk'),current__owner=actor).exclude(current__status__in=['completed','cancelled']).select_related('case','current').order_by('current__due_at','pk')
    for item in actions[:limit]:
        rows.append(_row('assigned_action',item.case,item.pk,item.reference,item.current.status,f'/projects/{item.case_id}/actions',description=item.current.description,recorded_due_at=item.current.due_at.isoformat() if item.current.due_at else None,deadline_basis=item.current.due_basis))
    from apps.baas.support_models import SupportEvent
    eligible=granted(actor,['support.read','support.own']).filter(kind='support').annotate(latest=Subquery(SupportEvent.objects.filter(case_id=OuterRef('pk')).order_by('-version').values('pk')[:1]))
    owned=SupportEvent.objects.filter(pk__in=eligible.values('latest'),owner=actor).exclude(action__in=['resolve','cancel','merge']).select_related('case').order_by('-pk')
    from apps.baas import support
    from apps.policy.support_validators import FLOW
    for event in owned[:limit]:
        finding=''
        try:
            support.snapshot(event.case);_,flow=support.config(event.case,FLOW)
            if support.meaning(flow,event.state) in ['resolved','cancelled','merged']:continue
        except (ValidationError,PermissionDenied):finding='workflow_requires_reconciliation'
        rows.append(_row('owned_support',event.case,event.pk,'Support case',event.state,'/my-work',finding=finding))
    from apps.workflows.models import HumanTask
    from apps.documents.controlled import current_version
    tasks=HumanTask.objects.filter(status='open',case_id__in=granted(actor,['document.read','document.review_controlled']).values('pk'),version__document__current_id=F('version_id')).exclude(version__template__definition__document_type__in=['accepted_finance_metadata','finance_report']).select_related('case','version__template','version__document').order_by('-pk')
    count=0
    for task in tasks[:100]:
        try:
            current_version(task.case,task.version_id)
            # Only the role this review was set for (a leadership report can have another reviewer).
            try:decision_authority(actor,task.case,task.required_role)
            except PermissionDenied:decision_authority(actor,task.case,task.required_role,delegated=True)
        except (ValidationError,PermissionDenied):continue
        rows.append(_row('eligible_document_review',task.case,task.pk,'Document version #'+str(task.version_id),'open',f'/projects/{task.case_id}/documents/{task.version_id}'));count+=1
        if count>=limit:break
    from apps.finance.models import InvoiceJob
    intents=InvoiceJob.objects.filter(actor=actor,invoice__case_id__in=granted(actor,['finance.read']).values('pk'),status__in=['held','unknown']).select_related('invoice__case').order_by('-pk')
    for job in intents[:limit]:rows.append(_row('initiated_finance_intent',job.invoice.case,job.pk,f'Invoice #{job.invoice_id} / {job.kind}',job.status,f'/projects/{job.invoice.case_id}/money'))
    from apps.baas import summaries
    versions=summaries.Version.objects.filter(request__case_id__in=granted(actor,['support.read','support.summary.read','support.summary.draft_read','support.summary.review']).values('pk')).select_related('request__case','actor').order_by('-pk')
    count=0
    for version in versions[:100]:
        try:
            summaries.review_controls(actor,version);summaries.current(version)
            latest=version.reviews.order_by('-pk').first()
            if latest:continue
        except (ValidationError,PermissionDenied,get_user_model().DoesNotExist):continue
        rows.append(_row('eligible_summary_review',version.request.case,version.pk,version.request.reference,'awaiting_current_reviewer','/my-work'));count+=1
        if count>=limit:break
    from apps.pmo import rfp,approvals,approval_routing
    from apps.pmo.models import RFPCase,ApprovalRouteReceipt
    rfps=RFPCase.objects.filter(case_id__in=granted(actor,['rfp.read','rfp.prepare']).values('pk'),current_intake__assignments__pm=actor).select_related('case','current_intake').distinct().order_by('-pk')
    count=0
    for source in rfps[:100]:
        try:
            rfp.ensure_open(source);assignment=rfp.current_assignment(source)
            if assignment.pm_id!=actor.pk:continue
        except (PermissionDenied,ValidationError):continue
        intake=source.current_intake
        rows.append(_row('assigned_rfp',source.case,assignment.pk,source.reference,'recorded_pm_assignment',f'/received-bids/{source.case_id}',recorded_due_at=intake.deadline_at.isoformat() if intake.deadline_at else None,deadline_basis=intake.deadline_status));count+=1
        if count>=limit:break
    receipts=ApprovalRouteReceipt.objects.filter(recipient=actor,job__request__case_id__in=granted(actor,['approval.read','approval.receive']).values('pk')).select_related('job__request__case','job__request__candidate__requirements','job__actor').order_by('-pk')
    count=0;seen=set()
    for receipt in receipts[:100]:
        job=receipt.job;request=job.request
        if request.pk in seen:continue
        seen.add(request.pk)
        try:
            if approval_routing.intent(job.actor,request,job.purpose)!=job.intent or receipt.payload!=job.intent['public']:continue
            finding=approvals.visibility(actor,request)
            if finding['status'] in ['referenced_accepted','referenced_rejected','referenced_withdrawn']:continue
        except (PermissionDenied,ValidationError,get_user_model().DoesNotExist):continue
        rows.append(_row('received_department_request',request.case,receipt.pk,request.reference,finding['status'],f'/projects/{request.case_id}',finding='source_verification_required' if finding['status']=='unavailable' else ''));count+=1
        if count>=limit:break
    from apps.finance.payroll_questions import inbox as payroll_question_inbox
    for case,question in payroll_question_inbox(actor,limit):
        rows.append({'kind':'payroll_hr_question','label':'Staff-cost question for HR','case_id':str(case.pk),
            'case_title':case.title,'synthetic':case.synthetic,'record_id':question['id'],
            'reference':question['question'],'status':question['state'],'display_status':{
                'owner_needed':'HR owner needed','dispatched':'Waiting for HR','answered':'HR reply ready',
                'recorded':'Ready for your review','held':'Needs current source or authority checks'}.get(question['state'],question['state']),
            'url':f'/projects/{case.pk}/payroll'})
    return {'rows':rows,'coverage':'Bounded current accessible recorded assignments, delivered department requests, role-eligible reviews, HR report questions and initiated operational work; not an exhaustive task or approval claim',
        'authority_from_discovery':False,'effect_tools':[]}
