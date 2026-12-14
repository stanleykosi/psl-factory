from apps.pmo.go_live_attestations import parse_attestation
from apps.pmo import rfp_fresh_intake
from uuid import uuid4
from urllib.parse import urlencode
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import render,redirect,get_object_or_404
from django.utils import timezone
from django.db.models import OuterRef, Q, Subquery
from django.views.decorators.http import require_http_methods, require_safe
from django.urls import reverse
from django.utils.dateparse import parse_datetime
from apps.identity.models import Grant
from apps.core.models import Evidence,Case,Audit
from apps.core.read_observation import observed_value, read_observation
from apps.core.evidence_access import public_evidence
from apps.core.templatetags.studio_ui import readable
from apps.core.presentation import workspace_name
from apps.core.workbench import granted,active
from apps.finance.models import BillingCoverage,Handoff,InvoiceJob,InvoiceIssue,InvoiceDelivery
from apps.policy.factory_validators import COMPONENT
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import active_component,reference_values,transition,resolve
from apps.policy.models import Configuration
from .models import FactoryWork,HumanTask
from . import factory as d
from .factory_progress_views import StartWithBackground, start_work, started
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


@login_required
@require_safe
def intake(request):
    queue=request.GET.get('queue','needs_me')
    if queue not in QUEUES:queue='needs_me'
    from apps.agents.assistant import cases_for
    from .factory_change_intake import pending_intakes
    options = intake_options(request.user)
    q = request.GET.get('q','').strip()[:120]
    selected = request.GET.get('entry') == 'default' and len(options) == 1
    if selected:
        response = redirect(reverse('factory_create') + '?' + urlencode({'definition': options[0]['definition'], 'queue': queue, 'q': q}))
        response['Cache-Control'] = 'no-store'
        return response
    from apps.identity.factory_access import startable_lines
    groups = {department: [] for department in DEPARTMENTS}
    available = {option['definition'] for option in options}
    # D-217: only the lines the person's base roles let them start are shown at all.
    lines = startable_lines(request.user)
    from apps.identity.factory_access import REMOVED_LINES
    for option in intake_catalogue():
        if option['definition'] not in REMOVED_LINES and (lines is None or option['definition'] in lines):
            groups[option['department']].append({**option, 'available': option['definition'] in available})
    from .process_directory import entries
    from apps.identity.factory_access import project_cases
    response=render(request,'factory/intake.html',{'options':options,'has_projects':project_cases(request.user).exists(),'groups':groups,'processes':entries(available),'change_intakes':pending_intakes(request.user),'queue':queue,'q':q,
        'can_ask_tola': cases_for(request.user, 'tola').exists()})
    response['Cache-Control']='no-store';return response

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
def presentation(actor,work,*,focus=None,include_progress=False):
    from apps.agents.factory_coordinator import decorate
    from .factory_preparers import decorate as preparation
    return decorate(actor,work,preparation(actor,work,_presentation(actor,work,focus=focus,include_progress=include_progress)))

LIST_ROW_SECONDS=60

def listed_presentation(actor,work):
    """presentation() for a queue or count row, remembered for a minute (reads only; the work page stays uncached).

    My work and its counts present up to 50 rows per poll, about a second each. The key holds the reader, the work
    item's revision and last change, and the reader's active grants and staff memberships, so any change to the work
    or to the reader's access rebuilds the row on the next read. Other records shown in a row may lag by up to a minute."""
    import hashlib
    from django.core.cache import cache
    from apps.identity.models import Grant, StaffMembership
    # The reader's access is the same for every row of one read, so a list or count asks for it once.
    access=observed_value(('listed-access',actor.pk),lambda:[
        list(Grant.objects.filter(user_id=actor.pk,active=True).order_by('pk').values_list('pk',flat=True)),
        list(StaffMembership.objects.filter(user_id=actor.pk,active=True).order_by('pk').values_list('pk','mode','role'))])
    # A weekly report can need review as soon as a project record changes, even if the work itself was untouched.
    source_revision = str(work.case.revision) if work.definition == 'pmo-weekly-report/v1' else ''
    key='work-row:'+hashlib.sha256('|'.join([str(actor.pk),str(work.pk),str(work.revision),source_revision,
        work.updated_at.isoformat() if work.updated_at else '',repr(access)]).encode()).hexdigest()
    row=cache.get(key)
    if row is None:
        row=presentation(actor,work)
        cache.set(key,row,LIST_ROW_SECONDS)
    # The remembered row carries the work as it was first read; callers rely on their own instance (queue
    # annotations such as assistant_agent, has_attempt and last_verification_at), so hand back this one.
    return settled({**row,'work':work} if 'work' in row else row)

def _presentation(actor,work,*,focus=None,include_progress=False):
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
            row.update(invoice_sending=True,needs_me=False,state='Confirming invoice delivery',
                       next_action='Checking the issue and delivery receipts. No further send is needed.')
        if not jobs and work.status in ('ready', 'waiting') and row['invoice_decisions'] and row['invoice_decisions'][0].verdict == 'approve':
            from .factory_progress import invoice_release_ready
            try:
                if d.invoices.invoice_lead(actor, work.case) and invoice_release_ready(work, actor):
                    row.update(can_release_invoice=True, needs_me=True, state='Approved and ready to send',
                               owner=actor.get_full_name() or actor.username, next_action='Issue and send invoice')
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
        row['delivery']=projection(actor,work)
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
        row.update(next_action=panel['next_action'],blocker=panel['finding'],readiness_changed=panel['readiness_changed'],can_reassess=False)
        row['can_advance']=row['can_advance'] and bool(panel['next_options'])
        if panel['readiness_changed']:row['state']='Supplied incumbent verification needs revalidation'
        elif panel['native']['stage']=='review':row.update(state='Awaiting independent Finance review',owner=', '.join(panel['reviewer_names']) or 'Unassigned',needs_me=panel['can_review'],department_wait=panel['can_review'])
        elif panel['native']['stage']=='observation':row.update(state='Awaiting current supplied incumbent observation',needs_me=permitted(actor,work,'ledger.verify'),department_wait=permitted(actor,work,'ledger.verify'))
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
        if panel['review_roles']:row.update(needs_me=True,department_wait=True,owner=actor.get_full_name() or actor.username,state='Awaiting native forecast review')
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

