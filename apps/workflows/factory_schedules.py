"""Selected F12/F13 native preparation. Finance owns treatment, inclusion and reviews."""
import hashlib,json,re
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from apps.core.models import Audit
from apps.core.evidence_access import restricted
from apps.core.services import lock_case,add_evidence,event
from apps.core.read_observation import observed_value
from apps.identity.models import Grant
from apps.identity.services import require,subject_scope
from apps.documents.contracts import digest,validate
from apps.finance import schedules as native,analysis,finding_words as hold_words
from apps.finance.models import FinanceRun,ScheduleWork,ScheduleAdjustment
from apps.pmo.services import subject
from . import reference_rule
from adapters.schedules import SuppliedScheduleAdapter
from .models import FactoryWork as Work,FactoryActivity as Activity,FactoryAttempt as Attempt
from .factory_delivery import investigation_key

DEFINITION='finance-schedules/v1'
KIND='agent_private_schedules_intake'
PROTOCOL='factory-schedules-intake/v1'
INCOME_RELATIONSHIPS = tuple(native.ROW['properties']['relationship']['enum'])
ID={'anyOf':[{'type':'integer','minimum':1},{'type':'null'}]}
SCHEMA={'type':'object','properties':{'protocol':{'const':PROTOCOL},'kind':{'enum':['income','inventory']},'parent_id':ID,'evidence_id':{'type':'integer','minimum':1},'payload':{'anyOf':[native.DETAIL,{'type':'null'}]}},'required':['protocol','kind','parent_id','evidence_id','payload'],'additionalProperties':False}

HOLD_WORDS = {
    'duplicate_unresolved': 'Row {k} may repeat something already in the accounts. Keep it as a separate item, or merge it into the accounts.',
    'source_overlap_requires_resolution': 'Row {k} uses accounts the parent already holds. Say whether it is already in the accounts or is separate.',
    'unknown_manual_amount': 'Row {k} has no amount yet. It is not counted as zero.',
    'relationship_not_configured': 'Row {k} uses a treatment that is not set up in Setup. PSL to confirm.',
    'repeated_manual_source': 'Row {k} uses an account that another manual row already uses.',
    'adjustment_lines_do_not_reconcile': 'The account lines of row {k} do not add up to its amount.',
    'reclassification_not_zero': 'The reclassification rows do not net to zero.',
    'parent_not_certifiable': 'The accounting note this rests on has not been reviewed in its current form.',
    'parent_line_missing': 'The accounting note has no line for this report line.',
    'income_rule_unconfigured': 'The income schedule rule is not set up yet. PSL to confirm.',
    'inventory_rule_unconfigured': 'The schedule inventory rule is not set up yet. PSL to confirm.',
    'month_amount_unknown': 'QuickBooks has no profit and loss figure for the month on an account in this line, so the month\'s income is not known.',
    'native_workbook_missing': 'The workbook is not attached.',
    'workbook_coverage_partial': 'The workbook does not claim to cover every schedule.',
}

def finding_words(result):
    """The findings of a held schedule in plain words, without codes, with the figures that explain a difference."""
    unit=' '+result['target_unit'].replace('_',' ') if result.get('target_unit') else ''
    words=[]
    for code in result['findings']:
        key,_,k=code.partition(':')
        if key=='child_parent_difference' and result.get('parent_basis'):
            child,parent=result.get('child_total'),result.get('converted_parent')
            # Sales are credit entries; said as money earned.
            money=lambda v:('-' if Decimal(v)>0 else '')+'₦'+format(abs(Decimal(v)),',.2f')
            words.append('The breakdown rows add up to '+money(child)+' but '+result['parent_label'][0].lower()+result['parent_label'][1:]+' is '+money(parent)+', a difference of ₦'+format(abs(Decimal(child)-Decimal(parent)),',.2f')+', more than is allowed. Correct the breakdown amounts or the treatment of a row so they add up.' if None not in (child,parent) else 'The breakdown rows cannot be compared because the income for the month is not known.')
        elif key=='child_parent_difference':
            child,parent,gap=result.get('child_total'),result.get('converted_parent'),result.get('child_residual')
            known=None not in (child,parent,gap)
            words.append('The breakdown rows add up to '+child+unit+' but the parent is '+parent+unit+', a difference of '+gap+unit+', more than is allowed. Correct the breakdown amounts or the treatment of a row so they add up to the parent.' if known else 'The breakdown rows cannot be added up to the parent because an amount is not known.')
        elif key in HOLD_WORDS:words.append(HOLD_WORDS[key].format(k=k))
        else:words.append(key.replace('_',' ').capitalize()+'.')
    return list(dict.fromkeys(words))

def held_for(count):return f'Held for {count} reason{"" if count==1 else "s"}, listed below.'

