from apps.pmo import rfp_fresh_intake
from uuid import uuid4
from urllib.parse import urlencode
from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError,PermissionDenied
from django.utils import timezone
from django.db.models import OuterRef, Q, Subquery
from apps.identity.models import Grant
from apps.core.models import Evidence, Case
from apps.core.read_observation import observed_value, read_observation
from apps.core.evidence_access import public_evidence
from apps.core.presentation import readable, workspace_name
from apps.core.workbench import granted,active
from apps.finance.models import BillingCoverage, Handoff, InvoiceJob, InvoiceDelivery
from apps.policy.factory_validators import COMPONENT
from apps.policy.services import active_component, reference_values, resolve
from .models import FactoryWork,HumanTask
from . import factory as d
from .factory_progress_views import StartWithBackground
from .factory_definitions import DEFINITIONS,definition

QUEUES={'needs_me':'Needs my attention','waiting':'Waiting on others','mine':'Started by me','active':'Active work','decisions':'Decisions','exceptions':'Exceptions','unassigned':'Unassigned','verified':'Verified outcomes'}


def work_queue_params(values, *, work=None):
    queue = values.get('queue', 'needs_me')
    params = {'queue': queue if queue in QUEUES else 'needs_me', 'q': values.get('q', '').strip()[:120]}
    line = values.get('line', '')
    if line in DEFINITIONS and (work is None or line == work.definition):
        params['line'] = line
    return params

# Discovery only: native forms and services still validate the exact project/action.
# D-217 (2 Dec 2026): each line shows its design name (the definition's title) and a short "when you use it" hint, in
# department order: Pre-sale, PMO, Delivery, Finance, HR. Received bids (Pre-sale) come first, from intake_catalogue.
INTAKES=(
    ('rfp-response/v1',DEFINITIONS['rfp-response/v1']['title'],'Answer a logged bid',('factory.start','rfp.read','evidence.add')),
    ('engagement/v1',DEFINITIONS['engagement/v1']['title'],'Log a new client engagement',('factory.start','engagement.read','engagement.capture')),
    ('commercial/v1',DEFINITIONS['commercial/v1']['title'],'Cost and price the work',('factory.start','commercial.prepare','costing.read','costing.source.read')),
    ('planning/v1',DEFINITIONS['planning/v1']['title'],'After an engagement is logged',('planning.read','factory.start')),
    ('pmo-issues/v1',DEFINITIONS['pmo-issues/v1']['title'],'Log and chase an issue',('factory.start','issue.read','evidence.add')),
    ('pmo-minutes/v1',DEFINITIONS['pmo-minutes/v1']['title'],'After a meeting',('factory.start','meeting.read','evidence.add')),
    ('pmo-escalation/v1',DEFINITIONS['pmo-escalation/v1']['title'],'When an issue needs escalating',('factory.start','issue.read','evidence.add')),
    ('pmo-weekly-report/v1',DEFINITIONS['pmo-weekly-report/v1']['title'],'Friday report for a client',('factory.start','report.read','evidence.add')),
    ('pmo-leadership-report/v1',DEFINITIONS['pmo-leadership-report/v1']['title'],'Tuesday or monthly leadership update',('factory.start','report.read','evidence.add')),
    ('pmo-change/v1',DEFINITIONS['pmo-change/v1']['title'],'Add or change a module',('factory.start','change.read','evidence.add')),
    ('pmo-emergency/v1',DEFINITIONS['pmo-emergency/v1']['title'],'Urgent fix in production',('factory.start','emergency.read','evidence.add')),
    ('delivery-release/v1',DEFINITIONS['delivery-release/v1']['title'],'Before a release goes out',('factory.start','delivery.read','evidence.add')),
    ('delivery-hypercare/v1',DEFINITIONS['delivery-hypercare/v1']['title'],'Watch a release after launch',('factory.start','delivery.read','evidence.add')),
    ('delivery-go-live/v1',DEFINITIONS['delivery-go-live/v1']['title'],'Client signs off go-live',('factory.start','delivery.read','evidence.add')),
    ('delivery-handover/v1',DEFINITIONS['delivery-handover/v1']['title'],'Hand the product to Support',('factory.start','delivery.read','evidence.add')),
    ('delivery-archive/v1',DEFINITIONS['delivery-archive/v1']['title'],'File the project records',('factory.start','delivery.read','evidence.add')),
    ('delivery-closure/v1',DEFINITIONS['delivery-closure/v1']['title'],'Close a finished project',('factory.start','delivery.read','evidence.add')),
    ('pmo-finance/v1',DEFINITIONS['pmo-finance/v1']['title'],'From a completed milestone',('finance.read','factory.start')),
    ('finance-ledger/v1',DEFINITIONS['finance-ledger/v1']['title'],'Check a ledger transaction',('factory.start','ledger.read','ledger.private.read','finance.read','evidence.add')),
    ('finance-schedules/v1',DEFINITIONS['finance-schedules/v1']['title'],'Month-end income schedules',('factory.start','schedules.read','finance.read','evidence.add')),
    ('finance-ppe/v1',DEFINITIONS['finance-ppe/v1']['title'],'Month-end fixed assets',('factory.start','ppe.read','finance.read','evidence.add')),
    ('finance-forecast/v1',DEFINITIONS['finance-forecast/v1']['title'],'Forecast cash for coming months',('factory.start','finance.read','evidence.add')),
    ('finance-accounts/v1',DEFINITIONS['finance-accounts/v1']['title'],'Month-end management accounts',('factory.start','finance.read','finance.calculate','evidence.add')),
    ('finance-bu/v1',DEFINITIONS['finance-bu/v1']['title'],'Totals by business unit',('factory.start','bu.read','bu.private.read','evidence.add')),
    ('finance-payroll/v1',DEFINITIONS['finance-payroll/v1']['title'],'Monthly payroll run',('factory.start','payroll.read','payroll.private.read','evidence.add')),
)
DEPARTMENTS=('Pre-sale','PMO','Delivery','Finance','HR')
LINE_DEPARTMENT={
    rfp_fresh_intake.LINE:'Pre-sale',
    'rfp-response/v1':'Pre-sale',
    'engagement/v1':'Pre-sale',
    'commercial/v1':'Pre-sale',
    'planning/v1':'Pre-sale',
    'pmo-issues/v1':'PMO',
    'pmo-minutes/v1':'PMO',
    'pmo-escalation/v1':'PMO',
    'pmo-weekly-report/v1':'PMO',
    'pmo-leadership-report/v1':'PMO',
    'pmo-change/v1':'PMO',
    'pmo-emergency/v1':'PMO',
    'delivery-release/v1':'Delivery',
    'delivery-hypercare/v1':'Delivery',
    'delivery-go-live/v1':'Delivery',
    'delivery-handover/v1':'Delivery',
    'delivery-archive/v1':'Delivery',
    'delivery-closure/v1':'Delivery',
    'pmo-finance/v1':'Finance',
    'finance-ledger/v1':'Finance',
    'finance-schedules/v1':'Finance',
    'finance-ppe/v1':'Finance',
    'finance-forecast/v1':'Finance',
    'finance-accounts/v1':'Finance',
    'finance-bu/v1':'Finance',
    'finance-payroll/v1':'HR',
}

def intake_catalogue():
    bid = {'definition': rfp_fresh_intake.LINE, 'title': 'Log a received bid',
           'description': 'When a bid document arrives', 'department': 'Pre-sale'}
    return [bid, *({'definition': name, 'title': title, 'description': description,
                    'department': LINE_DEPARTMENT[name]}
                   for name, title, description, _ in INTAKES)]


def intake_options(actor):
    from apps.identity.factory_access import startable_lines

    # D-217: only lines the person's base roles let them start; each still needs its actions on a project.
    lines = startable_lines(actor)
    available={}
    allowed = set()
    from apps.identity.factory_access import REMOVED_LINES
    for name, _, _, actions in INTAKES:
        if name in REMOVED_LINES or (lines is not None and name not in lines):
            continue
        if actions not in available:
            available[actions] = granted(actor, actions).filter(kind='project').exists()
        if available[actions]:
            allowed.add(name)
    if rfp_fresh_intake.available(actor).exists():
        allowed.add(rfp_fresh_intake.LINE)
    return [option for option in intake_catalogue() if option['definition'] in allowed]


def work_grant_scope(actor, *, include_native=False):
    """Grant-level discovery scope. Protected native records may narrow it further."""
    from apps.agents.department_context import work_definitions
    from apps.identity.factory_access import department_cases
    from apps.identity.models import Grant
    from apps.identity.pm_projects import managed_cases, within
    from apps.identity.services import visible_cases

    active(actor)
    scope=Q(pk__in=[])
    if include_native:
        from .native_station_access import candidates
        scope |= Q(pk__in=candidates(actor).values('pk'))
    for persona, role in [('tola', 'pmo-lead'), ('chidi', 'finance-lead')]:
        scope |= Q(definition__in=work_definitions(persona), case_id__in=department_cases(actor, role).values('pk'))
    scope |= Q(definition='pmo-leadership-report/v1', actor=actor,
               case_id__in=department_cases(actor, 'finance-lead', heads_only=True).values('pk'))
    from apps.identity.factory_access import CTO_LINES, PAYROLL_READ, ceo_cases, cto_cases, payroll_reader_cases

    # The CEO finds the work they started themselves; BU totals and payroll are never theirs to start.
    scope |= Q(actor=actor, case_id__in=ceo_cases(actor).values('pk')) & ~Q(
        definition__in=['finance-bu/v1', 'finance-payroll/v1'])
    # 3 Dec 2026: the CEO gives the last commercial approval, so she finds the costing work of her organisation's projects.
    scope |= Q(definition='commercial/v1', case_id__in=ceo_cases(actor).values('pk'))
    # 5 Dec 2026: Finance approves before the CEO, so the Finance Lead finds the costing work of her department's projects.
    scope |= Q(definition='commercial/v1', case_id__in=department_cases(actor, 'finance-lead', heads_only=True).values('pk'))
    # 3 Dec 2026: the CEO decides closure where a project names her Head of PMO, so she finds its closure work.
    scope |= Q(definition='delivery-closure/v1', case_id__in=ceo_cases(actor).values('pk'))
    # 9 Dec 2026 (Lines 11–12): the CEO reads leadership reports and decides emergency exceptions across her organisation.
    scope |= Q(definition__in=['pmo-leadership-report/v1', 'pmo-emergency/v1'], case_id__in=ceo_cases(actor).values('pk'))
    # 9 Dec 2026 (Line 18): Finance Lead confirms financial closure, so she finds closure work on her department's projects.
    scope |= Q(definition='delivery-closure/v1', case_id__in=department_cases(actor, 'finance-lead', heads_only=True).values('pk'))
    # 9 Dec 2026 (Lines 12–15): the CTO finds emergency and technical delivery work across her organisation.
    scope |= Q(definition__in=CTO_LINES, case_id__in=cto_cases(actor).values('pk'))

    scope |= Q(definition='finance-payroll/v1', case_id__in=payroll_reader_cases(actor, PAYROLL_READ).values('pk'))
    # 15 Dec 2026: a named recipient of a published BU report opens it to confirm receipt; the page shows the aggregate only.
    # Only when one work is opened (not in lists), so list pages cost no extra query.
    if include_native:
        from .factory_bu import recipient_work_ids
        scope |= Q(definition='finance-bu/v1', pk__in=recipient_work_ids(actor))
    # The invoice the Finance Lead assigned this person to prepare, and a PMO starter's own invoice on a project they run
    # (factory_preparers: Finance prepares it, the starter follows its progress).
    scope |= Q(definition='pmo-finance/v1', preparer=actor)
    scope |= Q(definition='pmo-finance/v1', actor=actor) & (
        Q(case_id__in=department_cases(actor, 'pmo-lead').values('pk')) | Q(case_id__in=managed_cases(actor)))
    explicit = visible_cases(actor)
    works = FactoryWork.objects.all() if include_native else FactoryWork.objects.exclude(definition='process-handoff/v1')
    if not explicit.exists():
        return works.filter(scope)
    by_actions = {}
    for name,spec in DEFINITIONS.items():
        actions=[spec['read'],'factory.read']+(['finance.read','ledger.private.read'] if name=='finance-ledger/v1' else [])+(['finance.read'] if name in ['finance-schedules/v1','finance-ppe/v1'] else [])
        by_actions.setdefault(frozenset(actions) - {'case.read', 'factory.read'}, []).append(name)
    grants = Grant.objects.filter(user=actor, active=True)
    managed = managed_cases(actor)
    legacy = Q(pk__in=[])
    for actions, names in by_actions.items():
        eligible = Q(definition__in=names)
        for action in sorted(actions):
            eligible &= Q(case_id__in=grants.filter(action=action).values('case_id'))
        if managed and not within(actions):
            # A project a PMO member manages counts only for lines read through PMO actions (pm_projects).
            eligible &= ~Q(case_id__in=managed)
        legacy |= eligible
    return works.filter(scope | (legacy & Q(case__in=explicit,
        case_id__in=grants.filter(action='factory.read').values('case_id'))))


