"""P14 evidence discovery, declared calculation and independent examples; no invented model approvals."""
from copy import copy,deepcopy
from django.db import transaction
from django.core.exceptions import ValidationError,PermissionDenied
from django.contrib.auth import get_user_model
from apps.core.models import Case
from apps.core.read_observation import read_observation,observed_check,observed_value
from apps.core.services import lock_case,event,bump,add_evidence
from apps.identity.models import Grant
from apps.identity.services import require,subject_scope
from apps.documents.contracts import digest,validate
from apps.policy.services import active_component,reference_values,decision_authority
from apps.policy.costing_validators import COMPONENT
from adapters.costing import SuppliedCostingContractAdapter,graph,calculate,compare,read,ARRAY,VALUE,KEY
from .services import subject
from .costing_models import CostingRule,CostingOracle,CostingReview,CostingRun,CostingBinding,CostingAF13Binding

def readable(a,c,source=False):
    observed_check(('costing.readable',a.pk,c.pk,source,subject_scope()),lambda:_readable(a,c,source))

def _readable(a,c,source):
    if not get_user_model().objects.filter(pk=a.pk,is_active=True).exists():raise PermissionDenied('Current active principal required')
    require(a,c,'case.read');require(a,c,'costing.read')
    if source:require(a,c,'costing.source.read')

def locked(a,case_id,action,expected=None):
    c=lock_case(a,case_id,action,expected);list(Grant.objects.select_for_update().filter(case=c).order_by('pk'));readable(a,c)
    if c.kind!='project':raise ValidationError('Exact project costing scope required')
    return c

def rule_for(c,pk):
    return copy(observed_value(('costing.rule',c.pk,pk),lambda:_rule_for(c,pk)))

def _rule_for(c,pk):
    r=CostingRule.objects.select_related('case','actor').filter(case=c,pk=pk).first()
    if not r:raise ValidationError('Exact case costing rule required')
    return r

def oracle_for(r,pk):
    return copy(observed_value(('costing.oracle',r.pk,pk),lambda:_oracle_for(r,pk)))

def _oracle_for(r,pk):
    o=CostingOracle.objects.filter(rule=r,pk=pk).first()
    if not o:raise ValidationError('Oracle must identify this exact rule')
    return o

def put_in_use(case):
    """Ids of the rules this case ever put forward as its costing policy (each use registers its exact rule)."""
    from apps.policy.models import RegisteredReference
    from apps.policy.costing_validators import SCHEMAS
    return set(RegisteredReference.objects.filter(case=case,schema_ref=SCHEMAS[COMPONENT][0]).values_list('content__rule_id',flat=True))

def superseded(r):
    """A newer version supersedes a rule. 7 Dec 2026: on PSL's organisation rate card (drafts confirmed by role) the version in use
    stays current while newer drafts wait, until one of them is put in use; a draft that is not the newest and never was in use
    is superseded. The version in use may be a card saved before 7 Dec (named owners): what keeps it is the draft waiting
    behind it, not its own basis (live 7 Dec: an unconfirmed daily draft stopped every project's costing)."""
    newer=CostingRule.objects.filter(case=r.case,reference=r.reference,version__gt=r.version)
    if not newer.exists():return False
    if not by_role(r.payload) and not any(by_role(n.payload) for n in newer):return True
    used=put_in_use(r.case)
    return r.pk not in used or newer.filter(pk__in=used).exists()

def by_role(v):
    from .rate_card import BY_ROLE
    return v.get('contract_basis')==BY_ROLE and v['owner_id'] is None and v['oracle_owner_id'] is None

def finance_only(v):
    """A by-role rule approved by Finance alone (7 Dec 2026, design engineer; PSL to confirm); an earlier one names the PMO Lead too."""
    return by_role(v) and v['owner_role']==v['oracle_role']

def current_source(r,o=None,kept=False):
    observed_check(('costing.current-source',r.pk,r.sha256,getattr(o,'pk',None),getattr(o,'sha256',None),kept,subject_scope()),lambda:_current_source(r,o,kept))

def _current_source(r,o,kept):
    # kept: a priced project's own version after the organisation put a newer one in use (6 Dec 2026, costing_studio.kept)
    if (superseded(r) and not kept) or r.sha256!=digest(r.payload):raise ValidationError('Rule source superseded or hash changed')
    from .costing_proposals import validate_adoption
    validate_adoption(r)
    if o and (o.rule_id!=r.pk or o.sha256!=digest(o.payload) or CostingOracle.objects.filter(rule=r,reference=o.reference,version__gt=o.version).exists()):raise ValidationError('Independent oracle changed; revalidate expectations')

