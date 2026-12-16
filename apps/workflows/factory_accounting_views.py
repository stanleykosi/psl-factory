from django.core.exceptions import ValidationError,PermissionDenied
from django.utils import timezone
from apps.core.read_observation import read_observation
from apps.finance import accounts_stations
from apps.finance.models import FinanceRun, FinanceReview
from . import factory as runtime,factory_accounting as service
from .models import HumanTask

REVIEW_LABELS = {'source': 'the trial-balance source', 'mapping': 'the mapping rule', 'allocation': 'the allocation rule',
                 'formula': 'the formula rule', 'adjustment': 'the reporting adjustment', 'output': 'the prepared accounting report'}
REVIEW_STATIONS = (
    ('source', 'Trial-balance source'), ('mapping', 'Mapping rules'), ('allocation', 'Allocation rules'),
    ('formula', 'Formula rules'), ('adjustment', 'Reporting adjustments'), ('output', 'Prepared output'),
)


@read_observation
def station_review(actor, work):
    """Station forms only need the publication gate, without building every task and recovery action."""
    runtime.access(actor, work.case, envelope=service.DEFINITION)
    if not set(accounts_stations.BUILT).issubset(accounts_stations.progress(work)):
        return {}
    try:
        _, value = runtime.profile(work, recovery=True)
        return {'state': service.snapshot(work, value, reader=actor)[0]}
    except (ValidationError, PermissionDenied):
        return {}


@read_observation
def presentation(actor,work,*,include_progress=False):
    from apps.agents.factory_coordinator import decorate
    return decorate(actor,work,_presentation(actor,work,include_progress=include_progress))