def visible(actor, *, work_id=None, case_id=None, candidates=None):
    query=work_grant_scope(actor, include_native=work_id is not None).select_related('case','actor','invoice','source_head')
    if work_id is not None:
        query=query.filter(pk=work_id)
        native=query.filter(definition='process-handoff/v1').first()
        if native:
            from .native_stations import readable
            if not readable(actor,native):
                return query.none()
    if case_id is not None:
        query=query.filter(case_id=case_id)
    if candidates is not None:
        query = query.filter(pk__in=candidates)
    from apps.finance.fixed_charge import preparation_access
    from apps.finance.models import BillingPreparation

    protected = query.filter(preparation__kind='fixed_contract').order_by().values('preparation_id')
    inaccessible = []
    for preparation in BillingPreparation.objects.filter(pk__in=protected).select_related('case'):
        try:
            preparation_access(actor, preparation)
        except (PermissionDenied, ValidationError):
            inaccessible.append(preparation.pk)
    return query.exclude(preparation_id__in=inaccessible)


def decision_inbox_row(row):
    return not (row.get('review_needs_update') or row.get('review_ready')) and (
        row.get('department_wait') or any(task.status == 'open' and task.kind == 'factory_review' for task in row['tasks'])
    )


def exception_inbox_row(row, status):
    if status == 'verified':
        # 10 Dec 2026: a verified line stays verified when related records change later (see settled); only a correction is a fix
        return bool(row.get('correction_required'))
    if status in ('ready', 'waiting'):
        holds = ('correction_required', 'review_needs_update', 'adoption', 'coordination_needed',
                 'execution_owner_needed', 'source_instruction_needed', 'source_followup_needed',
                 'operation_followup_needed', 'outcome_selection_needed', 'held_publication_needs_operator')
        return (any(row.get(hold) for hold in holds) or any(d.uncertain_job(job) for job in row['jobs'])
                or row['state'] == 'Execution rules need review')
    return status in ('blocked', 'owner_needed', 'configuration_needed', 'waiting_effect', 'followup_needed') or any(
        d.uncertain_job(job) for job in row['jobs']
    )

CHANGED_AFTER_VERIFIED = {'pmo-minutes/v1': 'Actions changed after these minutes. Start new minutes if needed.'}
CHANGED_AFTER_VERIFIED_DEFAULT = 'Related records changed after this was verified. Start it again if a new version is needed.'

def settled(row):
    """10 Dec 2026: for lists and counts, a line whose work is verified stays verified when records related to it change later.

    The change is a plain note on the row, not a fix: the verified output is not counted as broken and nobody is asked to redo it.
    The work page keeps the changed-source finding."""
    work=row.get('work')
    if work is None or work.status!='verified' or not row.get('readiness_changed'):return row
    return {**row,'readiness_changed':False,'needs_me':False,'can_reassess':False,'state':CHANGED_AFTER_VERIFIED.get(work.definition,CHANGED_AFTER_VERIFIED_DEFAULT)}

def permitted(actor,work,action):
    try:d.access(actor,work.case,action,work.definition);return True
    except PermissionDenied:return False

@read_observation
def presentation(actor,work,*,focus=None,include_progress=False,queue=False):
    from apps.agents.factory_coordinator import decorate
    from .factory_preparers import decorate as preparation
    return decorate(actor,work,preparation(actor,work,_presentation(actor,work,focus=focus,include_progress=include_progress,queue=queue)))

LIST_ROW_SECONDS=60

def listed_presentation(actor,work,*,decision_marker=None):
    """presentation() for a queue or count row, remembered for a minute (reads only; the work page stays uncached).

    My work and its counts present up to 50 rows per poll, about a second each. The key holds the reader, the work
    item's revision and last change, and the reader's active grants and staff memberships, so any change to the work
    or to the reader's access rebuilds the row on the next read. Other records shown in a row may lag by up to a minute."""
    import hashlib
    from django.core.cache import cache
    from apps.identity.models import Grant, StaffMembership
    # The reader's access is the same for every row of one read, so a list or count asks for it once.
    access=observed_value(('listed-access',actor.pk),lambda:[
        list(Grant.objects.filter(user_id=actor.pk,active=True).order_by('pk').values_list('pk','case_id','action')),
        list(StaffMembership.objects.filter(user_id=actor.pk,active=True).order_by('pk').values_list('pk','case_id','team_id','mode','role'))])
    # A new delivery source, issue fix or report can change the decision before
    # the worker next updates its own revision.
    release = work.definition == 'delivery-release/v1'
    uses_project_sources = release or work.definition in ('pmo-weekly-report/v1', 'pmo-minutes/v1')
    source_revision = repr((work.case_id, work.case.revision, work.status, decision_marker)) if uses_project_sources else ''
    if work.definition == 'finance-schedules/v1':
        # A schedule's review changes neither the work's revision nor its time: its own id stops the card offering "Remind" after it.
        from apps.finance.schedule_models import ScheduleReview
        source_revision = repr(ScheduleReview.objects.filter(work__case_id=work.case_id, work__reference=(work.request or {}).get('reference'))
                               .order_by('-pk').values_list('pk', flat=True).first())
    key='work-row:'+hashlib.sha256('|'.join([str(actor.pk),str(work.pk),str(work.revision),source_revision,
        work.updated_at.isoformat() if work.updated_at else '',repr(access)]).encode()).hexdigest()
    row=cache.get(key)
    if row is None:
        row=presentation(actor,work,queue=True,focus='list' if release else None)
        cache.set(key,row,LIST_ROW_SECONDS)
    # The remembered row carries the work as it was first read; callers rely on their own instance (queue
    # annotations such as assistant_agent, has_attempt and last_verification_at), so hand back this one.
    return settled({**row,'work':work} if 'work' in row else row)

