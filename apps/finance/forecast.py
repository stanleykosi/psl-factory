"""Versioned forecast assumptions and actual reconciliation; never money execution."""
import hashlib,json,re
from copy import copy,deepcopy
from calendar import monthrange
from datetime import date,timedelta
from decimal import Decimal,localcontext
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from apps.core.read_observation import observed_check,observed_fact,observed_value
from apps.core.services import lock_case,event,bump
from apps.identity.services import require,subject_scope
from apps.identity.factory_access import finance_lead_self_review
from apps.identity.models import Grant
from apps.pmo.services import subject
from apps.policy.services import active_component,reference_values,resolve,decision_authority
from adapters.forecast import scenario as parse_scenario,actual as parse_actual,day,UNCERTAINTY,OPENING_CONTRACT,opening_eligible
from .analysis import note,digest,review_authority
from .rules import decimal,number
from .models import ForecastItemSupport,ForecastScenario,ForecastRun,ForecastReview,ForecastActual,ForecastActualVerification,ForecastMatch,ForecastMatchReversal,InvoiceIssue,InvoiceCorrectionAcceptance,CashVerification,CashAllocation,CashReversal
from . import receivables,cash,corrections

def stored_month(value):
    """Stored ISO dates can predate the canonical ingestion format."""
    return date.fromisoformat(value).strftime('%Y-%m')


METHOD='D10.forecast_inclusion_rule_id'
IMPLEMENTATION='forecast/v2-continuation'

# Findings that mean the figures disagree or a record is out of date. They hold approval; anything else only leaves something out.
HISTORICAL='Scenario as-of is historical; capture a fresh actual-as-of scenario before new review/publication'
OLD_OPENING='Opening balance exceeds configured freshness: '
CORRECTION='Selected receivable has unresolved correction: '
EXCEEDS='Selected residual exceeds current corrected receivable: '
REVERSED='Matched actual source was reversed; reconciliation required'

def month_opening(as_of):
    """A forecast that starts on the 1st (design engineer, 24 Dec 2026, P77): its date does not move with the calendar."""
    return day(as_of).day==1

APPROVAL_DAYS=31

def approve_by(as_of):
    """The last day a forecast from this date may be reviewed: the day itself, or for one from the 1st, 31 days after that month ends
    (design engineer, 29 Dec 2026, P87)."""
    start=day(as_of)
    if not month_opening(as_of):return start
    return start.replace(day=monthrange(start.year,start.month)[1])+timedelta(days=APPROVAL_DAYS)

def current_start(as_of):
    """Whether a forecast from this date may still be reviewed."""
    return day(as_of)<=timezone.localdate()<=approve_by(as_of)

def exact(case,model,pk):
    r=model.objects.filter(case=case,pk=pk).first()
    if not r:raise ValidationError('Select the exact forecast subject on this case')
    return r

def method(case):
    c=active_component(METHOD,case);return c,reference_values(c)[0]

def precise(amount,rule):
    if amount is None:return
    n=decimal(amount)
    with localcontext() as ctx:
        ctx.prec=512
        if n!=n.quantize(Decimal(1).scaleb(-rule['decimal_places'])):raise ValidationError('Forecast amount exceeds configured precision; no implicit rounding')

def amount_sum(values):
    with localcontext() as ctx:
        ctx.prec=512
        return sum(values,Decimal(0))

def root_of(s):return s.root or s
def direction(item):return 'outflow' if item['kind']=='outflow' else 'inflow'

def matched(root,key):
    with localcontext() as ctx:
        ctx.prec=512
        return sum((m.amount for m in active_matches().filter(root=root,item_key=key)),Decimal(0))

def active_matches():return ForecastMatch.objects.filter(reversal__isnull=True)

def residual(s,item):
    with localcontext() as ctx:
        ctx.prec=512
        return None if item['amount'] is None else decimal(item['amount'])-matched(root_of(s),item['key'])

def unmatched_actual(a,links):
    with localcontext() as ctx:
        ctx.prec=512
        return None if a.payload['amount'] is None else number(decimal(a.payload['amount'])-amount_sum(x.amount for x in links if x.actual_id==a.pk))

def actual_available(r):
    if r.lot_id:
        return not CashReversal.objects.filter(lot_id=r.lot_id).exists()
    return ForecastActualVerification.objects.filter(actual=r).exists()

def validate_opening_evidence(case,o,proof,actual):
    expected={k:x for k,x in o.items() if k!='evidence_id'}
    if o.get('contract')==OPENING_CONTRACT and 'evidence_id' in o['boundary']:
        expected={k:x for k,x in expected.items() if k not in ['contract','boundary']}
        b=o['boundary'];declaration=subject(case,b['evidence_id'],'forecast_opening')
        try:body=json.loads(declaration.body)
        except (ValueError,TypeError):raise ValidationError('Boundary declaration must contain exact supplied snapshot relationship')
        boundary={k:x for k,x in b.items() if k!='evidence_id'}
        if body!=dict(boundary,snapshot_evidence_id=proof.pk,snapshot_sha256=proof.sha256,**expected):
            raise ValidationError('Opening boundary differs from exact supplied snapshot declaration')
    if actual!=expected:raise ValidationError('Opening balance differs from exact supplied evidence')


def opening_provenance(s):
    if not any(o.get('contract')==OPENING_CONTRACT for o in s.payload['openings']):return None
    result=[]
    for o in s.payload['openings']:
        proof=subject(s.case,o['evidence_id'],'forecast_opening')
        validate_opening_evidence(s.case,o,proof,json.loads(proof.body))
        boundary_id=o.get('boundary',{}).get('evidence_id',proof.pk)
        declaration=subject(s.case,boundary_id,'forecast_opening')
        result.append(dict(o,snapshot_sha256=proof.sha256,boundary_sha256=declaration.sha256,
            eligible=opening_eligible(o,s.payload['as_of']),verification='supplied_only_not_bank_authenticated'))
    return result


