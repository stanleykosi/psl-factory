"""Current F01 evidence -> reviewed private extraction -> Finance-owned unsent draft."""
import json
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import transaction
from django.utils import timezone
from apps.core.models import Case
from apps.core.services import add_evidence,event,bump
from apps.identity.services import require
from apps.identity.factory_access import finance_lead_self_review
from apps.documents.contracts import digest,validate
from apps.policy.services import decision_authority
from apps.policy.ledger_validators import PROJECTION as COMPONENT
from adapters.forecast import KEY
from adapters.ledger_projection import LedgerProjectionAdapter
from apps.agents import boundary as gateway
from . import ledger,ledger_resolution as resolutions
from .ledger_agent_models import LedgerProjection,LedgerAgentDraft as Draft,LedgerAgentDraftReview as Review
KIND='agent_private_ledger'

def source_access(a,c):
 gateway.readable(a,c,True);ledger.readable(a,c)
 for action in ['ledger.private.read','ledger.agent.read']:require(a,c,action)

def participant_access(a,case_ids):
 for c in Case.objects.filter(pk__in=case_ids):
  ledger.readable(a,c);require(a,c,'ledger.private.read')

def rules(c):return ledger.config(c,COMPONENT)

def locked(a,case_id,action,expected=None):
 c=ledger.locked(a,case_id,action,expected);source_access(a,c);return c

def authority(a,c,stem,preparers=(),value=None):
 source_access(a,c);p,v=rules(c) if value is None else (None,value)
 require(a,c,{'projector':'ledger.agent.project','owner':'ledger.agent.draft','reviewer':'ledger.agent.review'}[stem])
 if a.pk!=v[stem+'_id']:raise PermissionDenied('Exact configured Finance principal required')
 if stem=='projector':
  require(a,c,'agent.data.project');require(a,c,'evidence.add')
 # 19 Dec 2026: the current Finance Lead may review a draft she projected, owns or wrote; the decision records it.
 own=finance_lead_self_review(a,c,set(preparers)|{v['projector_id'],v['owner_id']},stem=='reviewer','Independent Finance reviewer required')
 return {'policy':p.pk if p else None,'native_authority':decision_authority(a,c,'Finance'),**own}

def binding(p):
 r=LedgerProjection.objects.select_related('lineage__case','actor').filter(projection=p,case=p.case).first()
 if not r:raise ValidationError('Native Finance projection binding required; a private label is insufficient')
 return r

def projection_access(a,p):
 r=binding(p);source_access(a,p.case);participant_access(a,r.snapshot['participant_cases']);return r

def source_snapshot(c,lineage,a):
 source_access(a,c);p,v=rules(c)
 if lineage.case_id!=c.pk or lineage.identity!=ledger.identity(c,lineage.payload) or lineage.pk not in v['lineage_ids']:raise ValidationError('Exact configured case lineage inventory required')
 report=ledger.report(a,c.pk,lineage.pk);x=lineage.checks.latest('pk')
 retired,resolution=resolutions.exclusions(lineage);case_ids={str(c.pk)}
 if resolution:
  packet=resolutions.Resolution.objects.get(pk=resolution['resolution'])
  case_ids|={str(pk) for pk in packet.members.values_list('lineage__case_id',flat=True)}
 participant_access(a,case_ids)
 return {'tenant':c.tenant,'case':str(c.pk),'policy':p.pk,'lineage':lineage.pk,'source_sha256':lineage.evidence.sha256,'report':digest(report),'verification_snapshot':x.snapshot,'participant_cases':sorted(case_ids),'fields':v['fields'],'purpose':v['purpose'],'projector':authority(a,c,'projector'),'owner':authority(get_user_model().objects.get(pk=v['owner_id']),c,'owner')},report