def _presentation(actor,work,*,focus=None,include_progress=False,queue=False):
    if work.definition=='pmo-issues/v1':
        from .factory_issue_views import presentation as issue_presentation
        return issue_presentation(actor,work)
    if work.definition=='finance-bu/v1':
        from .factory_bu_views import presentation as bu_presentation
        return bu_presentation(actor,work)
    if work.definition=='finance-payroll/v1':
        from .factory_payroll_views import presentation as payroll_presentation
        return payroll_presentation(actor,work)
    if work.definition=='rfp-response/v1':
        from .factory_rfp_views import presentation as rfp_presentation
        return rfp_presentation(actor,work)
    if work.definition=='finance-accounts/v1':
        from .factory_accounting_views import presentation as accounting_presentation
        return accounting_presentation(actor, work, include_progress=include_progress)
    from .factory_execution import available_actor,can_control
    execution_owner=available_actor(work);controlled=can_control(actor,work)
    execution_profile=None;role_missing=None
    from apps.policy.execution_settings import RoleMissing
    try:
        execution_profile=d.profile(work)
        profile_available=recovery_available=True
    except (ValidationError,PermissionDenied) as exc:
        profile_available=False
        if isinstance(exc,RoleMissing):role_missing=exc.messages[0].removeprefix('owner_needed: ')
        try:d.profile(work,recovery=True);recovery_available=True
        except (ValidationError,PermissionDenied):recovery_available=False
    tasks=list(HumanTask.objects.filter(case=work.case,factory_key__startswith=f'factory:{work.pk}:').select_related('claimed_by').order_by('pk'))
    jobs=d.invoice_jobs(work)
    state={'ready':'Ready to continue','waiting':'Waiting','blocked':'Action needed','owner_needed':'Owner needed','configuration_needed':'Setup needed','verified':'Verified','cancelled':'Cancelled','waiting_effect':'Awaiting reconciliation','followup_needed':'Stopped; invoice follow-up needed'}.get(work.status,'Check required')
    blocker=work.finding
    if work.finding:
        if work.status=='owner_needed':
            blocker='No eligible owner is configured for the dependent action.'
            if work.definition=='planning/v1' and 'owner_needed:' in work.finding:
                # 9 Dec 2026 (Line 5): the Planning stop says what is missing and who sets it, not a code.
                blocker=work.finding.split('owner_needed:',1)[1].strip().strip('[]\'" ').rstrip('.')+'.'
        elif work.status=='configuration_needed':blocker='A valid execution profile is needed before agent work can begin.'
        elif 'BUDGET_EXHAUSTED' in work.finding:blocker='This work has used its configured execution allowance.'
        elif any(s in work.finding for s in ['STALE','policy_changed','changed']):blocker='Source information or authority changed. Recheck it before continuing.'
        elif work.status=='blocked':blocker='A required source, rule or permission needs review before continuing.'
        elif work.finding.startswith('Waiting for '):blocker='Waiting for '+readable(work.finding.removeprefix('Waiting for ')).lower()
    if work.cancel_requested and work.status not in ['cancelled','followup_needed']:state='Cancellation requested'
    elif work.lease_until and work.lease_until>timezone.now():state='Processing'
    elif any(d.uncertain_job(j) for j in jobs):state='Effect uncertain';blocker='Reconcile the original operation before any resend.'
    elif any(t.status=='open' and t.kind=='factory_review' for t in tasks):state='Awaiting Finance decision'
    elif any(t.status=='open' and t.kind=='factory_information' for t in tasks):state='Waiting for information'
    elif work.invoice_id and InvoiceDelivery.objects.filter(invoice_id=work.invoice_id).exists() and work.status!='verified':state='Awaiting verification'
    for t in tasks:
        if t.kind=='factory_review':
            refs=t.context['packet'].get('factory_sources',{}).get('evidence',{})
            exact={r['id']:(r['version'],r['sha256']) for r in refs.values()}
            t.source_records=[e for e in public_evidence(Evidence.objects.filter(case=work.case,pk__in=exact)) if (e.version,e.sha256)==exact[e.pk]]
        t.can_claim=False;t.can_decide=False;t.can_supply=False;t.can_release=False;t.can_recheck=False;t.allowed_verdicts=[];t.authority_label=None
        if t.status!='open' or work.cancel_requested or work.status in ['verified','cancelled','followup_needed']:continue
        t.can_release=t.claimed_by_id is not None and not work.cancel_requested and work.status not in ['verified','cancelled','followup_needed'] and permitted(actor,work,'factory.manage')
        try:
            d.profile(work,recovery=True)
            if t.kind=='factory_review':
                d.assert_review_task_current(work,t)
                eligible=actor.pk in {u.pk for u in d.route(actor,work)}
                if eligible:
                    from .factory_routing import review_capabilities
                    capabilities=review_capabilities(work,actor);t.allowed_verdicts=capabilities['verdicts']
                    t.authority_label='Your review authority: configured invoice delegate' if capabilities['delegated'] else 'Your review authority: assigned Finance reviewer'
            elif t.kind=='factory_governance':
                from .factory_routing import evaluate
                eligible=evaluate(work)['governance_resolver_id']==actor.pk
            else:
                _,value=d.profile(work,recovery=True);eligible=value['information_resolver_id']==actor.pk and permitted(actor,work,'factory.information')
            t.can_claim=eligible and t.claimed_by_id is None
            t.can_decide=eligible and t.claimed_by_id==actor.pk and t.kind=='factory_review'
            t.can_supply=eligible and t.claimed_by_id==actor.pk and t.kind=='factory_information'
            t.can_recheck=eligible and t.claimed_by_id==actor.pk and t.kind=='factory_governance'
        except (ValidationError,PermissionDenied):pass
    next_action='Review the blocker and current evidence'
    if any(t.can_decide for t in tasks):next_action='Review this exact invoice publication packet'
    elif any(t.can_supply for t in tasks):next_action='Provide the requested source information'
    elif any(t.can_claim for t in tasks):next_action='Claim the available task'
    elif work.status=='verified':next_action='Inspect the verified output and receipts'
    elif any(d.uncertain_job(j) for j in jobs):next_action='Reconcile the original operation before considering another action'
    elif work.status=='followup_needed':next_action='Review the issued invoice through its authorised Finance correction workflow'
    elif work.lease_until and work.lease_until>timezone.now():next_action='Wait for the current worker observation'
    elif work.status in ['ready','waiting']:next_action='Continue eligible work or wait for the current owner'
    if not profile_available and work.status not in ['verified','cancelled','followup_needed'] and not any(t.can_claim or t.can_decide or t.can_supply or t.can_recheck for t in tasks):
        state='Execution rules need review';next_action='Review the current execution profile before continuing';blocker='Execution configuration or its bound version is unavailable. Independent source records remain accessible.'
        if role_missing:state='Owner needed';next_action='Name the role in Setup, Who does what';blocker=role_missing
    if next_action=='Continue eligible work or wait for the current owner' and not permitted(actor,work,'factory.execute'):
        next_action='Inspect current records; execution is not permitted for this account'
    if execution_owner is None and next_action=='Continue eligible work or wait for the current owner':
        next_action='Review execution responsibility before continuing'
    open_task=next((t for t in tasks if t.status=='open'),None)
    owner=(open_task.claimed_by.get_full_name() or open_task.claimed_by.username) if open_task and open_task.claimed_by else 'Unassigned'
    if not open_task and work.status not in ['owner_needed','configuration_needed'] and execution_owner is not None:
        owner=execution_owner.get_full_name() or execution_owner.username
    if work.status in ['verified','cancelled']:owner='No action required'
    adoption=None
    if not work.cancel_requested and work.status not in ['verified','cancelled','followup_needed'] and permitted(actor,work,'factory.manage') and permitted(actor,work,'policy.activate') and not (work.lease_until and work.lease_until>timezone.now()):
        try:
            config=active_component(definition(work.definition)['component'],work.case);value=reference_values(config)[0]
            if work.policy_id is not None and config.pk!=work.policy_id and value['enabled']:
                adoption={'id':config.pk,'revision':config.revision,'value':value,'effective_allowance':min(work.budget_limit,value['max_tokens']) if work.budget_limit else value['max_tokens']}
        except ValidationError:pass
    last_observation=work.activities.filter(attempts__phase='started').order_by('-attempts__created_at').values_list('attempts__created_at',flat=True).first()
    row={'work':work,'tasks':tasks,'jobs':jobs,'state':state,'blocker':blocker,'next_action':next_action,'owner':owner,'adoption':adoption,'evidence_as_of':last_observation,'review_needs_update':False,'review_ready':False,
        'can_advance':profile_available and execution_owner is not None and controlled and not work.cancel_requested and not (work.lease_until and work.lease_until>timezone.now()) and work.status not in d.TERMINAL|{'waiting_effect'},
        'can_reconcile':recovery_available and not (work.lease_until and work.lease_until>timezone.now()) and controlled and any(d.uncertain_job(j) for j in jobs),
        'can_manage':permitted(actor,work,'factory.manage'),'can_cancel':permitted(actor,work,'factory.manage') and work.status not in ['verified','cancelled'] and not work.cancel_requested,'needs_me':any(t.can_claim or t.can_decide or t.can_supply for t in tasks) or execution_owner is not None and execution_owner.pk==actor.pk and work.status=='ready'}
    from .factory_invoice_intake import bound as preparation_bound, selection as preparation_selection
    if preparation_bound(work):
        row['preparation_selection']=preparation_selection(work)
        row['preparation_history']=work.preparation_bindings.select_related('actor','preparation').order_by('sequence')
    if work.definition=='pmo-finance/v1' and work.invoice_id:
        from apps.finance.models import InvoiceReview
        if work.status == 'waiting_effect' and recovery_available and controlled and not row['can_reconcile'] and not (
                work.lease_until and work.lease_until > timezone.now()):
            from .factory_invoice_receipts import confirmed_waiting_job
            if confirmed_waiting_job(work, jobs):
                row.update(state='Original receipt recorded', blocker='', can_reconcile=True, needs_me=True,
                           recorded_invoice_receipt=True, next_action='Check the recorded invoice receipt before continuing')
        row['invoice_decisions']=InvoiceReview.objects.filter(invoice=work.invoice).select_related('actor').order_by('-pk')[:10]
        # A confirmed issue is not the final receipt. Keep the same reservation
        # visible while the worker delivers and checks it. A hold, expired lease
        # or unknown outcome always belongs to the reconciliation controls.
        if (jobs and work.status in ('ready','waiting') and not work.cancel_requested
                and not work.finding.startswith('The source findings')
                and all(j.status in ('pending','leased','confirmed') and not d.uncertain_job(j) for j in jobs)
                and not any(t.status=='open' for t in tasks)
                and getattr(getattr(work,'background_progress',None),'status',None) in ('queued','running','waiting')):
            row.update(invoice_sending=True,needs_me=False,state='Confirming the invoice number',
                       next_action='Checking the invoice register. Wait for the number before sending a client copy.')
        if not jobs and work.status in ('ready', 'waiting') and row['invoice_decisions'] and row['invoice_decisions'][0].verdict == 'approve':
            from .factory_progress import invoice_release_ready
            try:
                if d.invoices.invoice_lead(actor, work.case) and invoice_release_ready(work, actor):
                    row.update(can_release_invoice=True, needs_me=True, state='Approved and ready to issue',
                               owner=actor.get_full_name() or actor.username, next_action='Issue invoice')
            except (ValidationError, PermissionDenied):
                pass
        from .factory_routing import evaluate,task_authority_current
        row['routing']=evaluate(work)
        row['reviewer_findings']=sorted({r['summary'] for r in row['routing'].get('reviewer_findings',[])})
        row['responsibility_names']=responsibility_names(work.case,row['routing']['binding']['value'])
        reviews=[t for t in tasks if t.kind=='factory_review' and t.status in ['open','completed']]
        if (reviews and profile_available and work.status in ['ready','waiting'] and not work.cancel_requested
                and not (work.lease_until and work.lease_until>timezone.now())
                and not any(j.status in ['pending','unknown','leased','held'] for j in jobs)
                and not any(t.status=='open' and t.kind!='factory_review' for t in tasks)):
            try:packet=d.invoices.review_packet(work.invoice)
            except (ValidationError,PermissionDenied):packet=None
            current=[t for t in reviews if packet is not None and t.context.get('packet')==packet and task_authority_current(work,t,row['routing'])]
            if not current:
                row.update(review_needs_update=True,state='Review needs updating',owner='Unassigned',
                    blocker='The earlier review cannot be verified against current invoice information, Finance rules or assignments.',
                    next_action='Update the Finance review before continuing' if row['can_advance'] else 'Inspect the changed review rules; routing cannot be updated by this account',
                    advance_label='Update Finance review',needs_me=row['can_advance'])
            elif any(t.status=='completed' for t in current) and any(t.status=='open' and t not in current for t in reviews):
                from apps.policy.factory_routing_validators import principal
                try:
                    d.invoices.reviewed(work.invoice)
                    executor=principal(work.case,d.profile(work)[1]['executor_id'])
                except (ValidationError,PermissionDenied):pass
                else:
                    row.update(review_ready=True,state='Finance approval available',
                        owner=(executor.get_full_name() or executor.username) if executor else 'Unassigned',
                        blocker='The earlier exact approval is current. The newer review no longer applies and will remain in the history.',
                        next_action='Continue approved invoice work' if row['can_advance'] else 'Inspect the current approval; execution is not permitted for this account',
                        advance_label='Continue approved invoice work',needs_me=row['can_advance'])
        if work.status=='owner_needed' and 'responsibility' in work.finding:
            resolver=get_user_model().objects.filter(pk=row['routing']['governance_resolver_id']).first()
            row.update(state='Owner needed',owner=(resolver.get_full_name() or resolver.username) if resolver else 'Unassigned',
                next_action='Review responsibility assignments and recheck the current Finance route',
                needs_me=any(t.can_claim or t.can_recheck for t in tasks),department_wait=True)
    if work.definition=='engagement/v1':
        from .factory_engagement import operator_projection
        row.update(operator_projection(actor,work))
    if work.definition=='planning/v1':
        from .factory_planning import operator_projection
        row.update(operator_projection(actor,work))
    if work.definition=='commercial/v1':
        from .factory_commercial import projection
        row['commercial']=projection(actor,work)
        row['jobs']=row['commercial']['jobs']
        if any(j.status=='unknown' for j in row['jobs']):
            row.update(state='Client delivery uncertain',next_action='Reconcile the original client document delivery',can_advance=False,
                can_reconcile=controlled and not (work.lease_until and work.lease_until>timezone.now()))
        if work.status=='followup_needed':row.update(state='Stopped; client document follow-up needed',next_action='Review the delivered client version through its native follow-up controls')
        if row['commercial'].get('readiness_changed'):
            row.update(state='Prior commercial submission needs review',next_action='Review changed source or authority before resuming',readiness_changed=True,
                can_reassess=permitted(actor,work,'factory.manage'),needs_me=permitted(actor,work,'factory.manage'))
        if row['commercial']['decision_roles'] or row['commercial']['can_document_review'] or row['commercial']['owner_reviews']:
            row.update(needs_me=True,next_action='Review the exact native commercial or costing subject',owner=actor.get_full_name() or actor.username,department_wait=True)
        elif work.status in ('waiting','verified') and not work.cancel_requested:
            # 8 Dec 2026: on Client signs the project's PM records that the SOW was sent, then the client's answer
            from apps.pmo import sow_sent
            turn=sow_sent.client_step(actor,work)
            if turn:row.update(needs_me=True,next_action=turn,client_step=turn,owner=actor.get_full_name() or actor.username,department_wait=True)
    if work.definition=='delivery-release/v1':
        from .factory_delivery import projection
        row['delivery']=projection(actor,work,include_panels=not queue,listed=queue and focus=='list')
        # 10 Dec 2026 (L13 stations): whether the release is recorded, and whether this reader may prepare or record it
        from apps.pmo import delivery as delivery_records
        from apps.identity.factory_access import project_actions
        row['delivery']['released']=bool(delivery_records.release_observations(work.case,[row['delivery']['dossier'].pk]))
        row['delivery']['can_record']=bool({'delivery.manage','delivery.release_record'}&set(project_actions(actor,work.case)))
        if row['delivery']['planning_owner_names']:row['owner']=', '.join(row['delivery']['planning_owner_names'][:3])
        if work.status=='waiting':
            prerequisite=next((c for c in row['delivery']['checks'].values() if c['status']=='held'),None)
            if prerequisite:row.update(blocker=prerequisite['summary'],next_action=prerequisite['summary'])
        if work.status=='verified':row.update(next_action='Inspect the release readiness record and source approvals')
        if row['delivery']['can_decide']:row.update(needs_me=True,next_action='Review this exact Planning exit',owner=actor.get_full_name() or actor.username,department_wait=True)
        elif row['delivery']['returned'] and row['delivery']['remedy_finding'] and not work.cancel_requested:
            issue = row['delivery']['return_issue']
            state = 'Delivery returned' if row['delivery']['returned'].data['verdict']=='return' else 'Delivery rejected'
            finding = row['delivery']['remedy_finding']
            row.update(state=state, next_action=finding, blocker=finding, department_wait=False, can_advance=False,
                       owner=(issue.current.owner.get_full_name() or issue.current.owner.username) if issue else 'Unassigned',
                       needs_me=bool(issue and issue.current.owner_id==actor.pk))
        elif (row['delivery']['intake_current'] and not work.cancel_requested
                and work.status not in ('verified','cancelled','followup_needed','configuration_needed')
                and not row['delivery']['planning_owner_names'] and row['delivery']['checks']['planning_sources']['status']=='ready'
                and row['delivery']['checks']['planning_decision']['status']=='held'):
            row.update(state='Planning approver needed', owner='Unassigned',
                       next_action='Review the current Planning approval assignment.', department_wait=False)
        if row['delivery']['readiness_changed']:
            row.update(state='Prior release evidence needs review',next_action='Review changed native delivery sources or authority',readiness_changed=True,
                can_reassess=permitted(actor,work,'factory.manage'),needs_me=permitted(actor,work,'factory.manage'))
        if work.status=='followup_needed':row.update(state='Delivery follow-up needed',next_action='Review native delivery records')
    if work.definition=='delivery-hypercare/v1':
        from .factory_hypercare import projection
        row['hypercare']=projection(actor,work)
        if work.status=='waiting':
            prerequisite=next((c for c in row['hypercare']['checks'].values() if c['status']=='held'),None)
            if prerequisite:row.update(blocker=prerequisite['summary'],next_action=prerequisite['summary'])
            elif row['hypercare']['assessment'] and row['hypercare']['assessment'].snapshot['qualified'] is not True:
                row.update(blocker='Current stability observations remain unknown or fail the configured criteria.',next_action='Obtain corrected source observations before qualification')
                if row['hypercare']['observation_forms']:
                    row.update(needs_me=True, owner=actor.get_full_name() or actor.username,
                               next_action='Record the current stability observations')
        if work.status=='configuration_needed' and profile_available:
            if resolve('D11.hypercare_criteria_ref',work.case).status=='ACTIVE':
                row.update(state='Prerequisites need recheck',blocker='A current stability rule is available. Recheck the held work and any remaining source requirements.',next_action='Recheck corrected prerequisites')
            else:row.update(state='Stability rules need review',blocker='A current stability period, confirmation and metric rule is required.',next_action='Review the current stability criteria')
        if work.status=='verified':row.update(next_action='Inspect the qualified assessment and its source observations')
        if row['hypercare']['can_record_release'] or row['hypercare']['can_accept_go_live']:
            row.update(needs_me=True,owner=actor.get_full_name() or actor.username,
                next_action='Record the actual observed release' if row['hypercare']['can_record_release'] else 'Review the exact go-live acceptance evidence',
                department_wait=row['hypercare']['can_accept_go_live'])
        if row['hypercare']['readiness_changed']:
            row.update(state='Prior stability qualification needs review',next_action='Review changed observations or source authority',readiness_changed=True,
                can_reassess=permitted(actor,work,'factory.manage'),needs_me=permitted(actor,work,'factory.manage'))
    if work.definition in ['delivery-release/v1','delivery-hypercare/v1']:
        panel=row['delivery'] if work.definition=='delivery-release/v1' else row['hypercare']
        row['can_advance']&=panel['intake_current' if work.definition=='delivery-release/v1' else 'intake_valid']
        row['source_instruction_needed']=not panel['intake_authority_current']
        if row['source_instruction_needed']:
            row['can_advance']=False;row['state']='Project instruction needs review'
            if not (work.definition=='delivery-hypercare/v1' and (panel['can_record_release'] or panel['can_accept_go_live'])):
                row['next_action']='A current source owner must review the project instruction'
        if panel['can_reaffirm']:
            row.update(state='Project instruction needs review',next_action='Review the current project instruction and source responsibility',
                owner=actor.get_full_name() or actor.username,needs_me=True,can_advance=False)
    if work.definition=='delivery-archive/v1':
        from .factory_archive import projection
        row['archive']=projection(actor,work)
        row['can_advance']=row['can_advance'] and row['archive']['intake_current']
        if work.status not in ['verified','cancelled']:
            prerequisite=next((c for c in row['archive']['checks'].values() if c['status']=='held'),None)
            if prerequisite:row.update(blocker=prerequisite['summary'],next_action=prerequisite['summary'])
            if not profile_available:row.update(state='Execution setup needed',blocker='Set the execution limits. A permitted archive operator is needed when creating a new index.',next_action='Review archive execution settings')
        if row['archive']['can_correct'] and work.status not in ['verified','cancelled']:row['needs_me']=True
        if row['archive']['can_restart']:
            row.update(owner=actor.get_full_name() or actor.username,next_action='Review a fresh instruction before resuming stopped archive work')
        elif row['archive']['can_settle']:
            row.update(owner=actor.get_full_name() or actor.username,next_action='Complete the recorded stop before issuing a new instruction')
        if work.status=='verified':row.update(next_action='Inspect the current archive index and its exact evidence references')
        if row['archive']['readiness_changed']:
            row.update(state='Prior archive index needs review',next_action='Review changed inventory, storage rules or authority',readiness_changed=True,
                can_reassess=permitted(actor,work,'factory.manage'),needs_me=permitted(actor,work,'factory.manage'))
    if work.definition=='delivery-handover/v1':
        from .factory_handover import projection
        row['handover']=projection(actor,work);row['jobs']=row['handover']['jobs']
        pending_ack=[x for x in row['handover']['receipts'] if not x['ack'] or x['ack'].data['status']!='received']
        own_ack=any(x['can_ack'] or x.get('can_record_reply') for x in pending_ack)
        if row['handover']['finding'] and work.status in ['ready','waiting']:
            row.update(blocker=row['handover']['finding'],next_action=row['handover']['finding'])
            if work.status=='waiting':row['can_advance']=False
        if work.status=='waiting' and pending_ack:
            names=row['handover']['pending_owner_names']
            row.update(owner=', '.join(names) if names else 'Unassigned',next_action='Record actual receipt or resolve the handover gaps' if names else 'Review the current Support and Operations recipient authority',can_advance=False)
        if row['handover']['review_pending']:
            names=row['handover']['review_owner_names']
            row.update(owner=', '.join(names) if names else 'Unassigned',next_action='Review this exact controlled handover document' if names else 'Configure current controlled-document review authority',can_advance=False)
        if row['handover']['can_review']:
            row.update(needs_me=True,owner=actor.get_full_name() or actor.username,next_action='Review this exact controlled handover document',department_wait=True)
        if own_ack:row.update(needs_me=True,owner=actor.get_full_name() or actor.username,department_wait=True)
        if any(x.get('can_record_reply') for x in pending_ack):
            row['next_action']='Record Support’s actual reply with its proof'
        if not row['handover']['publication_current']:
            row.update(owner=(actor.get_full_name() or actor.username) if row['handover']['can_correct'] else 'Unassigned',
                next_action='Review changed document, recipient or publication policy before a fresh package',needs_me=row['handover']['can_correct'])
        elif row['handover']['can_correct'] and (row['handover']['finding'] or pending_ack and not row['handover']['pending_owner_names']):row['needs_me']=True
        if work.status=='owner_needed':row.update(blocker='Current handover execution authority needs review.',next_action='Review the configured handover publisher and its current project permissions')
        if work.status=='configuration_needed':row.update(blocker='Execution settings need review before the agent can continue.',next_action='Review handover operating limits')
        if any(j.status=='held' for j in row['jobs']):row.update(state='Handover delivery needs review',next_action='Review the held original delivery and its permitted recovery actions',can_advance=False)
        if any(j.status=='unknown' or j.status=='leased' and j.lease_until and j.lease_until<=timezone.now() for j in row['jobs']):
            row.update(state='Handover delivery uncertain',next_action='Reconcile the original internal delivery',can_advance=False,
                can_reconcile=controlled and not (work.lease_until and work.lease_until>timezone.now()))
        elif controlled and row['handover']['recorded_receipt'] and not (work.lease_until and work.lease_until > timezone.now()):
            row.update(state='Original handover receipt recorded', blocker='', can_reconcile=True, can_advance=False,
                       needs_me=True, next_action='Check the recorded handover receipts before continuing')
        if work.status=='followup_needed':row.update(state='Stopped; delivered handover needs follow-up',next_action='Review the original delivered package and actual recipient records')
        if work.status=='verified':row.update(next_action='Inspect the current handover package and actual recipient acknowledgements')
        if row['handover']['readiness_changed']:
            row.update(state='Prior handover needs review',next_action='Review changed documents, audience, authority or recipient gaps',readiness_changed=True,
                can_reassess=row['handover']['can_correct'] or own_ack,needs_me=row['handover']['can_correct'] or own_ack)
        contract_state = row['handover']['contract_state']
        if contract_state and work.status not in ('cancelled', 'followup_needed') and not any(
                j.status in ('unknown','leased','held','pending') for j in row['jobs']):
            from apps.pmo.support_handover import can_manage
            pending = contract_state in ('undecided','review_contract','awaiting_receipt')
            action = {'undecided':'Choose the handover route in the signed contract.', 'review_contract':'Check the updated contract.',
                      'awaiting_receipt':'Confirm when Support receives the handover.', 'direct':'View the direct-to-client contract decision.',
                      'received':'View the PM confirmation of Support receipt.'}[contract_state]
            if contract_state == 'direct' and work.status == 'waiting' and work.finding:
                action = work.finding
            row.update(next_action=action, blocker=action if pending or (contract_state == 'direct' and work.status == 'waiting') else '', needs_me=pending and can_manage(actor, work.case),
                       owner='Project manager' if pending else row['owner'])
    if work.definition=='delivery-closure/v1':
        from .factory_closure import projection
        row['closure']=projection(actor,work,include_execution=focus!='decision');panel=row['closure'];row['can_advance']&=bool(panel['next_options']) and panel['intake_current']
        row['next_action']=panel['next_action'];row['readiness_changed']=panel['readiness_changed']
        row['blocker']=panel['finding'] or (panel['next_action'] if not panel['next_options'] and work.status not in ['verified','cancelled','followup_needed'] else '')
        if panel['pending_review']:
            row.update(state='Awaiting document review',owner=', '.join(panel['reviewer_names']) or 'Unassigned',department_wait=panel['can_review'],needs_me=panel['can_review'])
        elif panel['closure'] and work.status!='verified':row.update(state='Closure recorded; verification pending',next_action='Verify the exact recorded closure and prescribed decision')
        elif panel['needs_correction'] and not panel['closure']:
            verdict = panel['decision'].data['verdict']
            row.update(state='Closure returned' if verdict=='return' else 'Closure rejected',
                       next_action='Record corrected source and prepare a new closure report',
                       owner='Unassigned',
                       needs_me=panel['can_correct'],department_wait=False,can_advance=False,correction_required=True)
        elif not panel['closure'] and not panel['report']['ready_to_prepare']:
            missing = next(check for check in panel['report']['checks'] if check['status'] != 'current')
            row.update(state='Closure evidence needed', next_action=missing['summary'],
                       blocker=panel['finding'] or missing['summary'],
                       needs_me=panel['can_correct'], department_wait=False)
        elif panel['document'] and panel['report']['ready_to_prepare'] and not (panel['decision'] and panel['decision'].data['verdict']=='approve'):
            row.update(state='Awaiting closure decision',owner=', '.join(panel['decision_names']) or 'Unassigned',department_wait=bool(panel['verdicts']),needs_me=bool(panel['verdicts']))
        if work.status=='verified':row.update(next_action='Inspect the recorded closure, exact report and prescribed decision')
        if panel['readiness_changed']:row.update(state='Recorded closure needs review',next_action='Review changed native source or authority; recorded closure remains in history',can_advance=False)
        if work.status=='followup_needed':row.update(state='Stopped; recorded closure needs follow-up',next_action='Inspect the existing native closure; stopping work cannot reopen it')
        row['can_reassess']=False
    if work.definition=='pmo-minutes/v1':
        from .factory_minutes import confirmed_waiting_job, projection
        row['minutes']=projection(actor,work);panel=row['minutes'];row['jobs']=panel['jobs']
        idle = not (work.lease_until and work.lease_until > timezone.now())
        row['can_reconcile'] = recovery_available and controlled and idle and any(d.uncertain_job(j) for j in panel['jobs'])
        row.update(next_action=panel['next_action'],blocker=panel['finding'],readiness_changed=panel['readiness_changed'],can_reassess=False)
        row['can_advance']=row['can_advance'] and bool(panel['next_options'])
        if not panel['confirmation']:
            row.update(state='Confirm actual meeting record',needs_me=permitted(actor,work,'meeting.record'),department_wait=permitted(actor,work,'meeting.record'))
        if panel['native']['review_request_needed']:
            row.update(state='Draft ready for review', blocker='', needs_me=panel['can_request_review'], department_wait=panel['can_request_review'])  # the PM's turn, not a stop (10 Dec 2026)
        elif panel['native']['stage']=='publication':
            row.update(state='Awaiting exact outward review or delivery',owner=', '.join(panel['reviewer_names']) or 'Unassigned',needs_me=panel['can_review'],department_wait=panel['can_review'])
        if any(d.uncertain_job(job) for job in panel['jobs']):
            row.update(state='Delivery uncertain',next_action='Check the original recipient delivery',can_advance=False)
        elif (recovery_available and controlled and idle and panel['native']['stage'] == 'complete'
                and confirmed_waiting_job(work, panel['jobs'])):
            row.update(state='Original receipt recorded', next_action='Check the recorded minutes receipts before continuing',
                       blocker='', can_reconcile=True, can_advance=False, needs_me=True, recorded_minutes_receipt=True)
        if panel['readiness_changed']:row.update(state='Current meeting or action changes need new minutes',needs_me=permitted(actor,work,'factory.manage'),can_reassess=permitted(actor,work,'factory.manage'),can_advance=False)
    if work.definition=='finance-ledger/v1':
        from .factory_ledger import projection
        row['ledger']=projection(actor,work,include_progress=include_progress);panel=row['ledger']
        from apps.finance import ledger_stations
        row['ledger_flow']={'done':ledger_stations.flags(work),'acts':ledger_stations.acts(actor,work)}   # 14 Dec 2026: stations 3 to 5
        row.update(next_action=panel['next_action'],blocker=panel['finding'],readiness_changed=panel['readiness_changed'],can_reassess=False)
        row['can_advance']=row['can_advance'] and bool(panel['next_options'])
        if panel['readiness_changed']:row['state']='Supplied incumbent verification needs revalidation'
        elif panel['native']['stage']=='review':row.update(state='Awaiting independent Finance review',owner=', '.join(panel['reviewer_names']) or 'Unassigned',needs_me=panel['can_review'],department_wait=panel['can_review'])
        elif panel['native']['stage']=='observation':row.update(state='Awaiting current supplied incumbent observation',needs_me=permitted(actor,work,'ledger.verify'),department_wait=permitted(actor,work,'ledger.verify'))
        # The work page only: newer books to check say so and whose turn it is. Lists stay as they are (10 Dec 2026).
        if not queue:
            from apps.finance import month_hub
            again = month_hub.again(actor, work)
            if again:
                row.update(state='QuickBooks’ figures changed' if again['changed'] else 'The books need checking again', blocker='', needs_me=again['can_start'],
                           department_wait=again['can_start'], books_changed=again)
    if work.definition=='finance-schedules/v1':
        from .factory_schedules import projection
        row['schedules']=projection(actor,work,include_progress=include_progress);panel=row['schedules']
        row.update(next_action=panel['next_action'],blocker=panel['finding'],readiness_changed=panel['readiness_changed'],can_reassess=False)
        row['can_advance']=row['can_advance'] and bool(panel['next_options'])
        if panel['pending_reviews']:
            row.update(state='Awaiting native Finance review',owner=', '.join(panel['reviewer_names']) or 'Unassigned',needs_me=panel['can_review'],department_wait=panel['can_review'])
        if panel['native'].get('stage')=='returned':
            row.update(state='Returned for correction', needs_me=permitted(actor,work,'factory.manage'),
                       can_advance=False,correction_required=True)
        elif panel['native'].get('stage')=='withdrawn':
            row.update(state='Approval withdrawn', can_advance=False,correction_required=True)
        elif panel['readiness_changed']:row['state']='Reviewed income detail or schedule inventory needs revalidation'
    if work.definition=='finance-ppe/v1':
        from .factory_ppe import projection
        row['ppe']=projection(actor,work,include_progress=include_progress);panel=row['ppe']
        row.update(next_action=panel['next_action'],blocker=panel['finding'],readiness_changed=panel['readiness_changed'],can_reassess=False)
        row['can_advance']=row['can_advance'] and bool(panel['next_options'])
        if panel['pending_reviews']:
            row.update(state='Awaiting native Finance review',owner=', '.join(panel['reviewer_names']) or 'Unassigned',needs_me=panel['can_review'],department_wait=panel['can_review'])
        stage=panel['native'].get('stage')
        if stage=='returned':
            row.update(state='Returned for correction', needs_me=permitted(actor,work,'factory.manage'),
                       can_advance=False,correction_required=True)
        elif panel['readiness_changed']:row['state']='Reviewed asset schedule needs revalidation'
        elif panel['pending_reviews']:
            row['state']={'source_review':'Awaiting asset register review','basis_review':'Awaiting reporting dates review',
                          'output_review':'Awaiting asset schedule review'}.get(stage,row['state'])
    if work.definition=='finance-forecast/v1':
        from .factory_forecast import projection
        from .factory_forecast_recovery import UNSETTLED, in_flight, needs_lookup, original_job, recorded
        row['forecast']=projection(actor,work,include_progress=include_progress);panel=row['forecast'];row['jobs']=panel['jobs']
        row.update(next_action=panel['next_action'],blocker=panel['finding'],readiness_changed=panel['readiness_changed'])
        row['can_advance']=row['can_advance'] and bool(panel['next_options']) and panel['intake_current']
        original = original_job(work, panel['jobs'])
        uncertain = original is not None and needs_lookup(original)
        receipt_recorded = original is not None and recorded(work, original, panel['jobs'])
        row['can_reconcile'] = (recovery_available and controlled and panel['intake_current']
                                and not in_flight(work) and (uncertain or receipt_recorded))
        row['forecast_original_job'] = original
        row['forecast_can_observe'] = row['can_reconcile'] and uncertain and not work.cancel_requested
        row['forecast_receipt_recorded'] = receipt_recorded
        row['forecast_can_recheck'] = row['can_manage'] and not any(
            job.status in UNSETTLED and job.publication.factory_source_id == work.source_head_id
            for job in panel['jobs'])
        if panel['review_roles']:
            state = 'Awaiting group disclosure review' if panel['status']['stage'] == 'group_review' else 'Awaiting native forecast review'
            row.update(needs_me=True, department_wait=True, owner=actor.get_full_name() or actor.username, state=state)
        if panel['readiness_changed']:row['state']='Recorded forecast evidence changed'
        if uncertain:
            row.update(state='Delivery uncertain',next_action='Check the original forecast delivery',can_advance=False)
        elif receipt_recorded and row['can_reconcile']:
            row.update(state='Original receipt recorded',next_action='Check the recorded forecast receipt',
                       can_advance=False,needs_me=True)
    if work.definition=='pmo-escalation/v1':
        from .factory_escalation import projection
        row['escalation']=projection(actor,work,include_progress=include_progress);panel=row['escalation'];row['jobs']=panel['jobs']
        row.update(next_action=panel['next_action'],blocker=panel['finding'],readiness_changed=panel['readiness_changed'])
        row['can_advance']=row['can_advance'] and bool(panel['next_options'])
        row['can_reconcile']=recovery_available and controlled and not (work.lease_until and work.lease_until>timezone.now()) and any(d.uncertain_job(j) for j in panel['jobs'])
        if panel['review_request_needed']:
            row.update(state='Note drafted', next_action='Send the note to the PMO Lead for review.',
                       needs_me=panel['can_request_review'], department_wait=False, can_advance=False,
                       owner=(actor.get_full_name() or actor.username) if panel['can_request_review'] else 'Communication preparer')
        if panel['review_pending']:row['state']='Waiting for the PMO Lead’s review of the note'
        if panel['review_verdicts']:row.update(needs_me=True,department_wait=True,owner=actor.get_full_name() or actor.username)
        if panel['native'].get('stage')=='decision':row.update(owner=', '.join(panel['owner_names']) or 'The project’s PM or a PMO Lead',needs_me=bool(panel['decision_roles']),department_wait=bool(panel['decision_roles']),state='Waiting for the decision to escalate to the client')
        if panel['sending']['waiting_for_record']:
            row.update(state='Waiting for the send to be recorded',next_action='Send the approved note, then record who it went to.',needs_me=panel['sending']['can_record_sent'],
                       department_wait=False,can_advance=False,owner='The project’s PM')
        if panel['native'].get('stage') == 'not_escalated':
            row.update(state='Not escalated', owner='No action required', needs_me=False, department_wait=False, can_advance=False)
        elif panel['native'].get('stage') == 'returned':
            row.update(state='Returned for correction', needs_me=permitted(actor,work,'factory.manage'),
                       department_wait=False,can_advance=False,correction_required=True)
        if panel['readiness_changed']:row['state']='Communication evidence needs revalidation'
    if work.definition=='pmo-leadership-report/v1':
        from .factory_leadership import projection
        row['reporting']=projection(actor,work,include_progress=include_progress);panel=row['reporting'];row['jobs']=panel['jobs']
        row.update(next_action=panel['next_action'],blocker=panel['finding'],readiness_changed=panel['readiness_changed'])
        row['can_advance']=row['can_advance'] and bool(panel['next_options'])
        row['can_reconcile']=recovery_available and controlled and not (work.lease_until and work.lease_until>timezone.now()) and any(d.uncertain_job(j) for j in panel['jobs'])
        if panel['review_verdicts']:row.update(state='Awaiting configured leadership review',owner=actor.get_full_name() or actor.username,needs_me=True,department_wait=True)
        if panel['readiness_changed']:row.update(state='Reviewed leadership report needs revalidation',can_advance=False,can_reassess=panel['can_correct'])
        # Optional editing is not an obligation while another principal reviews.
        # Native return/currentness/hold facts identify the correction need; native
        # can_correct remains the separate authority and settled-effect boundary.
        row['correction_required'] = bool(panel['return_review']) and not work.cancel_requested
        correction_due=panel['can_correct'] and bool(panel['readiness_changed'] or panel['finding'] or row['correction_required'] or work.status in ['blocked','owner_needed','configuration_needed'])
        row['needs_me']=bool(panel['review_verdicts'] or row['can_advance'] or row['can_reconcile'] or correction_due)
        row['can_manage']=row['can_manage'] and profile_available and not work.cancel_requested and work.status not in ['verified','cancelled','followup_needed'] and not (work.lease_until and work.lease_until>timezone.now())
        row['can_cancel']=row['can_cancel'] and work.status!='followup_needed'
    if work.definition=='pmo-weekly-report/v1':
        from .factory_reporting import projection
        row['reporting']=projection(actor,work,include_progress=include_progress,execution_profile=execution_profile);panel=row['reporting'];row['jobs']=panel['jobs']
        row.update(next_action=panel['next_action'],blocker=panel['finding'],readiness_changed=panel['readiness_changed'])
        row['can_advance']=row['can_advance'] and bool(panel['next_options'])
        if panel['template_required'] and not panel['next_options']:
            row.update(state='Report template needed')
        row['can_reconcile']=recovery_available and controlled and not (work.lease_until and work.lease_until>timezone.now()) and any(d.uncertain_job(j) for j in panel['jobs'])
        if panel['review_verdicts']:row.update(state='Awaiting PMO Lead review',owner=actor.get_full_name() or actor.username,needs_me=True,department_wait=True)
        if panel['readiness_changed']:row.update(state='Reviewed weekly report needs revalidation',can_advance=False,can_reassess=panel['can_correct'])
        # Optional editing is not an obligation while another principal reviews.
        # Native return/currentness/hold facts identify the correction need; native
        # can_correct remains the separate authority and settled-effect boundary.
        row['correction_required'] = bool(panel['template_required'] or panel['return_review']) and not work.cancel_requested
        correction_due=panel['can_correct'] and bool(row['correction_required'] or panel['readiness_changed'] or panel['finding'] or work.status in ['blocked','owner_needed','configuration_needed'])
        row['needs_me']=bool(panel['review_verdicts'] or row['can_advance'] or row['can_reconcile'] or correction_due)
        row['can_manage']=row['can_manage'] and profile_available and not work.cancel_requested and work.status not in ['verified','cancelled','followup_needed'] and not (work.lease_until and work.lease_until>timezone.now())
        row['can_cancel']=row['can_cancel'] and work.status!='followup_needed'
    if work.definition=='pmo-emergency/v1':
        from .factory_emergency import preauthorization_decisions, projection
        row['emergency']=projection(actor,work);panel=row['emergency'];row['jobs']=panel['jobs']
        row.update(next_action=panel['next_action'],blocker=panel['finding'],readiness_changed=panel['readiness_changed'])
        stage = panel['status']['stage']
        if stage=='refused':row['state']='Preauthorization refused'
        row['can_advance']=row['can_advance'] and bool(panel['next_options'])
        row['can_reconcile']=recovery_available and controlled and not (work.lease_until and work.lease_until>timezone.now()) and any(d.uncertain_job(j) for j in panel['jobs'])
        if work.status not in ('verified','cancelled','followup_needed') and not work.cancel_requested:
            actor_name = actor.get_full_name() or actor.username
            if panel['review_verdicts']:
                row.update(state='Awaiting retrospective report review', owner=actor_name,
                           next_action='Review the retrospective report', needs_me=True, department_wait=True)
            elif stage == 'preauthorization':
                preauth_options, _ = preauthorization_decisions(actor, work.case, panel['profile'])
                if preauth_options:
                    row.update(state='Awaiting preauthorisation decision', owner=actor_name,
                               next_action='Decide whether the emergency fix may go ahead', needs_me=True, department_wait=True)
                elif panel['human'].get('authorize') and not panel['data']['inputs']['authorization_id']:
                    try:
                        from apps.pmo import emergencies as emg_native
                        emg_native.preauthorization_inputs(work.case, panel['profile'])
                    except (ValidationError, PermissionDenied):
                        pass
                    else:
                        row.update(state='Ready for emergency authorisation', owner=actor_name,
                                   next_action='Authorise the preauthorised emergency fix', needs_me=True, department_wait=True)
            elif stage == 'implementation' and panel['human'].get('capture_outcome'):
                row.update(state='Awaiting implementation outcome', owner=actor_name,
                           next_action='Record what was actually implemented', needs_me=True, department_wait=True)
            elif stage == 'retrospective' and any(panel['human'].get(k) for k in ('record_review', 'retrospective_decision', 'reconcile_retrospective')):
                row.update(state='Awaiting retrospective review', owner=actor_name,
                           next_action='Record the post-implementation review and retrospective decision', needs_me=True, department_wait=True)
        if panel['readiness_changed']:row['state']='Retrospective evidence needs review'
    if work.definition=='pmo-change/v1':
        from .factory_change import projection
        row['change']=projection(actor,work);panel=row['change'];row['jobs']=panel['jobs']
        row.update(next_action=panel['next_action'],blocker=panel['finding'],readiness_changed=panel['readiness_changed'])
        row['can_advance']=row['can_advance'] and bool(panel['next_options'])
        row['can_reconcile']=recovery_available and controlled and not (work.lease_until and work.lease_until>timezone.now()) and any(d.uncertain_job(j) for j in panel['jobs'])
        if panel['readiness_changed']:row['state']='Verified change evidence changed'
    if work.definition=='delivery-go-live/v1':
        from .factory_go_live import projection
        row['go_live']=projection(actor,work);panel=row['go_live'];row['jobs']=panel['jobs']
        row['can_advance']&=bool(panel['next_options']) and panel['intake_current']
        row.update(next_action=panel['next_action'],readiness_changed=panel['readiness_changed'],
            blocker=panel['finding'] or (panel['next_action'] if not panel['next_options'] and work.status not in ['verified','cancelled','followup_needed'] else ''))
        if panel['pending_review'] and not work.cancel_requested:
            row.update(state='Awaiting document review',owner=', '.join(panel['review_names']) or 'Unassigned',
                needs_me=bool(panel['review_verdicts']),department_wait=bool(panel['review_verdicts']))
        elif panel.get('can_record_sent') and not work.cancel_requested:
            row.update(state='Ready to send to client',owner=', '.join(panel['pm_names']) or 'Unassigned',
                next_action='Record that the go-live document was sent to the client',
                needs_me=True,department_wait=True)
        elif panel['delivery_complete'] and not panel['acceptance'] and not work.cancel_requested:
            row.update(state='Awaiting PM and Client sign-off',owner=', '.join(panel['pm_names']) or 'Unassigned',
                needs_me=panel['can_accept'],department_wait=panel['can_accept'])
        elif panel['publication'] and not panel['acceptance'] and not work.cancel_requested:
            row.update(state='Awaiting client document delivery',needs_me=False,department_wait=False)
        responses = panel['client_responses']['items']
        if any(reply['outcome'] == 'declined' for reply in responses):
            row.update(state='Client declined go-live', can_advance=False, department_wait=False,
                       needs_me=permitted(actor, work, 'delivery.manage'))
        elif panel['document'] and any(reply['outcome'] == 'changes_requested' and
                reply['version_id'] == panel['document'].pk for reply in responses):
            row.update(state='Client requested changes', department_wait=False,
                       needs_me=panel['can_prepare_reply_successor'] or permitted(actor, work, 'policy.configure'))
        elif panel['document'] and any(reply['outcome'] == 'withdrawn' and
                reply['version_id'] == panel['document'].pk for reply in responses):
            row.update(state='Response correction recorded', department_wait=False,
                       needs_me=panel['can_prepare_reply_successor'])
        if any(j.status in ['unknown','leased'] and (j.status=='unknown' or j.lease_until and j.lease_until<=timezone.now()) for j in panel['jobs']):
            row.update(state='Document delivery uncertain',next_action='Reconcile the original go-live delivery before further work',can_advance=False,
                can_reconcile=controlled and not (work.lease_until and work.lease_until>timezone.now()))
        if any(j.status=='held' for j in panel['jobs']):row.update(state='Document delivery needs review',next_action='Review the original delivery and current permitted recovery actions',can_advance=False)
        if work.status=='verified':row.update(next_action='Inspect actual sign-off and continue into release stability follow-up')
        if panel['readiness_changed']:row.update(state='Recorded acceptance needs review',next_action='Review changed source, audience or authority; earlier acceptance remains in history',can_advance=False)
        if work.status=='followup_needed':row.update(state='Stopped; delivered document needs follow-up',next_action='Inspect original delivery and actual sign-off; stopping cannot undo them',can_advance=False)
        row['can_reassess']=False
    if row.get('readiness_changed'):
        row['owner']=(actor.get_full_name() or actor.username) if row.get('can_reassess') else 'Unassigned'
    # Retained native reviews and stale evidence do not reactivate stopped agent intent.
    if work.status=='cancelled':
        row.update(state='Cancelled',owner='No action required',blocker='',
            next_action='Inspect the stopped work and its retained history',needs_me=False,department_wait=False,
            can_advance=False,can_reconcile=False,can_cancel=False,can_reassess=False,adoption=None)
        for task in tasks:task.can_claim=task.can_decide=task.can_supply=task.can_release=task.can_recheck=False
        if row.get('archive',{}).get('can_restart'):
            row.update(owner=actor.get_full_name() or actor.username,
                next_action='Review a fresh instruction before resuming stopped archive work',needs_me=True)
    elif work.status=='followup_needed':
        row.update(can_advance=False,can_cancel=False,can_reassess=False,adoption=None)
        if work.definition=='pmo-finance/v1':
            row.update(state='Stopped; invoice follow-up needed',
                next_action='Review the issued invoice through its authorised Finance correction workflow')
    if execution_owner is None and row['state']=='Ready to continue':
        row['state']='Worker authority needs review'
    row['execution_owner_needed']=execution_owner is None and not work.cancel_requested and work.status not in ['verified','cancelled','followup_needed']
    return row