@transaction.atomic
def capture_rule(a,case_id,reference,evidence_id,expected=None,predecessor=None,action='costing.capture'):
    # 7 Dec 2026: Setup saves PSL's rate card as the PMO Lead or Finance under their review action (costing_setup.editor)
    c=locked(a,case_id,action,expected);readable(a,c,True);validate(KEY,reference);e=subject(c,evidence_id,'p14_rule');v=SuppliedCostingContractAdapter().read_rule(e);graph(v)
    if not c.synthetic and v['source_class']=='synthetic_fixture':raise ValidationError('Synthetic calculator cannot enter operational scope')
    if v['owner_id'] is not None and v['owner_id']==v['oracle_owner_id']:raise ValidationError('Independent oracle owner must differ from rule owner')
    for param in v['parameters']:subject(c,param['evidence_id'],'p14_parameter')
    old=CostingRule.objects.filter(case=c,reference=reference).order_by('-version').first()
    if old and old.sha256==digest(v):return old
    if old:
        from apps.policy.models import Configuration
        from apps.policy.costing_proposal_validators import COMPONENT as PROPOSAL_REVIEW
        if Configuration.objects.filter(case=c,component=PROPOSAL_REVIEW,states__state='active').exists():
            raise ValidationError('Submit this calculator change through its independent proposal review.')
    if (old.pk if old else None)!=predecessor:raise ValidationError('Explicit current rule predecessor required')
    r=CostingRule.objects.create(case=c,reference=reference,version=old.version+1 if old else 1,payload=v,sha256=digest(v),evidence=e,actor=a);event(a,c,'costing.rule_captured',rule=r.pk,native_workbook_verified=False);bump(c);return r

@transaction.atomic
def capture_oracle(a,case_id,rule_id,reference,evidence_id,expected=None,predecessor=None):
    c=locked(a,case_id,'costing.oracle.capture',expected);readable(a,c,True);r=rule_for(c,rule_id);current_source(r);validate(KEY,reference);e=subject(c,evidence_id,'p14_oracle');v=oracle_evidence(c,r.payload,r.sha256,e)
    old=CostingOracle.objects.filter(rule=r,reference=reference).order_by('-version').first()
    if old and old.sha256==digest(v):return old
    if (old.pk if old else None)!=predecessor:raise ValidationError('Explicit current oracle predecessor required')
    o=CostingOracle.objects.create(rule=r,reference=reference,version=old.version+1 if old else 1,payload=v,sha256=digest(v),evidence=e,actor=a);event(a,c,'costing.oracle_captured',oracle=o.pk);bump(c);return o

def oracle_evidence(case, rule, rule_hash, proof):
    value = SuppliedCostingContractAdapter().read_oracle(proof)
    if any(value[key] != rule[key] for key in ('calculator_ref', 'calculator_version')) or value['rule_sha256'] != rule_hash:
        raise ValidationError('Oracle must pin exact calculator/rule version')
    if not case.synthetic and value['source_class'] == 'synthetic_fixture':
        raise ValidationError('Synthetic examples cannot enter operational scope')
    examples = value['scenarios']
    if len({row['key'] for row in examples}) != len(examples) or {row['scenario'] for row in examples} != {'normal', 'exception'}:
        raise ValidationError('Distinct independent normal and exception examples required')
    for row in examples:
        calculate(rule, row['inputs'])
    return value


def oracle_owner_authority(actor, case, rule, preparer_id, confirmer_id=None):
    readable(actor, case, True)
    require(actor, case, 'costing.oracle.review')
    if by_role(rule):
        # 7 Dec 2026 (design engineer): Finance alone approves a rule. An earlier one needs two different people: whoever
        # changed it may confirm as their own role, since the other role's confirmer reviews the change.
        if not finance_only(rule) and actor.pk == confirmer_id:
            raise PermissionDenied('The two confirmations come from two different people: you confirmed this rule as PMO Lead.')
        return decision_authority(actor, case, rule['oracle_role'])
    if rule['oracle_owner_id'] is None or rule['oracle_role'] is None:
        raise ValidationError('Configure the relevant actual costing evidence owner and role before confirmation')
    if actor.pk != rule['oracle_owner_id']:
        raise PermissionDenied('Exact configured costing evidence owner required; case approval grants do not appoint model owners')
    if actor.pk in [preparer_id, rule['owner_id']]:
        raise PermissionDenied('Oracle reviewer must be independent of rule preparer and owner')
    return decision_authority(actor, case, rule['oracle_role'])


