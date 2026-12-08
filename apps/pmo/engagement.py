"""Pre-planning P03/P16 evidence; formal identity is separate from a Case UUID."""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import transaction
from apps.core.services import lock_case,event,bump,add_evidence
from apps.core.evidence_access import public_evidence
from apps.identity.models import Grant
from apps.identity.services import require
from apps.policy.services import active_component,reference_values,decision_authority,resolve
from apps.policy.engagement_validators import ASSIGN,REGISTER
from apps.documents.contracts import validate
from adapters.forecast import KEY
from adapters.project_identity import normalize
from .engagement_models import EngagementRecord as Record,ProjectIdentifier as Identifier

def scope(a,case_id,purpose,user_ids=()):
    c=lock_case(a,case_id,'engagement.'+purpose)
    require(a,c,'case.read');require(a,c,'engagement.read')
    if c.kind!='project':raise ValidationError('Project engagement scope required')
    ids=sorted({a.pk, *(pk for pk in user_ids if pk)})
    list(get_user_model().objects.select_for_update().filter(pk__in=ids).order_by('pk'))
    list(Grant.objects.select_for_update().filter(case=c).order_by('pk'))
    a.refresh_from_db();require(a,c,'engagement.'+purpose)
    return c

def proof(c,evidence_id):
    e=public_evidence(c.evidence.all()).filter(pk=evidence_id).first()
    if not e or e.kind not in ['engagement_source','engagement_assignment','engagement_registration','product_input','rfp_outcome','plan']:raise ValidationError('Same-case engagement/assignment/registration source evidence required')
    return e

def latest(c,kind):return Record.objects.filter(case=c,kind=kind).order_by('-pk').first()

def record(a,c,kind,key,data,e):
    validate(KEY,key);old=Record.objects.filter(case=c,operation_key=key).first()
    if old:
        if old.kind!=kind or old.data!=data or old.evidence_id!=e.pk or old.actor_id!=a.pk:raise ValidationError('Operation key binds other immutable engagement evidence')
        return old
    r=Record.objects.create(case=c,kind=kind,operation_key=key,data=data,evidence=e,actor=a)
    event(a,c,'engagement.'+kind,record=r.pk);bump(c);return r

NO_WON_BID='This project has no won bid yet.'

def won_dispositions(case):
    """The project's own won-bid conversions (Route A): a won RFP submission, or a Won recorded directly on the Costing line's
    Bid outcome station (an outcome tied to the bid itself, no submission). Only the bid's latest decision counts, so a lost
    or undecided bid, or another project's win, never appears."""
    from django.db.models import F,Q
    from .models import RFPDisposition
    latest=RFPDisposition.objects.filter(rfp__case=case).order_by('-pk').first()
    if latest is None or latest.kind!='route_a':return RFPDisposition.objects.none()
    return RFPDisposition.objects.filter(pk=latest.pk,rfp__case=case,kind='route_a',outcome__result='won').filter(
        Q(outcome__submission__isnull=False)|Q(outcome__submission__isnull=True,outcome__rfp=F('rfp')))

def derived_reference(case):
    """The engagement's reference comes from the project's bid (e.g. AMG-RFP-2026-015); without a bid, from the project itself."""
    import re
    from .models import RFPCase
    bid=RFPCase.objects.filter(case=case).values_list('reference',flat=True).first()
    if bid and re.fullmatch(KEY['pattern'],bid):return bid
    slug=re.sub(r'[^A-Za-z0-9_.:-]+','-',bid or case.title).strip('-_.:')[:100].strip('-_.:')
    return slug if slug else 'project-'+case.pk.hex[:12]