WAITING_STATUSES = ['waiting', 'waiting_effect', 'preparer_needed']


def with_bid_assigner(query):
    """5 Dec 2026: annotate each work with who assigned its received bid to the PM (the latest assignment on the case),
    in the same query, so the assigner can wait on the PM's costing work (`bid_work_waits`)."""
    from apps.pmo.models import RFPAssignment

    latest = RFPAssignment.objects.filter(intake__rfp__case_id=OuterRef('case_id')).order_by('-pk').values('actor_id')[:1]
    return query if 'bid_assigner' in query.query.annotations else query.annotate(bid_assigner=Subquery(latest))


def bid_work_waits(work, actor):
    """The PMO Lead who assigned the bid waits on the PM's open costing work (started by `start_bid_work`)."""
    return (work.definition == 'commercial/v1' and work.key.startswith('bid-work:') and work.actor_id != actor.pk
            and work.status not in ('verified', 'cancelled') and getattr(work, 'bid_assigner', None) == actor.pk)


def queue_context(actor, values, *, scope=None, page_size=8, empty_page_lookahead=0, include_row=None):
    from time import monotonic
    from django.core.paginator import Paginator
    from apps.core.design_views import discoverable_work
    from apps.core.read_budget import ReadLimit, limit_queries
    from apps.core.read_observation import observation_scope
    from . import finished_needs

    params=work_queue_params(values)
    queue,q,line=params['queue'],params['q'],params.get('line','')
    query=discoverable_work(actor) if scope is None else scope
    known_lines = set(query.order_by().values_list('definition', flat=True).distinct())
    line_choices = sorted((key, value['title']) for key, value in DEFINITIONS.items() if key in known_lines)
    if line:query=query.filter(definition=line)
    if q:query=query.filter(Q(request__reference__icontains=q)|Q(case__title__icontains=q)|Q(key__icontains=q))
    if queue=='verified':query=query.filter(status='verified')
    elif queue=='exceptions':query=query.filter(status__in=['blocked','owner_needed','configuration_needed','waiting_effect','followup_needed','ready','waiting'])|query.filter(invoice__invoicejob__status='unknown')|query.filter(definition__in=['pmo-issues/v1','finance-ledger/v1','finance-bu/v1','engagement/v1','pmo-minutes/v1','pmo-escalation/v1','pmo-weekly-report/v1','pmo-leadership-report/v1','finance-schedules/v1','finance-ppe/v1','finance-forecast/v1','finance-payroll/v1','pmo-emergency/v1','pmo-change/v1','rfp-response/v1','planning/v1','commercial/v1','delivery-release/v1','delivery-hypercare/v1','delivery-archive/v1','delivery-handover/v1','delivery-closure/v1','delivery-go-live/v1','finance-accounts/v1'],status='verified')
    elif queue=='needs_me':query=finished_needs.candidates(query.exclude(status='cancelled'))
    elif queue=='mine':query=query.filter(actor=actor)
    elif queue=='waiting':
        query=with_bid_assigner(query).filter(Q(status__in=WAITING_STATUSES)|Q(bid_assigner=actor.pk,definition='commercial/v1',
            key__startswith='bid-work:')&~Q(actor=actor)&~Q(status__in=['verified','cancelled']))
    else:query=query.exclude(status__in=['verified','cancelled'])
    paginator = Paginator(query.distinct().order_by('-updated_at', '-pk'), page_size)
    candidates = paginator.get_page(values.get('page'))
    items=[];deferred=[];evaluated=0;deadline=monotonic()+9
    for skipped in range(empty_page_lookahead + 1):
        # Finished work that a cheap question settles is not prepared at all.
        quiet=finished_needs.nothing_asked(actor,list(candidates),deadline=deadline) if queue=='needs_me' else ()
        for work in candidates:
            if work.pk in quiet:
                evaluated+=1
                continue
            try:
                with observation_scope(), limit_queries(1400, deadline=deadline):
                    row=listed_presentation(actor,work)
            except ReadLimit:
                deferred.append(work)
                continue
            evaluated+=1
            if queue=='verified' and row.get('readiness_changed'):continue
            if queue=='exceptions' and not exception_inbox_row(row,work.status):continue
            if queue=='needs_me' and not row['needs_me']:continue
            if queue=='waiting' and row['needs_me']:continue
            if queue=='decisions' and not decision_inbox_row(row):continue
            if queue=='unassigned' and row['owner']!='Unassigned':continue
            if include_row is not None and not include_row(work, row):continue
            items.append(row)
        if items or deferred or not candidates.has_next() or skipped == empty_page_lookahead:
            break
        candidates = paginator.page(candidates.next_page_number())
    from apps.finance.payroll_questions import queue_cards as payroll_question_cards
    questions=payroll_question_cards(actor,queue,q,line)
    return {'rows':items,'candidates':candidates,'deferred':deferred,'payroll_questions':questions,
        'queue':queue,'queues':QUEUES,'q':q,'line':line,'line_choices':line_choices,'work_query':'?'+urlencode(params),
        'line_title':DEFINITIONS[line]['title'] if line else '', 'as_of':timezone.now(),
        'evaluated':evaluated,'limited':bool(deferred),'sample_mode':bool(items) and all(r['work'].case.synthetic for r in items)}