def validate_inputs(case,v,*,opening_cutoff=None):
    if day(v['as_of'])>timezone.localdate():raise ValidationError('Forecast as-of is actual, not future')
    if v['months'][0]<v['as_of'][:7]:raise ValidationError('Forecast horizon cannot begin before its as-of month')
    if not set(o['account'] for o in v['openings']).issubset(v['coverage']['accounts']):raise ValidationError('Opening account is outside declared coverage')
    seen_issues=set()
    for o in v['openings']:
        proof=subject(case,o['evidence_id'],'forecast_opening')
        try:actual=json.loads(proof.body)
        except (ValueError,TypeError):raise ValidationError('Opening evidence must contain exact account/amount/date snapshot')
        validate_opening_evidence(case,o,proof,actual)
        if day(o['observed_on'])>day(v['as_of']):raise ValidationError('Opening observation is later than scenario as-of')
    for i in v['items']:
        subject(case,i['evidence_id'])
        if i['kind']=='receivable':
            issue=InvoiceIssue.objects.filter(pk=i['issue_id'],invoice__case=case).first()
            if not issue or i['issue_id'] in seen_issues:raise ValidationError('Select each exact captured receivable once')
            seen_issues.add(issue.pk)
            if issue.invoice.currency!=v['currency'] or issue.invoice.amount_basis!='gross_including_tax':raise ValidationError('Receivable currency/basis differs from scenario; no implicit FX')
            if opening_cutoff is not None and issue.created_at >= opening_cutoff:
                raise ValidationError('The invoice was not issued at the opening date.')
            if i['amount'] is not None and decimal(i['amount']) > cash.open_amount(issue, cutoff=opening_cutoff):
                raise ValidationError('Selected inflow exceeds the corrected receivable at the selected date')

@transaction.atomic
def capture(actor,case_id,reference,evidence_id,reason,expected,parent_id=None,*,month_opening=False):
    case=lock_case(actor,case_id,'finance.forecast.capture',expected);require(actor,case,'finance.read');note(reason)
    if not isinstance(reference,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}',reference):raise ValidationError('Supply an explicit scenario reference')
    e=subject(case,evidence_id,'forecast_input');v=parse_scenario(e.body)
    parent=exact(case,ForecastRun,parent_id) if parent_id else None
    root=None
    if parent:
        approved(parent,current=False);c,m=method(case);root=root_of(parent.scenario)
        old=parent.scenario.payload
        if any(v[k]!=old[k] for k in ['entity','currency','basis']):raise ValidationError('Roll-forward preserves entity/currency/basis')
        if v['as_of']<=old['as_of'] or v['months'][0]<=old['months'][0]:raise ValidationError('Roll-forward advances actual as-of and horizon start')
        if v['months'][0]!=v['as_of'][:7]:raise ValidationError('Roll-forward starts in the new actual as-of month')
        source={i['key']:i for i in old['items']};new={i['key']:i for i in v['items']};roll={r['key']:r for r in v['rollover']}
        unresolved={k for k,i in source.items() if residual(parent.scenario,i) is None or residual(parent.scenario,i)>0}
        if set(roll)!=unresolved or set(new)!={k for k in unresolved if roll[k]['disposition']=='carry'}:raise ValidationError('Explicitly carry or cancel every unresolved item, and no other item')
        for k,i in new.items():
            if {x:y for x,y in i.items() if x!='expected_on'}!={x:y for x,y in source[k].items() if x!='expected_on'}:raise ValidationError('Roll-forward preserves original amount/due/source/owner; only expected date changes')
            if not i['expected_on'] or stored_month(i['expected_on']) not in v['months']:raise ValidationError('Carried items require an explicit new expected date within horizon')
        # A forecast close is never silently promoted to an actual opening.
        if {o['evidence_id'] for o in v['openings']} & {o['evidence_id'] for o in old['openings']}:raise ValidationError('Roll-forward requires fresh actual opening evidence')
    elif v['rollover']:raise ValidationError('Rollover dispositions require an exact prior reviewed run')
    # Residuals on rollover retain original selected amounts; the live balance may now be lower after actual allocation.
    if parent:
        check=dict(v,items=[i for i in v['items'] if i['kind']!='receivable']);validate_inputs(case,check)
    else:
        # Only the monthly draft service selects a historical opening. Supplied inputs retain the live limit.
        from datetime import datetime, time
        from .revenue import ZONE
        cutoff = datetime.combine(day(v['as_of']), time.min, ZONE) if month_opening else None
        validate_inputs(case, v, opening_cutoff=cutoff)
    s=ForecastScenario.objects.create(case=case,reference=reference,number=(ForecastScenario.objects.filter(case=case,reference=reference).count()+1),root=root,parent=parent,evidence=e,payload=v,reason=reason,actor=actor)
    event(actor,case,'forecast.captured',scenario=s.pk,parent=parent.pk if parent else None);bump(case);return s

def ancestry(s):
    chain=[];seen=set();node=s
    while node:
        if node.pk in seen or node.case_id!=s.case_id:raise ValidationError('Invalid forecast ancestry')
        seen.add(node.pk);chain.append(node);node=node.parent.scenario if node.parent_id else None
    chain.reverse()
    if chain[0].pk!=root_of(s).pk:raise ValidationError('Forecast root differs from original ancestry')
    return chain

def support_current(record):
    try:
        for action in ['finance.read','finance.forecast.capture','finance.forecast.review']:require(record.actor,record.case,action)
        auth=review_authority(record.actor,record.case,'forecast_rollover' if record.scenario.parent_id else 'forecast',record.role,'approve',record.scenario.actor_id)
        strip=lambda v:{k:x for k,x in v.items() if k!='D05.decision_action_matrix'}
        return strip(auth)==strip(record.authority)
    except (ValidationError,PermissionDenied):return False

def item_provenance(s):
    chain=ancestry(s);result={}
    supports=list(ForecastItemSupport.objects.filter(root=root_of(s),scenario_id__in=[x.pk for x in chain]).select_related('evidence','actor','case','scenario').order_by('pk'))
    for item in s.payload['items']:
        history=[]
        for node in chain:
            prior=next((i for i in node.payload['items'] if i['key']==item['key']),None)
            if prior is None:raise ValidationError('Carried item has no exact original occurrence')
            history.append({'scenario':node.pk,'parent_run':node.parent_id,'as_of':node.payload['as_of'],'expected_on':prior['expected_on']})
        original=next(i for i in chain[0].payload['items'] if i['key']==item['key'])
        proof=subject(s.case,original['evidence_id'])
        records=[x for x in supports if x.item_key==item['key']];latest=records[-1] if records else None
        state=latest.uncertainty if latest else original.get('uncertainty','unknown')
        if state not in UNCERTAINTY:raise ValidationError('Explicit valid supplied uncertainty required')
        active=support_current(latest) if latest else True
        fresh=bool(latest and latest.mode=='renewed_support' and latest.scenario_id==s.pk and active)
        continued=bool((len(history)>1 and not (fresh and state=='no_known_uncertainty')) or state in ['disputed','uncertain'] or not active)
        result[item['key']]={'original_scenario':chain[0].pk,'original_due':original['original_due'],
            'first_captured_as_of':chain[0].payload['as_of'],'original_evidence_id':proof.pk,'original_evidence_sha256':proof.sha256,
            'carry_count':len(history)-1,'history':history,'uncertainty':state,'reliability':'unknown',
            'fresh_external_support':False,'renewed_supplied_support':fresh,'continued_review_required':continued,
            'support_authority_current':active,'support_id':latest.pk if latest else None,
            'support_history':[{'id':x.pk,'scenario':x.scenario_id,'previous':x.previous_id,'evidence_id':x.evidence_id,'sha256':x.evidence.sha256,
                'mode':x.mode,'observed_on':x.observed_on.isoformat() if x.observed_on else None,'uncertainty':x.uncertainty} for x in records]}
    return result