@transaction.atomic
def capture(a,case_id,route,evidence_id,reference,key,rfp_disposition=None):
    c=scope(a,case_id,'capture');e=proof(c,evidence_id);validate(KEY,reference)
    if route not in ['A','B','C']:raise ValidationError('Explicit engagement Route A/B/C required')
    if route=='A':
        if not won_dispositions(c).filter(pk=rfp_disposition).exists():
            raise ValidationError('Choose this project’s won bid decision.' if won_dispositions(c).exists() else NO_WON_BID)
    elif rfp_disposition is not None:raise ValidationError('Only Route A links an RFP disposition')
    if route=='C' and e.kind!='product_input':raise ValidationError('Route C requires Product paper source evidence')
    return record(a,c,'capture',key,{'route':route,'reference':reference,'rfp_disposition':rfp_disposition},e)

def authority(a,c,component,role,purpose):
    cfg=active_component(component,c);v=reference_values(cfg)[0]
    if role not in v[purpose+'_roles']:raise PermissionDenied('Configured source-role ownership required')
    return cfg,v,decision_authority(a,c,role)

def current_capture(c):
    r=latest(c,'capture')
    if not r:raise ValidationError('Capture initial engagement before assignment or registration')
    return r

def pm_candidates(case):
    """Current appointed candidates only; the assignment command rechecks fresh."""
    from apps.policy.role_assignments import eligibility
    try:
        values=reference_values(active_component('D05.role_principal_assignments',case))
    except (PermissionDenied,ValidationError):
        return get_user_model().objects.none()
    nominated={value['user_id'] for value in values if value['role']=='PM'}
    current=[pk for pk in nominated if eligibility(case,values,pk)['eligible_role_bundle']]
    from apps.identity.services import can
    users=get_user_model().objects.filter(pk__in=current,is_active=True)
    allowed=[u.pk for u in users if can(u,case,'engagement.read')]
    return get_user_model().objects.filter(pk__in=allowed).order_by('username','pk')


def won_rfp_manager(actor,case):
    """A current authorised suggestion, never a new appointment or permission."""
    from .models import RFPDisposition
    from .rfp import current_assignment as rfp_assignment
    from .rfp_outcomes import historical_submission,assert_public_submission_sources
    require(actor,case,'engagement.read')
    source=current_capture(case)
    for action in ['case.read','engagement.read','engagement.capture']:require(source.actor,case,action)
    if source.data['route']!='A':return None
    require(actor,case,'rfp.read')
    disposition=RFPDisposition.objects.select_related('rfp__current_intake','outcome__submission__response').filter(
        pk=source.data['rfp_disposition'],rfp__case=case,kind='route_a',outcome__result='won').first()
    if not disposition:raise ValidationError('The winning proposal needs source review.')
    if disposition.outcome.submission_id is None:return None   # won directly on the Costing line: no bid-response manager to carry
    assert_public_submission_sources(case,disposition.outcome.submission)
    response=historical_submission(case,disposition.outcome.submission)
    assignment=rfp_assignment(disposition.rfp)
    if (disposition.snapshot.get('response')!=response.pk or assignment.pk!=response.assignment_id
            or not pm_candidates(case).filter(pk=assignment.pm_id).exists()):
        raise ValidationError('Confirm a currently appointed manager; the winning proposal assignment changed.')
    return {'pm_id':assignment.pm_id,'assignment':assignment.pk,'disposition':disposition.pk}

@transaction.atomic
def assign(a,case_id,pm_id,role,evidence_id,key):
    c=scope(a,case_id,'assign');e=proof(c,evidence_id);capture=current_capture(c)
    cfg,v,owner=authority(a,c,ASSIGN,role,'assignment')
    pm=get_user_model().objects.get(pk=pm_id,is_active=True);require(pm,c,'engagement.read');pm_role=decision_authority(pm,c,'PM')
    return record(a,c,'assignment',key,{'capture':capture.pk,'pm_id':pm.pk,'policy':cfg.pk,'role':role,'authority':owner,'pm_authority':pm_role},e)

def sole_pm(case):
    """The one person Who does what currently appoints as PM here, or None (none named, or several to choose from)."""
    people=list(pm_candidates(case)[:2])
    return people[0] if len(people)==1 else None