class StartForm(StartWithBackground):
    key=forms.CharField(widget=forms.HiddenInput,max_length=100)
    assistant_turn=forms.UUIDField(required=False,widget=forms.HiddenInput)
    draft_version=forms.IntegerField(required=False,min_value=1,widget=forms.HiddenInput)
    case=forms.ModelChoiceField(queryset=Case.objects.none())
    mode=forms.ChoiceField(required=False,initial='completion',choices=[('completion','PMO completion'),('existing-preparation/v1','Existing Finance preparation')])
    from apps.finance.models import BillingPreparation, Invoice
    preparation=forms.ModelChoiceField(queryset=BillingPreparation.objects.none(),required=False,label='Exact collective usage or fixed-contract preparation')
    invoice=forms.ModelChoiceField(queryset=Invoice.objects.none(),required=False,label='Existing native invoice (required if already drafted)')
    due_date=forms.DateField(required=False,widget=forms.DateInput(attrs={'type':'date'}),label='Exact invoice due date for existing preparation')
    coverage=forms.ModelChoiceField(queryset=BillingCoverage.objects.none(),required=False,label='Contract and service (PMO completion only)')
    handoff=forms.ModelChoiceField(queryset=Handoff.objects.none(),required=False,label='PMO completion received by Finance')
    reference=forms.CharField(max_length=100,label='Invoice reference')
    revision=forms.IntegerField(min_value=1,widget=forms.HiddenInput)
    def __init__(self,actor,data=None,case_id=None):
        super().__init__(data=data,initial={'key':uuid4().hex})
        cases=granted(actor,['finance.read','factory.start']).filter(kind='project');self.fields['case'].queryset=cases
        self.fields['case'].label_from_instance=workspace_name
        selected=cases.filter(pk=case_id).first() if case_id else None
        if selected:
            self.fields['case'].initial=selected;self.fields['revision'].initial=selected.revision
            self.fields['coverage'].queryset=BillingCoverage.objects.filter(case=selected)
            self.fields['handoff'].queryset=Handoff.objects.filter(case=selected).select_related('milestone')
            self.fields['handoff'].label_from_instance=lambda h:h.milestone.name
            from apps.finance.models import BillingPreparation, Invoice
            from apps.finance.fixed_charge import preparation_access
            ids=[]
            for prep in BillingPreparation.objects.filter(case=selected).filter(Q(kind='fixed_contract')|Q(kind='usage',usage__collective_acceptance__isnull=False)):
                try:preparation_access(actor,prep)
                except (PermissionDenied,ValidationError):continue
                ids.append(prep.pk)
            self.fields['preparation'].queryset=BillingPreparation.objects.filter(pk__in=ids)
            self.fields['preparation'].label_from_instance=lambda p:f'{p.kind} preparation #{p.pk}: {p.result.get("total")} {p.result.get("currency")}'
            self.fields['invoice'].queryset=Invoice.objects.filter(case=selected,preparation_id__in=ids)
            self.fields['invoice'].label_from_instance=lambda i:f'{i.reference} v{i.version} (preparation #{i.preparation_id})'

    def clean(self):
        values=super().clean()
        from adapters.billing_usage import KEY

        if values.get('reference') and not KEY.fullmatch(values['reference']):
            self.add_error('reference', 'Use a valid invoice reference.')
        values['mode']=values.get('mode') or 'completion'
        fields=['preparation'] if values.get('mode')=='existing-preparation/v1' else ['coverage','handoff']
        for field in fields:
            if not values.get(field):self.add_error(field,'Select the exact source for this intake mode.')
        return values