def continuation_summary(items):
    count=sum(bool(i.get('provenance',{}).get('continued_review_required')) for i in items)
    return {'label':'continued_review_uncertainty','item_count':count,'reliability':'unknown','review_is_fresh_support':False} if count else None

@transaction.atomic
def record_support(actor,case_id,scenario_id,item_key,previous_id,evidence_id,mode,uncertainty,observed_on,role,reason,expected):
    case=lock_case(actor,case_id,'finance.forecast.capture',expected)
    list(Grant.objects.select_for_update().filter(case=case))
    require(actor,case,'finance.read');require(actor,case,'finance.forecast.review');note(reason)
    s=exact(case,ForecastScenario,scenario_id)
    if ForecastScenario.objects.filter(case=case,reference=s.reference,number__gt=s.number).exists():raise ValidationError('Select current scenario revision')
    if not current_start(s.payload['as_of']):raise ValidationError('Support declaration requires current actual-as-of scenario')
    item=next((i for i in s.payload['items'] if i['key']==item_key),None)
    if not item:raise ValidationError('Select exact current forecast item')
    if mode not in ['reaffirmation','renewed_support'] or uncertainty not in UNCERTAINTY:raise ValidationError('Choose explicit support mode and declared uncertainty')
    if observed_on is not None:
        observed_on=day(observed_on) if isinstance(observed_on,str) else observed_on
        if observed_on>timezone.localdate():raise ValidationError('Supporting observation cannot be future')
    root=root_of(s);previous=ForecastItemSupport.objects.filter(root=root,item_key=item_key).order_by('-pk').first()
    if previous_id!=(previous.pk if previous else None):raise ValidationError('Select exact current support predecessor')
    if previous and previous.scenario_id not in {x.pk for x in ancestry(s)}:raise ValidationError('Support predecessor must belong to this exact scenario ancestry')
    e=subject(case,evidence_id)
    if mode=='renewed_support' and e.kind!='forecast_support':raise ValidationError('Renewal requires explicit supplied forecast_support evidence, not a review or opening')
    original=next(i for i in root.payload['items'] if i['key']==item_key);original_e=subject(case,original['evidence_id'])
    prior_e=previous.evidence if previous else original_e
    if mode=='reaffirmation' and (e.pk!=prior_e.pk or observed_on!=(previous.observed_on if previous else None) or uncertainty!=(previous.uncertainty if previous else original.get('uncertainty','unknown'))):raise ValidationError('Reaffirmation preserves prior evidence identity, observed date and uncertainty')
    if mode=='renewed_support' and (e.sha256==original_e.sha256 or ForecastItemSupport.objects.filter(root=root,item_key=item_key,evidence__sha256=e.sha256).exists()):raise ValidationError('Renewed supplied support requires different evidence bytes; review or reupload is not renewal')
    auth=review_authority(actor,case,'forecast_rollover' if s.parent_id else 'forecast',role,'approve',s.actor_id)
    snapshot={'original_evidence_id':original_e.pk,'original_evidence_sha256':original_e.sha256,'original_due':original['original_due'],
        'previous_evidence_id':prior_e.pk,'previous_evidence_sha256':prior_e.sha256,'evidence_sha256':e.sha256}
    record=ForecastItemSupport.objects.create(case=case,root=root,scenario=s,item_key=item_key,previous=previous,evidence=e,mode=mode,uncertainty=uncertainty,
        observed_on=observed_on,role=role,snapshot=snapshot,authority=auth,reason=reason,actor=actor)
    event(actor,case,'forecast.support_declared',support=record.pk,scenario=s.pk,item=item_key,mode=mode,uncertainty=uncertainty);bump(case);return record

TEMPLATE_SELECTED = 'forecast.report_template_selected'


