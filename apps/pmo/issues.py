from datetime import date
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from adapters.pmo_issue_workbook import normalize_type, parse_engineers
from apps.agents.models import CaseUpload
from apps.core.services import lock_case, event, bump
from apps.identity.models import Grant
from apps.identity.services import can, require
from apps.policy.services import decision_authority
from apps.documents.contracts import validate
from .models import Issue, IssueState, IssueClosureEntry
from .commercial import note_required
from .issue_access import issue_subject as subject

SEVERITIES=['Critical','High','Medium','Low']


def owned(case,pk):
    user=get_user_model().objects.filter(pk=pk,is_active=True).first()
    if not user or not can(user,case,'issue.own'):
        raise ValidationError('Every issue requires an active case-scoped responsible owner')
    return user


def links(case,values):
    validate({'type':'array','maxItems':20,'uniqueItems':True,'items':{'type':'object','properties':{
        'kind':{'enum':['risk','incident','change']},'source_ref':{'type':'string','minLength':1,'maxLength':240},
        'evidence_id':{'type':'integer','minimum':1}},'required':['kind','source_ref','evidence_id'],'additionalProperties':False}},values)
    for item in values:
        subject(case,item['evidence_id'],{'risk':'risk_reference','incident':'incident','change':'change_request'}[item['kind']])
    return values


def current_issue(case,pk,state_id):
    issue=Issue.objects.select_related('current').filter(case=case,pk=pk).first()
    if not issue or issue.current_id!=state_id:raise ValidationError('Select this case current issue state; refresh stale commands')
    return issue


def save_state(actor,case,issue,values):
    state=IssueState.objects.create(issue=issue,number=issue.states.count()+1,actor=actor,**values)
    issue.current=state;issue.save(update_fields=['current'])
    event(actor,case,'issue.updated',issue=issue.pk,state=state.pk,status=state.status)
    bump(case)
    return state


TEMPLATE_COPY_FIELDS = [
    'module', 'description', 'assigned_engineer', 'date_opened', 'date_opened_text',
    'date_closed', 'date_closed_text', 'jira_ticket', 'screenshot',
]


def _parse_iso_date(value, label):
    if value is None or value == '':
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        raise ValidationError(f'{label} must be a valid YYYY-MM-DD date') from None


def _screenshot_upload(case, screenshot_id):
    if screenshot_id is None:
        return None
    upload = CaseUpload.objects.filter(case=case, pk=screenshot_id).first()
    if upload is None:
        raise ValidationError('Choose a screenshot uploaded to this project')
    return upload


def next_reference(case):
    """The next issue number in this project's register, e.g. AMG-RFP-2026-015-ISS-004. The case is locked by the caller.
    The project reference leads because an issue ID is unique across the organisation; imported workbook IDs are not touched."""
    from .project_reference import project_reference
    prefix=project_reference(case,100)+'-ISS-'
    taken=[int(r[len(prefix):]) for r in Issue.objects.filter(case=case,reference__startswith=prefix).values_list('reference',flat=True) if r[len(prefix):].isdigit()]
    number=max(taken,default=0)+1
    while Issue.objects.filter(tenant=case.tenant,reference=f'{prefix}{number:03d}').exists():number+=1
    return f'{prefix}{number:03d}'