def start_invoice(actor, values):
    case_id, key, reference, revision = (values['case'].pk, values['key'], values['reference'], values['revision'])
    if values['mode']=='existing-preparation/v1':
        from .factory_invoice_intake import start as start_preparation

        return start_preparation(actor,case_id,key,values['preparation'].pk,reference,values['due_date'],revision,
                                 values['invoice'].pk if values['invoice'] else None)
    return d.start(actor,case_id,key,values['coverage'].pk,values['handoff'].pk,reference,revision)


def responsibility_names(case,value,cache=None):
    """Nominations are readable facts, never authority; do not expose foreign accounts."""
    from apps.policy.factory_routing_validators import principal
    labels={'process_owner_id':'Invoice process owner','activity_owner_id':'Review routing owner',
        'policy_owner_id':'Review policy owner','governance_resolver_id':'Responsibility resolver'}
    rows=[];cache={} if cache is None else cache;people={}
    for key,label in labels.items():
        pk=value.get(key) if isinstance(value,dict) else None
        cache_key=(case._state.db,str(case.pk),pk,key=='governance_resolver_id') if pk is None or type(pk) is int else None
        if cache_key in cache:
            rows.append({'label':label,**cache[cache_key]});continue
        person=None
        if type(pk) is int and pk>0:
            if pk not in people:people[pk]=get_user_model().objects.filter(pk=pk,grant__case=case).distinct().first()
            person=people[pk]
        name=(person.get_full_name() or person.username) if person else 'Not assigned' if pk is None else 'Account unavailable in this workspace'
        status='Unknown' if pk is None else 'Current workspace access' if person and principal(case,pk,key=='governance_resolver_id') else 'Access needs review'
        fact={'name':name,'status':status}
        if cache_key is not None:cache[cache_key]=fact
        rows.append({'label':label,**fact})
    return rows


