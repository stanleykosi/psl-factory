from datetime import timedelta
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Coalesce
from django.utils import timezone
from apps.core.models import Audit, Case
from apps.core.services import event, lock_case, bump
from apps.identity.models import Grant
from .models import PublicationJob, PublicationReceipt
from .controlled import current_version, validate_review, publication_requirements


@transaction.atomic
def claim_publication(case_id=None,job_id=None,*,include_previous=False,seen_jobs=None):
    now=timezone.now()
    query=PublicationJob.objects.select_for_update(skip_locked=True,of=('self',)).filter(
        Q(status__in=['pending','unknown'])|Q(status='leased',lease_until__lte=now))
    if case_id is not None:query=query.filter(publication__version__document__case_id=case_id)
    if job_id is not None:query=query.filter(pk=job_id)
    if seen_jobs:query=query.exclude(pk__in=seen_jobs)
    # An attempted job moves behind earlier unattempted work across worker polls.
    job=query.order_by(Coalesce('lease_until','publication__created_at'),'pk').first()
    if not job:
        return None
    previous=job.status
    job.status='leased';job.fence+=1;job.attempts+=1;job.lease_until=now+timedelta(seconds=30)
    job.save(update_fields=['status','fence','attempts','lease_until'])
    return (job.pk,job.fence,previous) if include_previous else (job.pk,job.fence)


def check_fence(job,fence):
    if job.fence!=fence or job.status!='leased' or not job.lease_until or job.lease_until<=timezone.now():
        raise ValidationError('Expired publication worker fence')


@transaction.atomic
def finish_publication(job_id,fence,status,error=''):
    initial=PublicationJob.objects.select_related('publication__version__document').get(pk=job_id)
    Case.objects.select_for_update().get(pk=initial.publication.version.document.case_id)
    job=PublicationJob.objects.select_for_update().select_related('publication__version__document').get(pk=job_id)
    check_fence(job,fence)
    job.status=status;job.error=error[:400];job.save(update_fields=['status','error'])
    p=job.publication
    prefix='agent.data.finance_metadata_delivery_' if p.version.template.definition['document_type']=='accepted_finance_metadata' else 'document.delivery_'
    event(p.actor,p.version.document.case,prefix+status,publication=p.pk,fence=fence,error=job.error)
    if status == 'confirmed' and p.factory_work_id:
        from apps.workflows.factory_progress import wake_receipt_check
        wake_receipt_check(p.factory_work_id)


