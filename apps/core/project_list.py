"""Bounded project summaries over the current viewer's recorded sources."""
from collections import defaultdict
from datetime import date
import hashlib
import json
from time import monotonic

from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, F, Max, Window
from django.db.models.functions import RowNumber

from apps.core.evidence_access import public_evidence
from apps.core.models import Evidence
from apps.core.project_journey import WORK_STATUS, engagement_facts
from apps.core.read_budget import ReadLimit, limit_queries
from apps.core.read_observation import observation_scope
from apps.pmo.models import DeliveryRecord, Milestone


STATIONS = {
    'engagement/v1': 'Engagement',
    'commercial/v1': 'Pre-sale',
    'rfp-response/v1': 'Pre-sale',
    'planning/v1': 'Planning',
    'delivery-release/v1': 'Release',
    'delivery-go-live/v1': 'Go-live',
    'delivery-hypercare/v1': 'Release follow-up',
    'delivery-archive/v1': 'Archive',
    'delivery-handover/v1': 'Handover',
    'delivery-closure/v1': 'Closure',
}
WORK_LIMIT = 8
# About 60 reads per project row, and a page holds up to 25 rows (workbench.discover page_size).
PAGE_QUERIES = 2500
PAGE_SECONDS = 8


def next_milestone(case):
    from apps.finance.models import BillingCoverage
    from apps.finance.project_money import STAGES, expected_milestone, terms

    stages, _, coverage_id, _ = terms(case)
    coverage = BillingCoverage.objects.filter(case=case, pk=coverage_id).first() if coverage_id else None
    if not coverage:
        return None
    completions = Milestone.objects.filter(case=case)
    visible_proof = public_evidence(case.evidence.all())
    for stage in STAGES:
        if stage == 'signed_sow':
            continue
        if stage not in stages:
            return None
        name = expected_milestone(case, coverage, stage)
        if not name:
            return None
        completion = completions.filter(name=name)
        if completion.filter(evidence__in=visible_proof).exists():
            continue
        if completion.exists():
            return None
        due = stages[stage].get('due_date')
        return {'name': name, 'due': date.fromisoformat(due) if due else None}
    return None


def _closed_dates(projects):
    closed = [row.pk for row in projects if row.project_status_visible and
              row.has_closed_dossier and not row.has_open_dossier]
    if not closed:
        return {}
    evidence = public_evidence(Evidence.objects.filter(case_id__in=closed))
    closures = DeliveryRecord.objects.filter(
        dossier__case_id__in=closed, kind='closure', evidence__in=evidence,
    ).order_by('dossier__case_id', '-created_at', '-pk').distinct('dossier__case_id')
    return dict(closures.values_list('dossier__case_id', 'created_at'))


def _scope(actor, projects):
    from apps.workflows.factory_views import work_grant_scope

    # Payroll, BU and fixed-contract preparations use their separate protected discovery paths.
    return work_grant_scope(actor).filter(case_id__in=projects).exclude(
        definition__in=('finance-payroll/v1', 'finance-bu/v1'),
    ).exclude(preparation__kind='fixed_contract')


def _work_rows(scope):
    selected = scope.annotate(_rank=Window(
        expression=RowNumber(), partition_by=[F('case_id')],
        order_by=[F('updated_at').desc(), F('pk').desc()],
    )).filter(_rank__lte=WORK_LIMIT + 1)
    by_project = defaultdict(list)
    for work in selected.select_related('case', 'actor', 'invoice', 'source_head').defer('source_head__body'):
        by_project[work.case_id].append(work)
    return by_project


COUNTS_CACHE_TTL = 60
# On these lines verification closes the review. Any post-verification
# activity (e.g. recording a client's answer) is a separate staff action,
# never a correction_required flag on the already verified work.
VERIFIED_WITHOUT_CORRECTIONS = frozenset({
    'planning/v1', 'engagement/v1', 'commercial/v1', 'pmo-finance/v1',
})


# These queue projections resolve the same decision and exception flags as
# the full work page. Both readers must see the same current policy and grants.
SHARED_DECISIONS = frozenset({'delivery-release/v1', 'pmo-weekly-report/v1', 'pmo-minutes/v1'})


def _decision_grants(actor, case_ids):
    from apps.identity.services import counted_grants
    from apps.identity.factory_access import DEPARTMENT_READS, department_cases

    grants = counted_grants(actor, case_ids)
    for role, allowed in DEPARTMENT_READS.items():
        projects = department_cases(actor, role).filter(pk__in=case_ids)
        grants.update((pk, action) for pk in projects.values_list('pk', flat=True) for action in allowed)
    return grants