def current(p):
 r=binding(p);projection_access(r.actor,p);pins,report=source_snapshot(p.case,r.lineage,r.actor)
 if r.snapshot!=pins:raise ValidationError('Finance source/read/review/resolution/policy/owner changed; fresh projection required')
 value=LedgerProjectionAdapter().project(report,pins['fields']);quotes=list(dict.fromkeys(value['fields'].values()))
 if p.process_id!='F01' or p.purpose!=pins['purpose'] or p.payload!={'quotes':quotes,'source_sha256':p.evidence.sha256,'source_version':p.evidence.version} or p.evidence.body!=json.dumps(value,ensure_ascii=False,sort_keys=True) or p.sha256!=digest(p.payload):raise ValidationError('Exact native Finance projection provenance required')
 return r

def egress_review(a,p,preparers=()):
 projection_access(a,p);return authority(a,p.case,'reviewer',set(preparers)|{p.actor_id})

@transaction.atomic
def project(a,case_id,lineage_id,key,expected=None):
 c=locked(a,case_id,'ledger.agent.project',expected);validate(KEY,key)
 w=ledger.exact(c,lineage_id);pins,report=source_snapshot(c,w,a);old=LedgerProjection.objects.filter(case=c,intent_key=key).first()
 if old:
  if old.lineage_id!=w.pk or old.actor_id!=a.pk or old.snapshot!=pins:raise ValidationError('Projection intent changed; explicit new key required')
  return old
 value=LedgerProjectionAdapter().project(report,pins['fields']);quotes=list(dict.fromkeys(value['fields'].values()))
 if len('\n'.join(quotes))>12000:raise ValidationError('Projection budget exceeded')
 e=add_evidence(a,c.pk,KIND,json.dumps(value,ensure_ascii=False,sort_keys=True),'internal:ledger-current-evidence-projection')
 payload={'quotes':quotes,'source_sha256':e.sha256,'source_version':e.version}
 p=gateway.Projection.objects.create(case=c,evidence=e,process_id='F01',purpose=pins['purpose'],version=1,payload=payload,sha256=digest(payload),actor=a)
 r=LedgerProjection.objects.create(case=c,intent_key=key,projection=p,lineage=w,policy_id=pins['policy'],snapshot=pins,actor=a);event(a,c,'agent.data.ledger_projected',binding=r.pk);bump(c);return r

def result_context(a,c,receipt):
 source_access(a,c);r=gateway.Receipt.objects.select_related('job__projection__case','job__projection__evidence').filter(job__projection__case=c,pk=receipt).first()
 if not r or r.job.projection.evidence.kind!=KIND:raise ValidationError('Exact native Finance extraction receipt required')
 source=current(r.job.projection);report=gateway.inspect(a,c.pk,r.pk)
 if not report['currently_accepted']:raise ValidationError('Current human-reviewed extraction required before reuse')
 rr=gateway.Review.objects.get(pk=report['review']);p,v=rules(c)
 return source,rr,{'source':source.pk,'result_review':rr.pk,'policy':p.pk,'owner':authority(a,c,'owner')}

@transaction.atomic
def reuse(a,case_id,receipt,key,expected=None):
 c=locked(a,case_id,'ledger.agent.draft',expected);validate(KEY,key);source,rr,pins=result_context(a,c,receipt)
 text='\n'.join(f['quote'] for f in rr.result['facts']);_,v=rules(c)
 if not text or len(text)>v['max_draft_chars']:raise ValidationError('Reviewed quotes must form a nonempty bounded draft')
 old=Draft.objects.filter(case=c,reference=key).order_by('-version').first()
 if old:
  if old.snapshot!=pins or old.result_review_id!=rr.pk:raise ValidationError('Draft intent changed; use a new reference')
  return old
 row=Draft.objects.create(case=c,reference=key,version=1,source=source,result_review=rr,owner=a,actor=a,body=text,sha256=digest({'text':text}),snapshot=pins);event(a,c,'agent.data.ledger_drafted',draft=row.pk);bump(c);return row
def draft_for(c,pk):
 r=Draft.objects.select_related('source__projection','result_review__receipt').filter(case=c,pk=pk).first()
 if not r:raise ValidationError('Exact private Finance draft required')
 return r