def _presentation(actor,work,*,include_progress=False):
    runtime.access(actor,work.case,envelope=service.DEFINITION)
    def permitted(action):
        try:runtime.access(actor,work.case,action,service.DEFINITION);return True
        except PermissionDenied:return False
    tasks=list(HumanTask.objects.filter(case=work.case,kind='factory_accounting_review',context__work=work.pk).select_related('claimed_by').order_by('pk'))
    from .factory_execution import available_actor
    execution_owner=available_actor(work)
    value=None;observed=None;finding='';current=False;planning_ready=False;formula=None;options=[];jobs=[]
    try:
        _,value=runtime.profile(work,recovery=True);observed,latest,missing,stale,_,jobs=service.snapshot(work,value,reader=actor);current=True
        if work.status!='verified':options,_=service.eligible(work,value,observed,latest,missing,stale,tasks,jobs)
        formula=FinanceRun.objects.filter(pk=observed['formula']).first()
    except (ValidationError,PermissionDenied):finding='Review the current execution settings and source permissions before continuing.'
    if current:
        if execution_owner is None:finding='A current execution owner is required before further agent work. Existing Finance decisions remain available to authorised reviewers.'
        else:
            try:runtime.profile(work);planning_ready=True
            except (ValidationError,PermissionDenied):finding='Choose how this work will be coordinated before further agent work. Existing Finance decisions remain available to authorised reviewers.'
    for task in tasks:
        task.exact_review=task.can_claim=task.can_decide=False;task.verdicts=[]
        task.label = 'Review ' + REVIEW_LABELS.get(task.context.get('purpose'), 'Finance evidence')
        if not current or task.status != 'open':
            continue
        try:
            _, review_packet = service.matching_review_task(work, task, value, observed)
            task.exact_review=True
            candidate = next((row for row in review_packet['candidates'] if row['id'] == actor.pk), None)
        except (ValidationError,PermissionDenied):continue
        if candidate:
            task.can_claim=task.claimed_by_id is None;task.can_decide=task.claimed_by_id==actor.pk;task.verdicts=list(candidate['decisions'])
    actionable=[t for t in tasks if t.can_claim or t.can_decide]
    waiting=[t for t in tasks if t.status=='open']
    status={'ready':'Ready to continue','waiting':'Work in progress','verified':'Verified','configuration_needed':'Configuration needed',
        'owner_needed':'Owner needed','blocked':'Accounting inputs need review','waiting_effect':'Report result uncertain','cancelled':'Cancelled','followup_needed':'Source-owned follow-up needed'}.get(work.status,'Check required')
    can_advance=current and planning_ready and bool(options) and permitted('factory.execute') and (execution_owner and actor.pk==execution_owner.pk or permitted('factory.manage')) and not work.cancel_requested and not (work.lease_until and work.lease_until>timezone.now()) and work.status not in ['verified','cancelled','followup_needed','configuration_needed','owner_needed','blocked','waiting_effect']
    owner='Unassigned';next_action='Continue eligible accounting work' if can_advance else 'Inspect current native sources and the permitted next action'
    if actionable:
        status='Awaiting Finance decision';owner=actor.get_full_name() or actor.username;next_action='Review the exact source, rule or accounting output'
    elif waiting:
        status='Awaiting Finance decision';claimed=next((t.claimed_by for t in waiting if t.claimed_by_id),None)
        owner=(claimed.get_full_name() or claimed.username) if claimed else 'Unassigned';next_action='Wait for a currently authorised Finance reviewer'
    elif can_advance:owner=execution_owner.get_full_name() or execution_owner.username
    if not current and finding:
        status='Execution rules need review';next_action='Review current source and execution rules before further work'
    elif not planning_ready and not waiting:
        status='Execution owner needs review' if execution_owner is None else 'Work coordination needs setup'
        next_action='Review execution authority before continuing' if execution_owner is None else 'Choose how this work will be coordinated'
    changed=False; verified_report=None
    if work.status=='verified':
        owner='No action required';next_action='Inspect the reviewed report and native recipient receipts'
        try:verified_report=service.verified(work,value,observed)
        except (ValidationError,PermissionDenied,TypeError):
            changed=True;status='Published report needs review';next_action='Review changed source or authority; earlier publication remains in the history'
    if work.cancel_requested or work.status in ['cancelled','followup_needed']:
        can_advance=False
        for task in tasks:task.can_claim=task.can_decide=False
        actionable=[]
    adoption=None
    if permitted('factory.manage') and permitted('policy.activate') and not work.cancel_requested and work.status not in ['verified','cancelled','followup_needed']:
        from apps.policy.services import resolve,reference_values
        resolved=resolve('OPS.factory_accounting_execution',work.case)
        if resolved.status=='ACTIVE' and work.policy_id and resolved.configuration.pk!=work.policy_id:
            proposal=reference_values(resolved.configuration)[0]
            if proposal['enabled']:adoption={'id':resolved.configuration.pk,'revision':resolved.configuration.revision,'effective_allowance':min(work.budget_limit,proposal['max_tokens'])}
    blocker=finding or work.finding
    if blocker.startswith('['):blocker='Review the recorded exception and current settings before continuing.'
    can_reassess = (permitted('factory.execute') and permitted('finance.source') and not work.cancel_requested
                    and work.status not in ('cancelled', 'waiting_effect')
                    and not (work.lease_until and work.lease_until > timezone.now())
                    and not service.PublicationJob.objects.filter(publication__factory_work=work,
                        status__in=('pending', 'unknown', 'leased', 'held')).exists())
    source_followup = work.status == 'followup_needed' and not work.cancel_requested
    if source_followup:
        next_action = ('Review the returned report and recheck the source records' if can_reassess
                       else 'Wait for a source owner to check the returned report')
    delivery_due = service.PublicationJob.objects.filter(publication__factory_work=work).filter(
        service.Q(status='unknown') | service.Q(status='leased', lease_until__lte=timezone.now())).exists()
    can_reconcile = (delivery_due and permitted('factory.execute') and permitted('document.publish')
                     and (execution_owner and actor.pk == execution_owner.pk or permitted('factory.manage'))
                     and not (work.lease_until and work.lease_until > timezone.now()))
    if delivery_due and work.status not in ('verified', 'cancelled', 'followup_needed'):
        status = 'Report delivery uncertain'
        can_advance = False
        next_action = ('Check the original report receipts' if can_reconcile
                       else 'Wait for an authorised person to check the original report receipts')
    setup = accounting_setup(work, observed, value, permitted('policy.read')) if current else None
    if setup and work.status=='configuration_needed' and not waiting:
        status='Setup needed';next_action='Check the missing Finance settings.'
    progress = accounting_progress(work, observed, options, jobs) if include_progress and current else None
    return {'work':work,'state':status,'next_action':next_action,'owner':owner,'needs_me':bool(actionable) or can_advance or can_reconcile or (source_followup and can_reassess),
        'department_wait':bool(actionable),'tasks':tasks,'jobs':[],'can_advance':can_advance,'can_cancel':permitted('factory.manage') and work.status not in ['verified','cancelled','followup_needed'],
        'can_reconcile':can_reconcile,
        'can_reassess':can_reassess,
        'readiness_changed':changed,'blocker':blocker,'profile_available':value is not None,'adoption':adoption,
        'coordination_needed':current and not planning_ready and execution_owner is not None,'execution_owner_needed':current and execution_owner is None,'can_configure_coordination':permitted('policy.configure'),
        'accounting':{'state':observed,'formula':formula,'value':value,'progress':progress,'setup':setup,'stations':accounts_stations.progress(work),
                      'verified_report':verified_report},'evidence_as_of':work.updated_at}