@login_required
def index(request):
    from apps.identity import role_work
    from apps.identity.role_work_views import page_number

    # Retain legacy filtered workspace links while making the root a work-first surface.
    if any(k in request.GET for k in ['kind','area','tenant']):
        from apps.core.workbench_views import home
        return home(request)
    context = queue_context(request.user, request.GET)
    positions = role_work.workspace_positions(request.user)
    context['role_heading'] = ' · '.join(dict.fromkeys(position['name'] for position in positions))
    context['workspace_positions'] = positions
    if (positions or context['queue'] == 'decisions') and context['queue'] in ('needs_me', 'decisions') and not (
            context['q'] or context['line']):
        context['assignments'] = role_work.dashboard(request.user, page_number(request.GET.get('assignments_page')),
                                                    positions=positions, include_workspace_decisions=False)
    response=render(request,'factory/queue.html',context)
    response['Cache-Control']='no-store';return response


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

    params=work_queue_params(values)
    queue,q,line=params['queue'],params['q'],params.get('line','')
    query=discoverable_work(actor) if scope is None else scope
    known_lines = set(query.order_by().values_list('definition', flat=True).distinct())
    line_choices = sorted((key, value['title']) for key, value in DEFINITIONS.items() if key in known_lines)
    if line:query=query.filter(definition=line)
    if q:query=query.filter(Q(request__reference__icontains=q)|Q(case__title__icontains=q)|Q(key__icontains=q))
    if queue=='verified':query=query.filter(status='verified')
    elif queue=='exceptions':query=query.filter(status__in=['blocked','owner_needed','configuration_needed','waiting_effect','followup_needed','ready','waiting'])|query.filter(invoice__invoicejob__status='unknown')|query.filter(definition__in=['pmo-issues/v1','finance-ledger/v1','finance-bu/v1','engagement/v1','pmo-minutes/v1','pmo-escalation/v1','pmo-weekly-report/v1','pmo-leadership-report/v1','finance-schedules/v1','finance-ppe/v1','finance-forecast/v1','finance-payroll/v1','pmo-emergency/v1','pmo-change/v1','rfp-response/v1','planning/v1','commercial/v1','delivery-release/v1','delivery-hypercare/v1','delivery-archive/v1','delivery-handover/v1','delivery-closure/v1','delivery-go-live/v1','finance-accounts/v1'],status='verified')
    elif queue=='needs_me':query=query.exclude(status='cancelled').exclude(status='verified',definition='pmo-finance/v1')
    elif queue=='mine':query=query.filter(actor=actor)
    elif queue=='waiting':
        query=with_bid_assigner(query).filter(Q(status__in=WAITING_STATUSES)|Q(bid_assigner=actor.pk,definition='commercial/v1',
            key__startswith='bid-work:')&~Q(actor=actor)&~Q(status__in=['verified','cancelled']))
    else:query=query.exclude(status__in=['verified','cancelled'])
    paginator = Paginator(query.distinct().order_by('-updated_at', '-pk'), page_size)
    candidates = paginator.get_page(values.get('page'))
    items=[];deferred=[];evaluated=0;deadline=monotonic()+9
    for skipped in range(empty_page_lookahead + 1):
        for work in candidates:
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

def assistant_origin(request, form, envelope):
    turn_id = request.GET.get('assistant_turn')
    if request.method != 'GET' or not turn_id:
        return None
    from apps.agents.assistant import cited_record, work_intent
    from apps.agents.assistant_drafts import FIELDS, latest

    try:
        turn = work_intent(request.user, turn_id, envelope, request.GET.get('case'))
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect('design_agents')
    if turn.started_work_id:
        return redirect('factory_detail', work_id=turn.started_work_id)
    form.initial.update({'assistant_turn': turn.pk, 'key': str(turn.pk)})
    draft = latest(turn)
    if draft:
        form.initial.update(draft.payload)
        form.initial['draft_version'] = draft.number
    field = FIELDS[envelope][0]
    pk = cited_record(turn, field)
    if pk is not None and form.fields[field].queryset.filter(pk=pk).exists():
        form.initial[field] = pk
    return None


@transaction.atomic
def submit_start(request, form_values, envelope, start_native):
    from apps.agents import assistant_drafts

    if request.POST.get('action') == 'save_draft':
        assistant_drafts.save(request.user, envelope, form_values)
        return redirect(reverse('factory_create') + '?' + urlencode({
            'definition': envelope, 'case': form_values['case'].pk, 'assistant_turn': form_values['assistant_turn'],
        }))
    if form_values['assistant_turn']:
        work = assistant_drafts.start(request.user, envelope, form_values, start_native)
    else:
        work = start_native()
    return started(request, work, form_values['background'])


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


@login_required
def create(request):
    envelope=request.POST.get('definition',request.GET.get('definition','pmo-finance/v1'))
    from apps.identity.factory_access import ALL_LINES, LINE_REFUSAL, REMOVED_LINES, may_start
    if envelope in REMOVED_LINES:
        return render(request,'factory/line_refused.html',{'message':REMOVED_LINES[envelope]},status=403)
    if envelope in ALL_LINES and not may_start(request.user, envelope):
        # D-217: the same base-role rule as the Start work list and the API, before any project or source is read.
        return render(request,'factory/line_refused.html',{'message':LINE_REFUSAL},status=403)
    if envelope == rfp_fresh_intake.LINE:
        from .factory_fresh_bid_views import create as log_bid
        return log_bid(request)
    if envelope not in {line for line, _, _, _ in INTAKES}:raise Http404
    if envelope=='rfp-response/v1':
        from .factory_rfp_views import create as create_rfp
        return create_rfp(request)
    if envelope=='finance-accounts/v1':
        from .factory_accounting_views import create as create_accounting
        return create_accounting(request)
    if envelope=='pmo-issues/v1':
        from .factory_issue_views import create
        return create(request)
    if envelope=='pmo-minutes/v1':
        from .factory_minutes_views import create
        return create(request)
    if envelope=='finance-ledger/v1':
        from .factory_ledger_views import create
        return create(request)
    if envelope=='finance-schedules/v1':
        from .factory_schedules_views import create
        return create(request)
    if envelope=='finance-ppe/v1':
        from .factory_ppe_views import create
        return create(request)
    if envelope=='pmo-leadership-report/v1':
        from .factory_leadership_views import ReportingProfileForm
        form_class=ReportingProfileForm
    if envelope=='pmo-weekly-report/v1':
        from .factory_reporting_views import ReportingProfileForm
        form_class=ReportingProfileForm
    elif envelope=='finance-forecast/v1':
        from .factory_forecast_views import create as create_forecast
        return create_forecast(request)
    if envelope=='finance-bu/v1':
        from .factory_bu_views import create as create_bu
        return create_bu(request)
    if envelope=='finance-payroll/v1':
        from .factory_payroll_views import create as create_payroll
        return create_payroll(request)
    if envelope=='pmo-escalation/v1':
        from .factory_escalation_views import create
        return create(request)
    if envelope=='pmo-emergency/v1':
        from .factory_emergency_views import create as create_emergency
        return create_emergency(request)
    if envelope=='pmo-change/v1':
        from .factory_change_views import create as create_change
        return create_change(request)
    if envelope=='delivery-go-live/v1':
        from .factory_go_live_views import create as create_go_live
        return create_go_live(request)
    if envelope=='delivery-closure/v1':
        from .factory_closure_views import create as create_closure
        return create_closure(request)
    if envelope=='delivery-handover/v1':
        from .factory_handover_views import create as create_handover
        return create_handover(request)
    if envelope=='delivery-archive/v1':
        from .factory_archive_views import create as create_archive
        return create_archive(request)
    if envelope=='delivery-hypercare/v1':return create_delivery(request,envelope)
    if envelope=='delivery-release/v1':return create_delivery(request)
    if envelope=='commercial/v1':return create_commercial(request)
    if envelope=='engagement/v1':
        from .factory_engagement_views import create
        return create(request)
    if envelope=='pmo-leadership-report/v1':
        from .factory_leadership_views import create
        return create(request)
    if envelope=='pmo-weekly-report/v1':
        from .factory_reporting_views import create
        return create(request)
    if envelope=='planning/v1':return create_planning(request)
    case_id=request.POST.get('case') if request.method=='POST' else request.GET.get('case')
    try:form=StartForm(request.user,request.POST if request.method=='POST' else None,case_id)
    except (ValueError,ValidationError):
        form=StartForm(request.user,data={});form.is_valid();form.add_error(None,'Choose an available workspace.')
    if request.method=='POST' and form.is_valid():
        v=form.cleaned_data
        try:
            return submit_start(request, v, envelope, lambda: start_invoice(request.user, v))
        except ValidationError as exc:form.add_error(None,str(exc))
    response = assistant_origin(request, form, envelope)
    if response is not None:
        return response
    return render(request,'factory/start.html',{'form':form,'available_cases':granted(request.user,['finance.read','factory.start']).filter(kind='project')})