def _decision_markers(case_ids):
    from apps.policy.models import PolicyState
    from apps.workflows.models import HumanTask

    opened = HumanTask.objects.filter(case_id__in=case_ids, status='open').values('case_id').annotate(
        total=Count('pk'), latest_id=Max('pk'))
    policies = PolicyState.objects.filter(configuration__case_id__in=case_ids).values(
        'configuration__case_id').annotate(latest_id=Max('pk'))
    return ({row['case_id']: (row['total'], row['latest_id']) for row in opened},
            {row['configuration__case_id']: row['latest_id'] for row in policies})


def briefing_markers(actor, rows):
    ids = {row.case_id for row in rows if row.definition in SHARED_DECISIONS}
    if not ids:
        return {}
    grants = _decision_grants(actor, ids)
    tasks, policies = _decision_markers(ids)
    return {pk: (tasks.get(pk, (0, 0)), policies.get(pk, 0), tuple(sorted(a for c, a in grants if c == pk)))
            for pk in ids}


def _counts_cache_key(actor, case, rows, can_decide_release, task_marker, policy_marker, actor_grants):
    payload = {
        'actor': actor.pk,
        'case': str(case.pk),
        'rev': case.revision,
        'decide': bool(can_decide_release),
        'grants': actor_grants,
        'tasks': task_marker,
        'policy': policy_marker,
        'work': [(w.pk, w.revision, w.status, w.invoice_id, w.definition) for w in rows],
    }
    return 'psl:proj_counts:v1:' + hashlib.sha256(json.dumps(payload, sort_keys=True).encode('utf-8')).hexdigest()


def _counts(actor, rows, can_decide_release, *, case=None, task_marker=(0, 0), policy_marker=0, actor_grants=()):
    from apps.workflows.factory_delivery import subject as release_subject
    from apps.workflows.factory_views import decision_inbox_row, exception_inbox_row, listed_presentation, presentation
    from apps.workflows.models import HumanTask

    if len(rows) > WORK_LIMIT:
        return None, None
    # Never give an already remembered row a second minute in the totals cache.
    shared = case is not None and any(w.definition in SHARED_DECISIONS for w in rows)
    key = None
    if case is not None and not shared:
        key = _counts_cache_key(actor, case, rows, can_decide_release, task_marker, policy_marker, actor_grants)
    if key:
        cached = cache.get(key)
        if isinstance(cached, tuple) and len(cached) == 2:
            return cached
    reviews, exceptions = 0, 0
    for work in rows:
        if work.status == 'verified' and work.definition in VERIFIED_WITHOUT_CORRECTIONS:
            continue
        if (work.definition == 'delivery-release/v1' and work.status == 'configuration_needed'
                and not can_decide_release and not work.invoice_id
                and not HumanTask.objects.filter(case_id=work.case_id, factory_key__startswith=f'factory:{work.pk}:',
                                                 kind='factory_review', status='open').exists()):
            # The Exceptions queue includes this exact setup hold. Without
            # Planning authority or an open review, no decision row can apply.
            release_subject(work, actor)
            exceptions += 1
            continue
        with observation_scope():
            # The release queue already resolves the decision and first hold.
            # Rendering the full evidence and progress panels here used to
            # exhaust the count budget before a second line could be checked.
            if shared and work.definition in SHARED_DECISIONS:
                marker = (task_marker, policy_marker, tuple(actor_grants))
                row = listed_presentation(actor, work, decision_marker=marker)
            elif work.definition == 'delivery-release/v1':
                row = presentation(actor, work, queue=True, focus='list')
            else:
                row = presentation(actor, work)
        if work.status not in ('verified', 'cancelled') and decision_inbox_row(row):
            reviews += 1
        if exception_inbox_row(row, work.status):
            exceptions += 1
    result = (reviews, exceptions)
    if key:
        cache.set(key, result, COUNTS_CACHE_TTL)
    return result


def _inspect(fn, args, query_limit):
    try:
        with limit_queries(query_limit):
            return fn(*args)
    except (ReadLimit, PermissionDenied, ValidationError):
        return None