def held_count(work):
    """How many reasons the work was last held for, from `held_for`; 0 when it waits for anything else."""
    found=re.match(r'Held for (\d+) reasons?, listed below\.$',work.finding or '')
    return int(found[1]) if found and work.status=='waiting' else 0

CHANGED = 'The books, a finance rule or a review changed after this was drawn. Open it to see what to do next.'

def finding(exc):
    """Why the work is held, for the line's banner: one message as it is; several are listed on the station, so the banner only counts them (never full sentences joined by a semicolon)."""
    if not isinstance(exc,ValidationError):return str(exc)
    if len(exc.messages)!=1:return held_for(len(exc.messages))
    return CHANGED if exc.messages[0]==analysis.CHANGED else exc.messages[0]

def inputs(actor,case,kind,parent_id,evidence_id,payload,check=True):
    native.readable(actor,case)
    data={'protocol':PROTOCOL,'kind':kind,'parent_id':parent_id,'evidence_id':evidence_id,'payload':payload};validate(SCHEMA,data)
    if type(evidence_id) is not int or parent_id is not None and type(parent_id) is not int:raise ValidationError('Exact integer native references required')
    evidence_kind='income_detail' if kind=='income' else 'schedule_inventory'
    e=subject(case,evidence_id,evidence_kind)
    parent=FinanceRun.objects.filter(case=case,pk=parent_id,kind='mapping').first() if parent_id else None
    if kind=='income' and not parent:raise ValidationError('Select this case exact mapping note')
    if kind=='inventory' and (parent_id is not None or payload is not None):raise ValidationError('Inventory comes only from exact supplied evidence')
    body=payload if kind=='income' and payload is not None else SuppliedScheduleAdapter().read(e,evidence_kind)
    validate(native.DETAIL if kind=='income' else native.INVENTORY_BODY,body)
    if len(json.dumps(data))>120000:raise ValidationError('Bounded supplied schedule input required')
    if check and parent:analysis.ensure_current(parent)
    return data,e,parent,body

def source(work,actor=None,current=True):
    actor=actor or work.actor
    # One page read asks for this several times. `current` stays its own question: only it re-checks the mapping and the preparer.
    data,e,parent,body=observed_value(('schedule-source',work.pk,work.source_head_id,actor.pk,current,subject_scope()),lambda:_source(work,actor,current))
    return deepcopy(data),e,parent,deepcopy(body)

def _source(work,actor,current):
    native.readable(actor,work.case);e=work.source_head
    if not e or e.case_id!=work.case_id or e.kind!=KIND or e.sha256!=hashlib.sha256(e.body.encode()).hexdigest():raise ValidationError('Exact schedule intake required')
    try:data=json.loads(e.body)
    except (ValueError,TypeError):raise ValidationError('Typed schedule intake required') from None
    validate(SCHEMA,data)
    audit=Audit.objects.filter(case=work.case,actor_id=e.created_by_id,action__in=['factory.schedules_intake','factory.schedules_source'],data={'evidence_id':e.pk,'sha256':e.sha256}).first()
    if not audit or data['kind']!=work.request['kind']:raise ValidationError('Exact schedule source provenance required')
    selected=inputs(actor,work.case,data['kind'],data['parent_id'],data['evidence_id'],data['payload'],current)
    if current:
        native.readable(e.created_by,work.case)
        for action in ['evidence.add','factory.start' if audit.action=='factory.schedules_intake' else 'factory.manage']:require(e.created_by,work.case,action)
    return selected

def capture(actor,case,data,action):
    e=add_evidence(actor,case.pk,KIND,json.dumps(data,sort_keys=True),'psl:'+PROTOCOL)
    event(actor,case,action,evidence_id=e.pk,sha256=e.sha256);return e

@transaction.atomic
def start(actor,case_id,key,kind,parent_id,evidence_id,payload,reference,expected=None):
    from .factory import access
    c=lock_case(actor,case_id,'factory.start',expected);access(actor,c,'factory.start',DEFINITION);require(actor,c,'evidence.add')
    if not isinstance(key,str) or not key.isascii() or not 1<=len(key)<=100:raise ValidationError('Bounded work identity required')
    if not reference_rule.valid(reference):raise ValidationError(reference_rule.MESSAGE)
    data,_,_,_=inputs(actor,c,kind,parent_id,evidence_id,payload)
    request={'kind':kind,'reference':reference};sha=digest(request);business=digest([str(c.pk),DEFINITION,kind,reference])
    old=Work.objects.filter(case=c).filter(Q(key=key)|Q(definition=DEFINITION,business_key=business)).first()
    if old:
        if old.actor_id!=actor.pk or old.definition!=DEFINITION or old.request_hash!=sha or source(old,actor)[0]!=data:raise ValidationError('IDEMPOTENCY_CONFLICT: correct the existing schedules work')
        return old
    w=Work.objects.create(case=c,actor=actor,key=key,definition=DEFINITION,request=request,request_hash=sha,business_key=business,source_head=capture(actor,c,data,'factory.schedules_intake'))
    event(actor,c,'factory.started',work=w.pk,definition=DEFINITION);return w