@login_required
@require_http_methods(['GET','HEAD','POST'])
def detail(request,work_id,focus=None):
    from apps.core.read_observation import observation_scope

    if request.method in ['GET', 'HEAD']:
        with observation_scope():
            return _detail(request, work_id, focus)
    return _detail(request, work_id, focus)


def _detail(request,work_id,focus=None):
    from .screen_focus import SCREENS, require_action

    work=visible(request.user,work_id=work_id).first()
    if work is None:
        if request.method in ('GET','HEAD'):
            from apps.identity.work_access_views import unavailable
            return unavailable(request,work_id)
        raise Http404
    if focus and focus not in SCREENS.get(work.definition, {}):
        raise Http404
    if work.definition=='process-handoff/v1':
        from .native_station_views import detail
        return detail(request,work)
    if work.definition=='engagement/v1':
        from .factory_engagement_views import detail as engagement_detail
        return engagement_detail(request,work)
    if work.definition=='rfp-response/v1':
        from .factory_rfp_views import detail as rfp_detail
        return rfp_detail(request,work,focus)
    if work.definition=='finance-accounts/v1':
        from .factory_accounting_views import detail as accounting_detail
        return accounting_detail(request,work,focus)
    if work.definition=='pmo-issues/v1':
        from .factory_issue_views import detail
        return detail(request,work)
    if work.definition=='pmo-minutes/v1':
        from .factory_minutes_views import detail
        return detail(request,work,focus)
    if work.definition=='finance-ledger/v1':
        from .factory_ledger_views import detail
        return detail(request,work,focus)
    if work.definition=='finance-schedules/v1':
        from .factory_schedules_views import detail
        return detail(request,work,focus)
    if work.definition=='finance-ppe/v1':
        from .factory_ppe_views import detail
        return detail(request,work,focus)
    if work.definition=='finance-forecast/v1':
        from .factory_forecast_views import detail as forecast_detail
        return forecast_detail(request,work,focus)
    if work.definition=='finance-bu/v1':
        from .factory_bu_views import detail as bu_detail
        return bu_detail(request,work,focus)
    if work.definition=='finance-payroll/v1':
        from .factory_payroll_views import detail as payroll_detail
        return payroll_detail(request,work,focus)
    if work.definition=='pmo-escalation/v1':
        from .factory_escalation_views import detail
        return detail(request,work,focus)
    if work.definition=='pmo-leadership-report/v1':
        from .factory_leadership_views import detail
        return detail(request,work,focus)
    if work.definition=='pmo-weekly-report/v1':
        from .factory_reporting_views import detail
        return detail(request,work,focus)
    if work.definition=='pmo-emergency/v1':
        from .factory_emergency_views import detail as emergency_detail
        return emergency_detail(request,work,focus)
    if work.definition=='pmo-change/v1':
        from .factory_change_views import detail as change_detail
        return change_detail(request,work)
    if work.definition=='delivery-go-live/v1':
        from .factory_go_live_views import detail as go_live_detail
        return go_live_detail(request,work,focus)
    if work.definition=='delivery-closure/v1':
        from .factory_closure_views import detail as closure_detail
        return closure_detail(request,work,focus)
    if work.definition=='delivery-handover/v1':
        from .factory_handover_views import detail as handover_detail
        return handover_detail(request,work,focus)
    if work.definition=='delivery-archive/v1':
        from .factory_archive_views import detail as archive_detail
        return archive_detail(request,work)
    params=work_queue_params(request.GET,work=work)
    return_queue,q=params['queue'],params['q']
    if request.method=='POST':
        try:
            operation=request.POST.get('action');revision=int(request.POST.get('revision','0'))
            require_action(work, focus, operation)
            if operation=='observe_department' and work.definition!='planning/v1' or operation=='reassess' and work.definition not in ['planning/v1','commercial/v1','delivery-release/v1','delivery-hypercare/v1']:raise ValidationError('Choose an action available for this work')
            if operation=='replace_preparation':
                from .factory_invoice_intake import replace
                from datetime import date
                due=date.fromisoformat(request.POST['due_date']) if request.POST.get('due_date') else None
                replace(request.user,work.pk,int(request.POST.get('preparation','0')),request.POST.get('reference',''),due,revision,request.POST.get('reason',''))
            elif operation=='advance':
                if work.definition in {'delivery-release/v1','delivery-hypercare/v1'}:
                    from .factory_progress import set_progress
                    set_progress(request.user,work.pk,revision,True)
                    messages.success(request,'Release follow-up will continue in the background.' if
                                     work.definition=='delivery-hypercare/v1' else 'Release work will continue in the background.')
                    return redirect(request.get_full_path())
                d.advance(request.user,work.pk,revision)
            elif operation=='release_invoice':
                from .factory_progress import queue_invoice_release
                queue_invoice_release(request.user,work.pk,revision)
                messages.success(request,'Invoice issuance and delivery queued. Check for the original receipts.')
                return redirect(request.get_full_path())
            elif operation=='invoice_comment':
                from .factory_invoice_review import comment
                comment(request.user,work.pk,int(request.POST.get('task','0')),
                        int(request.POST.get('task_revision','0')),request.POST.get('comment',''))
                messages.success(request,'Comment recorded for this invoice review.')
                return redirect(request.get_full_path())
            elif operation=='invoice_milestone_proof':
                if work.definition!='pmo-finance/v1':raise ValidationError('Use the exact invoice evidence request')
                from .factory_invoice_information_views import supply
                supply(request,work)
                messages.success(request,'Private milestone proof recorded. It does not approve the invoice.')
                return redirect(request.get_full_path())
            elif operation=='reassess':
                if work.definition=='delivery-hypercare/v1':
                    from .factory_hypercare import reassess
                elif work.definition=='delivery-release/v1':
                    from .factory_delivery import reassess
                elif work.definition=='commercial/v1':
                    from .factory_commercial import reassess
                else:
                    from .factory_planning import reassess
                reassess(request.user,work.pk,revision,request.POST.get('reason',''))
            elif operation=='observe_department':
                from .factory_planning import observe_department
                observe_department(request.user,work.pk,revision,int(request.POST.get('request','0')),int(request.POST.get('receipt','0')),int(request.POST.get('evidence','0')))
            elif operation in ['department_input','department_effort_review','department_input_rules']:
                if work.definition!='planning/v1':raise ValidationError('Planning work required.')
                from .factory_planning import department_action
                department_action(request.user,work.pk,revision,int(request.POST.get('case_revision','0')),operation,request.POST)
            elif operation=='commercial_decision':
                if work.definition!='commercial/v1':raise ValidationError('Commercial work required')
                from .factory_commercial import decide
                decide(request.user,work.pk,revision,request.POST.get('kind'),request.POST.get('target'),request.POST.get('verdict'),int(request.POST.get('evidence','0')),request.POST.get('note',''))
            elif operation=='delivery_decision':
                if work.definition!='delivery-release/v1':raise ValidationError('Delivery work required')
                from .factory_delivery import decide
                decide(request.user,work.pk,revision,request.POST.get('verdict'),int(request.POST.get('evidence','0')),request.POST.get('note',''),int(request.POST.get('case_revision','0')),request.POST.get('packet',''),
                       issue_id=int(request.POST['blocking_issue']) if request.POST.get('blocking_issue') else None)
            elif operation=='delivery_workaround':
                if work.definition!='delivery-release/v1':raise ValidationError('Delivery work required')
                from .factory_delivery import link_client_workaround

                fields = {'return_id', 'issue_state_id', 'response_id', 'review_id'}
                expected_fields = fields | {'action', 'revision', 'case_revision', 'note'}
                if set(request.POST) - expected_fields - {'csrfmiddlewaretoken'} or any(
                        len(request.POST.getlist(key)) != 1 for key in expected_fields):
                    raise ValidationError('Choose the exact current return, issue and reviewed client response.')
                link_client_workaround(request.user, work.pk, revision, int(request.POST['case_revision']),
                                       **{key: int(request.POST[key]) for key in fields}, note=request.POST['note'])
                messages.success(request, 'Client workaround linked for a fresh Planning decision.')
                return redirect(request.get_full_path())
            elif operation=='hypercare_observation':
                if work.definition!='delivery-hypercare/v1':raise ValidationError('Release follow-up work required')
                from .factory_hypercare import observe
                kind=request.POST.get('kind')
                if kind=='release':
                    data={'readiness':int(request.POST['readiness']) if request.POST.get('readiness') else None,
                        'released_at':request.POST.get('released_at',''),'reference':request.POST.get('reference',''),
                        'evidence':int(request.POST.get('evidence','0')),'note':request.POST.get('note',''),
                        'deployment_environment':request.POST.get('deployment_environment'),
                        'private_log':int(request.POST['private_log']) if request.POST.get('private_log') else None}
                elif kind=='acceptance':data={'receipt':int(request.POST.get('receipt','0')),'pm_signature':int(request.POST.get('pm_signature','0')),
                    'client_signature':int(request.POST.get('client_signature','0')),'attestation':parse_attestation(request.POST.get('attestation','')),'packet':request.POST.get('packet',''),'note':request.POST.get('note','')}
                else:raise ValidationError('Choose an actual release or go-live acceptance observation')
                observe(request.user,work.pk,revision,int(request.POST.get('case_revision','0')),kind,data)
            elif operation=='stability_source':
                if work.definition!='delivery-hypercare/v1':raise ValidationError('Release follow-up work required')
                from .factory_hypercare import record_stability
                record_stability(request.user,work.pk,revision,int(request.POST.get('case_revision','0')),request.POST)
            elif operation=='reconcile':d.reconcile(request.user,work.pk,revision)
            elif operation=='stop_invoice_draft':
                from .factory_invoice_cancellation import DraftStop, DraftStopForm
                form = DraftStopForm(request.POST)
                if not form.is_valid():raise ValidationError('Enter a reason of up to 2,000 characters and review the recorded invoice selection.')
                d.manage(request.user, work.pk, revision, 'cancel', draft_stop=DraftStop(**form.cleaned_data))
            elif operation in ['resume','cancel']:d.manage(request.user,work.pk,revision,operation)
            elif operation=='adopt_profile':d.adopt_profile(request.user,work.pk,revision,int(request.POST.get('configuration','0')),request.POST.get('reason',''))
            elif operation=='release_claim':
                t=get_object_or_404(HumanTask,case=work.case,pk=request.POST.get('task'),factory_key__startswith=f'factory:{work.pk}:')
                d.release_task_claim(request.user,t.pk,int(request.POST.get('task_revision','0')),request.POST.get('reason',''))
            elif operation=='claim':
                t=get_object_or_404(HumanTask,case=work.case,pk=request.POST.get('task'),factory_key__startswith=f'factory:{work.pk}:')
                d.claim_task(request.user,t.pk,int(request.POST.get('task_revision','0')))
            elif operation=='decide':
                t=get_object_or_404(HumanTask,case=work.case,pk=request.POST.get('task'),factory_key__startswith=f'factory:{work.pk}:')
                d.decide(request.user,t.pk,int(request.POST.get('task_revision','0')),request.POST.get('verdict'),int(request.POST.get('evidence','0')),request.POST.get('reason',''))
            elif operation=='responsibility_recheck':
                from .factory_routing import recheck
                t=get_object_or_404(HumanTask,case=work.case,pk=request.POST.get('task'),factory_key__startswith=f'factory:{work.pk}:')
                recheck(request.user,t.pk,int(request.POST.get('task_revision','0')),request.POST.get('reason',''))
            elif operation=='information':
                t=get_object_or_404(HumanTask,case=work.case,pk=request.POST.get('task'),factory_key__startswith=f'factory:{work.pk}:')
                d.provide_information(request.user,t.pk,int(request.POST.get('task_revision','0')),int(request.POST.get('case_revision','0')),request.POST.get('kind'),request.POST.get('body',''),request.POST.get('source',''))
            else:raise ValidationError('Choose a current available action')
            messages.success(request,'Action recorded. Check the current work and receipt status.')
            return redirect(request.get_full_path())
        except (ValidationError,ValueError) as exc:
            messages.error(request,' '.join(exc.messages) if isinstance(exc,ValidationError) else 'Review the current recorded references.')
        work=get_object_or_404(visible(request.user, candidates=[work_id]),pk=work_id)
    row=presentation(request.user,work)
    if work.definition == 'pmo-finance/v1' and work.invoice_id:
        from .factory_invoice_cancellation import eligible, existing_issue, readback
        row['invoice_draft_stop'] = readback(request.user, work)
        if row['invoice_draft_stop']:
            row['next_action'] = 'Inspect the cancelled draft and recorded reason'
            selected = row['invoice_draft_stop']['existing_invoice']
            if selected and request.GET.get('existing_invoice') == str(selected.pk):
                row['show_existing_invoice'] = True
        elif row['can_cancel'] and focus != 'decision' and eligible(request.user, work, jobs=row['jobs']):
            row['can_stop_invoice_draft'] = True
            try:
                issue = existing_issue(request.user, work)
                row['invoice_stop_alternative'] = issue.invoice if issue else None
            except (PermissionDenied, ValidationError):
                pass
    if work.definition == 'pmo-finance/v1' and focus in (None, 'decision'):
        from .factory_invoice_review import annotate_comments, context
        from .factory_invoice_information_views import decorate
        row['invoice_context'] = None if row.get('invoice_draft_stop') else context(request.user, row)
        decorate(request.user,row)
        if focus == 'decision' and row['invoice_context']:
            annotate_comments(row)
            if request.method == 'POST' and request.POST.get('action') == 'invoice_comment':
                row['comment_task'] = request.POST.get('task')
                row['comment_draft'] = request.POST.get('comment', '')[:2000]
    if focus is None and row.get('can_release_invoice'):
        row.update(advance_label='Issue and send invoice', advance_action='release_invoice')
    elif work.definition == 'pmo-finance/v1' and focus is None and row['can_advance'] and not row['jobs']:
        from .factory_progress import ACTIVE, invoice_release_ready
        from .models import FactoryProgress
        if not FactoryProgress.objects.filter(work=work, status__in=ACTIVE).exists():
            try:
                if invoice_release_ready(work):
                    row.update(advance_label='Issue and send invoice', advance_action='release_invoice',
                               state='Approved; ready to send')
            except (ValidationError, PermissionDenied):
                pass
    if work.definition=='delivery-hypercare/v1' and request.method=='POST' and request.POST.get('action')=='stability_source':
        from .stability_forms import observation_forms
        row['hypercare']['observation_forms']=observation_forms(request.user,work,request.POST)
    from apps.agents.factory_catalogue import CATALOGUE
    activities=[] if focus else list(work.activities.prefetch_related('attempts').order_by('pk'))
    for activity in activities:
        activity.title=CATALOGUE[activity.kind].title
        for attempt in activity.attempts.all():
            if work.definition=='delivery-hypercare/v1':
                from .factory_hypercare import attempt_projection
                attempt.display_result=attempt_projection(attempt)
            elif work.definition=='delivery-release/v1':
                from .factory_delivery import attempt_projection
                attempt.display_result=attempt_projection(attempt)
            elif work.definition=='planning/v1':
                from .factory_planning import attempt_projection
                attempt.display_result=attempt_projection(attempt)
            elif work.definition=='commercial/v1':
                from .factory_commercial import attempt_projection
                attempt.display_result=attempt_projection(attempt)
            attempt.summary='Activity started with current source references.' if attempt.phase=='started' else 'The activity could not continue.' if attempt.phase=='failed' else 'A native result or next activity was recorded.'
            if attempt.result.get('verified'):
                attempt.summary={'planning/v1':'The current planning artifact and internal delivery handoff match.',
                    'commercial/v1':'Declared costing, the reviewed client version and its recipient receipts match.',
                    'delivery-release/v1':'Native release-evidence readiness matches the current delivery prerequisites.',
                    'delivery-hypercare/v1':'Current observations meet the configured stability criteria; closure and financial release remain separate.'}.get(work.definition,'Native invoice and delivery receipts match the expected output.')
            elif attempt.result.get('dispatch_job'):attempt.summary='Processing was requested from the native invoice worker. Inspect receipts for the observed result.'
            elif attempt.result.get('waiting')=='approval':attempt.summary='The exact publication packet is waiting for an eligible Finance decision.'
            elif attempt.result.get('waiting')=='input':attempt.summary='A native information task records the missing source and configured resolver.'
    proofs=public_evidence(Evidence.objects.filter(case=work.case,kind='invoice_review'))
    job_ids=[j.pk for j in row['jobs']]
    history=Audit.objects.filter(case=work.case,action__startswith='invoice.effect_',data__job__in=job_ids).order_by('pk')
    if job_ids and work.definition == 'pmo-finance/v1':
        from apps.finance.models import InvoiceDelivery, InvoiceIssue
        receipts = {job_id: receipt_id for model in (InvoiceIssue, InvoiceDelivery)
                    for job_id, receipt_id in model.objects.filter(invoice__case=work.case, job_id__in=job_ids)
                    .values_list('job_id', 'pk')}
        for job in row['jobs']:
            job.receipt_id = receipts.get(job.pk)
            job.needs_lookup = d.uncertain_job(job)
    if work.definition=='planning/v1':
        from apps.pmo import planning
        row['planning']=planning.report(request.user,work.case_id)
        row['packet']=work.source_head
        try:planning.read(work.case,work.source_head,'packet','coordinate')
        except (ValidationError,PermissionDenied):row['packet']=None
        row['current_packet']=planning.latest(work.case,'packet')
        from apps.pmo.planning_input_forms import panels as department_panels
        row['department_panels']=department_panels(request.user,work.case,work.source_head,
            row['planning'].get('department_inputs') if row['planning'].get('packet_id')==work.source_head_id else None,
            request.POST,request.POST.get('action'))
        from .factory_planning import owner_panels, readiness_progress
        row['owner_panels']=owner_panels(request.user,work)
        row['planning_progress']=readiness_progress(request.user,work,row['planning'])
        from apps.pmo.models import DeliverySource
        row['handoff']=DeliverySource.objects.filter(dossier__case=work.case,kind='scope_baseline',evidence_id=row['planning'].get('readiness_id')).first() if row['planning'].get('readiness_id') else None
        row['can_read_routing_setup'] = work.status == 'owner_needed' and permitted(request.user, work, 'policy.read')
    if work.definition == 'delivery-hypercare/v1':
        from apps.pmo.delivery import release_observations
        dossier_id = row['hypercare']['dossier'].pk
        row['hypercare']['release_observation'] = release_observations(work.case, [dossier_id], request.user).get(dossier_id)
    template='factory/hypercare_detail.html' if work.definition=='delivery-hypercare/v1' else 'factory/delivery_detail.html' if work.definition=='delivery-release/v1' else 'factory/commercial_detail.html' if work.definition=='commercial/v1' else 'factory/planning_detail.html' if work.definition=='planning/v1' else 'factory/detail.html'
    response=render(request,template,{'case':work.case,'row':row,'activities':activities,'review_evidence':proofs,'effect_history':history,'can_configure':permitted(request.user,work,'policy.configure'),'queue':return_queue,'q':q,'as_of':timezone.now(),'focus':focus})
    response['Cache-Control']='no-store';return response

