"""Which finished work can still wait on the reader, asked without preparing its row (My work, "needs me" and counts).

A verified row that has changed since is settled to needs_me False (factory_views.settled), so only what a line asks of a
person on unchanged, verified work counts here. Every answer below errs towards preparing the row: a work is left out only
where its full row cannot say needs_me. Most questions are therefore "could this reader do that step at all?", not "is the
step waiting?". tests/test_finished_needs.py compares the two; a line that gains a new step on verified work must change
this file with it.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, OuterRef, Q

from apps.core.read_budget import ReadLimit, limit_queries
from apps.core.read_observation import observation_scope

# Nobody can be asked anything on these once verified, so the "needs me" query leaves them out.
NEVER = (
    'delivery-archive/v1', 'delivery-closure/v1', 'finance-ledger/v1', 'finance-ppe/v1', 'finance-schedules/v1',
    'planning/v1', 'pmo-change/v1', 'pmo-emergency/v1', 'pmo-issues/v1', 'process-handoff/v1',
)
INVOICE = 'pmo-finance/v1'
# Someone can still be asked on these: a cheap question says whether it can be this reader.
ASKED = (
    'commercial/v1', 'delivery-go-live/v1', 'delivery-handover/v1', 'delivery-hypercare/v1', 'delivery-release/v1',
    'engagement/v1', 'finance-accounts/v1', 'finance-bu/v1', 'finance-forecast/v1', 'finance-payroll/v1',
    'pmo-escalation/v1', 'pmo-leadership-report/v1', 'pmo-minutes/v1', 'pmo-weekly-report/v1', 'rfp-response/v1',
)
# A verified row of these can be an exception ("correction required") as well, so the counts still need the whole row.
CORRECTABLE = (
    'delivery-closure/v1', 'finance-ppe/v1', 'finance-schedules/v1', 'pmo-escalation/v1', 'pmo-leadership-report/v1',
    'pmo-weekly-report/v1',
)


def candidates(query):
    """The "needs me" query without the verified work that can never need anyone."""
    from apps.agents.factory_coordinator import unanswered

    # An unanswered planning request asks for its receipt on any line, whatever the work's status says.
    return (query.exclude(status='verified', definition=INVOICE)
            .exclude(Q(status='verified', definition__in=NEVER), ~Exists(unanswered(activity__work=OuterRef('pk')))))


def nothing_asked(actor, works, *, deadline):
    """The ids among these works whose full row is certain to say needs_me False. Anything unsure is left to the row."""
    from apps.agents.factory_coordinator import unanswered

    finished = [work for work in works if work.status == 'verified' and work.definition in (INVOICE, *NEVER, *ASKED)]
    if not finished:
        return set()
    found = set()
    with observation_scope():
        try:
            with limit_queries(1400, deadline=deadline):
                planning = set(unanswered(activity__work__in=finished).values_list('activity__work_id', flat=True))
                jobs = _open_jobs(finished)
        except ReadLimit:
            return set()
        for work in finished:
            # A finished invoice is never listed under "needs me".
            if work.definition != INVOICE and work.pk in planning:
                continue
            if work.definition in ASKED:
                try:
                    with limit_queries(1400, deadline=deadline):
                        if _may_need(actor, work, jobs):
                            continue
                except (ReadLimit, PermissionDenied, ValidationError):
                    continue
            found.add(work.pk)
    return found


def _open_jobs(works):
    """One question for all rows that wait on a delivery: which have one that a person can still act on."""
    from apps.documents.models import PublicationJob
    from apps.workflows.models import HumanTask

    def of(*lines):
        return [work.pk for work in works if work.definition in lines]

    accounts, bids = of('finance-accounts/v1'), of('rfp-response/v1')
    reports = of('pmo-leadership-report/v1', 'pmo-weekly-report/v1')
    found = set()
    if accounts or bids or reports:
        found.update(PublicationJob.objects.filter(
            Q(publication__factory_work_id__in=accounts + reports, status__in=('unknown', 'leased'))
            | Q(publication__factory_work_id__in=bids, status='held')).values_list('publication__factory_work_id', flat=True))
    if accounts:
        found.update(HumanTask.objects.filter(kind='factory_accounting_review', status='open', context__work__in=accounts,
                                              case_id__in=[work.case_id for work in works])
                     .values_list('context__work', flat=True))
    return found


def _may_need(actor, work, jobs):
    from .factory_preparers import holds
    from .factory_views import permitted

    line, case = work.definition, work.case

    def can(*actions):
        return holds(actor, case, actions)

    if line in ('finance-accounts/v1', 'rfp-response/v1'):
        return work.pk in jobs
    if line == 'commercial/v1':
        # Only the client's step is left on a verified contract: the same question the row asks.
        from apps.pmo import sow_sent
        if work.cancel_requested:
            return False
        try:
            sow_sent.witness.witness(actor, case)   # the step refuses anyone else: asked first, as it is the cheap part
        except (PermissionDenied, ValidationError):
            return False
        return sow_sent.client_step(actor, work) is not None
    if line == 'engagement/v1':
        # Changed engagement evidence asks a manager to look; nothing else does.
        return permitted(actor, work, 'factory.manage')
    if line == 'pmo-escalation/v1':
        # A returned decision asks a manager; the send and the reviews are over once verified.
        return permitted(actor, work, 'factory.manage')
    if line == 'pmo-minutes/v1':
        return any(can(action) for action in ('document.request_review', 'document.review_controlled', 'meeting.record'))
    if line in ('pmo-weekly-report/v1', 'pmo-leadership-report/v1'):
        # An open delivery to check, a review to give, or a correction to make.
        if work.pk in jobs or can('document.review_controlled'):
            return True
        if not can('evidence.add'):
            return False
        if can('factory.manage'):
            return True
        if line == 'pmo-leadership-report/v1':
            from .factory_leadership import can_correct_automatic
            return can_correct_automatic(actor, work)
        return False
    if line == 'finance-forecast/v1':
        return can('finance.forecast.review')
    if line == 'delivery-go-live/v1':
        return (can('delivery.manage') or can('document.review_controlled') or can('policy.configure')
                or can('factory.manage', 'evidence.add'))
    if line == 'delivery-handover/v1':
        from apps.pmo import support_handover
        from apps.pmo.handover_replies import available_roles
        return (can('delivery.support_receive') or can('document.review_controlled') or can('factory.manage', 'evidence.add')
                or support_handover.can_manage(actor, case) or bool(available_roles(actor, case)))
    if line in ('delivery-release/v1', 'delivery-hypercare/v1'):
        from apps.pmo import delivery

        from .factory_delivery import intake_authority
        try:
            intake_authority(work)
        except PermissionDenied:
            return True   # the project instruction needs a current source owner
        if line == 'delivery-hypercare/v1':
            return False
        # A returned Planning decision asks the linked issue's owner.
        dossier = delivery.dossier_for(case, work.request['dossier'], current=False)
        decision = delivery.latest(dossier, 'planning_decision', False)
        return bool(decision and decision.data['verdict'] in ('return', 'reject'))
    # Payroll and business-unit reports: a reviewer may still have a turn, and a recipient may still have to confirm receipt.
    if line == 'finance-payroll/v1':
        from apps.finance.payroll_models import PayrollReportReceipt as Receipt

        from .factory_payroll import publication
        review, by = 'payroll.review', 'publication'
    else:
        from apps.finance.bu_models import BUReceipt as Receipt

        from .factory_bu import publication
        review, by = 'bu.review', 'report'
    if permitted(actor, work, review):
        return True
    report = publication(work)
    return report is not None and not Receipt.objects.filter(actor=actor, **{by: report}).exists()