def schedule(work, *, metadata_only=False):
    # No person in the question itself: the callers check access, and the memo lives for one person's one read.
    return observed_value(('schedule-record',work.pk,work.source_head_id,metadata_only,subject_scope()),lambda:_schedule(work,metadata_only))

def _schedule(work,metadata_only):
    pk=Attempt.objects.filter(activity__work=work,phase='observed',result__head=work.source_head_id,result__has_key='schedule').order_by('-pk').values_list('result__schedule',flat=True).first()
    rows = ScheduleWork.objects.filter(pk=pk, case=work.case, kind=work.request['kind'], reference=work.request['reference'])
    if metadata_only:
        return rows.only('pk').first()
    return rows.select_related('case', 'actor', 'parent').first()

def match(work,w,data,e,parent,body):
    if w.evidence_id!=e.pk or w.parent_id!=(parent.pk if parent else None) or w.payload!=body:raise ValidationError('Exact selected evidence, mapping note and supplied detail required')
    native.current(w)

def report(work,actor):
    data,e,parent,body=source(work,actor);w=schedule(work)
    result={'schedule':w.pk if w else None,'kind':data['kind'],'stage':'preparation','finding':'','fixes':[],'ledger_posted':False,'native_workbook_verified':False}
    try:
        if parent:
            gaps=analysis.certification_findings(parent)
            if gaps:
                result['fixes']=hold_words.plain(gaps)
                raise ValidationError([x['text'] for x in result['fixes']])
        if not w:return result
        result['stage']='rebuild';match(work,w,data,e,parent,body)
        if w.result['status']!='ready':result['stage']='source_correction';raise ValidationError(finding_words(w.result))
        latest_review = w.reviews.order_by('-pk').first()
        if latest_review and latest_review.verdict in ('return', 'reject', 'revoke'):
            if latest_review.verdict == 'revoke':
                return dict(result, stage='withdrawn', finding='Finance must review whether to restore the approval of this exact version.')
            return dict(result, stage='returned', finding='Correct the source and prepare a new version for Finance review.')
        result['stage']='output_review';native.approved(w)
        result['stage']='complete'
    except (ValidationError,PermissionDenied) as exc:result['finding']=held_for(len(result['fixes'])) if result['fixes'] else finding(exc)
    return result

def running(work):
    """The factory's background work on this is queued, running or waiting for its next turn."""
    from .models import FactoryProgress
    return FactoryProgress.objects.filter(work=work,status__in=('queued','running','waiting')).exists()


def now(work,actor):
    """(state, review) for what the monthly card and the work page both say about a Schedules line: 'returned' or 'withdrawn' after
    Finance's decision; 'working' or 'stopped' while the next step is the app's own (with the approval it follows, if any); else
    (None, None). Reads only, and from the work itself, never a remembered row."""
    if work.cancel_requested or work.status in ('cancelled','followup_needed'):return None,None
    try:
        facts=report(work,actor);w=schedule(work)
    except (ValidationError,PermissionDenied):return None,None
    stage=facts['stage'];latest=w.reviews.select_related('actor').order_by('-pk').first() if w else None
    if stage in ('returned','withdrawn'):return stage,latest
    if facts['finding'] or stage not in ('preparation','complete') or work.status in ('verified','blocked','owner_needed','configuration_needed','waiting_effect'):
        return None,None
    return ('working' if running(work) else 'stopped'),(latest if stage=='complete' else None)


def now_words(state,review):
    """The sentence for `now`, or None where the line's own station sentence is the one to say."""
    if not review:return None   # nothing approved yet: there is no last check to speak of
    if state=='stopped':return 'The last check is not running. Open it and choose Continue background work in the More menu.'
    by=review.actor.get_full_name() or review.actor.get_username()
    at=timezone.localtime(review.created_at).strftime('%d %b %H:%M').lstrip('0')
    if state=='returned':return f'{"Rejected" if review.verdict=="reject" else "Returned"} by {by}, {at}. Correct it, then it goes back for review.'
    if state=='withdrawn':return f'{by} withdrew the approval, {at}. It needs a new decision.'
    return f'Approved by {by}, {at}. The factory is checking the result and its receipts. Nothing is needed from you now.'


