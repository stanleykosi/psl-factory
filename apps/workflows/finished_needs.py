"""Which finished work can still wait on the reader, asked without preparing its row (My work, "needs me").

A verified row that has changed since is settled to needs_me False (factory_views.settled), so only what a line asks of a
person on unchanged, verified work counts here. Every answer below errs towards preparing the row: a work is left out only
where its full row cannot say needs_me. tests/test_finished_needs.py compares the two for each line; a line that gains a
new step on verified work must change this file with it.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, OuterRef, Q

from apps.core.read_budget import ReadLimit, limit_queries
from apps.core.read_observation import observation_scope

# Nobody can be asked anything on these once verified, so the query leaves them out.
NEVER = (
    'delivery-archive/v1', 'delivery-closure/v1', 'finance-ledger/v1', 'finance-ppe/v1', 'finance-schedules/v1',
    'planning/v1', 'pmo-change/v1', 'pmo-emergency/v1', 'pmo-issues/v1', 'process-handoff/v1',
)
INVOICE = 'pmo-finance/v1'
# One cheap question decides these. Every other line has its verified rows prepared in full.
ASKED = ('commercial/v1', 'engagement/v1', 'finance-accounts/v1', 'finance-payroll/v1', 'rfp-response/v1')


def candidates(query):
    """The "needs me" query without the verified work that can never need anyone."""
    from apps.agents.factory_coordinator import unanswered

    # An unanswered planning request asks for its receipt on any line, whatever the work's status says.
    return (query.exclude(status='verified', definition=INVOICE)
            .exclude(Q(status='verified', definition__in=NEVER), ~Exists(unanswered(activity__work=OuterRef('pk')))))


def nothing_asked(actor, works, *, deadline):
    """The ids among these works whose full row is certain to say needs_me False. Anything unsure is left to the row."""
    from apps.agents.factory_coordinator import unanswered

    asked = [work for work in works if work.status == 'verified' and work.definition in ASKED]
    if not asked:
        return set()
    try:
        with observation_scope(), limit_queries(1400, deadline=deadline):
            planning = set(unanswered(activity__work__in=asked).values_list('activity__work_id', flat=True))
            jobs = _open_jobs(asked)
    except ReadLimit:
        return set()
    found = set()
    for work in asked:
        if work.pk in planning:
            continue
        try:
            with observation_scope(), limit_queries(1400, deadline=deadline):
                if not _may_need(actor, work, jobs):
                    found.add(work.pk)
        except (ReadLimit, PermissionDenied, ValidationError):
            continue
    return found


def _open_jobs(works):
    """One question for all accounting and bid rows: which have a delivery or a review that a person can still act on."""
    from apps.documents.models import PublicationJob
    from apps.workflows.models import HumanTask

    accounts = [work.pk for work in works if work.definition == 'finance-accounts/v1']
    bids = [work.pk for work in works if work.definition == 'rfp-response/v1']
    found = set()
    if accounts or bids:
        found.update(PublicationJob.objects.filter(
            Q(publication__factory_work_id__in=accounts, status__in=('unknown', 'leased'))
            | Q(publication__factory_work_id__in=bids, status='held')).values_list('publication__factory_work_id', flat=True))
    if accounts:
        found.update(HumanTask.objects.filter(kind='factory_accounting_review', status='open', context__work__in=accounts,
                                              case_id__in=[work.case_id for work in works])
                     .values_list('context__work', flat=True))
    return found


def _may_need(actor, work, jobs):
    from .factory_views import permitted

    if work.definition in ('finance-accounts/v1', 'rfp-response/v1'):
        return work.pk in jobs
    if work.definition == 'commercial/v1':
        # Only the client's step is left on a verified contract: the same question the row asks.
        from apps.pmo import sow_sent
        return not work.cancel_requested and sow_sent.client_step(actor, work) is not None
    if work.definition == 'engagement/v1':
        # Changed engagement evidence asks a manager to look; nothing else does.
        return permitted(actor, work, 'factory.manage')
    # Payroll: a reviewer may still have a turn, and a recipient may still have to confirm receipt.
    from apps.finance.payroll_models import PayrollReportReceipt

    from .factory_payroll import publication
    if permitted(actor, work, 'payroll.review'):
        return True
    report = publication(work)
    return report is not None and not PayrollReportReceipt.objects.filter(actor=actor, publication=report).exists()