def rule_confirmer(r):
    row=CostingReview.objects.filter(rule=r,oracle=None).order_by('-pk').first()
    return row.actor_id if row and row.verdict=='confirm' else None

def authority(a,r,o=None):
    if o:
        return oracle_owner_authority(a,r.case,r.payload,r.actor_id,rule_confirmer(r) if by_role(r.payload) else None)
    v=r.payload
    if finance_only(v):readable(a,r.case,True);require(a,r.case,'costing.oracle.review');return decision_authority(a,r.case,v['owner_role'])
    readable(a,r.case,True);require(a,r.case,'costing.rule.review')
    if by_role(v):return decision_authority(a,r.case,v['owner_role'])  # 7 Dec 2026: whoever is the PMO Lead confirms
    if v['owner_id'] is None or v['owner_role'] is None:raise ValidationError('Configure the relevant actual costing evidence owner and role before confirmation')
    if a.pk!=v['owner_id']:raise PermissionDenied('Exact configured costing evidence owner required; case approval grants do not appoint model owners')
    return decision_authority(a,r.case,v['owner_role'])

def oracle_results(r,o,require_match=False):
    rows=[];known=held=False
    for x in o.payload['scenarios']:
        actual=calculate(r.payload,x['inputs']);match=compare(actual,x['expected']);known|=actual['status']=='known';held|=actual['status']=='held';rows.append({'key':x['key'],'matches':match,'actual':actual,'expected_sha256':digest(x['expected'])})
    if require_match and (not all(x['matches'] for x in rows) or not known or not held):raise ValidationError('Independent examples must match and cover known and held/unknown outcomes')
    return rows

@transaction.atomic
def review(a,case_id,rule_id,oracle_id,verdict,operation_key,evidence_id,expected=None):
    peek=CostingRule.objects.filter(case_id=case_id,pk=rule_id).first()
    c=locked(a,case_id,'costing.oracle.review' if oracle_id or (peek and finance_only(peek.payload)) else 'costing.rule.review',expected);r=rule_for(c,rule_id);o=oracle_for(r,oracle_id) if oracle_id else None;auth=authority(a,r,o);validate(KEY,operation_key)
    if verdict not in ['confirm','dispute','withdraw']:raise ValidationError('Typed source confirmation disposition required')
    e=subject(c,evidence_id,'p14_review');pins={'rule':r.sha256,'oracle':o.sha256 if o else None};old=CostingReview.objects.filter(rule=r,operation_key=operation_key).first()
    if old:
        if (old.actor_id,old.oracle_id,old.verdict,old.evidence_id)!=(a.pk,oracle_id,verdict,e.pk):raise ValidationError('Review key conflicts with historical intent')
        return old
    if verdict=='confirm':
        current_source(r,o)
        from .rate_card import require_contingency
        require_contingency(r.payload)  # 5 Dec 2026: a rate card without contingency is never confirmed
        if o:confirmed(r);oracle_results(r,o,True)
    row=CostingReview.objects.create(rule=r,oracle=o,verdict=verdict,operation_key=operation_key,authority=auth,snapshot=pins,evidence=e,actor=a);event(a,c,'costing.evidence_reviewed',review=row.pk,case_cost_approved=False);bump(c);return row

def confirmed(r,o=None,kept=False):
    current_source(r,o,kept);row=CostingReview.objects.filter(rule=r,oracle=o).select_related('actor').order_by('-pk').first()
    if not row or row.verdict!='confirm':raise ValidationError('Current rule/independent oracle confirmation required')
    if row.authority!=authority(row.actor,r,o) or row.snapshot!={'rule':r.sha256,'oracle':o.sha256 if o else None}:raise ValidationError('Evidence owner authority/source changed')
    return row

def configured(c,actor=None):
    p,r,o,v=observed_value(('costing.configured',c.pk,getattr(actor,'pk',None),subject_scope()),lambda:_configured(c,actor))
    return copy(p),copy(r),copy(o),deepcopy(v)

def _configured(c,actor):
    p=active_component(COMPONENT,c);v=reference_values(p)[0]
    source_case=c
    if 'studio_source_id' in v:
        from .costing_studio import source_case as studio_case
        source_case=studio_case(actor,c,v)
    r=rule_for(source_case,v['rule_id'])
    o=oracle_for(r,v['oracle_id']) if 'oracle_id' in v else None
    return p,r,o,v