def responsibility_names(case,value,cache=None):
    """Nominations are readable facts, never authority; do not expose foreign accounts."""
    from apps.policy.factory_routing_validators import principal
    labels={'process_owner_id':'Invoice process owner','activity_owner_id':'Review routing owner',
        'policy_owner_id':'Review policy owner','governance_resolver_id':'Responsibility resolver'}
    rows=[];cache={} if cache is None else cache
    for key,label in labels.items():
        pk=value.get(key) if isinstance(value,dict) else None
        cache_key=(case._state.db,str(case.pk),pk,key=='governance_resolver_id') if pk is None or type(pk) is int else None
        if cache_key in cache:
            rows.append({'label':label,**cache[cache_key]});continue
        person=None
        if type(pk) is int and pk>0:
            person=get_user_model().objects.filter(pk=pk,grant__case=case).distinct().first()
        name=(person.get_full_name() or person.username) if person else 'Not assigned' if pk is None else 'Account unavailable in this workspace'
        status='Unknown' if pk is None else 'Current workspace access' if person and principal(case,pk,key=='governance_resolver_id') else 'Access needs review'
        fact={'name':name,'status':status}
        if cache_key is not None:cache[cache_key]=fact
        rows.append({'label':label,**fact})
    return rows

def responsibility_context(request,case):
    """Only authorised native work and bounded filters can become return navigation."""
    query_key=request.GET.get('work','')
    work_key=request.POST.get('work',query_key) if request.method=='POST' else query_key
    if request.method=='POST' and query_key and work_key!=query_key:raise Http404
    work=None
    if work_key:
        if not work_key.isascii() or not work_key.isdecimal() or len(work_key)>19 or not 1<=int(work_key)<=2**63-1:raise Http404
        work=get_object_or_404(visible(request.user, candidates=[int(work_key)]),pk=int(work_key),case=case,definition='pmo-finance/v1')
    values = {key: request.POST.get(key, request.GET.get(key, '')) for key in ('queue', 'q', 'line')}
    params = work_queue_params(values, work=work)
    suffix = '?' + urlencode({'work': work.pk, **params}) if work else ''
    return {'selected_work': work, **params, 'configuration_url': request.path + suffix,
            'return_url': reverse('factory_detail', args=[work.pk]) + '?' + urlencode(params) if work else None}