def current_draft(a,r):
 if Draft.objects.filter(case=r.case,reference=r.reference,version__gt=r.version).exists():raise ValidationError('Draft superseded')
 source_access(a,r.case);_,_,pins=result_context(r.owner,r.case,r.result_review.receipt_id)
 if pins!=r.snapshot:raise ValidationError('Reviewed source/result/owner context changed')
 return pins
@transaction.atomic
def revise(a,case_id,pk,body,expected=None):
 c=locked(a,case_id,'ledger.agent.draft',expected);r=draft_for(c,pk);current_draft(a,r);_,v=rules(c)
 if a.pk!=r.owner_id:raise PermissionDenied('Current named human owner required')
 if not isinstance(body,str) or not body.strip() or len(body)>v['max_draft_chars']:raise ValidationError('Bounded human revision required')
 row=Draft.objects.create(case=c,reference=r.reference,version=r.version+1,parent=r,source=r.source,result_review=r.result_review,owner=a,actor=a,body=body,sha256=digest({'text':body}),snapshot=r.snapshot);event(a,c,'agent.data.ledger_draft_revised',draft=row.pk);bump(c);return row
@transaction.atomic
def review(a,case_id,pk,verdict,expected=None):
 c=locked(a,case_id,'ledger.agent.review',expected);r=draft_for(c,pk);projection_access(a,r.source.projection);auth=authority(a,c,'reviewer',[r.actor_id,r.owner_id,r.source.actor_id]);_,v=rules(c)
 if verdict not in ['approve','return','withdraw']:raise ValidationError('Typed draft review required')
 if v['independent_review'] and a.pk in [r.actor_id,r.owner_id,r.source.actor_id] and not auth.get('self_review'):raise PermissionDenied('Independent draft reviewer required')
 if verdict=='approve':current_draft(r.owner,r)
 row=Review.objects.create(draft=r,actor=a,verdict=verdict,authority=auth);event(a,c,'agent.data.ledger_draft_reviewed',review=row.pk);bump(c);return row
@transaction.atomic
def report(a,case_id,pk):
 c=locked(a,case_id,'ledger.agent.read');r=draft_for(c,pk);rr=Review.objects.select_related('actor').filter(draft=r).order_by('-pk').first();accepted=False
 projection_access(a,r.source.projection)
 if rr and rr.verdict=='approve':
  try:
   current_draft(r.owner,r);projection_access(rr.actor,r.source.projection);_,v=rules(c);accepted=rr.authority==authority(rr.actor,c,'reviewer',[r.actor_id,r.owner_id,r.source.actor_id]) and (timezone.now()-rr.created_at).total_seconds()<=v['review_ttl_seconds']
  except (ValidationError,PermissionDenied):pass
 history=[{'id':x.pk,'verdict':x.verdict,'actor':x.actor_id,'recorded_at':x.created_at.isoformat()} for x in Review.objects.filter(draft=r).order_by('-pk')[:20]]
 return {'draft':r.pk,'version':r.version,'body':r.body,'owner':r.owner_id,'sha256':r.sha256,'lineage':r.snapshot,'review':rr.pk if rr else None,'review_history':history,'currently_approved':accepted,'human_revision':r.parent_id is not None,'parent':r.parent_id,'provider_binding_classification':r.result_review.receipt.job.intent['binding']['classification'],'real_model_evaluated':False,'sent':False,'ledger_posted':False,'financial_effect':False}

@transaction.atomic
def approved_evidence(a,case_id,pk):
 c=locked(a,case_id,'ledger.agent.reuse');authority(a,c,'owner');value=report(a,c.pk,pk)
 if not value['currently_approved']:raise ValidationError('Current independently approved Finance evidence required')
 return {'schema':'psl.reviewed-finance-evidence/v1','classification':'reviewed_finance_draft_not_accounting_authority','draft':value['draft'],'version':value['version'],'body':value['body'],'sha256':value['sha256'],'source':value['lineage'],'review':value['review'],'provider_binding_classification':value['provider_binding_classification'],'native_authenticity_verified':False,'posted':False,'published':False,'owner_acceptance_granted':False}