def rule_for_use(actor,case,rule_id):
    readable(actor,case,True)
    local=CostingRule.objects.select_related('case','actor').filter(case=case,pk=rule_id).first()
    if local:return local
    _,rule,_,_=configured(case,actor)
    if rule.pk!=rule_id:raise ValidationError('Select the exact calculator configured for this project.')
    return rule

@transaction.atomic
def run(a,case_id,plan_id,engineering_id,security_id,inputs_id,operation_key,expected=None,*,finance_approval=None):
    c=locked(a,case_id,'costing.calculate',expected);readable(a,c,True);validate(KEY,operation_key);p,r,o,v=configured(c,a)
    sources={k:subject(c,pk,kind) for k,pk,kind in [('plan',plan_id,'plan'),('engineering',engineering_id,'engineering_estimate'),('security',security_id,'security_estimate')]};e=subject(c,inputs_id,'p14_inputs');inputs=read(e.body,ARRAY(VALUE,1));pins={'policy':p.pk,'contract':v,'sources':{k:[ev.pk,ev.sha256] for k,ev in sources.items()},'inputs_sha256':e.sha256}
    outputs = None
    if finance_approval is not None:
        from apps.core.models import Audit
        from apps.identity.factory_access import department_cases

        approval = Audit.objects.filter(case=c, actor=a, action='factory.finance_bid_adjustment_approved',
                                        pk=finance_approval, data__input_evidence=e.pk).first()
        if not approval or not department_cases(a, 'finance-lead', heads_only=True).filter(pk=c.pk).exists():
            raise PermissionDenied('Current Finance Lead approval for these exact bid inputs is required.')
        outputs = approval.data['outputs']
        pins.update(finance_approval=approval.pk, approved_outputs=outputs)
    from .project_rates import applied
    payload,rates=applied(c,r)
    if rates:pins['project_rates']=rates  # 4 Dec 2026: this project's approved rates in place of the card's for those roles
    old=CostingRun.objects.filter(case=c,operation_key=operation_key).first()
    if old:
        if old.snapshot!=pins or old.actor_id!=a.pk or old.evidence_id!=e.pk:raise ValidationError('Calculation key conflicts; never overwrite a prior calculation')
        return old
    result=calculate(payload,inputs,approved_outputs=outputs)
    result['oracle_results']=oracle_results(r,o,True) if o else []
    row=CostingRun.objects.create(case=c,rule=r,operation_key=operation_key,snapshot=pins,inputs=inputs,result=result,evidence=e,actor=a);event(a,c,'costing.calculated',run=row.pk,status=result['status']);bump(c);return row

def current_run(row,require_known=True):
    r,o=observed_value(('costing.current-run',row.pk,require_known,subject_scope()),lambda:_current_run(row,require_known))
    return copy(r),copy(o)

def _current_run(row,require_known):
    readable(row.actor,row.case,True);require(row.actor,row.case,'costing.calculate');p,r,o,v=configured(row.case,row.actor)
    if row.rule_id!=r.pk or row.snapshot['policy']!=p.pk or row.snapshot['contract']!=v:raise ValidationError('Costing policy/rule/oracle changed; calculate a new exact version')
    from .project_rates import applied
    if row.snapshot.get('project_rates',[])!=applied(row.case,r)[1]:raise ValidationError('A project rate changed; calculate the costing again.')
    if require_known and row.result['status']!='known':raise ValidationError('Unknown costing cannot become commercial costing evidence')
    return r,o

@transaction.atomic
def bind(a,case_id,run_id,expected=None):
    c=locked(a,case_id,'costing.bind',expected);readable(a,c,True);row=CostingRun.objects.select_related('case','actor').filter(case=c,pk=run_id).first()
    if not row:raise ValidationError('Exact case calculation required')
    current_run(row);old=CostingBinding.objects.filter(run=row).first()
    if old:return old
    # Deliberately no amounts/raw source in generic commercial evidence.
    e=add_evidence(a,c.pk,'costing','P14 declared calculation #'+str(row.pk)+'; exact source/independent oracle lineage '+digest(row.snapshot)+'; existing case-cost approvals still required','local:p14-calculation')
    b=CostingBinding.objects.create(run=row,costing=e,snapshot={'run':digest(row.snapshot),'plan':row.snapshot['sources']['plan'][0]},actor=a);event(a,c,'costing.bound',binding=b.pk);bump(c);return b

def verify_costing(cost,plan_id):
    observed_check(('costing.verify',cost.pk,plan_id,subject_scope()),lambda:_verify_costing(cost,plan_id))