@transaction.atomic
def log_issue(actor,case_id,reference,title,kind,owner_id,next_action,evidence_id,note,expected,severity=None,external_links=None,
              *,module='',description='',assigned_engineer='',date_opened=None,date_opened_text='',date_closed=None,date_closed_text='',
              jira_ticket='',screenshot_id=None):
    case=lock_case(actor,case_id,'issue.manage',expected)
    clean_kind=normalize_type(kind)
    if reference is None:reference=next_reference(case)
    if case.kind!='project' or not reference.strip() or len(reference)>160 or not title.strip() or len(title)>240 or not clean_kind or len(clean_kind)>100:
        raise ValidationError('A project, unique issue ID, title and type are required')
    if not next_action.strip() or len(next_action)>1000:raise ValidationError('Every issue needs an explicit next action')
    if len(module or '')>120 or len(description or '')>4000 or len(jira_ticket or '')>240:
        raise ValidationError('Issue template details exceed the allowed field length')
    note_required(note)
    if severity is not None:
        if severity not in SEVERITIES:raise ValidationError('Use the source Critical/High/Medium/Low severity values')
        decision_authority(actor,case,'PM')
    if Issue.objects.filter(tenant=case.tenant,reference=reference).exists():
        raise ValidationError('Issue identity already exists in this tenant; link the authoritative record instead of duplicating')
    eng_text, _ = parse_engineers(assigned_engineer)
    issue=Issue.objects.create(case=case,tenant=case.tenant,reference=reference)
    return save_state(actor,case,issue,{'title':title,'kind':clean_kind,'severity':severity,'owner':owned(case,owner_id),
        'module':(module or '').strip(),'description':(description or '').strip(),'assigned_engineer':eng_text,
        'date_opened':_parse_iso_date(date_opened,'Date opened'),'date_opened_text':(date_opened_text or '').strip()[:80],
        'date_closed':_parse_iso_date(date_closed,'Date closed'),'date_closed_text':(date_closed_text or '').strip()[:80],
        'jira_ticket':(jira_ticket or '').strip(),'screenshot':_screenshot_upload(case,screenshot_id),
        'next_action':next_action,'status':'Open','acknowledged_at':None,'resolved_at':None,
        'evidence':subject(case,evidence_id),'fix':None,'root_cause':None,'external_links':links(case,external_links or []),'note':note})


@transaction.atomic
def update_issue(actor,case_id,issue_id,state_id,operation,evidence_id,note,expected,next_action=None,owner_id=None,severity=None,fix_id=None,root_cause_id=None):
    case=lock_case(actor,case_id,'issue.manage' if operation=='manage' else 'issue.work',expected)
    issue=current_issue(case,issue_id,state_id)
    if operation != 'manage':
        from .issue_team_models import IssueTeamAssignment
        assignment = IssueTeamAssignment.objects.filter(issue=issue).order_by('-number').first()
        if assignment and assignment.mode == 'team':
            raise ValidationError('Record the actual external team response with its source proof and reply time.')
    state = _update_state(actor, case, issue, operation, evidence_id, note, next_action,
                          owner_id, severity, fix_id, root_cause_id)
    if operation == 'manage' and owner_id is not None:
        # A workbook row whose owner was not a PSL user waited for the PM to name one; naming one starts the follow-up.
        from .issue_follow_up import start_when_owner_named
        start_when_owner_named(actor, case, issue)
    return state


def _update_state(actor, case, issue, operation, evidence_id, note, next_action=None,
                  owner_id=None, severity=None, fix_id=None, root_cause_id=None):
    """Shared state construction after the public command has checked its source authority."""
    old=issue.current
    if old.status=='Closed':raise ValidationError('Closed history is preserved; reopen policy is not configured')
    note_required(note)
    values={k:getattr(old,k) for k in ['title','kind','severity','owner','next_action','status','acknowledged_at','resolved_at','fix','root_cause','external_links',*TEMPLATE_COPY_FIELDS]}
    values.update(evidence=subject(case,evidence_id),note=note)
    if next_action is not None:
        if not next_action.strip() or len(next_action)>1000:raise ValidationError('An explicit next action is required')
        values['next_action']=next_action
    if operation=='manage':
        if owner_id is not None:values['owner']=owned(case,owner_id)
        if severity is not None:
            if severity not in SEVERITIES:raise ValidationError('Unknown severity')
            decision_authority(actor,case,'PM');values['severity']=severity
    else:
        if owner_id is not None or severity is not None:
            raise ValidationError('Owner reassignment and PM severity are separate manager operations')
        owned(case,old.owner_id)
        if actor.pk!=old.owner_id:raise ValidationError('Only the current responsible owner records work progress')
        if old.status not in ['Open','In Progress']:raise ValidationError('Resolved work awaits QA and PM closure log updates')
        if operation=='acknowledge':
            if old.acknowledged_at:raise ValidationError('Already acknowledged')
            values['acknowledged_at']=timezone.now()
        elif operation in ['start','progress','resolve']:
            if not old.acknowledged_at:raise ValidationError('Record owner acknowledgement first')
            values['status']='In Progress'
            if operation=='resolve':
                if not old.severity:raise ValidationError('PM must set severity before resolution')
                values['fix']=subject(case,fix_id,'resolution')
                values['root_cause']=subject(case,root_cause_id,'root_cause') if root_cause_id else old.root_cause
                if old.severity=='Critical' and not values['root_cause']:raise ValidationError('Critical issues require documented root cause')
                values['status']='Resolved';values['resolved_at']=timezone.now()
        else:raise ValidationError('Unsupported issue operation')
    return save_state(actor,case,issue,values)


