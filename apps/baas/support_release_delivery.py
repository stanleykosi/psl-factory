from datetime import timedelta
from django.core.exceptions import ValidationError,PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .delivery_lease import LeaseLost, check_lease as check, finish_if_current
from apps.core.models import Case
from apps.core.services import event
from apps.agents.boundary import lock_principals
from . import support_release as d

@transaction.atomic
def claim(case_id):
 now=timezone.now();q=d.Job.objects.select_for_update(of=('self',),skip_locked=True).filter(packet__case_id=case_id).filter(Q(status__in=['pending','unknown'])|Q(status='leased',lease_until__lte=now)).order_by('pk')
 j=q.first()
 if not j:return
 # Lease uses the immutable prepared budget; receipt recovery does not resolve current policy.
 j.status='leased';j.fence+=1;j.attempts+=1;j.lease_until=now+timedelta(seconds=j.packet.snapshot['lease_seconds']);j.save(update_fields=['status','fence','attempts','lease_until']);return j.pk,j.fence


@transaction.atomic
def finish(pk,fence,status):
 initial=d.Job.objects.get(pk=pk);Case.objects.select_for_update().get(pk=initial.packet.case_id);j=d.Job.objects.select_for_update().get(pk=pk);check(j,fence)
 j.status=status;j.error={'held':'Current source/release/destination/budget controls hold new delivery','unknown':'Outcome unknown; reconcile persisted receipt before retry'}.get(status,'');j.save(update_fields=['status','error']);event(j.decision.actor,j.packet.case,'agent.data.support_response_'+status,job=j.pk)

@transaction.atomic
def deliver_internal(pk,fence):
 initial=d.Job.objects.get(pk=pk);c=Case.objects.select_for_update().get(pk=initial.packet.case_id);lock_principals(c)
 j=d.Job.objects.select_for_update().select_related('packet__draft__owner','decision__actor').get(pk=pk);check(j,fence)
 from adapters.support_response import InternalSupportResponseAdapter
 existing=InternalSupportResponseAdapter().lookup(j)
 if existing:return existing
 from apps.workflows.readiness import gate
 gate(c,'supportresponse')
 v=d.releasable(j)
 if j.attempts>v['max_attempts']:raise ValidationError('Response attempt budget exhausted')
 check(j,fence)
 return d.Receipt.objects.create(job=j,operation_key='support-response:'+str(c.pk)+':'+str(j.packet_id),recipient_id=j.packet.snapshot['recipient'],payload=j.packet.payload,sha256=j.packet.sha256,classification='internal_storage_only')

def run_once(case_id, adapter=None):
    from adapters.support_response import InternalSupportResponseAdapter
    lease = claim(case_id)
    if not lease:
        return False
    pk, fence = lease
    job = d.Job.objects.select_related('packet__case').get(pk=pk)
    adapter = adapter or InternalSupportResponseAdapter()
    if type(adapter) is not InternalSupportResponseAdapter and not job.packet.case.synthetic:
        return finish_if_current(job, fence, finish, 'held')
    try:
        check(job, fence)
        if not adapter.lookup(job):
            adapter.deliver(pk, fence)
        # An adapter response is insufficient without a persisted native receipt.
        if not InternalSupportResponseAdapter().lookup(job):
            raise ValidationError('No native verified receipt')
    except LeaseLost:
        return True
    except (TimeoutError, ConnectionError):
        status = 'unknown'
    except (ValidationError, PermissionDenied, ValueError, TypeError):
        status = 'held'
    else:
        status = 'confirmed'
    return finish_if_current(job, fence, finish, status)