def _verify_costing(cost,plan_id):
    b=CostingBinding.objects.select_related('run__case','run__actor','actor').filter(costing=cost).first()
    if not b:return # Legacy supplied costing remains independent; no global invented gate.
    readable(b.actor,cost.case,True);require(b.actor,cost.case,'costing.bind');current_run(b.run)
    if b.snapshot!={'run':digest(b.run.snapshot),'plan':plan_id}:raise ValidationError('Generated costing belongs to another exact plan')

def af13_examples(p,o):
    if o is None:
        raise ValidationError('Independent examples are required for an AF13 acceptance package.')
    from apps.documents.validation_models import ValidationExample
    examples=list(ValidationExample.objects.filter(case=p.case,pk__in=p.payload['example_ids']))
    for scenario in o.payload['scenarios']:
        expected_output={'oracle_sha256':o.sha256,'scenario_sha256':digest(scenario)}
        if not any(ex.scenario==scenario['scenario'] and ex.expected==expected_output and ex.process_ids==['P14'] for ex in examples):raise ValidationError('AF13 examples must pin every independently reviewed oracle scenario/input/output')

@transaction.atomic
def bind_af13(a,case_id,run_id,package_id,expected=None):
    from apps.documents import validation as af
    c=locked(a,case_id,'costing.af13.bind',expected);readable(a,c,True);row=CostingRun.objects.select_related('case','actor').filter(case=c,pk=run_id).first()
    if not row:raise ValidationError('Exact case calculation required')
    r,o=current_run(row);p=af.package_for(c,package_id);af.package_current(p)
    if (hasattr(p,'private_readiness_packet') or hasattr(p,'private_protection_packet')):raise ValidationError('Private readiness evidence needs its scoped native adapter')
    if p.payload['process_ids']!=['P14'] or COMPONENT not in p.payload['policy_components']:raise ValidationError('Exact P14 package and selected costing policy required; no wider readiness claim')
    af13_examples(p,o)
    # Existing AF13 human reviews remain independent; do not create acceptance here.
    approved={kind:af.approved_review(p,kind) for kind in ['meaning','expectations']}
    for rr in approved.values():readable(rr.actor,c,True)
    reviews={kind:rr.pk for kind,rr in approved.items()}
    pins={'run':digest(row.snapshot),'package':p.sha256,'reviews':reviews,'oracle_results_sha256':digest(row.result['oracle_results'])}
    old=CostingAF13Binding.objects.filter(run=row,package=p).first()
    if old:
        if old.snapshot!=pins:raise ValidationError('AF13 reviews changed; prepare a new exact package')
        return old
    b=CostingAF13Binding.objects.create(run=row,package=p,snapshot=pins,actor=a);event(a,c,'costing.af13_bound',binding=b.pk,acceptance_granted=False);bump(c);return b

def package_readiness(p,a=None):
    b=CostingAF13Binding.objects.filter(package=p).select_related('run__case','run__actor','actor').order_by('-pk').first()
    if not b:return {'status':'not_bound','native_workbook_verified':False}
    try:
        if a:readable(a,p.case)
        readable(b.actor,p.case,True);require(b.actor,p.case,'costing.af13.bind');r,o=current_run(b.run);af13_examples(p,o)
        from apps.documents.validation import approved_review,package_current
        package_current(p)
        reviews={k:approved_review(p,k) for k in ['meaning','expectations']}
        for rr in reviews.values():readable(rr.actor,p.case,True)
        if b.snapshot['reviews']!={k:rr.pk for k,rr in reviews.items()}:raise ValidationError('AF13 reviews changed')
        return {'status':'local_rule_oracle_verified','binding':b.pk,'run':b.run_id,'native_workbook_verified':False,'acceptance_granted':False}
    except (ValidationError,PermissionDenied):return {'status':'reassessment_required','binding':b.pk,'native_workbook_verified':False}

@read_observation
def report(a,case_id,run_id):
    c=Case.objects.get(pk=case_id);readable(a,c)
    if c.kind!='project':raise ValidationError('Exact project costing scope required')
    row=CostingRun.objects.select_related('case','actor').filter(case=c,pk=run_id).first()
    if not row:raise ValidationError('Exact case calculation required')
    holds=[]
    try:current_run(row)
    except (ValidationError,PermissionDenied) as exc:holds.append(str(exc))
    value={'run':row.pk,'recorded_status':row.result['status'],'current_usable':not holds,'holds':holds,'native_workbook_verified':False,'cost_approved':False,'invoice_created':False}
    from apps.identity.services import can
    if can(a,c,'costing.source.read'):value.update(result=row.result,snapshot=row.snapshot,inputs=row.inputs)
    return value