class ProfileForm(forms.Form):
    provider=forms.ChoiceField(required=False,label='Coordinator selection',choices=[('','Not decided'),('synthetic_factory_v1','Isolated test coordinator'),('governed_factory_v1','Configured coordinator')])
    max_steps=forms.IntegerField(min_value=1,max_value=100,label='Maximum agent decisions')
    max_tokens=forms.IntegerField(min_value=1,max_value=1000000,label='Shared token allowance')
    tokens_per_call=forms.IntegerField(min_value=1,max_value=32000,label='Tokens reserved per decision')
    max_children=forms.IntegerField(min_value=1,max_value=100,label='Maximum activity records')
    max_depth=forms.IntegerField(min_value=1,max_value=5,label='Maximum delegation depth')
    lease_seconds=forms.IntegerField(min_value=1,max_value=300,label='Worker lease in seconds')
    max_age_seconds=forms.IntegerField(min_value=1,max_value=31536000,label='Maximum evidence age in seconds')
    required_evidence_kinds=forms.CharField(label='Required source types, separated by commas')
    information_resolver_id=forms.ModelChoiceField(queryset=get_user_model().objects.none(),required=False,label='Information resolver')
    executor_id=forms.ModelChoiceField(queryset=get_user_model().objects.none(),required=False,label='Invoice executor')
    evidence=forms.ModelChoiceField(queryset=Evidence.objects.none(),label='Recorded configuration decision')
    enabled=forms.BooleanField(required=False,label='Enable this execution profile')
    def __init__(self,case,*args,definition='pmo-finance/v1',**kwargs):
        super().__init__(*args,**kwargs);self.case=case;self.fields['evidence'].queryset=Evidence.objects.filter(case=case,kind='policy_decision')
        for field,action in [('information_resolver_id','factory.information'),('executor_id','factory.execute')]:
            self.fields[field].queryset=get_user_model().objects.filter(is_active=True,grant__case=case,grant__active=True,grant__action=action).distinct()
        if definition in ['pmo-escalation/v1','delivery-go-live/v1','pmo-change/v1','pmo-emergency/v1']:
            preparers=get_user_model().objects.filter(is_active=True)
            for action in ['case.read','issue.read' if definition=='pmo-escalation/v1' else 'emergency.read' if definition=='pmo-emergency/v1' else 'change.read' if definition=='pmo-change/v1' else 'delivery.read','factory.execute','issue.escalate' if definition=='pmo-escalation/v1' else 'emergency.manage' if definition=='pmo-emergency/v1' else 'change.manage' if definition=='pmo-change/v1' else 'delivery.manage','document.draft','document.request_review']:
                if definition=='pmo-escalation/v1' and action=='document.request_review':continue
                preparers=preparers.filter(grant__case=case,grant__active=True,grant__action=action)
            self.fields['preparer_id']=forms.ModelChoiceField(queryset=preparers.distinct(),required=False,label='Existing escalation communication preparer' if definition=='pmo-escalation/v1' else 'Existing Emergency report preparer' if definition=='pmo-emergency/v1' else 'Existing change preparer' if definition=='pmo-change/v1' else 'Existing PM for report preparation',
                help_text='Selection grants no issue or document authority.' if definition=='pmo-escalation/v1' else 'Selection does not grant Emergency or document permissions.' if definition=='pmo-emergency/v1' else 'Selection does not grant change or document permissions.' if definition=='pmo-change/v1' else 'Selection does not confer PM authority. Current business-role assignment is checked again at execution.')

    def clean_provider(self):
        value=self.cleaned_data['provider']
        if value=='synthetic_factory_v1' and not self.case.synthetic:raise forms.ValidationError('Synthetic factory provider cannot activate for operational data')
        return value