@observed_fact
def calculate(s, *, receivables_as_of=None):
    from . import month_forecast
    case=s.case;v=s.payload;findings=[]
    r=resolve(METHOD,case);c=r.configuration;m=reference_values(c)[0] if r.status=='ACTIVE' else None
    provenance=item_provenance(s)
    # A forecast from the 1st is reckoned on that day, so the same records give the same calculation on any later day.
    reckoned=day(v['as_of']) if month_opening(v['as_of']) and day(v['as_of'])<=timezone.localdate() else timezone.localdate()
    manifest={'implementation':IMPLEMENTATION,'item_provenance':provenance,'scenario':s.pk,'source_hash':s.evidence.sha256,'method':{'status':r.status,'id':c.pk if c else None},'today':reckoned.isoformat()}
    selection = case.audit.filter(action=TEMPLATE_SELECTED, data__scenario=s.pk).order_by('-pk').values_list('data__source', flat=True).first()
    if selection is not None:
        manifest['report_selection'] = selection
    ledger,position=receivables.calculate(case,day(receivables_as_of) if receivables_as_of else reckoned);manifest['receivables']=ledger
    from .forecast_actuals import actuals_for
    actuals = list(actuals_for(case, s).select_related('evidence').order_by('pk'))
    # Settlement capacity is global in match(). Only this lineage offsets its expectations.
    root = root_of(s)
    links = list(active_matches().filter(root=root).order_by('pk'))
    manifest['actuals'] = [[a.pk, actual_available(a), a.evidence.sha256] for a in actuals]
    manifest['verifications'] = list(ForecastActualVerification.objects.filter(
        actual_id__in=[a.pk for a in actuals]).order_by('pk').values_list('pk', flat=True))
    manifest['matches'] = list(ForecastMatch.objects.filter(root=root).order_by('pk').values_list('pk', flat=True))
    manifest['match_reversals'] = list(ForecastMatchReversal.objects.filter(
        match__root=root).order_by('pk').values_list('pk', flat=True))
    if not m:findings.append('Configure '+METHOD+': '+r.status)
    if not current_start(v['as_of']):findings.append(HISTORICAL)
    openings={o['account']:o for o in v['openings']}
    if set(openings)!=set(v['coverage']['accounts']):findings.append('Opening account coverage is incomplete')
    for o in openings.values():
        if m:
            precise(o['amount'],m)
            if (day(v['as_of'])-day(o['observed_on'])).days>m['opening_max_age_days']:findings.append(OLD_OPENING+o['account'])
    coverage_partial=any(v['coverage'][k]!='complete' for k in ['inflows','outflows']) or bool(v['coverage']['omissions'])
    if coverage_partial:findings.append('Declared source coverage is partial or unknown; omitted activity is outside this forecast')
    selected={i['issue_id'] for i in v['items'] if i['kind']=='receivable'}
    omitted=[x for x in position['invoices'] if x['issue'] not in selected and (x['open'] is None or decimal(x['open'])!=0)]
    if omitted:findings.append('Captured receivables omitted from selected scenario')
    queues={k:position[k] for k in ['unbilled_drafts','uncertain_issuance','pending_corrections','uncertain_corrections','pending_cash_successors','reported_unverified','unmatched_cash']}
    queues['verified_unallocated_cash']=[g for g in position['groups'] if g['unallocated_cash'] is None or decimal(g['unallocated_cash'])>0]
    if any(queues.values()):findings.append('Captured unbilled, unmatched, unverified or uncertain activity remains outside selected cash assumptions')
    inputs=[];unscheduled=[]
    verified_ids = {pk for pk, verified, _ in manifest['actuals'] if verified}
    # psl_workbook_native_inputs holds all flows in the case until the
    # invalid match is reversed, even when it belongs to another root.
    invalid_actuals = active_matches().filter(case=case).filter(
        Q(actual__lot__cashreversal__isnull=False) |
        Q(actual__lot__isnull=True, actual__forecastactualverification__isnull=True)
    ).exists()
    if invalid_actuals:findings.append(REVERSED)
    if any(a.pk not in verified_ids for a in actuals):findings.append('Unverified actuals remain in the actual queue')
    if any(a.payload['amount'] is None or decimal(a.payload['amount'])>amount_sum(x.amount for x in links if x.actual_id==a.pk) for a in actuals if a.pk in verified_ids):findings.append('Unmatched actuals require explicit investigation; no automatic settlement inferred')
    with localcontext() as ctx:
        ctx.prec=512
        for i in v['items']:
            amount=residual(s,i)
            if amount is not None and amount<0:raise ValidationError('Actual links exceed original selected forecast amount')
            if m:precise(number(amount),m)
            if i['kind']=='receivable':
                issue=InvoiceIssue.objects.get(pk=i['issue_id'],invoice__case=case)
                if corrections.unresolved(issue):findings.append(CORRECTION+i['key'])
                if amount is not None and amount>cash.open_amount(issue):findings.append(EXCEEDS+i['key'])
            p=provenance[i['key']]
            if p['continued_review_required']:findings.append('Continued review uncertainty: '+i['key']+'; '+p['uncertainty']+'; timing review is not fresh support or reliability')
            row=dict(i,residual=number(amount),matched=number(matched(root_of(s),i['key'])),provenance=p)
            inputs.append(row)
            if not i['expected_on'] or stored_month(i['expected_on']) not in v['months']:
                unscheduled.append(i['key']);findings.append('Unknown/out-of-horizon timing: '+i['key'])
        opening_date_gap=any(not opening_eligible(o,v['as_of']) for o in openings.values())
        if opening_date_gap:findings.append('Opening is not the declared as-of start of day; intervening cash reconciliation is unavailable')
        if any(o['amount'] is None for o in openings.values()) or set(openings)!=set(v['coverage']['accounts']) or opening_date_gap:opening=None
        else:opening=sum((decimal(o['amount']) for o in openings.values()),Decimal(0))
        if v['months'][0] > v['as_of'][:7]:
            # A later start skips part of the forecast inventory, which can contain
            # expected and unverified movements in addition to recorded actuals.
            opening = None
            findings.append('Opening for a later forecast month requires reconciliation from the scenario cut-off')
        # A drafted forecast's month with nothing recorded in a direction is unknown; supplied files calculate as before.
        silent=month_forecast.unrecorded(v) if month_forecast.drafted(s) else {}
        periods=[]
        for month in v['months']:
            values={}
            for d in ['inflow','outflow']:
                rows=[i for i in inputs if direction(i)==d and i['expected_on'] and stored_month(i['expected_on'])==month]
                unknown=month in silent.get(d,()) or bool(invalid_actuals) or any(i['residual'] is None for i in rows) or any(direction(i)==d and i['key'] in unscheduled for i in inputs)
                values[d]=None if unknown else sum((decimal(i['residual']) for i in rows),Decimal(0))
            if m:
                from apps.policy.forecast_validators import chain
                close=chain(number(opening),number(values['inflow']),number(values['outflow']))
            else:close=None
            expected_values=dict(values)
            realized={}
            for d in ['inflow','outflow']:
                realized[d]=sum((decimal(a.payload['amount']) for a in actuals if a.pk in verified_ids and a.payload['amount'] is not None and a.payload['direction']==d and stored_month(a.payload['occurred_on'])==month),Decimal(0))
                if values[d] is not None:values[d]+=realized[d]
            if m:close=chain(number(opening),number(values['inflow']),number(values['outflow']))
            periods.append({'month':month,'opening':number(opening),'inflow':number(values['inflow']),'outflow':number(values['outflow']),'closing':close,
                'expected_inflow':number(expected_values['inflow']),'expected_outflow':number(expected_values['outflow']),'actual_inflow':number(realized['inflow']),'actual_outflow':number(realized['outflow'])})
            opening=None if close is None else decimal(close)
    if any(p['closing'] is None for p in periods):findings.append('Projected balance is unknown; missing input is not zero')
    result={'implementation':IMPLEMENTATION,'continuation':continuation_summary(inputs),'status':'held' if not m else 'partial' if findings else 'ready','entity':v['entity'],'currency':v['currency'],'basis':v['basis'],'as_of':v['as_of'],
        'coverage':v['coverage'],'scope':'captured_case_and_explicit_account_inventory_only','full_business_cash_forecast':False,'periods':periods,'items':inputs,'omitted_receivables':omitted,'queues':queues,'findings':findings,
        'actuals':[{'id':a.pk,'direction':a.payload['direction'],'amount':a.payload['amount'],'verified':a.pk in verified_ids,'unmatched':unmatched_actual(a,links)} for a in actuals],
        'rollover':v['rollover'],'execution_authorized':False}
    if silent:result['unrecorded']=silent
    opening_sources=opening_provenance(s)
    if opening_sources is not None:
        manifest['opening_contract']=OPENING_CONTRACT;manifest['opening_provenance']=opening_sources
        result['opening_contract']=OPENING_CONTRACT;result['opening_provenance']=opening_sources
    from .forecast_workbook import apply as compare_workbook
    compare_workbook(s,m,manifest,result)
    return manifest,result