class ResponsibilityForm(forms.Form):
    availability_mode=forms.ChoiceField(required=False,label='Check reviewer availability?',choices=[('', 'Not decided'),
        ('not_applied','Do not apply availability windows'),('current_window_required','Require a confirmed available window')],
        help_text='When required, missing or unconfirmed periods hold only the affected decision. An absent reviewer needs an already authorised substitute.')
    authority_mode=forms.ChoiceField(required=False,label='Who may review invoices?',choices=[('', 'Not decided'),
        ('direct_only','Assigned Finance reviewers'),('direct_or_configured_delegate','Assigned Finance reviewers or configured delegates')],
        help_text='Delegates still need current authority for this project, decision, amount, currency and dates. An unknown choice holds only the dependent review.')
    process_owner_id=forms.ModelChoiceField(queryset=get_user_model().objects.none(),required=False,label='Invoice process owner')
    activity_owner_id=forms.ModelChoiceField(queryset=get_user_model().objects.none(),required=False,label='Review routing owner')
    policy_owner_id=forms.ModelChoiceField(queryset=get_user_model().objects.none(),required=False,label='Review policy owner')
    governance_resolver_id=forms.ModelChoiceField(queryset=get_user_model().objects.none(),required=False,label='Responsibility resolver')
    evidence=forms.ModelChoiceField(queryset=Evidence.objects.none(),label='Recorded configuration decision')
    def __init__(self,case,*args,**kwargs):
        super().__init__(*args,**kwargs)
        from apps.policy.factory_routing_validators import principal,OWNERS
        users=list(get_user_model().objects.filter(is_active=True,grant__case=case,grant__active=True,grant__action='factory.read').distinct())
        for name in (*OWNERS,'governance_resolver_id'):
            ids=[u.pk for u in users if principal(case,u.pk,name=='governance_resolver_id')]
            self.fields[name].queryset=get_user_model().objects.filter(pk__in=ids).order_by('username')
            self.fields[name].label_from_instance=lambda user:user.get_full_name() or user.username
            self.fields[name].help_text='Leave blank when unknown. Selection does not grant permission to approve invoices.'
        self.fields['evidence'].queryset=Evidence.objects.filter(case=case,kind='policy_decision')