def snapshot(work,value,reader=None):
    from .factory import access
    actor=reader or work.execution_actor;access(actor,work.case,'factory.read' if reader is not None else 'factory.execute',DEFINITION)
    data,e,parent,body=source(work,actor);w=schedule(work);n=report(work,actor)
    latest={KIND:work.source_head,e.kind:e}
    missing=[k for k in value['required_evidence_kinds'] if k not in latest]
    stale=[k for k in value['required_evidence_kinds'] if k in latest and latest[k].created_at<timezone.now()-timedelta(seconds=value['max_age_seconds'])]
    state={'case_revision':work.case.revision,'profile':work.policy_id,'sources':[(work.source_head_id,work.source_head.sha256)],'native':n,'checks':{'evidence':e.sha256,'parent':parent.operation_key if parent else None,'schedule':w.sha256 if w else None,'reviews':list(w.reviews.values_list('pk',flat=True)) if w else []}}
    state['hash']=digest(state);state['work_revision']=work.revision
    return state,latest,missing,stale,[],[]

def eligible(work,value,state,latest,missing,stale,tasks,jobs):
    if not Activity.objects.filter(work=work,key=investigation_key(work,state),status='succeeded').exists():return ['ACT04'],'Investigate selected evidence, native checks and human review needs'
    if missing or stale:return [],'Current configured intake evidence required'
    n=state['native']
    if n['finding']:return [],n['finding']
    if n['stage']=='preparation':return ['ACT08'],'Prepare exact supplied detail with native schedule rules'
    if n['stage']=='complete':return ['ACT13'],'Verify exact reviewed native output and downstream links'
    return [],'Await native Finance review'

def verify(work,actor):
    data,e,parent,body=source(work,actor);w=schedule(work)
    if not w:raise ValidationError('Native schedule required')
    match(work,w,data,e,parent,body);review=native.approved(w)
    if w.result['status']!='ready':raise ValidationError('Resolve native dependent holds')
    if parent:
        gaps=analysis.certification_findings(parent)
        if gaps:raise ValidationError([x['text'] for x in hold_words.plain(gaps)])
    return {'verified':True,'verification_scope':'selected_supplied_income_detail' if w.kind=='income' else 'selected_supplied_schedule_dependency_inventory','head':work.source_head_id,'schedule':w.pk,'schedule_sha256':w.sha256,'schedule_review':review.pk,'parent':w.parent_id,'source_evidence':e.pk,'ledger_posted':False,'native_workbook_verified':False,'complete_inventory':w.result.get('complete_inventory',False),'consumer_refs':sorted({x for s in body.get('schedules',[]) for x in s['consumer_refs']}),'adjustment_ids':list(ScheduleAdjustment.objects.filter(work=w).order_by('pk').values_list('adjustment_id',flat=True))}

def act(work,choice,value,latest,missing,tasks,jobs):
    from .factory import access
    c=lock_case(work.execution_actor,work.case_id,'factory.execute');access(work.execution_actor,c,'factory.execute',DEFINITION)
    list(Grant.objects.select_for_update().filter(case=c).order_by('pk'))
    if c.revision!=work.case.revision:raise ValidationError('STALE_VERSION: schedule context changed')
    data,e,parent,body=source(work,work.execution_actor);kind=choice['activity']
    if kind=='ACT04':
        if data['kind']=='income':
            accounts={r['account'] for r in parent.result['rows'] if r['report_line']==body['report_line']}
            findings=[{'key':r['key'],'proposed_treatment':r['relationship'],'duplicate_state':r['duplicate_state'],'source_overlap':bool(accounts & set(r['source_accounts'])),'duplicate_resolution_evidence':r['duplicate_resolution_evidence_id'],'unknown_amount':r['amount'] is None,'account_line_count':len(r['adjustment_lines'])} for r in body['rows']]
        else:
            keys={r['key'] for r in body['schedules']}
            findings=[{'key':r['key'],'owner_selected':r['owner_id'] is not None,'unselected_dependencies':sorted(set(r['dependencies'])-keys),'source_link_count':len(r['source_evidence_ids']),'formula_link_count':len(r['formula_evidence_ids']),'validation_package':r['validation_package_id'],'consumer_refs':r['consumer_refs']} for r in body['schedules']]
        return {'head':work.source_head_id,'source_findings':findings,'investigation':report(work,work.execution_actor),'questions':['Finance must decide manual detail treatment and resolve duplicate evidence.','Supplied inventory does not establish complete native workbook scope. Each schedule needs its own owner, dependencies and AF13 evidence.'],'private_amounts_disclosed':False,'approval_granted':False}
    if kind=='ACT08':
        w=native.prepare(work.execution_actor,c.pk,data['kind'],work.request['reference'],data['parent_id'],
                         body if data['kind']=='income' else None,e.pk,c.revision)
        return {'head':work.source_head_id,'schedule':w.pk,'status':w.result['status'],'ledger_posted':False}
    if kind=='ACT13':
        require(work.execution_actor,c,'schedules.report');result=verify(work,work.execution_actor);work.status='verified';return result
    raise ValidationError('Human schedule decisions cannot be performed by a model')