def accounting_setup(work, state, value, can_read_rules):
    if not state['mapping']:
        return None
    missing = []
    if 'statement_contract_id' in value and value['statement_contract_id'] is None:
        missing.append('Statement contract')
    if value['allocation_mode'] == 'company_and_bu' and value['bu_metrics'] is None:
        missing.append('Business-unit metrics')
    if not missing:
        return None
    account_map = state['policies'].get('D06.account_bu_maps',{})
    return {'missing':missing,'mapping_revision':account_map['revision'] if account_map.get('status')=='ACTIVE' else None,
            'hold': work.status=='configuration_needed',
            'rules_url':'/setup/rules/finance' if can_read_rules else None}


def review_stations(work, state, tasks):
    exact = state.get('reviews', [])
    current_ids = [item['review']['id'] for item in exact if item['review']['id']]
    decisions = FinanceReview.objects.filter(case=work.case,pk__in=current_ids).select_related('actor').only(
        'actor__first_name','actor__last_name','actor__username','created_at','evidence_id')
    decision_by_id = {row.pk:row for row in decisions}
    open_targets = {(task.context.get('purpose'),task.context.get('packet',{}).get('target')):task
                    for task in tasks if task.exact_review}
    stations = []
    for purpose, label in REVIEW_STATIONS:
        subjects = []
        for item in exact:
            if item['purpose'] != purpose:
                continue
            review = item['review']
            task = open_targets.get((purpose,item['id']))
            if review['valid']:
                status='Approved'
            elif task and (task.can_claim or task.can_decide):
                status='Needs your review'
            elif task:
                status='Waiting for a reviewer'
            elif review['verdict'] in {'return','reject','revoke'}:
                status={'return':'Returned','reject':'Rejected','revoke':'Withdrawn'}[review['verdict']]
            elif review['id']:
                status='Decision needs recheck'
            else:
                status='Review not yet open'
            subjects.append({'status':status,'subject':item['id'],'decision':decision_by_id.get(review['id'])})
        stations.append({'label':label,'subjects':subjects,'unavailable':'After calculation' if purpose=='output' else 'Not yet due'})
    return stations


def accounting_progress(work, observed, options, jobs):
    from .factory_progress import current_plan_step

    if work.status == 'verified':
        return None
    now = timezone.now()
    unresolved = [job for job in jobs if job.status in ('pending', 'unknown', 'leased', 'held')]
    if any(job.status == 'unknown' or job.status == 'leased' and
           (job.lease_until is None or job.lease_until <= now) for job in unresolved):
        return {'label': 'Delivery is uncertain. Check the original report receipts.', 'watching': False}
    if any(job.status == 'held' for job in unresolved):
        return {'label': 'Report delivery needs recovery.', 'watching': False}
    if any(job.status == 'leased' for job in unresolved):
        return {'label': 'Report delivery is in progress.', 'watching': True}
    if unresolved:
        return {'label': 'The report is queued for delivery.', 'watching': True}

    labels = {'ACT04': 'Investigating the accounting sources.', 'ACT08': 'Calculating the accounting figures.',
              'ACT09': 'Drafting the accounting report.', 'ACT13': 'Verifying the report receipts.'}
    label = labels.get(current_plan_step(work, observed['hash'], options))
    return {'label': label, 'watching': True} if label else None