@transaction.atomic
def deliver_internal(job_id,fence):
    # The implemented adapter is local: current grants, snapshot checks and receipt creation share a transaction.
    # External network adapters must use a separate reserved-effect protocol, not this transaction boundary.
    job=PublicationJob.objects.select_related('publication__version__document').get(pk=job_id)
    p=job.publication
    if p.version.template.definition['document_type']=='accepted_finance_metadata':
        from apps.finance.accepted_documents import deliver
        return deliver(job_id,fence)
    if p.factory_work_id:
        from apps.workflows.models import FactoryWork
        FactoryWork.objects.select_for_update().get(pk=p.factory_work_id)
    case=Case.objects.select_for_update().get(pk=p.version.document.case_id)
    job=PublicationJob.objects.select_for_update().get(pk=job_id)
    check_fence(job,fence)
    # Lock actual grant rows so a concurrent revocation cannot overtake this local effect.
    from apps.workflows.readiness import gate
    list(Grant.objects.select_for_update().filter(case=case).order_by('pk'))
    gate(case,'publication')
    from apps.pmo.models import EscalationDocumentBinding
    source_actor_ids=list(EscalationDocumentBinding.objects.filter(version=p.version_id,decision__isnull=False).values_list('decision__actor_id',flat=True))
    from apps.pmo.models import EmergencyDocumentBinding
    emergency_binding=EmergencyDocumentBinding.objects.filter(version=p.version_id).first()
    if emergency_binding:
        source_actor_ids += [g[0] for g in emergency_binding.manifest['authority_grants']]
    from apps.pmo.models import ChangeDocumentBinding, StandardBinding, StandardPreapproval, ChangeDecision
    change_binding=ChangeDocumentBinding.objects.filter(version=p.version_id).select_related('authorization').first()
    if change_binding:
        auth=change_binding.authorization
        source_actor_ids+=list(ChangeDecision.objects.filter(pk__in=auth.decision_ids).values_list('actor_id',flat=True))
        snapshot=auth.preapproval_snapshot
        source_actor_ids+=list(StandardBinding.objects.filter(pk=snapshot.get('binding_id')).values_list('actor_id',flat=True))
        source_actor_ids+=list(StandardPreapproval.objects.filter(pk__in=snapshot.get('preapproval_ids',[])).values_list('actor_id',flat=True))
        from apps.pmo.models import AuthorityRecoveryRequest,AuthorityRecoveryDecision,AuthorityRecoveryRecord
        recovery_requests=AuthorityRecoveryRequest.objects.filter(adoption__revision_id=auth.commercial_id) if auth.commercial_id else AuthorityRecoveryRequest.objects.none()
        source_actor_ids+=list(recovery_requests.values_list('actor_id',flat=True))
        source_actor_ids+=list(AuthorityRecoveryDecision.objects.filter(request__in=recovery_requests).values_list('actor_id',flat=True))
        source_actor_ids+=list(AuthorityRecoveryRecord.objects.filter(request__in=recovery_requests).values_list('actor_id',flat=True))
    from apps.pmo.models import DeliveryDocumentBinding,RFPDocumentBinding
    from apps.finance.models import FinanceDocumentBinding,FinancePerformanceBinding,ForecastBinding
    if FinanceDocumentBinding.objects.filter(version=p.version_id).exists() or FinancePerformanceBinding.objects.filter(version=p.version_id).exists() or ForecastBinding.objects.filter(version=p.version_id).exists():source_actor_ids+=list(Grant.objects.filter(case=case).values_list('user_id',flat=True))
    if DeliveryDocumentBinding.objects.filter(version=p.version_id).exists() or RFPDocumentBinding.objects.filter(version=p.version_id).exists():
        source_actor_ids+=list(Grant.objects.filter(case=case).values_list('user_id',flat=True))
    list(Grant.objects.select_for_update().filter(case=case,user_id__in=[p.actor_id]+([p.review.actor_id] if p.review_id else [])+p.recipient_ids+source_actor_ids))
    from apps.identity.services import require
    require(p.actor,case,'document.publish')
    if p.factory_work_id:
        from apps.workflows.factory_publications import publication_scope
        scope=publication_scope(p.actor,case,p.version,p.factory_work_id)
        if scope['factory_policy_id']!=p.factory_policy_id or scope['factory_source_id']!=p.factory_source_id:raise ValidationError('Factory profile or commercial source changed before publication')
    version=current_version(case,p.version_id)
    if version.template.definition['document_type'] == 'sow':
        from apps.pmo.sow_sent import require_factory_mode
        require_factory_mode(version)
    from apps.pmo.leadership_reporting import binding_access
    binding_access(p.actor,version)
    from apps.pmo.rfp_documents import sender,dispatch_requirements
    sender(p.actor,version)
    dispatch_requirements(version)
    from apps.finance.documents import sender as finance_sender
    finance_sender(p.actor,version)
    review=validate_review(case,version)
    policies,recipients,retention=publication_requirements(case,version)
    if policies!=p.policies or recipients!=p.recipient_ids or (review.pk if review else None)!=p.review_id:
        raise ValidationError('Publication policy/review snapshot changed; cancel and prepare a new reviewed revision')
    for recipient in recipients:
        check_fence(job,fence)
        receipt,created=PublicationReceipt.objects.get_or_create(publication=p,recipient_id=recipient,defaults={
            'operation_key':f'{p.operation_key}:user:{recipient}','payload':version.payload,'payload_sha256':version.payload_sha256})
        if receipt.payload_sha256!=version.payload_sha256 or receipt.payload!=version.payload:
            raise ValidationError('Existing publication receipt payload does not match')
    check_fence(job,fence)
    return str(p.pk)