@transaction.atomic
def auto_assign(a,case):
    """Record the project's one current PM as the engagement's PM, from that appointment alone (8 Dec 2026, D-236).

    No second confirmation: the authority is the existing D05 appointment, which stays checked at every use (a changed
    appointment makes the record stale). `a` is only the work's actor and is kept on the record for the audit trail.
    Several PMs, or none, leave the choice to the PMO Lead."""
    c=lock_case(a,case.pk,'factory.execute');capture=current_capture(c)
    pm=sole_pm(c)
    if pm is None:return None
    appointment=decision_authority(pm,c,'PM')
    from apps.documents.contracts import digest
    key='auto-assign-'+digest([capture.pk,pm.pk,appointment])
    return record(a,c,'assignment',key,{'capture':capture.pk,'pm_id':pm.pk,'policy':None,'role':'PM','authority':appointment,
        'pm_authority':appointment,'automatic':True},proof(c,capture.evidence_id))

def current_assignment(c):
    r=latest(c,'assignment');capture=current_capture(c)
    if not r or r.data['capture']!=capture.pk:raise ValidationError('Current engagement PM assignment required')
    if r.data.get('automatic'):
        pm=get_user_model().objects.get(pk=r.data['pm_id'],is_active=True);require(pm,c,'engagement.read')
        if r.data['authority']!=r.data['pm_authority'] or decision_authority(pm,c,'PM')!=r.data['pm_authority']:
            raise ValidationError('The PM appointment changed; the assignment is recorded again from the current one')
        return r
    require(r.actor,c,'engagement.assign');cfg,v,owner=authority(r.actor,c,ASSIGN,r.data['role'],'assignment')
    pm=get_user_model().objects.get(pk=r.data['pm_id'],is_active=True);require(pm,c,'engagement.read')
    if cfg.pk!=r.data['policy'] or owner!=r.data['authority'] or decision_authority(pm,c,'PM')!=r.data['pm_authority']:raise ValidationError('Assignment authority changed; record fresh source evidence')
    return r

@transaction.atomic
def register(a,case_id,value,role,evidence_id,plan_id,key,details_id=None):
    c=scope(a,case_id,'register');e=proof(c,evidence_id);assignment=current_assignment(c)
    from . import engagement_details as details
    plan = details.initiation_source(c, current_capture(c), plan_id)
    if plan is None:raise ValidationError('Planning evidence required for formal project registration; signature is not required')
    cfg,v,owner=authority(a,c,REGISTER,role,'registration');normalized=normalize(value,v)
    prior=Record.objects.filter(case=c,operation_key=key,kind='registration').first()
    pmo_intake = (prior.data.get('registration_standard') == details.PMO_REGISTRATION
                  if prior else not c.synthetic)
    selected=details.check_registration(c,v,value,plan_id,evidence_id,details_id,pmo_intake=pmo_intake)
    contract={k:v[k] for k in ['format','case_sensitive','max_length']}
    namespace=Identifier.objects.filter(tenant=c.tenant,namespace=v['namespace']).first()
    if namespace and namespace.rules!=contract:raise ValidationError('Namespace normalization contract conflicts with existing identity history; use a reviewed namespace version')
    old=Identifier.objects.filter(tenant=c.tenant,namespace=v['namespace'],normalized=normalized).first()
    if old and old.case_id!=c.pk:raise ValidationError('Identifier already belongs to another case; resolve the identity conflict explicitly')
    data={'capture':current_capture(c).pk,'assignment':assignment.pk,'namespace':v['namespace'],'value':value,'normalized':normalized,'plan':plan.pk,'plan_sha256':plan.sha256,'policy':cfg.pk,'role':role,'authority':owner,'previous_registration':latest(c,'registration').pk if latest(c,'registration') else None}
    if pmo_intake:
        data['registration_standard'] = details.PMO_REGISTRATION
    if prior:
        data['previous_registration']=prior.data['previous_registration']
        binding=details.Binding.objects.filter(registration=prior).first()
        if (binding.details_id if binding else None)!=details_id:raise ValidationError('Registration retry must retain its original project details.')
    r=record(a,c,'registration',key,data,e)
    if selected and not prior:details.Binding.objects.create(registration=r,details=selected)
    if old is None:Identifier.objects.create(case=c,tenant=c.tenant,namespace=v['namespace'],value=value,normalized=normalized,rules=contract,record=r)
    return r