@login_required
def responsibility_configuration(request,case_id):
    from apps.core.views import accessible_case
    from apps.policy.factory_routing_validators import COMPONENT as responsibility,OWNERS,METHOD_V2,METHOD_V3
    from apps.policy.availability_forms import ReviewerAvailabilityForm
    from apps.policy.reviewer_availability import draft_record as draft_availability
    from apps.policy.reviewer_availability_validators import COMPONENT as AVAILABILITY
    from apps.policy.impact import configuration as readable_configuration
    from apps.policy.role_forms import InvoiceDelegationForm
    from apps.policy.role_assignments import draft_invoice_delegation
    case=accessible_case(request.user,case_id);d.access(request.user,case,'policy.configure')
    context=responsibility_context(request,case)
    binding=resolve(responsibility,case)
    current_value=reference_values(binding.configuration)[0] if binding.status=='ACTIVE' else None
    form=ResponsibilityForm(case,request.POST if request.method=='POST' and request.POST.get('action')=='draft' else None)
    if not form.is_bound and current_value:form.initial['authority_mode']=current_value.get('authority_mode','direct_only')
    if not form.is_bound and current_value:form.initial['availability_mode']=current_value.get('availability_mode','not_applied')
    delegate_form=InvoiceDelegationForm(request.user,case,request.POST if request.method=='POST' and request.POST.get('action')=='invoice_delegation_draft' else None,prefix='invoice_delegate')
    availability_form=ReviewerAvailabilityForm(request.user,case,request.POST if request.method=='POST' and request.POST.get('action')=='availability_draft' else None,prefix='reviewer_availability')
    if request.method=='POST':
        try:
            if request.POST.get('action')=='draft' and form.is_valid():
                value={name:form.cleaned_data[name].pk if form.cleaned_data[name] else None for name in (*OWNERS,'governance_resolver_id')}
                method=(METHOD_V3 if 'availability_mode' in request.POST or current_value and current_value['method']==METHOD_V3 else
                    current_value['method'] if 'authority_mode' not in request.POST and current_value else METHOD_V2)
                value.update(definition='pmo-finance/v1',process_id='F30',activity='ACT10',method=method)
                if method in [METHOD_V2,METHOD_V3]:value['authority_mode']=(current_value.get('authority_mode','direct_only') if 'authority_mode' not in request.POST and current_value else form.cleaned_data['authority_mode'] or None)
                if method==METHOD_V3:value['availability_mode']=(current_value.get('availability_mode') if 'availability_mode' not in request.POST and current_value else form.cleaned_data['availability_mode'] or None)
                draft_operator_policy(request.user,case.pk,responsibility,value,form.cleaned_data['evidence'].pk,timezone.now())
                messages.success(request,'Responsibility draft saved for validation.');return redirect(context['configuration_url'])
            elif request.POST.get('action')=='invoice_delegation_draft' and delegate_form.is_valid():
                data=delegate_form.cleaned_data
                draft_invoice_delegation(request.user,case.pk,delegate_form.record(),data['evidence'].pk,data['effective_from'],data['source_configuration'],data['replacement'] or None)
                messages.success(request,'Invoice delegation draft saved. Review it before activation.');return redirect(context['configuration_url'])
            elif request.POST.get('action')=='delegation_transition':
                if not delegate_form.source_available:raise PermissionDenied('Current delegation source access required')
                config=get_object_or_404(Configuration,case=case,component='D05.delegation_rules',pk=int(request.POST.get('configuration','0')))
                readable_configuration(request.user,case.pk,config.pk)
                transition(request.user,config.pk,request.POST.get('state'));return redirect(context['configuration_url'])
            elif request.POST.get('action')=='availability_draft' and availability_form.is_valid():
                data=availability_form.cleaned_data
                draft_availability(request.user,case.pk,availability_form.record(),data['evidence'].pk,data['effective_from'],data['source_configuration'],data['replacement'] or None)
                messages.success(request,'Availability draft saved for validation.');return redirect(context['configuration_url'])
            elif request.POST.get('action')=='availability_transition':
                if not availability_form.source_available:raise PermissionDenied('Current availability source access required')
                config=get_object_or_404(Configuration,case=case,component=AVAILABILITY,pk=int(request.POST.get('configuration','0')))
                readable_configuration(request.user,case.pk,config.pk)
                transition(request.user,config.pk,request.POST.get('state'));return redirect(context['configuration_url'])
            elif request.POST.get('action')=='transition':
                config=get_object_or_404(Configuration,case=case,component=responsibility,pk=int(request.POST.get('configuration','0')))
                transition(request.user,config.pk,request.POST.get('state'));return redirect(context['configuration_url'])
        except (ValidationError,ValueError) as exc:
            (delegate_form if request.POST.get('action')=='invoice_delegation_draft' else
                availability_form if request.POST.get('action')=='availability_draft' else form).add_error(None,str(exc))
    configs=list(Configuration.objects.filter(case=case,component=responsibility).prefetch_related('states').order_by('-pk'))
    names_cache={}
    can_activate=Grant.objects.filter(case=case,user=request.user,active=True,action='policy.activate').exists()
    for config in configs:
        state=max(config.states.all(),key=lambda s:s.pk,default=None);current=state.state if state else 'unknown'
        config.current_status=current.capitalize()
        config.can_validate=current=='draft';config.can_activate=can_activate and current=='validated';config.can_revoke=can_activate and current=='active'
        try:config.settings_value=reference_values(config)[0] if config.envelope.get('value') is not None else None
        except (ValidationError,KeyError,TypeError):config.settings_value=None
        config.nominees=responsibility_names(case,config.settings_value,names_cache)
        config.effective_at=parse_datetime(config.envelope.get('effective_from',''))
    mode_label=lambda value:('Not decided' if value is None or value.get('authority_mode','direct_only') is None else
        'Assigned Finance reviewers or configured delegates' if value.get('authority_mode')=='direct_or_configured_delegate' else 'Assigned Finance reviewers')
    delegation_versions=[]
    if delegate_form.source_available:
        for config in Configuration.objects.filter(case=case,component='D05.delegation_rules').prefetch_related('states').order_by('-pk')[:20]:
            try:readable_configuration(request.user,case.pk,config.pk)
            except PermissionDenied:continue
            state=max(config.states.all(),key=lambda s:s.pk,default=None);current=state.state if state else 'unknown'
            config.current_status=current.capitalize();config.can_validate=current=='draft';config.can_activate=can_activate and current=='validated';config.can_revoke=can_activate and current=='active'
            delegation_versions.append(config)
    availability_versions=[]
    if availability_form.source_available:
        for config in Configuration.objects.filter(case=case,component=AVAILABILITY).prefetch_related('states').order_by('-pk')[:20]:
            try:readable_configuration(request.user,case.pk,config.pk)
            except PermissionDenied:continue
            state=max(config.states.all(),key=lambda s:s.pk,default=None);current=state.state if state else 'unknown'
            config.current_status=current.capitalize();config.can_validate=current=='draft';config.can_activate=can_activate and current=='validated';config.can_revoke=can_activate and current=='active'
            availability_versions.append(config)
    availability_label=('Not decided' if current_value is None or current_value.get('availability_mode','not_applied') is None else
        'Confirmed available window required' if current_value.get('availability_mode')=='current_window_required' else 'Availability windows not applied')
    context.update(case=case,form=form,configurations=configs,current_names=responsibility_names(case,current_value,names_cache),
        current_configured=binding.status=='ACTIVE',current_authority_mode=mode_label(current_value),invoice_delegation_form=delegate_form,
        delegation_versions=delegation_versions,reviewer_availability_form=availability_form,availability_versions=availability_versions,
        current_availability_mode=availability_label,as_of=timezone.now())
    response=render(request,'factory/responsibility.html',context);response['Cache-Control']='no-store';return response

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