class PlanningStartForm(StartWithBackground):
    definition=forms.CharField(initial='planning/v1',widget=forms.HiddenInput)
    key=forms.CharField(max_length=100,widget=forms.HiddenInput)
    assistant_turn=forms.UUIDField(required=False,widget=forms.HiddenInput)
    draft_version=forms.IntegerField(required=False,min_value=1,widget=forms.HiddenInput)
    case=forms.ModelChoiceField(queryset=Case.objects.none(),label='Project')
    packet=forms.ModelChoiceField(queryset=Evidence.objects.none(),label='Current planning packet')
    reference=forms.CharField(max_length=100,label='Work reference')
    revision=forms.IntegerField(min_value=1,widget=forms.HiddenInput)
    def __init__(self,actor,data=None,case_id=None):
        super().__init__(data=data,initial={'key':uuid4().hex})
        cases=granted(actor,['planning.read','factory.start']).filter(kind='project');self.fields['case'].queryset=cases
        self.fields['case'].label_from_instance=workspace_name
        selected=cases.filter(pk=case_id).first() if case_id else None
        if selected:
            self.fields['case'].initial=selected;self.fields['revision'].initial=selected.revision
            packet=Evidence.objects.filter(case=selected,kind='planning_packet').order_by('-version').first()
            self.fields['packet'].queryset=Evidence.objects.filter(pk=packet.pk) if packet else Evidence.objects.none()
            self.fields['packet'].label_from_instance=lambda e:'Planning packet, version '+str(e.version)


class CommercialStartForm(StartWithBackground):
    definition=forms.CharField(initial='commercial/v1',widget=forms.HiddenInput)
    key=forms.CharField(max_length=100,widget=forms.HiddenInput)
    assistant_turn=forms.UUIDField(required=False,widget=forms.HiddenInput)
    draft_version=forms.IntegerField(required=False,min_value=1,widget=forms.HiddenInput)
    case=forms.ModelChoiceField(queryset=Case.objects.none(),label='Project')
    reference=forms.CharField(max_length=100,label='Commercial work reference')
    predecessor=forms.IntegerField(required=False,widget=forms.HiddenInput)
    revision=forms.IntegerField(min_value=1,widget=forms.HiddenInput)
    def __init__(self,actor,data=None,case_id=None):
        from apps.pmo import commercial_intake
        from apps.pmo.costing_models import CostingRule,CostingOracle
        from apps.pmo.models import CommercialRevision,CommercialCase
        from apps.documents.models import Template
        super().__init__(data=data,initial={'key':uuid4().hex})
        cases=granted(actor,['factory.start','commercial.prepare','costing.read','costing.source.read']).filter(kind='project')
        self.fields['case'].queryset=cases;self.fields['case'].label_from_instance=workspace_name
        selected=cases.filter(pk=case_id).first() if case_id else None
        specs={'requirements':('Requirements',['requirements']),'plan':('Project plan',['plan']),
            'engineering_estimate':('Engineering effort and timeline',['engineering_estimate']),'security_estimate':('Security effort and timeline',['security_estimate']),
            'sow':('SOW content',['sow']),'inputs':('Declared costing inputs',['p14_inputs']),'context_id':('Request or client feedback context',['requirements','client_feedback','change_request'])}
        for key,(label,kinds) in specs.items():
            query=Evidence.objects.filter(case=selected,kind__in=kinds) if selected else Evidence.objects.none()
            if key != 'inputs':
                query=public_evidence(query)
            self.fields[key]=forms.ModelChoiceField(queryset=query,required=False,label=label)
            self.fields[key].label_from_instance=lambda e:e.source+' · version '+str(e.version)
        rule_query=CostingRule.objects.filter(case=selected)
        oracle_query=CostingOracle.objects.filter(rule__case=selected)
        if selected:
            from apps.pmo import costing
            try:
                _,rule,oracle,_=costing.configured(selected,actor)
                rule_query=rule_query | CostingRule.objects.filter(pk=rule.pk)
                if oracle:
                    oracle_query=oracle_query | CostingOracle.objects.filter(pk=oracle.pk)
            except (PermissionDenied,ValidationError):
                pass
        for key,label,query in [('rule_id','Calculator rule',rule_query),('oracle_id','Independent example set',oracle_query),
            ('template_id','Client SOW template',Template.objects.filter(case=selected,definition__document_type='sow')),('predecessor_id','Prior commercial proposal',CommercialRevision.objects.filter(dossier__case=selected))]:
            self.fields[key]=forms.ModelChoiceField(queryset=query if selected else query.none(),required=False,label=label)
            self.fields[key].label_from_instance=lambda obj:getattr(obj,'reference',getattr(obj,'name','Proposal'))+' · '+str(getattr(obj,'version',getattr(obj,'number','')))
        if selected:
            self.fields['case'].initial=selected;self.fields['revision'].initial=selected.revision
            old=commercial_intake.latest(selected)
            if old:
                self.fields['predecessor'].initial=old.pk
                try:
                    for key,value in commercial_intake.read(actor,selected,old).items():self.fields[key].initial=value
                except (ValidationError,PermissionDenied):pass
            self.fields['predecessor_id'].initial=CommercialCase.objects.filter(case=selected).values_list('current_id',flat=True).first()

def start_commercial(actor, values):
    from apps.pmo import commercial_intake
    from .factory_commercial import start
    from adapters.commercial_intake import FIELDS

    sources = {key: values[key].pk if values[key] else None for key in FIELDS}
    head = commercial_intake.capture(actor,values['case'].pk,sources,values['predecessor'],values['revision'])
    work = start(actor,values['case'].pk,values['key'],head.pk,values['reference'])
    if values['assistant_turn'] and work.request != {'intake': head.pk, 'reference': values['reference']}:
        raise ValidationError('Commercial work already exists with different inputs. Open it to record a correction.')
    return work