def summaries(actor, cases):
    if not cases:
        return []
    case_ids = [case.pk for case in cases]
    # A review grant may disappear while project read access stays in place.
    grants = _decision_grants(actor, case_ids)
    visible_work = [case.pk for case in cases if (case.pk, 'factory.read') in grants]
    closed_dates = _closed_dates(cases)
    station = {}
    work = {}
    task_markers = {}
    policy_markers = {}
    if visible_work:
        scope = _scope(actor, visible_work)
        latest = scope.filter(definition__in=STATIONS).exclude(status='cancelled').order_by(
            'case_id', '-updated_at', '-pk',
        ).distinct('case_id')
        station = {case_id: (definition, status) for case_id, definition, status in
                   latest.values_list('case_id', 'definition', 'status')}
        work = _work_rows(scope)
        task_markers, policy_markers = _decision_markers(list(work))
    rfp_case_ids = [case.pk for case in cases if (case.pk, 'rfp.read') in grants]
    rfp_managers = _rfp_managers(rfp_case_ids) if rfp_case_ids else {}
    rows = []
    with limit_queries(PAGE_QUERIES, deadline=monotonic() + PAGE_SECONDS):
        for case in cases:
            closed = case.project_status_visible and case.has_closed_dossier and not case.has_open_dossier
            opened = case.project_status_visible and case.has_open_dossier
            phase, state = None, None
            if not closed and case.pk in station:
                definition, status = station[case.pk]
                phase = STATIONS[definition]
                state = 'Outcome recorded' if status == 'verified' else WORK_STATUS.get(status)
            manager = _inspect(engagement_facts, (actor, case), 128) if (case.pk, 'engagement.read') in grants else None
            rfp_pm = None
            if not (manager and manager.get('manager')) and (case.pk, 'rfp.read') in grants:
                rfp_pm = rfp_managers.get(case.pk)  # a received bid has no engagement yet; its accountable PM is the RFP assignment
            milestone = _inspect(next_milestone, (case,), 64) if not closed and (case.pk, 'finance.read') in grants else None
            counts = _inspect(
                lambda c=case: _counts(
                    actor, work.get(c.pk, ()), (c.pk, 'delivery.planning_decide') in grants,
                    case=c, task_marker=task_markers.get(c.pk, (0, 0)), policy_marker=policy_markers.get(c.pk, 0),
                    actor_grants=sorted(a for cid, a in grants if cid == c.pk),
                ),
                (), 190,
            ) if case.pk in visible_work else None
            reviews, exceptions = counts or (None, None)
            rows.append({
                'case': case, 'manager': (manager.get('manager') if manager else None) or rfp_pm,
                'lifecycle': 'Closed' if closed else 'Active' if opened else None,
                'closed_at': closed_dates.get(case.pk), 'phase': phase, 'state': state,
                'milestone': milestone, 'reviews': reviews, 'exceptions': exceptions,
            })
    return rows


def _rfp_managers(case_ids):
    """Batch-load accountable RFP PMs for multiple project cases (D-215)."""
    from apps.pmo.rfp_models import RFPAssignment, RFPCase

    intake_by_case = {}
    for case_id, intake_id in RFPCase.objects.filter(
        case_id__in=case_ids, current_intake__isnull=False,
    ).order_by('case_id', 'pk').values_list('case_id', 'current_intake_id'):
        intake_by_case.setdefault(case_id, intake_id)
    if not intake_by_case:
        return {}
    pm_by_intake = {}
    for assignment in RFPAssignment.objects.filter(
        intake_id__in=set(intake_by_case.values()),
    ).select_related('pm').order_by('intake_id', '-pk').distinct('intake_id'):
        if assignment.pm.is_active:
            pm_by_intake[assignment.intake_id] = assignment.pm.get_full_name() or assignment.pm.get_username()
    return {case_id: pm_by_intake[intake_id] for case_id, intake_id in intake_by_case.items() if intake_id in pm_by_intake}


def _rfp_manager(case):
    """The accountable PM recorded on a received RFP, for a project with no engagement yet (D-215). None when no PM is assigned."""
    from apps.pmo.rfp_models import RFPAssignment, RFPCase

    intake_id = RFPCase.objects.filter(case=case, current_intake__isnull=False).values_list('current_intake_id', flat=True).first()
    if not intake_id:
        return None
    assignment = RFPAssignment.objects.filter(intake_id=intake_id).select_related('pm').order_by('-pk').first()
    if not assignment or not assignment.pm.is_active:
        return None
    return assignment.pm.get_full_name() or assignment.pm.get_username()