@transaction.atomic
def close_issue_log(actor,case_id,issue_id,state_id,role,evidence_id,note,expected):
    case=lock_case(actor,case_id,'issue.close_log',expected)
    issue=current_issue(case,issue_id,state_id);state=issue.current
    if role not in ['QA','PM'] or state.status!='Resolved':raise ValidationError('QA and PM log updates close a resolved issue; no separate approval task')
    decision_authority(actor,case,role)
    from .coordinator_intake import accept
    accept(actor,case,state,"P54")
    note_required(note)
    if IssueClosureEntry.objects.filter(state=state,role=role).exists():raise ValidationError('This role already updated the closure log for this exact resolution')
    for entry in state.closure_entries.select_related('actor'):
        require(entry.actor,case,'issue.close_log')
        decision_authority(entry.actor,case,entry.role)
        subject(case,entry.evidence_id)
    result=IssueClosureEntry.objects.create(state=state,role=role,evidence=subject(case,evidence_id),note=note,actor=actor)
    event(actor,case,'issue.closure_log',issue=issue.pk,entry=result.pk,role=role)
    if set(state.closure_entries.values_list('role',flat=True))=={'QA','PM'}:
        values={k:getattr(state,k) for k in ['title','kind','severity','owner','next_action','acknowledged_at','resolved_at','fix','root_cause','external_links',*TEMPLATE_COPY_FIELDS]}
        if values['date_closed'] is None and not values['date_closed_text']:
            values['date_closed']=timezone.localdate()
        values.update(status='Closed',evidence=result.evidence,note='QA and PM closure log updates completed')
        save_state(actor,case,issue,values)
    else:bump(case)
    return result

@transaction.atomic
def reopen_issue(actor,case_id,issue_id,state_id,role,evidence_id,note,next_action,expected):
    case=lock_case(actor,case_id,'issue.reopen',expected)
    issue=current_issue(case,issue_id,state_id);state=issue.current
    if state.status!='Closed':raise ValidationError('Only closed issues use the configured reopen operation')
    if not next_action.strip() or len(next_action)>1000:raise ValidationError('Reopened work needs an explicit next action')
    note_required(note)
    authority=decision_authority(actor,case,role,'reopen')
    values={k:getattr(state,k) for k in ['title','kind','severity','owner','external_links',*TEMPLATE_COPY_FIELDS]}
    owned(case,state.owner_id)
    values.update(status='Open',acknowledged_at=None,resolved_at=None,fix=None,root_cause=None,
        date_closed=None,date_closed_text='',
        evidence=subject(case,evidence_id),note=note,next_action=next_action)
    result=save_state(actor,case,issue,values)
    event(actor,case,'issue.reopened',state=result.pk,previous=state.pk,role=role,authority=authority)
    return result