def settled(w):
    from apps.agents.factory_coordinator import pending,has_receipt
    if w.lease_until and w.lease_until>timezone.now():raise ValidationError('CONFLICT: current worker owns this work')
    p=pending(w)
    if p and not has_receipt(p):raise ValidationError('Reconcile original planning response first')

def corrector(actor,case,definition,action):
    """Who may replace a line's source (P61). Someone who controls factory work corrects it as before (False). Otherwise only a person who
    could have started this line on this project and holds its preparing action, recorded as an intake of their own (True)."""
    from apps.core.factory_api.intake import start_projects
    from apps.identity.services import can
    from .factory import access
    if can(actor,case,'factory.manage'):
        access(actor,case,'factory.manage',definition);return False
    access(actor,case,'factory.start',definition);require(actor,case,action)
    if not start_projects(actor,definition).filter(pk=case.pk).exists():raise PermissionDenied('You cannot change this work.')
    return True


def may_correct(actor,case,definition,action):
    try:corrector(actor,case,definition,action);return True
    except (ValidationError,PermissionDenied):return False


def newer_source(work,actor):
    """What a held schedule can be drawn again from: the latest confirmed mapping and the latest records of its month, or the same ones
    when it was compared with the year so far. None when there is nothing to change. Nothing anyone recorded is altered."""
    from apps.finance import month_books
    data,e,parent,_=source(work,actor,False)
    s=schedule(work)
    parent_id=data['parent_id']
    if parent is not None:
        latest=month_books.latest_mapping(work.case,parent.result['period'])
        if latest and month_books.is_current(latest) and not month_books.unconfirmed(work.case,latest):parent_id=latest.pk
    if s is not None and s.result['status']=='ready' and parent_id==data['parent_id']:
        return None
    period=e_period(e) or (parent.result['period'] if parent else None)
    evidence_id=e.pk
    # Inventory has no period. It requires an explicit replacement, never a None == None match.
    if period and data['kind']=='income':
        newer=work.case.evidence.filter(kind=e.kind,pk__gt=e.pk).order_by('-pk')
        for row in newer.iterator(chunk_size=50):
            if e_period(row)==period and not restricted(row):
                evidence_id=row.pk
                break
    changed=(parent_id,evidence_id)!=(data['parent_id'],data['evidence_id'])
    if not changed and not native.stale_comparison(s):return None
    month=month_books.month_label(period) if period else 'the month'
    return {'label':'Use the newer records' if changed else f'Compare {month} again',
            'source':{'kind':data['kind'],'parent_id':parent_id,'evidence_id':evidence_id,'payload':data['payload'] if evidence_id==e.pk else None}}


def e_period(evidence):
    try:return str(json.loads(evidence.body).get('period') or '')[:7] or None
    except (ValueError,TypeError,AttributeError):return None


@transaction.atomic
def correct(actor,work_id,expected,case_expected,kind,parent_id,evidence_id,payload,reason):
    from .factory import access
    w=Work.objects.select_for_update(of=('self',)).select_related('case','source_head','actor').get(pk=work_id,definition=DEFINITION)
    own=corrector(actor,w.case,DEFINITION,'schedules.prepare');c=lock_case(actor,w.case_id,'evidence.add',case_expected);w.case=c
    if type(expected) is not int or w.revision!=expected or w.cancel_requested or w.status in ['cancelled','followup_needed']:raise ValidationError('Refresh active schedule work')
    settled(w);analysis.note(reason);old=source(w,actor,False)[0];new=inputs(actor,c,kind,parent_id,evidence_id,payload)[0]
    if kind!=w.request['kind']:raise ValidationError('Correction must retain native work kind')
    if old==new:
        try:
            source(w,actor);s=schedule(w)
            if not s:raise ValidationError('No prepared output')
            native.current(s)
        except (ValidationError,PermissionDenied):pass
        else:
            if not native.stale_comparison(s):raise ValidationError('Current target awaits human review or has already been reviewed; do not rebuild that wait')
    before=w.source_head_id;w.source_head=capture(actor,c,new,'factory.schedules_intake' if own else 'factory.schedules_source');w.status='ready';w.finding='';w.revision+=1;w.save()
    event(actor,c,'factory.schedules_corrected',work=w.pk,previous=before,current=w.source_head_id,reason=reason)
    from .factory_progress import wake_waiting
    wake_waiting(w.pk)
    return w


def redraw_before_confirming(actor, work_id):
    """Where the rules now give other figures, draw the mapping again and say so. It confirms nothing, and it is kept even when a
    confirmation that follows is refused: the page needs the new draft."""
    from apps.finance import month_books
    from .factory import access
    w=Work.objects.select_related('case','source_head','actor').filter(pk=work_id,definition=DEFINITION).first()
    if not w:return False
    access(actor,w.case,'factory.start',DEFINITION)
    data,_,parent,_=source(w,actor,False)
    return bool(data['kind']=='income' and parent and month_books.redraw_if_changed(actor,w.case,parent.result['period']))