def receipt_only_recovery(publication):
    """Recovery contract from immutable native bindings, never request payload."""
    if publication.factory_work_id and publication.factory_work.definition in {
        'pmo-escalation/v1','pmo-weekly-report/v1','pmo-leadership-report/v1','pmo-minutes/v1',
        'finance-forecast/v1','finance-accounts/v1','delivery-handover/v1'}:
        return True
    if publication.factory_work_id:
        from apps.workflows.models import FactoryProgress
        if FactoryProgress.objects.filter(work_id=publication.factory_work_id).exists():return True
    # Only the selected-facts weekly client mode opts unbound native reports in.
    # Mutable period-root fields must not erase an uncertain original's protection.
    from apps.pmo.models import MinutesReportBinding
    if MinutesReportBinding.objects.filter(version_id=publication.version_id,manifest__source_mode='leadership_selected_facts/v1').exists():return True
    return publication.version.audience=='client' and MinutesReportBinding.objects.filter(
        version_id=publication.version_id,report_id__isnull=False,
        manifest__source_mode='weekly_client_facts/v1').exists()


def exact_internal_receipts(publication):
    """Validate the entire local inbox, including immutable recipient operation keys."""
    from adapters.publications import InternalPublicationAdapter
    rows = list(PublicationReceipt.objects.select_for_update().filter(publication=publication).order_by('pk'))
    if (not rows or not InternalPublicationAdapter().lookup(publication) or
            any(row.operation_key != f'{publication.operation_key}:user:{row.recipient_id}' for row in rows)):
        raise ValidationError('The exact original recipient receipts are required.')
    return rows


@transaction.atomic
def mark_receipt_only(job, fence):
    # A non-local adapter can observe acceptance before the inbox reflects it.
    # Persist that distinction before the first possible call, including crashes.
    publication = job.publication
    case = Case.objects.select_for_update().get(pk=publication.version.document.case_id)
    current = PublicationJob.objects.select_for_update().get(pk=job.pk)
    check_fence(current, fence)
    event(publication.actor, case, 'document.receipt_only_dispatch', job=job.pk,
          publication=publication.pk, operation_key=publication.operation_key, fence=fence)


@transaction.atomic
def reconcile_inbox_absence(job_id, fence):
    """Only local recipient inserts share the case and job locks with this decision."""
    initial = PublicationJob.objects.select_related('publication__version__document').get(pk=job_id)
    case = Case.objects.select_for_update().get(pk=initial.publication.version.document.case_id)
    job = PublicationJob.objects.select_for_update().get(pk=job_id)
    check_fence(job, fence)
    publication = job.publication
    from apps.policy.models import Configuration
    from apps.policy.services import reference_values
    component = 'D11.template_storage_retention_rules'
    pinned = Configuration.objects.filter(pk=publication.policies.get(component), component=component).first()
    if Audit.objects.filter(case=case, action='document.receipt_only_dispatch', data__job=job_id,
                            data__publication=publication.pk).exists():
        raise TimeoutError('Only an original receipt can settle this dispatch.')
    if (not pinned or reference_values(pinned)[0].get('repository') != 'internal-versioned' or
            not publication.recipient_ids or not receipt_only_recovery(publication)):
        raise ValidationError('No protected local inbox binding for this publication.')
    # Any partial or conflicting observation is still uncertain. Never authorize
    # replacement or retry on a negative network lookup.
    if list(PublicationReceipt.objects.select_for_update().filter(publication=publication).order_by('pk')):
        exact_internal_receipts(publication)
        finish_publication(job_id, fence, 'confirmed')
        return
    check_fence(job, fence)
    job.fence += 1
    job.lease_until = None
    job.status = 'held'
    job.error = 'No internal recipient received this publication. Review the original before retry or cancellation.'
    job.save(update_fields=['status', 'error', 'fence', 'lease_until'])
    event(publication.actor, case, 'document.inbox_absence_reconciled', job=job.pk, publication=publication.pk,
          operation_key=publication.operation_key, fence=fence, next_fence=job.fence, status=job.status,
          recipient_count=len(publication.recipient_ids))


