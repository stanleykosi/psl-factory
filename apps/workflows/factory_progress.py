"""Bounded background progression through the existing factory coordinator."""
from datetime import timedelta
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Case, DateTimeField, Exists, F, OuterRef, Value, When
from django.utils import timezone

from apps.agents import factory_coordinator
from apps.core.models import Audit
from apps.core.services import event
from apps.documents.models import PublicationJob
from apps.finance.models import InvoiceIssue, InvoiceJob
from apps.pmo.approval_models import ApprovalRouteJob

from . import factory
from .factory_execution import can_control, require_control
from .models import FactoryAttempt, FactoryProgress, FactoryWork


ACTIVE = ('queued', 'running', 'waiting')
WAIT_INTERVAL = timedelta(seconds=45)
LEASE = timedelta(minutes=6)
# What records that a person asked for a work to run in the background, or paused it. A stop queues a request without asking.
ASKED = ('factory.background_enrolled', 'factory.preparer_named', 'factory.background_paused')


def current_plan_started_at(work, observation_hash, options):
    """Read the start of a matching unsettled claim with one permitted step."""
    if (len(options) != 1 or work.cancel_requested or work.status in factory.TERMINAL or
            not work.lease_until or work.lease_until <= timezone.now()):
        return None
    settled = FactoryAttempt.objects.filter(activity_id=OuterRef('activity_id'), number=OuterRef('number'),
                                             phase__in=('observed', 'failed'))
    active = FactoryAttempt.objects.filter(activity__work=work, activity__kind='ACT03', phase='started',
                                            fence=work.fence, observation__hash=observation_hash).filter(~Exists(settled))
    return active.order_by('-pk').values_list('created_at', flat=True).first()


def current_plan_step(work, observation_hash, options):
    """Read the one permitted step of a matching unsettled planning claim."""
    return options[0] if current_plan_started_at(work, observation_hash, options) is not None else None


def wake_receipt_check(work_id):
    # A previously requested observer may acknowledge a committed receipt.
    # Preserve explicit pauses and never create authority to send.
    now = timezone.now()
    FactoryProgress.objects.filter(work_id=work_id, work__status='waiting_effect',
                                   status__in=['held', 'waiting']).update(
        status='queued', available_at=now, observation='', updated_at=now)


def wake_waiting(work_id):
    """A native decision or receipt can advance an existing authorised request."""
    now = timezone.now()
    FactoryProgress.objects.filter(work_id=work_id, status__in=['waiting', 'running']).update(
        available_at=Case(When(status='waiting', then=Value(now)), default=F('available_at'),
                          output_field=DateTimeField()),
        observation='', updated_at=now)
    # A job held because the work was blocked (for example by a missing setup value) is revived once the work is ready or waiting
    # again, so a person's next action or fix carries on by itself without a separate Continue (9 Dec 2026).
    FactoryProgress.objects.filter(work_id=work_id, status='held', work__status__in=['ready', 'waiting'],
                                   work__cancel_requested=False).update(status='waiting', available_at=now, observation='', updated_at=now)


@transaction.atomic
def set_progress(actor, work_id, expected, enabled, *, initial=False):
    # Native intake can hold the case lock while an existing worker owns work.
    # Skip a busy row at intake so those transactions cannot wait on each other.
    work = FactoryWork.objects.select_for_update(of=('self',), skip_locked=initial).select_related(
        'case', 'actor',
    ).filter(pk=work_id).first()
    if work is None:
        raise ValidationError('The work item is busy or unavailable. Open it to request background work.')
    require_control(actor, work)
    if work.revision != expected:
        raise ValidationError('The work item changed. Open the current item and try again.')
    return _enrol(actor, work, enabled, initial=initial)


def can_continue(work):
    return not work.cancel_requested and work.status not in factory.TERMINAL | {'waiting_effect'}


def _enrol(actor, work, enabled, *, initial=False):
    """Caller owns the locked work and has checked the specific requested action."""
    job = FactoryProgress.objects.select_for_update().filter(work=work).first()
    if initial and job:
        return job
    if work.cancel_requested:
        raise ValidationError('A stop is already recorded. Check the original operations before continuing.')
    if enabled and not can_continue(work):
        raise ValidationError('Use the work item’s follow-up or recovery action before asking it to continue.')
    if job and ((enabled and job.status in ACTIVE) or (not enabled and job.status == 'paused')):
        return job
    if not job and not enabled:
        raise ValidationError('There is no background request to pause.')
    if not job:
        job = FactoryProgress(work=work)
    job.requested_by = actor
    job.status = 'queued' if enabled else 'paused'
    job.available_at = timezone.now()
    job.token = None
    job.observation = ''
    job.save()
    event(actor, work.case, 'factory.background_enrolled' if enabled else 'factory.background_paused',
          work=work.pk, request=job.pk)
    return job