@transaction.atomic
def prepare(actor,case_id,scenario_id,expected):
    case=lock_case(actor,case_id,'finance.forecast.calculate',expected);require(actor,case,'finance.read');s=exact(case,ForecastScenario,scenario_id)
    if ForecastScenario.objects.filter(case=case,reference=s.reference,number__gt=s.number).exists():raise ValidationError('Select current scenario revision')
    manifest,result=calculate(s);h=digest({'manifest':manifest,'result':result})
    old=ForecastRun.objects.filter(scenario=s,sha256=h).first()
    if old:return old
    run=ForecastRun.objects.create(case=case,scenario=s,manifest=manifest,result=result,sha256=h,actor=actor)
    event(actor,case,'forecast.prepared',run=run.pk,status=result['status']);bump(case);return run

def ensure_current(run):
    # Asked once for each page read, its refusal too: a calculation that is out of date is asked about again and again.
    observed_check(('forecast.ensure-current',run.pk,run.sha256,subject_scope()),lambda:_ensure_current(run))

def _ensure_current(run):
    require(run.actor,run.case,'finance.forecast.calculate');require(run.scenario.actor,run.case,'finance.forecast.capture')
    if ForecastScenario.objects.filter(case=run.case,reference=run.scenario.reference,number__gt=run.scenario.number).exists():raise ValidationError('A newer forecast scenario revision exists')
    manifest,result=calculate(run.scenario)
    if run.sha256!=digest({'manifest':manifest,'result':result}):raise ValidationError('Forecast sources, actuals, matches, date or policy changed; calculate and review current evidence')

def review_snapshot(run):
    check_sources(run)
    ensure_current(run);c,m=method(run.case)
    if run.result['status']=='held' or run.result['status']=='partial' and m['partial_publication']=='hold':raise ValidationError('Configured policy holds this incomplete forecast')
    if any(not i['provenance']['support_authority_current'] for i in run.result['items']):raise ValidationError('Supplied support declaration authority changed; record a current authorized correction')
    # The database holds this shape exactly. What an approval was signed with is recorded beside it (`signed_for`).
    return {'run_hash':run.sha256,'method':c.pk,'implementation':IMPLEMENTATION,
        'review_kind':'continuation_of_uncertain_expectation' if run.result['continuation'] else 'forecast_expectation',
        'item_provenance':run.manifest['item_provenance'],'review_is_fresh_support':False}

def approval_inputs(s, *, run=None):
    """Check the signed run's disclosure against the same fresh calculation used for the input digest."""
    from . import forecast_gaps
    from apps.workflows.finance_forecast_records import saved_changes
    # Age the current records at the reviewed cutoff. The passage of time
    # alone must not change the overdue amounts or the disclosure.
    cutoff = run.manifest['receivables']['as_of'] if run is not None else None
    manifest,result=calculate(s, receivables_as_of=cutoff)
    if run is not None:
        forecast_gaps.require_current_activity(run, manifest, result)
    keys=('implementation','item_provenance','scenario','source_hash','method','actuals','verifications','matches','match_reversals',
          'workbook_comparison','opening_contract','opening_provenance')
    if 'report_selection' in manifest:
        keys += ('report_selection',)
    selected=[InvoiceIssue.objects.get(pk=i['issue_id'],invoice__case=s.case) for i in s.payload['items'] if i['kind']=='receivable']
    return digest({'manifest':{k:manifest.get(k) for k in keys},'items':result['items'],'periods':result['periods'],
        'receivables':[[x.pk,number(cash.open_amount(x)),bool(corrections.unresolved(x))] for x in selected],'saved_changes':saved_changes(s)})

def latest_review(run):
    return copy(observed_value(('forecast.latest-review',run.pk),lambda:_latest_review(run)))

def _latest_review(run):
    return ForecastReview.objects.filter(run=run).defer('reason').order_by('-pk').first()

SIGNED='forecast.approval_signed'

def signed_for(review):
    """What this approval was signed with: the records it rests on, and what was not in. None for one recorded before 24 Dec 2026."""
    return deepcopy(observed_value(('forecast.signed-for',review.pk),lambda:_signed_for(review)))

def _signed_for(review):
    row=review.run.case.audit.filter(action=SIGNED,data__review=review.pk).order_by('-pk').first()
    return row.data if row else None

# --- does an approval still stand, and may the forecast be sent -------------------------------------------------------------------
#
# `approval_stands` is for what people see: pages, cards, the chat and the work's stage (design engineer, Dec 2026: an approved
# forecast stays approved unless its figures change). `approved` is the strict check for anything that sends, releases, publishes,
# rolls forward or discloses. Where one passes and the other does not, `approve_again` says so in plain words.

MONTH_FLOWS = ('month', 'inflow', 'outflow', 'expected_inflow', 'expected_outflow', 'actual_inflow', 'actual_outflow')

APPROVE_AGAIN = ('It can’t be sent yet: someone’s access, a Setup rule or other finance records changed since it was approved. '
                 'Its figures are the same. Approve it again first.')

SAVE_AGAIN = ('It can’t be sent: the person who worked out this forecast no longer has access to do that. Someone else can change the '
              'inputs and save them.')

# Nobody else can save over it: saving reads the forecast as current, which needs the person who saved it last.
GIVE_ACCESS_BACK = ('It can’t be sent: the person who saved this forecast no longer has access to do that. Give them that access again.')

NEEDS_ACCESS = (SAVE_AGAIN, GIVE_ACCESS_BACK)

GAPS_CHANGED = 'What is not in this forecast has changed. Read the list on the review page, then approve again.'


def _revised(s):
    return ForecastScenario.objects.filter(case=s.case, reference=s.reference, number__gt=s.number).exists()


def _same_gaps(signed, missing):
    """The provisional flag and which gaps, never how they are worded. One approved before gaps were signed claimed there were none."""
    if signed is None:
        return not missing
    return signed.get('provisional') == bool(missing) and {g['key'] for g in signed.get('not_in') or []} == {g['key'] for g in missing}


def _figures(manifest, result, open_amounts):
    """What a forecast says: its rows, each month's money in and out, its matches and what its invoices have open. Opening balances
    are the scenario's own, which never changes; a month's closing follows from these."""
    return digest({'items': [{k: v for k, v in i.items() if k != 'provenance'} for i in result['items']],
                   'periods': [[p[k] for k in MONTH_FLOWS] for p in result['periods']],
                   'matches': sorted(manifest['matches']), 'match_reversals': sorted(manifest['match_reversals']),
                   'receivables': open_amounts})