@login_required
def configuration(request,case_id):
    from apps.core.views import accessible_case
    envelope=request.POST.get('definition',request.GET.get('definition','pmo-finance/v1'))
    if envelope not in DEFINITIONS:raise Http404
    spec=definition(envelope);component=spec['component']
    case=accessible_case(request.user,case_id);d.access(request.user,case,'policy.configure',envelope)
    form_class=ProfileForm
    if envelope=='pmo-issues/v1':
        class IssueProfileForm(ProfileForm):
            reference_max_age_seconds=forms.IntegerField(required=False,min_value=1,max_value=31536000,label='Source observation maximum age in seconds (blank means unknown)',help_text='Use an explicit source-owner threshold only. No default freshness or SLA is inferred.')
        form_class=IssueProfileForm
    if envelope=='pmo-minutes/v1':
        from .factory_minutes_views import MinutesProfileForm
        form_class=MinutesProfileForm
    elif envelope=='pmo-leadership-report/v1':
        from .factory_leadership_views import ReportingProfileForm
        form_class=ReportingProfileForm
    elif envelope=='pmo-weekly-report/v1':
        from .factory_reporting_views import ReportingProfileForm
        form_class=ReportingProfileForm
    elif envelope=='finance-forecast/v1':
        from .factory_forecast_views import ForecastProfileForm
        form_class=ForecastProfileForm
    elif envelope=='finance-accounts/v1':
        from .factory_accounting_views import AccountingProfileForm
        form_class=AccountingProfileForm
    elif envelope=='rfp-response/v1':
        from .factory_rfp_views import RFPProfileForm
        form_class=RFPProfileForm
    form=form_class(case,request.POST if request.method=='POST' else None,definition=envelope)
    if envelope in ['pmo-issues/v1','finance-ledger/v1','finance-bu/v1','engagement/v1','pmo-minutes/v1','pmo-escalation/v1','finance-schedules/v1','finance-ppe/v1','finance-payroll/v1','pmo-emergency/v1','pmo-change/v1','planning/v1','commercial/v1','delivery-release/v1','delivery-hypercare/v1','delivery-archive/v1','delivery-handover/v1','delivery-closure/v1','delivery-go-live/v1']:
        for name in (['executor_id','information_resolver_id'] if envelope in ['pmo-issues/v1','finance-ledger/v1','finance-bu/v1','engagement/v1','finance-schedules/v1','finance-ppe/v1','finance-payroll/v1','planning/v1','delivery-release/v1','delivery-hypercare/v1'] else ['information_resolver_id']):
            form.fields[name].widget=forms.HiddenInput();form.fields[name].disabled=True
    if envelope in ['pmo-minutes/v1','pmo-escalation/v1','pmo-emergency/v1','pmo-change/v1','commercial/v1','delivery-handover/v1','delivery-go-live/v1']:
        form.fields['executor_id'].label='Controlled document publisher'
        form.fields['executor_id'].queryset=form.fields['executor_id'].queryset.filter(grant__case=case,grant__active=True,grant__action='document.publish').distinct()
        if envelope in ['pmo-escalation/v1','pmo-emergency/v1','pmo-change/v1','delivery-handover/v1','delivery-go-live/v1']:
            for action in ['case.read','issue.read' if envelope=='pmo-escalation/v1' else 'emergency.read' if envelope=='pmo-emergency/v1' else 'change.read' if envelope=='pmo-change/v1' else 'delivery.read']:
                form.fields['executor_id'].queryset=form.fields['executor_id'].queryset.filter(grant__case=case,grant__active=True,grant__action=action).distinct()
    if envelope in ['delivery-archive/v1','delivery-closure/v1']:
        form.fields['executor_id'].label='Closure finaliser' if envelope=='delivery-closure/v1' else 'Archive operator'
        for action in ['case.read','delivery.read','delivery.manage']:
            form.fields['executor_id'].queryset=form.fields['executor_id'].queryset.filter(grant__case=case,grant__active=True,grant__action=action).distinct()
    if request.method=='POST' and request.POST.get('action')=='draft' and form.is_valid():
        value=dict(form.cleaned_data);proof=value.pop('evidence')
        value['required_evidence_kinds']=[v.strip() for v in value['required_evidence_kinds'].split(',') if v.strip()]
        for name in ['information_resolver_id','executor_id']+(['preparer_id'] if envelope in ['pmo-escalation/v1','pmo-weekly-report/v1','pmo-leadership-report/v1','finance-forecast/v1','delivery-go-live/v1','pmo-change/v1','pmo-emergency/v1'] else []):value[name]=value[name].pk if value[name] else None
        if envelope=='finance-accounts/v1':
            value['template_id']=value['template_id'].pk if value['template_id'] else None
            for name in ['allocation_mode','audience','bu_metrics']:value[name]=value[name] or None
            statement_contract=value.pop('statement_contract_id')
            if 'statement_contract_id' in request.POST:
                value['statement_contract_id']=statement_contract.pk if statement_contract else None
        if envelope=='rfp-response/v1':
            value['template_id']=value['template_id'].pk if value['template_id'] else None
            value['route_key']=value['route_key'] or None
        selected=value.pop('provider') or None
        if 'provider' not in request.POST:selected='synthetic_factory_v1' if case.synthetic else None
        value.update(definition=envelope,review_role=None if envelope in ['pmo-issues/v1','finance-ledger/v1','finance-bu/v1','engagement/v1','pmo-minutes/v1','pmo-escalation/v1','pmo-weekly-report/v1','pmo-leadership-report/v1','finance-schedules/v1','finance-ppe/v1','finance-forecast/v1','finance-payroll/v1','pmo-emergency/v1','pmo-change/v1','rfp-response/v1','planning/v1','commercial/v1','delivery-release/v1','delivery-hypercare/v1','delivery-archive/v1','delivery-handover/v1','delivery-closure/v1','delivery-go-live/v1'] else 'Finance',provider=selected)
        try:
            draft_operator_policy(request.user,case.pk,component,value,proof.pk,timezone.now());messages.success(request,'Draft saved. Validate it before activation.');return redirect(request.path+'?definition='+envelope)
        except ValidationError as exc:form.add_error(None,str(exc))
    elif request.method=='POST' and request.POST.get('action')=='transition':
        try:pk=int(request.POST.get('configuration','0'))
        except ValueError:messages.error(request,'Choose an available configuration version.');return redirect(request.path)
        config=get_object_or_404(Configuration,case=case,component=component,pk=pk)
        from apps.policy.models import ScopeApplication
        from apps.policy.scopes import authorized as source_authorized
        application=ScopeApplication.objects.select_related('source__configuration__case').filter(configuration=config).first()
        if application:source_authorized(request.user,application.source.configuration.case,'policy.read')
        try:transition(request.user,config.pk,request.POST.get('state'));return redirect(request.path+'?definition='+envelope)
        except ValidationError as exc:messages.error(request,str(exc))
    configs=list(Configuration.objects.filter(case=case,component=component).prefetch_related('states').order_by('-pk'))
    can_activate=Grant.objects.filter(case=case,user=request.user,active=True,action='policy.activate').exists()
    readable_configs=[]
    from apps.policy.models import ScopeApplication
    from apps.policy.scopes import authorized as source_authorized
    for config in configs:
        application=ScopeApplication.objects.select_related('source__configuration__case').filter(configuration=config).first()
        if application:
            try:source_authorized(request.user,application.source.configuration.case,'policy.read')
            except PermissionDenied:continue
        readable_configs.append(config)
        current=max(config.states.all(),key=lambda s:s.pk).state
        config.can_validate=current=='draft';config.can_activate=can_activate and current=='validated';config.can_revoke=can_activate and current=='active'
        try:config.settings_value=reference_values(config)[0]
        except (ValidationError,KeyError):config.settings_value=None
    response=render(request,'factory/configuration.html',{'case':case,'form':form,'configurations':readable_configs,'definition':envelope,'definition_title':spec['title']});response['Cache-Control']='no-store';return response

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