def invoice_release_ready(work, actor=None):
    if (work.definition != 'pmo-finance/v1' or not work.invoice_id or work.status not in ('ready', 'waiting')
            or work.cancel_requested or work.lease_until and work.lease_until > timezone.now()):
        return False
    _, profile = factory.profile(work)
    current = factory.snapshot(work, profile)
    jobs = current[-1]
    if jobs or InvoiceIssue.objects.filter(invoice_id=work.invoice_id).exists():
        return False
    actions, finding = factory.eligible(work, profile, *current)
    if not actions and finding == factory.AWAITING_INVOICE_SEND:
        if actor is None:
            return False
        if not factory.invoices.invoice_lead(actor, work.case):
            raise PermissionDenied('Only a Finance Lead can confirm issue of this invoice.')
        factory.access(actor, work.case, 'factory.execute')
        factory.access(actor, work.case, 'finance.invoice.issue')
        factory.access(actor, work.case, 'finance.invoice.deliver')
        return True
    return actions == ['ACT11'] and work.status == 'ready'


@transaction.atomic
def queue_invoice_release(actor, work_id, expected):
    work = FactoryWork.objects.select_for_update(of=('self',)).select_related('case', 'invoice').get(pk=work_id)
    lead = work.definition == 'pmo-finance/v1' and factory.invoices.invoice_lead(actor, work.case)
    if not lead:
        require_control(actor, work)
    if work.revision != expected or not invoice_release_ready(work, actor):
        raise ValidationError('The invoice is not ready to issue. Review the current sources and Finance approval.')
    if lead:
        # The reservation records an explicit instruction to issue the approved invoice.
        # Its unique operation key and exact review pin survive retries and worker restarts.
        reservation = factory.invoices.reserve(actor, work.case_id, work.invoice_id, 'issue', 'Finance',
                                              work.case.revision, factory_work_id=work.pk)
        work.revision += 1
        work.status = 'ready'
        work.finding = ''
        work.save(update_fields=['revision', 'status', 'finding'])
        event(actor, work.case, 'factory.invoice_send_authorised', work=work.pk, invoice=work.invoice_id,
              review=reservation.intent['review'], job=reservation.pk)
        job = _enrol(actor, work, True)
    else:
        job = set_progress(actor, work.pk, expected, True)
    wake_waiting(work.pk)
    return job


def asked(work):
    """A person asked for this work to run in the background and nobody has paused that since."""
    last = Audit.objects.filter(case_id=work.case_id, action__in=ASKED, data__work=work.pk).order_by(
        '-created_at', '-pk').values_list('action', flat=True).first()
    return last not in (None, 'factory.background_paused')


def _out_of_date():
    """A finished request whose work is ready again, with no stop asked for: the work was opened again."""
    return FactoryProgress.objects.filter(status='finished', work__status='ready', work__cancel_requested=False)


@transaction.atomic
def take_over(actor, work_id, *, restarted=False):
    """A person who opens work again is the one asking for it now.

    Its finished or held request becomes theirs only where they may control the work; otherwise it stays with whoever
    asked first, and the worker checks them as before. No request is made where there was none, and a paused one stays
    paused. `restarted` is a press of Start again on stopped work, which asks again even after a pause.
    """
    work = FactoryWork.objects.select_for_update(of=('self',)).select_related('case', 'actor').get(pk=work_id)
    left = FactoryProgress.objects.filter(work=work, status__in=('finished', 'held'), work__status='ready',
                                          work__cancel_requested=False)
    if left.exists() and (restarted or asked(work)) and can_control(actor, work):
        _enrol(actor, work, True)


@transaction.atomic
def claim(work_id=None):
    now = timezone.now()
    # Healed here, by the worker, so that no line has to remember to queue and work already left this way carries on too.
    # The request keeps who asked; run_job checks that person again before anything runs.
    stale = _out_of_date().select_for_update(skip_locked=True, of=('self',)).select_related('work')
    for row in stale if work_id is None else stale.filter(work_id=work_id):
        if asked(row.work):
            row.status, row.available_at, row.token, row.observation = 'queued', now, None, ''
            row.save(update_fields=['status', 'available_at', 'token', 'observation', 'updated_at'])
    due = FactoryProgress.objects.select_for_update(skip_locked=True).filter(
        status__in=ACTIVE, available_at__lte=now,
    )
    if work_id is not None:
        due = due.filter(work_id=work_id)
    job = due.order_by('available_at', 'pk').first()
    if job:
        job.status = 'running'
        job.token = uuid4()
        job.available_at = now + LEASE
        job.save(update_fields=['status', 'token', 'available_at', 'updated_at'])
    return job


def inspect(work):
    if work.status in {'verified', 'cancelled', 'followup_needed'}:
        return 'finished'
    if not can_continue(work):
        return 'held'
    if work.lease_until and work.lease_until > timezone.now():
        return 'busy'
    outstanding = factory_coordinator.pending(work)
    publications = PublicationJob.objects.filter(publication__factory_work=work)
    approval_routes = ApprovalRouteJob.objects.filter(request__case=work.case, intent__factory_execution__work=work.pk)
    if (outstanding and not factory_coordinator.has_receipt(outstanding)
            or any(factory.uncertain_job(job) for job in factory.invoice_jobs(work))
            or publications.filter(status='unknown').exists()
            or publications.filter(status='leased', lease_until__lte=timezone.now()).exists()
            or approval_routes.filter(status='unknown').exists()
            or approval_routes.filter(status='leased', lease_until__lte=timezone.now()).exists()):
        return 'held'
    return 'ready'