@transaction.atomic
def confirm_maps(actor,work_id,*,work_revision,case_revision,source_head_id,mapping_id,source_version,review_fingerprint,fingerprint=None):
    """Finance confirms the account maps (and the mapping drawn with them) where the hold is, through month_books.confirm: the same
    authority-checked review as the monthly page. The review changes the mapping's snapshot, so the work is pointed at the mapping drawn
    again, with the same income detail, and wakes. Refused in words when this person may not record the review.

    A mapping still without figures for accounts that had no postings is first drawn again from its read with them as 0, and confirmed only
    if nothing else differs (`fingerprint` is what the page listed). All or nothing; the old mapping is kept."""
    from apps.finance import month_books
    from .factory import access
    w=Work.objects.select_for_update(of=('self',)).select_related('case','source_head','actor').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.start',DEFINITION)
    w.case = lock_case(actor, w.case_id, 'factory.start')
    stale = 'STALE_VERSION: The schedule or mapping changed. Refresh before confirming.'
    if (any(type(value) is not int for value in (work_revision, case_revision, source_head_id, mapping_id, source_version))
            or (work_revision, case_revision, source_head_id) != (w.revision, w.case.revision, w.source_head_id)):
        raise ValidationError(stale)
    if w.cancel_requested or w.status in {'verified', 'cancelled', 'followup_needed', 'waiting_effect'}:
        raise ValidationError('CONFLICT: Refresh active schedule work')
    settled(w)
    data,_,parent,_=source(w,actor,False)
    if data['kind']!='income' or not parent:raise ValidationError('This schedule has no account mapping to confirm.')
    reviewed = dict(mapping_id=mapping_id, source_version=source_version, review_fingerprint=review_fingerprint)
    read=month_books.current_read(actor,w.case,parent) if parent.kind=='mapping' else None
    if fingerprint and read is None:
        raise ValidationError('There is no current read of the books, so nothing was counted. Check QuickBooks is connected, read the month '
                              'again, then confirm.')
    keys=month_books.countable(parent,read) if fingerprint else []
    # Counting adopts the month's newest draft, so it pins the mapping on the page; confirming alone also needs that to be the newest.
    current = parent if keys else month_books.latest_mapping(w.case, parent.result['period'])
    if not current or reviewed != month_books.mapping_review(current):
        raise ValidationError(stale)
    # Other rows are accepted only for the same figures (the same file and adjustments under other rules); other figures are not.
    if not keys and not month_books.same_figures(parent,current):
        raise ValidationError(stale)
    target=parent
    if keys:
        if not month_books.can_count(actor,w.case,parent):raise ValidationError('Only the Finance Lead can count these as ₦0 and confirm the mapping.')
        if fingerprint!=month_books.counted_fingerprint(parent,read,keys):
            raise ValidationError('The accounts listed have changed. Refresh the schedule and check them again.')
        w.case.refresh_from_db(fields=['revision'])
        target=month_books.mapping(actor,w.case,read)
        if not month_books.only_counted(parent,target,set(keys)):
            raise ValidationError('Drawing the mapping again would change more than these accounts, so nothing was changed. '
                                  'Check the month on the monthly reports page.')
        w.case.refresh_from_db(fields=['revision'])
    elif fingerprint:raise ValidationError('These accounts are already counted. Refresh the schedule.')
    elif current.pk==parent.pk and not month_books.maps_unreviewed(w.case) and not month_books.unconfirmed(w.case,parent):
        raise ValidationError('The account maps are already confirmed.')
    try:made=month_books.confirm(actor,w.case,parent.result['period'],month_books.mapping_review(target) if keys else reviewed)
    except month_books.MappingChanged:
        raise ValidationError(stale) from None
    except PermissionDenied as exc:
        raise ValidationError('The review of the account maps must come from someone other than who set them.' if 'different reviewer' in str(exc) else
                               'You may not record the review of the account maps. Ask the Finance Lead.') from None
    if not month_books.only_counted(target if keys else current, made, set()):
        raise ValidationError(stale)
    # Counting does not wait for a maps review someone else records: that hold stays, with its own button.
    if not keys and month_books.maps_unreviewed(w.case):raise ValidationError('You may not record the review of the account maps. Ask the Finance Lead.')
    w.case.refresh_from_db(fields=['revision'])
    if made.pk!=parent.pk:
        # Like a correction, but the new head is the work's own intake again (the person who started it holds factory.start, not factory.manage)
        c=lock_case(actor,w.case_id,'evidence.add',w.case.revision);w.case=c
        before=w.source_head_id
        w.source_head=capture(actor,c,dict(data,parent_id=made.pk),'factory.schedules_intake');w.status='ready';w.finding='';w.revision+=1;w.save()
        event(actor,c,'factory.schedules_corrected',work=w.pk,previous=before,current=w.source_head_id,reason='The account maps were confirmed, so the schedule is drawn again on the confirmed mapping.')
        from .factory_progress import wake_waiting
        wake_waiting(w.pk)
    return w