def _invoices(s):
    return [InvoiceIssue.objects.get(pk=i['issue_id'], invoice__case=s.case) for i in s.payload['items'] if i['kind'] == 'receivable']


def _figures_of(run):
    """The figures of a stored calculation, from the calculation itself: the open amounts from the records it names."""
    ledger = run.manifest['receivables']
    applied = [row[0] for row in ledger['applied_corrections']]
    open_amounts = []
    for issue in _invoices(run.scenario):
        allocated = CashAllocation.objects.filter(pk__in=ledger['allocations'], issue=issue).exclude(
            Q(cashreversal__pk__in=ledger['reversals']) | Q(lot__cashreversal__pk__in=ledger['reversals']))
        with localcontext() as ctx:
            ctx.prec = 512
            face = corrections.adjusted_face(issue, InvoiceCorrectionAcceptance.objects.filter(pk__in=applied, correction__issue=issue))
        open_amounts.append([issue.pk, number(amount_sum([face, -amount_sum(a.amount for a in allocated)]))])
    return _figures(run.manifest, run.result, open_amounts)


def _figures_now(run):
    manifest, result = calculate(run.scenario, receivables_as_of=run.manifest['receivables']['as_of'])
    return _figures(manifest, result, [[x.pk, number(cash.open_amount(x))] for x in _invoices(run.scenario)])


@observed_fact
def approval_stands(run):
    """The latest review approves this exact calculation, and nothing it says has changed. Not who holds which role today, rule
    versions, our own version or the rest of the receivables ledger. Never use it to send anything: `approved` is for that."""
    r = latest_review(run)
    if not r or r.verdict != 'approve' or r.snapshot.get('run_hash') != run.sha256:
        return False
    from . import forecast_gaps
    try:
        if _revised(run.scenario):
            return False
        check_sources(run)
        if not _same_gaps(signed_for(r), forecast_gaps.missing(run)):
            return False
        try:
            signed = _figures_of(run)
        except KeyError:
            # A calculation too old to give its figures is held to the strict check.
            approved(run)
            return True
        return signed == _figures_now(run)
    except (ValidationError, PermissionDenied):
        return False


def approve_again(run):
    """None unless the approval stands and sending would still be refused; then why, in plain words."""
    try:
        approved(run)  # first: when it may be sent, the figures need not be worked out again
    except (ValidationError, PermissionDenied):
        if not approval_stands(run):
            return None
        if lost := _lost_access(run):
            return lost
        if current_start(run.result['as_of']):
            return APPROVE_AGAIN
        last = approve_by(run.result['as_of'])
        return ('It can’t be sent: someone’s access, a Setup rule or other finance records changed since it was approved, and the '
                f'last day to approve it again was {last.day} {last:%B %Y}.')
    return None


def _lost_access(run):
    """Why approving again cannot help, or None: whoever saved the forecast may no longer do so, or whoever worked out the calculation it
    would sign may not."""
    try:
        require(run.scenario.actor, run.case, 'finance.forecast.capture')
    except PermissionDenied:
        return GIVE_ACCESS_BACK
    try:
        saved = _afresh(run)
    except (ValidationError, PermissionDenied):
        return None
    try:
        if saved.pk:
            require(saved.actor, run.case, 'finance.forecast.calculate')
        return None
    except PermissionDenied:
        return SAVE_AGAIN


def _afresh(run):
    """The calculation approving again would sign: the saved one its records give today, or a new one, not saved and by nobody yet."""
    manifest, result = calculate(run.scenario)
    saved = ForecastRun.objects.filter(scenario=run.scenario, sha256=digest({'manifest': manifest, 'result': result})).first()
    return saved or ForecastRun(case=run.case, scenario=run.scenario, manifest=manifest, result=result)


@observed_fact
def fresh_gaps(run):
    """(what approving again would sign as not in, why it may not be approved, who worked that calculation out or None when a new one
    would be made), all from one calculation worked out afresh, as `for_approval_again` does. All None when it cannot be worked out."""
    from . import forecast_gaps
    try:
        fresh = _afresh(run)
        return forecast_gaps.missing(fresh), forecast_gaps.hold(fresh), fresh.actor_id
    except (ValidationError, PermissionDenied):
        return None, None, None


@transaction.atomic
def for_approval_again(preparer, run, expected, shown=None):
    """(calculation, case revision) to approve again: this one, or, when records or rules moved on without moving a figure, a new
    calculation of the same forecast, made in the preparer's name so the reviewer stays a different person. Nothing is redrafted.
    `shown` is the keys of what the page listed as not in; without it, the list the earlier approval was signed with is what was seen."""
    from . import forecast_gaps
    why = approve_again(run)
    if not why:
        return run, expected
    if why in NEEDS_ACCESS:
        raise ValidationError(why)
    fresh = run
    try:
        ensure_current(run)
    except (ValidationError, PermissionDenied):
        fresh = prepare(preparer, run.case_id, run.scenario_id, expected)
        if _figures_of(fresh) != _figures_of(run):
            raise ValidationError('The figures changed since the approval. Save the forecast again for a new review.')
        expected = type(run.case).objects.values_list('revision', flat=True).get(pk=run.case_id)
    if shown is None:
        shown = [g['key'] for g in forecast_gaps.signed(run)[1]]
    if set(shown) != {g['key'] for g in forecast_gaps.missing(fresh)}:
        raise ValidationError(GAPS_CHANGED)
    return fresh, expected


def check_sources(run):
    observed_check(('forecast.check-sources',run.pk,run.scenario_id,subject_scope()),lambda:_check_sources(run))

def _check_sources(run):
    from .month_forecast import opening_changed
    if opening_changed(run.scenario):
        raise ValidationError('The balances in the books changed. Prepare the forecast from the corrected reading.')
    from apps.workflows.finance_forecast_records import saved_changes
    for change in saved_changes(run.scenario):
        key, rows = ('key', 'items') if 'key' in change else ('account', 'openings')
        source = next((row for row in run.scenario.payload[rows] if row[key] == change[key]), None)
        if not source or any(source[k] != change[k] for k in ('amount', 'expected_on') if k in change):
            raise ValidationError('Save the forecast changes again to include them in a new calculation.')


def current(run):
    """An approved calculation stays current while its inputs do; before approval the freshness checks apply."""
    if not approval_stands(run):ensure_current(run)