def owns_request(job, work_id):
    # The caller holds work first, as does pause. A committed claim may finish its one activity.
    current = FactoryProgress.objects.select_for_update().filter(pk=job.pk, work_id=work_id).first()
    return bool(current and current.status == 'running' and current.token and
                current.token == job.token and current.available_at > timezone.now())


def schedule_stop(work, actor):
    if work.status in {'cancelled', 'followup_needed'}:
        FactoryProgress.objects.filter(work=work).update(status='finished', token=None, updated_at=timezone.now())
    else:
        FactoryProgress.objects.update_or_create(work=work, defaults={
            'requested_by': actor, 'status': 'queued', 'available_at': timezone.now(),
            'token': None, 'observation': '',
        })


@transaction.atomic
def settle_stop(job):
    work = FactoryWork.objects.select_for_update().get(pk=job.work_id)
    if not owns_request(job, work.pk):
        return 'queued', ''
    if not work.cancel_requested:
        return 'held', ''
    if work.status in {'verified', 'cancelled', 'followup_needed'}:
        return 'finished', ''
    if work.lease_until and work.lease_until > timezone.now():
        return 'waiting', ''
    # Observe native outcomes only. This worker cannot make or retry a business effect.
    status = factory.cancellation_status(work)
    if not owns_request(job, work.pk):
        return 'queued', ''
    if work.status != status or work.lease_until:
        work.status, work.lease_until = status, None
        work.revision += 1
        work.save(update_fields=['status', 'lease_until', 'revision'])
        event(job.requested_by, work.case, 'factory.cancellation_observed', work=work.pk, status=status)
    return ('waiting' if status == 'waiting_effect' else 'finished'), ''


def run_job(job):
    work = FactoryWork.objects.select_related('case', 'actor').get(pk=job.work_id)
    if work.cancel_requested:
        return settle_stop(job)
    try:
        require_control(job.requested_by, work)
    except PermissionDenied:
        # A lead may continue only the invoice whose issue they explicitly reserved.
        # This confers no cancel, pause or general control over another person's work.
        if (work.definition != 'pmo-finance/v1' or not work.invoice_id
                or not (lead := factory.invoices.invoice_lead(job.requested_by, work.case))
                or not InvoiceJob.objects.filter(invoice_id=work.invoice_id, kind='issue', actor=job.requested_by,
                    intent__factory_execution__work=work.pk, intent__issuer_authority__invoice_finance_lead=lead).exists()):
            raise
        factory.access(job.requested_by, work.case, 'factory.execute')
    if work.status == 'waiting_effect' and work.definition in {
            'pmo-weekly-report/v1', 'pmo-change/v1', 'pmo-emergency/v1', 'pmo-escalation/v1',
            'pmo-leadership-report/v1', 'delivery-go-live/v1', 'finance-accounts/v1', 'commercial/v1', 'rfp-response/v1'}:
        recovered = factory.reconcile_publication(job.requested_by, work.pk, work.revision, work.definition,
                                                 confirmed_only=True, progress=job)
        if recovered:
            return 'queued', ''
    if work.definition == 'pmo-issues/v1':
        from .factory_issues import sync_owner
        if sync_owner(work.pk, progress=job):
            work.refresh_from_db()
    state = inspect(work)
    if state != 'ready':
        return ('waiting', job.observation) if state == 'busy' else (state, '')
    if job.observation:
        _, profile = factory.profile(work)
        if factory.snapshot(work, profile)[0]['hash'] == job.observation:
            return 'waiting', job.observation
    progressed = factory.run_once(work.pk, progress=job)
    work = FactoryWork.objects.select_related('case', 'actor').get(pk=work.pk)
    state = inspect(work)
    if state != 'ready':
        return ('waiting', '') if state == 'busy' else (state, '')
    if progressed or work.status == 'ready':
        return 'queued', ''
    _, profile = factory.profile(work)
    return 'waiting', factory.snapshot(work, profile)[0]['hash']


def run_once(*, work_id=None):
    job = claim() if work_id is None else claim(work_id=work_id)
    if not job:
        return None
    try:
        status, observation = run_job(job)
    except (ValidationError, PermissionDenied):
        status, observation = 'held', ''
    now = timezone.now()
    completed = FactoryProgress.objects.filter(pk=job.pk, token=job.token, status='running',
        updated_at=job.updated_at, available_at__gt=now).update(
        status=status, observation=observation, token=None,
        available_at=now + WAIT_INTERVAL if status == 'waiting' else now, updated_at=now,
    )
    if not completed:
        # A source wake during processing needs another observation. A pause or
        # replacement owns a different state/token and is preserved by this filter.
        FactoryProgress.objects.filter(pk=job.pk, token=job.token, status='running').update(
            status='queued', observation='', token=None, available_at=now, updated_at=now)
    return job.pk