def returned_income_review(schedule):
    """The return this schedule answers: its own, or, while a rebuild is still held, the one on the version it replaced."""
    for _ in range(20):
        if schedule is None or schedule.kind != 'income':
            return None
        if schedule.result['status'] == 'ready':
            review = schedule.reviews.order_by('-pk').first()
            return review if review and review.verdict == 'return' and review.snapshot == schedule.snapshot else None
        schedule = ScheduleWork.objects.filter(case_id=schedule.case_id, kind='income', reference=schedule.reference,
                                               version=schedule.version - 1).first()
    return None


@transaction.atomic
def resubmit_returned_row(actor, work_id, expected, case_expected, target, return_id, row_key, relationship):
    from .factory_execution import can_control, require_control
    from .factory_progress import set_progress

    if any(type(value) is not int or value < 1 for value in (work_id, expected, case_expected, target, return_id)):
        raise ValidationError('Open the current returned schedule before submitting a correction.')
    work = Work.objects.select_for_update(of=('self',)).select_related('source_head', 'case').get(
        pk=work_id, definition=DEFINITION)
    if actor.pk != work.actor_id:
        raise PermissionDenied('The assigned preparer corrects the returned row.')
    require_control(actor, work)
    case = native.locked(actor, work.case_id, 'schedules.prepare', case_expected)
    work.case = case
    corrector(actor, case, DEFINITION, 'schedules.prepare')
    for action in ('schedules.report', 'evidence.add'):
        require(actor, case, action)
    if work.revision != expected or work.cancel_requested or work.status in ('cancelled', 'followup_needed'):
        raise ValidationError('Open the current returned schedule before submitting a correction.')
    settled(work)
    current = schedule(work)
    returned = returned_income_review(current)
    if not returned or current.pk != target or returned.pk != return_id:
        raise ValidationError('Correct the exact schedule and decision that Finance returned.')
    data, evidence, parent, body = source(work, actor)
    match(work, current, data, evidence, parent, body)
    selected = next((row for row in body['rows'] if row['key'] == row_key), None)
    if selected is None or relationship not in INCOME_RELATIONSHIPS:
        raise ValidationError('Choose a row from the returned schedule and its relationship.')
    if relationship == selected['relationship']:
        raise ValidationError('Choose a different relationship for the selected row.')
    corrected = dict(body, rows=[dict(row, relationship=relationship) if row is selected else row for row in body['rows']])
    native.inputs(actor, case, 'income', parent, corrected)
    native.income_result(case, parent, corrected)
    revised = correct(actor, work.pk, expected, case_expected, 'income', parent.pk, evidence.pk, corrected,
                      'Preparer corrected one relationship on the returned schedule.')
    event(actor, case, 'finance.schedule_returned_row_corrected', work=work.pk, previous_schedule=current.pk,
          return_review=returned.pk, row=row_key, previous_relationship=selected['relationship'],
          relationship=relationship, current_source=revised.source_head_id)
    if can_control(actor, revised):
        set_progress(actor, revised.pk, revised.revision, True)
    return revised


def duplicate_rows(schedule):
    if not schedule or schedule.kind != 'income' or schedule.result['status'] != 'held':
        return []
    unresolved = {finding.split(':', 1)[1] for finding in schedule.result['findings']
                  if finding.startswith('duplicate_unresolved:')}
    return [row for row in schedule.payload['rows'] if row['relationship'] == 'additive' and row['key'] in unresolved]