def own_record(actor,case,run):
    """The forecast's own calculation as the record a review rests on, kept once per exact result; no one has to make it by hand."""
    from apps.core.models import Evidence
    body=json.dumps({'forecast_run':run.pk,'scenario':run.scenario.reference,'revision':run.scenario.number,'status':run.result['status'],'sha256':run.sha256},sort_keys=True)
    sha=hashlib.sha256(body.encode()).hexdigest()
    found=Evidence.objects.filter(case=case,kind='forecast_review',sha256=sha).order_by('pk').first()
    if found:return found
    version=(Evidence.objects.filter(case=case,kind='forecast_review').aggregate(v=Max('version'))['v'] or 0)+1
    record=Evidence.objects.create(case=case,kind='forecast_review',version=version,body=body,source='psl:forecast-run/'+str(run.pk),sha256=sha,created_by=actor)
    event(actor,case,'evidence.added',evidence=record.pk,kind='forecast_review',version=version,sha256=sha);return record

@transaction.atomic
def review(actor,case_id,run_id,role,verdict,evidence_id,reason,expected):
    case=lock_case(actor,case_id,'finance.forecast.review',expected);list(Grant.objects.select_for_update().filter(case=case));run=exact(case,ForecastRun,run_id);note(reason)
    require(actor,case,'finance.read')
    if verdict not in ['approve','return','reject']:raise ValidationError('Choose exact review verdict')
    # Only an approval needs a current calculation; a held or out-of-date one can still be returned or rejected.
    snapshot=review_snapshot(run) if verdict=='approve' else {'run_hash':run.sha256}
    if verdict=='approve':
        from . import forecast_gaps
        held=forecast_gaps.hold(run)
        if held:raise ValidationError(held)
    authority=review_authority(actor,case,'forecast_rollover' if run.scenario.parent_id else 'forecast',role,verdict,run.actor_id)
    if verdict=='approve':
        from .coordinator_operations_cash import receive_forecast_sources
        receive_forecast_sources(run,actor)
    r=ForecastReview.objects.create(run=run,snapshot=snapshot,role=role,verdict=verdict,authority=authority,evidence=subject(case,evidence_id,'forecast_review') if evidence_id is not None else own_record(actor,case,run),reason=reason,actor=actor)
    event(actor,case,'forecast.reviewed',review=r.pk,run=run.pk,verdict=verdict)
    if verdict=='approve':
        missing=forecast_gaps.missing(run)
        event(actor,case,SIGNED,review=r.pk,inputs=approval_inputs(run.scenario, run=run),provisional=bool(missing),not_in=missing)
    bump(case);return r

def review_authority_matches(current, recorded):
    key = 'D05.decision_action_matrix'
    return {name: pin for name, pin in current.items() if name != key} == {
        name: pin for name, pin in recorded.items() if name != key}


def approved(run,current=True):
    return copy(observed_value(('forecast.approved',run.pk,run.sha256,current,subject_scope()),lambda:_approved(run,current)))

def _approved(run,current):
    r=latest_review(run)
    if not r or r.verdict!='approve':raise ValidationError('Exact configured human forecast approval is required')
    if not current:
        if r.snapshot.get('run_hash')!=run.sha256:raise ValidationError('Historical forecast review does not identify exact run')
        return r
    require(r.actor,run.case,'finance.read')
    require(r.actor,run.case,'finance.forecast.review')
    auth=review_authority(r.actor,run.case,'forecast_rollover' if run.scenario.parent_id else 'forecast',r.role,r.verdict,run.actor_id)
    if not review_authority_matches(auth,r.authority):raise ValidationError('Forecast review authority changed')
    signed = signed_for(r)
    if signed:
        check_sources(run)
        require(run.actor, run.case, 'finance.forecast.calculate')
        require(run.scenario.actor, run.case, 'finance.forecast.capture')
        if (r.snapshot.get('run_hash') != run.sha256 or
                ForecastScenario.objects.filter(case=run.case, reference=run.scenario.reference, number__gt=run.scenario.number).exists()
                or signed['inputs'] != approval_inputs(run.scenario, run=run)):
            raise ValidationError('The forecast’s records changed after this was approved. Approve the updated forecast.')
    elif r.snapshot!=review_snapshot(run):raise ValidationError('Exact current forecast review is stale')
    # Re-evaluate the signed calculation, never silently upgrade an older
    # signature or replace its disclosure with a newly computed one.
    from . import forecast_gaps
    held = forecast_gaps.hold(run)
    if held:
        raise ValidationError(held)
    if not _same_gaps(signed, forecast_gaps.missing(run)):
        raise ValidationError('The gaps on this forecast need a new review before it can be used.')
    return r

def _norm_actual(payload):
    out = dict(payload)
    if isinstance(out.get('occurred_on'), str):
        try:
            out['occurred_on'] = date.fromisoformat(out['occurred_on']).isoformat()
        except ValueError:
            pass
    return out


@transaction.atomic
def capture_actual(actor,case_id,evidence_id,expected,lot_id=None):
    case=lock_case(actor,case_id,'finance.forecast.actual',expected);list(Grant.objects.select_for_update().filter(case=case));require(actor,case,'finance.read');e=subject(case,evidence_id,'forecast_actual');v=parse_actual(e.body)
    if day(v['occurred_on'])>timezone.localdate():raise ValidationError('Actual transaction date cannot be future')
    lot=CashVerification.objects.filter(pk=lot_id,receipt__case=case).first() if lot_id else None
    if lot_id:
        if not lot or CashReversal.objects.filter(lot=lot).exists():raise ValidationError('Select a current active verified cash lot')
        value=cash.lot_payload(lot)
        received = parse_datetime(value['received_at'])
        if not received or not timezone.is_aware(received):
            raise ValidationError('Verified cash requires a receipt time with a timezone')
        received_on = timezone.localtime(received).date().isoformat()
        dimensions = {'source': value['source'], 'transaction': value['transaction_ref'],
                      'currency': value['currency'], 'direction': 'inflow', 'occurred_on': received_on}
        # Compare money numerically; formatting does not create a different transaction.
        if (any(v[key] != fact for key, fact in dimensions.items())
                or v['amount'] is None or decimal(v['amount']) != lot.amount):
            raise ValidationError('Actual statement differs from exact verified cash lot')
    old=ForecastActual.objects.filter(case=case,source=v['source'],transaction=v['transaction']).order_by('-pk').first()
    predecessor=None
    if old:
        old_norm = _norm_actual(old.payload)
        if old_norm==v and old.lot_id==(lot.pk if lot else None):return old
        completing = (not lot and not old.lot_id and old.payload['amount'] is None
                      and v['amount'] is not None and not actual_available(old))
        replacing_lot = (lot and old.lot_id and lot.successor_id and lot.successor.parent_id == old.lot_id
                         and CashReversal.objects.filter(lot=old.lot).exists())
        if not (completing or replacing_lot):
            raise ValidationError('Actual source transaction already captured with different facts; investigate')
        if any(v[k]!=old_norm[k] for k in ['entity','account','currency','basis','source','transaction','direction','occurred_on']):raise ValidationError('Corrected cash actual preserves original dimensions')
        predecessor=old
    r=ForecastActual.objects.create(case=case,source=v['source'],transaction=v['transaction'],payload=v,evidence=e,lot=lot,supersedes=predecessor,actor=actor)
    event(actor,case,'forecast.actual_reported',actual=r.pk,verified_lot=lot_id);bump(case);return r