def create_planning(request):
    from .factory_planning import start
    case_id=request.POST.get('case') if request.method=='POST' else request.GET.get('case')
    try:form=PlanningStartForm(request.user,request.POST if request.method=='POST' else None,case_id)
    except (ValueError,ValidationError):
        form=PlanningStartForm(request.user,data={});form.is_valid();form.add_error(None,'Choose an available project.')
    if request.method=='POST' and form.is_valid():
        v=form.cleaned_data
        try:
            return submit_start(request, v, 'planning/v1', lambda: start(request.user,v['case'].pk,v['key'],v['packet'].pk,v['reference'],v['revision']))
        except ValidationError as exc:form.add_error(None,str(exc))
    response = assistant_origin(request, form, 'planning/v1')
    if response is not None:
        return response
    return render(request,'factory/planning_start.html',{'form':form,'available_cases':granted(request.user,['planning.read','factory.start']).filter(kind='project')})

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


def create_commercial(request):
    case_id=request.POST.get('case') if request.method=='POST' else request.GET.get('case')
    try:form=CommercialStartForm(request.user,request.POST if request.method=='POST' else None,case_id)
    except (ValueError,ValidationError):
        form=CommercialStartForm(request.user,data={});form.is_valid();form.add_error(None,'Choose an available project.')
    if request.method=='POST' and form.is_valid():
        v=form.cleaned_data
        try:
            return submit_start(request, v, 'commercial/v1', lambda: start_commercial(request.user, v))
        except ValidationError as exc:form.add_error(None,'; '.join(exc.messages))
    response = assistant_origin(request, form, 'commercial/v1')
    if response is not None:
        return response
    return render(request,'factory/commercial_start.html',{'form':form,'available_cases':granted(request.user,['factory.start','commercial.prepare','costing.read','costing.source.read']).filter(kind='project')})


class DeliveryStartForm(StartWithBackground):
    definition=forms.CharField(initial='delivery-release/v1',widget=forms.HiddenInput)
    key=forms.CharField(max_length=100,widget=forms.HiddenInput)
    case=forms.ModelChoiceField(queryset=Case.objects.none(),label='Project')
    dossier=forms.ModelChoiceField(queryset=Case.objects.none(),label='Delivery candidate')
    reference=forms.CharField(max_length=100,label='Delivery work reference')
    revision=forms.IntegerField(min_value=1,widget=forms.HiddenInput)
    def __init__(self,actor,data=None,case_id=None):
        from apps.pmo.models import DeliveryDossier
        super().__init__(data=data,initial={'key':uuid4().hex})
        cases=granted(actor,['factory.start','delivery.read','evidence.add']).filter(kind='project')
        self.fields['case'].queryset=cases;self.fields['case'].label_from_instance=workspace_name
        selected=cases.filter(pk=case_id).first() if case_id else None
        self.fields['dossier'].queryset=DeliveryDossier.objects.filter(case=selected).select_related('candidate') if selected else DeliveryDossier.objects.none()
        self.fields['dossier'].label_from_instance=lambda row:row.candidate.reference
        if selected:self.fields['case'].initial=selected;self.fields['revision'].initial=selected.revision

def create_delivery(request,envelope='delivery-release/v1'):
    if envelope=='delivery-hypercare/v1':
        from .factory_hypercare import start
    else:
        from .factory_delivery import start
    case_id=request.POST.get('case') if request.method=='POST' else request.GET.get('case')
    try:form=DeliveryStartForm(request.user,request.POST if request.method=='POST' else None,case_id)
    except (ValueError,ValidationError):
        form=DeliveryStartForm(request.user,data={});form.is_valid();form.add_error(None,'Choose an available project.')
    form.fields['definition'].initial=envelope
    if request.method=='GET' and request.GET.get('dossier'):
        try:
            if form.fields['dossier'].queryset.filter(pk=request.GET['dossier']).exists():form.fields['dossier'].initial=request.GET['dossier']
        except (ValueError,ValidationError):messages.error(request,'Choose an available delivery candidate.')
    if request.method=='POST' and form.is_valid():
        v=form.cleaned_data
        try:
            return start_work(request, lambda: start(request.user, v['case'].pk, v['key'], v['dossier'].pk,
                              v['reference'], v['revision']), v['background'])
        except ValidationError as exc:form.add_error(None,str(exc))
    return render(request,'factory/delivery_start.html',{'form':form,'definition':envelope,
        'intake_title':'Start release follow-up' if envelope=='delivery-hypercare/v1' else 'Start delivery work',
        'available_cases':granted(request.user,['factory.start','delivery.read','evidence.add']).filter(kind='project')})