@transaction.atomic
def resolve_duplicates(actor, work_id, expected, case_expected, target, choices, proof_id, reason):
    from .factory import access
    from .factory_execution import can_control
    from .factory_progress import set_progress

    work = Work.objects.select_for_update(of=('self',)).select_related('case', 'actor', 'source_head').get(
        pk=work_id, definition=DEFINITION)
    corrector(actor, work.case, DEFINITION, 'schedules.prepare')
    case = lock_case(actor, work.case_id, 'schedules.prepare', case_expected)
    require(actor, case, 'schedules.report')
    work.case = case
    data, evidence, parent, body = source(work, actor)
    schedule_version = schedule(work)
    if not schedule_version or schedule_version.pk != target or work.revision != expected:
        raise ValidationError('Review the current held schedule before recording the duplicate checks.')
    match(work, schedule_version, data, evidence, parent, body)
    rows = duplicate_rows(schedule_version)
    allowed = {'already_represented', 'separately_justified'}
    if (not isinstance(choices, dict) or not rows or set(choices) != {row['key'] for row in rows}
            or any(not isinstance(choice, str) or choice not in allowed for choice in choices.values())):
        raise ValidationError('Choose a treatment for every shown addition.')
    proof = subject(case, proof_id, 'finance_review')
    if restricted(proof):
        raise ValidationError('Choose accessible Finance evidence for these duplicate checks.')
    updated_rows = []
    for row in body['rows']:
        treatment = choices.get(row['key'])
        if treatment == 'already_represented':
            continue
        if treatment == 'separately_justified':
            row = dict(row, duplicate_state=treatment, duplicate_resolution_evidence_id=proof.pk)
        updated_rows.append(row)
    revised = correct(actor, work.pk, expected, case_expected, 'income', parent.pk, evidence.pk,
                      dict(body, rows=updated_rows), reason)
    event(actor, case, 'finance.schedule_duplicates_resolved', work=work.pk, previous_schedule=target,
          current_source=revised.source_head_id, evidence=proof.pk, choices=choices)
    if can_control(actor, revised):
        set_progress(actor, revised.pk, revised.revision, True)
    return revised


@transaction.atomic
def review(actor,work_id,expected,case_expected,target,verdict,evidence,note):
    from .factory import access
    from .factory_progress import wake_waiting
    w=Work.objects.select_for_update(of=('self',)).select_related('case','source_head','actor').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.read',DEFINITION);source(w,actor);s=schedule(w)
    if type(expected) is not int or w.revision!=expected or w.cancel_requested or not s or s.pk!=target:raise ValidationError('Review exact active native target')
    settled(w)
    decision = native.review(actor,w.case_id,target,verdict,evidence,note,case_expected)
    wake_waiting(w.pk)
    return decision

@transaction.atomic
def export(actor,work_id,expected,case_expected,target,kind,evidence):
    from .factory import access
    w=Work.objects.select_for_update(of=('self',)).select_related('case','source_head','actor').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.read',DEFINITION);source(w,actor);s=schedule(w)
    if type(expected) is not int or w.revision!=expected or w.cancel_requested or not s or s.pk!=target:raise ValidationError('Export exact active reviewed target')
    settled(w);return native.export_adjustment(actor,w.case_id,target,kind,evidence,case_expected)

def projection(actor,work,*,include_progress=False):
    from .factory import profile
    from .factory_progress import current_plan_step
    native.readable(actor,work.case);source(work,actor,False);s=schedule(work);options=[];changed=False;message='';n={}
    step = None
    try:
        _,v=profile(work,recovery=True);state,latest,missing,stale,tasks,jobs=snapshot(work,v,reader=actor);n=state['native'];options,message=eligible(work,v,state,latest,missing,stale,tasks,jobs)
        if work.status=='verified':verify(work,actor)
        if include_progress:
            step = current_plan_step(work, state['hash'], options)
    except (ValidationError,PermissionDenied) as exc:message=finding(exc);changed=work.status=='verified'
    pending_reviews=[];names=[];can_review=False
    if s and n.get('stage') in ('output_review', 'withdrawn') and s.result['status']=='ready' and not work.cancel_requested:
        pending_reviews=[s.pk]
        from apps.identity.factory_access import finance_review_candidates
        for user in finance_review_candidates(work.case,'schedules.review'):
            try:native.authority(user,s)
            except (ValidationError,PermissionDenied):continue
            names.append(user.get_full_name() or user.username);can_review=can_review or user.pk==actor.pk
    progress = {'label': 'Investigating the selected income and schedule evidence.', 'watching': True} if step == 'ACT04' else None
    return {'schedule':s,'next_options':options,'next_action':message,'finding':message if not options else '', 'readiness_changed':changed,'pending_reviews':pending_reviews,'reviewer_names':names,'can_review':can_review,'native':n,'links':list(ScheduleAdjustment.objects.filter(work=s).select_related('adjustment')) if s else [],'progress':progress}

@transaction.atomic
def restart(actor,work_id,expected,case_expected,reason):
    from .factory import access
    w=Work.objects.select_for_update(of=('self',)).select_related('case','source_head','actor').get(pk=work_id,definition=DEFINITION)
    access(actor,w.case,'factory.manage',DEFINITION);c=lock_case(actor,w.case_id,'factory.manage',case_expected);analysis.note(reason);settled(w)
    if type(expected) is not int or w.revision!=expected or w.status!='cancelled':raise ValidationError('Refresh settled cancelled work')
    source(w,actor,False);w.status='ready';w.cancel_requested=False;w.finding='';w.revision+=1;w.save();event(actor,c,'factory.schedules_restarted',work=w.pk,reason=reason);return w