@transaction.atomic
def verify_actual(actor,case_id,actual_id,role,evidence_id,expected):
    case=lock_case(actor,case_id,'finance.forecast.actual_verify',expected);list(Grant.objects.select_for_update().filter(case=case));r=exact(case,ForecastActual,actual_id);c,m=method(case)
    require(actor,case,'finance.read')
    proof=subject(case,evidence_id,'forecast_actual_verification')
    if ForecastActual.objects.filter(supersedes=r).exists():
        raise ValidationError('Select the current actual for verification.')
    if r.lot_id:raise ValidationError('Existing verified cash lot is already the actual source; no second attestation')
    if role not in m['actual_roles']:raise PermissionDenied('Configured actual verifier role/separation is required')
    # 19 Dec 2026: the current Finance Lead may verify an actual she reported; the verification records it.
    own=finance_lead_self_review(actor,case,[r.actor_id],m['distinct_actual_reporter'],'Configured actual verifier role/separation is required') if role=='Finance' else {}
    if not own and m['distinct_actual_reporter'] and r.actor_id==actor.pk:raise PermissionDenied('Configured actual verifier role/separation is required')
    if r.payload['amount'] is None or parse_actual(proof.body)!=_norm_actual(r.payload):raise ValidationError('Known exact actual verification statement is required')
    precise(r.payload['amount'],m);auth=dict(decision_authority(actor,case,role),**{METHOD:c.pk},**own)
    result,created=ForecastActualVerification.objects.get_or_create(actual=r,defaults={'evidence':proof,'authority':auth,'actor':actor})
    if created:event(actor,case,'forecast.actual_verified',actual=r.pk,verification=result.pk);bump(case)
    return result

@transaction.atomic
def match(actor,case_id,scenario_id,item_key,actual_id,amount,operation_key,evidence_id,expected):
    case=lock_case(actor,case_id,'finance.forecast.match',expected);list(Grant.objects.select_for_update().filter(case=case));s=exact(case,ForecastScenario,scenario_id);a=exact(case,ForecastActual,actual_id);c,m=method(case)
    require(actor,case,'finance.read')
    if not isinstance(operation_key,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}',operation_key):raise ValidationError('Supply an exact match operation key')
    amount=decimal(amount,positive=True);precise(number(amount),m);root=root_of(s)
    old=ForecastMatch.objects.filter(case=case,operation_key=operation_key).first()
    if old:
        if (old.root_id,old.item_key,old.actual_id,old.amount)!=(root.pk,item_key,a.pk,amount):raise ValidationError('Match operation key reused with changed facts')
        return old
    item=next((i for i in s.payload['items'] if i['key']==item_key),None)
    if not item or not actual_available(a) or a.payload['amount'] is None:raise ValidationError('Select exact remaining forecast item and verified actual')
    if any(s.payload[k]!=a.payload[k] for k in ['entity','currency','basis']) or a.payload['direction']!=direction(item) or a.payload['account'] not in s.payload['coverage']['accounts']:raise ValidationError('Actual dimensions/direction/account do not match scenario')
    if date.fromisoformat(a.payload['occurred_on'])<day(root.payload['as_of']):raise ValidationError('Actual predates original forecast cut-off; opening double-count risk')
    remaining=residual(s,item)
    with localcontext() as ctx:
        ctx.prec=512
        capacity=decimal(a.payload['amount'])-sum((r.amount for r in active_matches().filter(actual=a)),Decimal(0))
    if remaining is None or amount>remaining or amount>capacity:raise ValidationError('Match exceeds known forecast or actual capacity')
    if m['matching']=='exact_only' and (amount!=remaining or amount!=capacity):raise ValidationError('Configured matching requires exact full settlement')
    proof=subject(case,evidence_id,'forecast_match')
    r=ForecastMatch.objects.create(case=case,root=root,item_key=item_key,actual=a,amount=amount,operation_key=operation_key,evidence=proof,authority={METHOD:c.pk},actor=actor)
    event(actor,case,'forecast.actual_matched',match=r.pk,actual=a.pk,item=item_key);bump(case);return r

@transaction.atomic
def unmatch(actor,case_id,match_id,evidence_id,reason,expected):
    case=lock_case(actor,case_id,'finance.forecast.match',expected);list(Grant.objects.select_for_update().filter(case=case));note(reason)
    require(actor,case,'finance.read')
    match=exact(case,ForecastMatch,match_id);c,m=method(case);proof=subject(case,evidence_id,'forecast_match')
    r,created=ForecastMatchReversal.objects.get_or_create(match=match,defaults={'evidence':proof,'authority':{METHOD:c.pk,'method':m['match_reversal']},'reason':reason,'actor':actor})
    if created:event(actor,case,'forecast.match_reversed',match=match.pk,reversal=r.pk);bump(case)
    return r

@transaction.atomic
def prioritize(actor,case_id,run_id,role,reference,description,owner_id,due_at,evidence_id,reason,expected):
    case=lock_case(actor,case_id,'finance.forecast.prioritize',expected);list(Grant.objects.select_for_update().filter(case=case));run=exact(case,ForecastRun,run_id);review=approved(run)
    require(actor,case,'finance.read')
    authority=review_authority(actor,case,'forecast_priority',role,'approve',run.actor_id)
    if owner_id is None or due_at is None:raise ValidationError('Forecast follow-up requires an explicit accountable owner and deadline')
    proof=subject(case,evidence_id,'forecast_review')
    from apps.pmo.meetings import create_action
    from .models import ForecastPriority
    from apps.workflows.native_stations import receive_advice
    receive_advice('F40',review,actor,case=case)
    item=create_action(actor,case.pk,reference,description,owner_id,due_at,proof.pk,reason,case.revision)
    binding=ForecastPriority.objects.create(review=review,action=item,authority=authority)
    event(actor,case,'forecast.priority_recorded',priority=binding.pk,review=review.pk,action_item=item.pk,execution_authorized=False);return binding