def run_publication_once(adapter=None,case_id=None,job_id=None,lookup_only=False,*,seen_jobs=None,reconcile_internal=False):
    from adapters.publications import InternalPublicationAdapter
    adapter=adapter or InternalPublicationAdapter()
    lease=claim_publication(case_id,job_id,include_previous=True,seen_jobs=seen_jobs)
    if not lease:
        return False
    job_id,fence,previous=lease
    if seen_jobs is not None:seen_jobs.add(job_id)
    job=PublicationJob.objects.select_related('publication__version__document','publication__factory_work').get(pk=job_id)
    # A native immutable factory binding, not caller payload, owns this stricter recovery contract.
    uncertain_original=previous in ['unknown','leased'] and receipt_only_recovery(job.publication)
    if uncertain_original:lookup_only=True
    if type(adapter) is not InternalPublicationAdapter and not job.publication.version.document.case.synthetic:
        finish_publication(job_id,fence,'unknown' if uncertain_original else 'held','Fault/test adapters are restricted to synthetic cases')
        return True
    def _finish(status,error=''):
        try:
            finish_publication(job_id,fence,status,error)
        except ValidationError:
            return
    try:
        # Reconcile persisted effects before checking whether new delivery is still permitted.
        receipt=adapter.lookup(job.publication)
        if receipt:
            _finish('confirmed')
            return True
        if (uncertain_original and type(adapter) is InternalPublicationAdapter
                and (reconcile_internal or not job.publication.factory_work_id)):
            reconcile_inbox_absence(job_id, fence)
            return True
        if lookup_only:
            raise TimeoutError('Receipt-only reconciliation found no verified receipt; no delivery authorised')
        if job.attempts>5:
            _finish('held','Attempt budget exhausted; operator reconciliation required')
            return True
        if type(adapter) is not InternalPublicationAdapter:
            mark_receipt_only(job, fence)
        check_fence(job, fence)
        adapter.deliver(job_id,fence)
    except (TimeoutError,ConnectionError):
        _finish('unknown','Outcome unknown; receipt lookup required before retry')
    except (ValidationError,PermissionDenied,ValueError) as exc:
        # An unsuccessful lookup cannot turn an uncertain original into safe-to-retry work.
        _finish('unknown' if uncertain_original else 'held',str(exc))
    else:
        _finish('confirmed')
    return True


@transaction.atomic
def operate_publication(actor,case_id,job_id,action,reason,expected):
    initial=PublicationJob.objects.select_related('publication__version__template').filter(pk=job_id,publication__version__document__case_id=case_id).first()
    native=initial is not None and initial.publication.version.template.definition['document_type']=='accepted_finance_metadata'
    if native:
        from apps.finance.accepted_documents import operate
        return operate(actor,case_id,job_id,action,reason,expected)
    case=lock_case(actor,case_id,'document.operate',expected)
    job=PublicationJob.objects.select_for_update().select_related('publication__version__document').filter(
        pk=job_id,publication__version__document__case=case).first()
    if not job or action not in ['cancel','retry'] or not reason.strip() or len(reason)>4000:
        raise ValidationError('Choose a case job, recovery action and concise reason')
    from adapters.publications import InternalPublicationAdapter
    if job.status in ['confirmed','cancelled'] or job.status=='leased' and job.lease_until>timezone.now():
        raise ValidationError('Confirmed, cancelled or actively leased publication cannot be changed')
    if InternalPublicationAdapter().lookup(job.publication):
        raise ValidationError('Delivery already has receipts; reconcile it instead of cancelling or retrying')
    if job.status in ['unknown','leased'] and receipt_only_recovery(job.publication):
        raise ValidationError('Uncertain original communication requires receipt-only reconciliation; cancellation cannot authorise a replacement')
    if action=='retry':
        if job.status!='held':
            raise ValidationError('Only held jobs need operator retry; unknown jobs reconcile through the worker')
        p=job.publication
        version=current_version(case,p.version_id)
        from apps.pmo.leadership_reporting import binding_access
        binding_access(p.actor,version)
        from apps.pmo.rfp_documents import dispatch_requirements
        dispatch_requirements(version)
        validate_review(case,version)
        policies,recipients,_=publication_requirements(case,version)
        if policies!=p.policies or recipients!=p.recipient_ids:
            raise ValidationError('Policy changed; create a new reviewed document version')
        if p.factory_work_id:
            from apps.workflows.factory_publications import publication_scope
            scope=publication_scope(p.actor,case,version,p.factory_work_id)
            if scope['factory_policy_id']!=p.factory_policy_id or scope['factory_source_id']!=p.factory_source_id:raise ValidationError('Factory scope changed; cancel and prepare a new exact reviewed document version')
        job.status='pending';job.attempts=0
    else:
        job.status='cancelled'
    job.error=reason[:400];job.save(update_fields=['status','attempts','error'])
    event(actor,case,'document.operator_'+action,job=job.pk,publication=job.publication_id,reason=reason)
    bump(case)