def current_registration(c):
    r=latest(c,'registration');assignment=current_assignment(c)
    if not r or r.data['assignment']!=assignment.pk:raise ValidationError('Current assignment and registration required')
    require(r.actor,c,'engagement.register');cfg,v,owner=authority(r.actor,c,REGISTER,r.data['role'],'registration')
    if cfg.pk!=r.data['policy'] or owner!=r.data['authority']:raise ValidationError('Registration authority changed; reaffirm source registration')
    from .engagement_details import bound_current
    bound_current(c,r,v)
    return r

@transaction.atomic
def export_registration(a,case_id,key):
    import json
    c=scope(a,case_id,'export');r=current_registration(c);validate(KEY,key)
    old=Record.objects.filter(case=c,operation_key=key).first()
    if old:
        if old.kind!='export' or old.data['registration']!=r.pk or old.actor_id!=a.pk:raise ValidationError('Export key binds another registration')
        return old.evidence
    e=add_evidence(a,c.pk,'engagement_registration',json.dumps({'format':'psl.project-registration/v1','case_id':str(c.pk),'registration':r.pk,**r.data},sort_keys=True),'psl:engagement-registration')
    record(a,c,'export',key,{'registration':r.pk},e);return e

@transaction.atomic
def link_delivery(a,case_id,dossier_id,key):
    from .delivery import capture_source
    from apps.documents.contracts import digest
    c=scope(a,case_id,'export');r=current_registration(c);validate(KEY,key)
    old=Record.objects.filter(case=c,operation_key=key).first()
    if old:
        if old.kind!='delivery_link' or old.actor_id!=a.pk or old.data['registration']!=r.pk or old.data['dossier']!=dossier_id:raise ValidationError('Delivery link key binds other registration evidence')
        return old
    e=export_registration(a,c.pk,'registration-'+digest(key));c.refresh_from_db()
    source=capture_source(a,c.pk,dossier_id,'registration',r.data['namespace']+':'+r.data['value'],e.pk,{},c.revision)
    return record(a,c,'delivery_link',key,{'registration':r.pk,'dossier':dossier_id,'source':source.pk},e)

def report(a,case_id):
    from apps.core.models import Case
    from .identity_resolution import report as identity_report
    c=Case.objects.get(pk=case_id)
    require(a,c,'case.read');require(a,c,'engagement.read')
    if c.kind!='project':raise ValidationError('Project engagement scope required')
    r=latest(c,'registration');assignment_status='missing';registration_status='missing'
    try:current_assignment(c);assignment_status='current'
    except (ValidationError,PermissionDenied,get_user_model().DoesNotExist):assignment_status='held_or_stale'
    try:current_registration(c);registration_status='current'
    except (ValidationError,PermissionDenied,get_user_model().DoesNotExist):registration_status='held_or_stale'
    return {'case_id':str(c.pk),'capture':latest(c,'capture').pk if latest(c,'capture') else None,'assignment_status':assignment_status,
        'assignment_policy':resolve(ASSIGN,c).status,'registration_policy':resolve(REGISTER,c).status,'registration_status':registration_status,
        'historical_registration':r.data if r else None,'identifier_history':list(Identifier.objects.filter(case=c).values('namespace','value')),
        'next_steps':['Preserve route provenance and investigate possible duplicate identities.','Record PM assignment with current source-role authority.','Register a source identifier during Planning; prior aliases remain immutable.'],
        'identity_resolution':identity_report(a,c.pk),'effect_tools':[]}
