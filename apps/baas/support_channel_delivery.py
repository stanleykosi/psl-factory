from datetime import timedelta
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .delivery_lease import LeaseLost, check_lease as fence, finish_if_current
from django.core.exceptions import ValidationError,PermissionDenied
from apps.core.models import Case
from apps.core.services import event
from apps.agents.boundary import lock_principals
from adapters.support_channel import SupportChannelAdapter
from apps.documents.contracts import digest
from . import support_channel as d

@transaction.atomic
def claim(case_id):
 now=timezone.now();j=d.Job.objects.select_for_update(of=('self',),skip_locked=True).filter(claim__case_id=case_id).filter(Q(status__in=['pending','unknown'])|Q(status='leased',lease_until__lte=now)).order_by('pk').first()
 if not j:return
 j.status='leased';j.fence+=1;j.attempts+=1;j.lease_until=now+timedelta(seconds=j.intent['lease_seconds']);j.save(update_fields=['status','fence','attempts','lease_until']);return j.pk,j.fence

@transaction.atomic
def finish(pk,f,status):
 initial=d.Job.objects.get(pk=pk);Case.objects.select_for_update().get(pk=initial.claim.case_id);j=d.Job.objects.select_for_update().get(pk=pk);fence(j,f);j.status=status;j.save(update_fields=['status']);event(j.actor,j.claim.case,'agent.data.support_channel_check_'+status,job=j.pk)

def authorized_job(pk, token):
    case_id = d.Job.objects.values_list('claim__case_id', flat=True).get(pk=pk)
    case = Case.objects.select_for_update().get(pk=case_id)
    lock_principals(case)
    job = d.Job.objects.select_for_update(of=('self',)).select_related('claim__case', 'actor').get(pk=pk)
    fence(job, token)
    from apps.workflows.readiness import gate
    gate(case, 'supportchannel')
    if job.attempts > job.intent['max_attempts']:
        raise ValidationError('Original channel check attempt budget exhausted')
    if d.intent(job.actor, job.claim) != job.intent:
        raise ValidationError('Channel-check source/policy/principal/binding changed')
    fence(job, token)
    return job


def execute(pk, f, adapter):
    with transaction.atomic():
        job = authorized_job(pk, f)
        if type(adapter) is not SupportChannelAdapter and not job.claim.case.synthetic:
            raise PermissionDenied('Fault adapters are synthetic only')
    # Authorization above covers this one exact private GET. Never hold a case,
    # principal or job lock across the network. Recheck before accepting data.
    fence(job, f)
    value = adapter.verify(job)
    with transaction.atomic():
        job = authorized_job(pk, f)
        _, rules = d.rules(job.claim.case)
        d.validate_result(job.claim, value, rules)
        fence(job, f)
        receipt = d.Receipt.objects.create(job=job, payload=value, sha256=digest(value), binding=job.intent['binding'])
        fence(job, f)
        return receipt


def run_once(case_id, adapter=None):
    adapter = adapter or SupportChannelAdapter()
    lease = claim(case_id)
    if not lease:
        return False
    pk, token = lease
    job = d.Job.objects.select_related('claim__case').get(pk=pk)
    if type(adapter) is not SupportChannelAdapter and not job.claim.case.synthetic:
        return finish_if_current(job, token, finish, 'held')
    try:
        fence(job, token)
        # Reconcile a committed local observation before another read-only GET.
        if not SupportChannelAdapter().lookup(job):
            execute(pk, token, adapter)
    except LeaseLost:
        return True
    except (ConnectionError, TimeoutError, UnicodeError):
        status = 'unknown'
    except (ValidationError, PermissionDenied, ValueError, TypeError):
        status = 'held'
    else:
        status = 'confirmed'
    return finish_if_current(job, token, finish, status)

@transaction.atomic
def operate(a,case_id,pk,action,reason,expected=None):
 c=d.locked(a,case_id,'operate',expected);j=d.Job.objects.select_for_update().filter(pk=pk,claim__case=c).first()
 if not j or action not in ['retry','cancel'] or not isinstance(reason,str) or not reason.strip() or len(reason)>400:raise ValidationError('Exact channel check/action/reason required')
 if SupportChannelAdapter().lookup(j) or j.status in ['confirmed','cancelled'] or j.status=='leased' and j.lease_until>timezone.now():raise ValidationError('Committed or active observation cannot change')
 if j.status=='unknown':raise ValidationError('Unknown read requires original scoped worker reconciliation')
 if action=='retry':
  if j.status!='held' or j.intent!=d.intent(j.actor,j.claim) or j.attempts>=j.intent['max_attempts']:raise ValidationError('Original check intent/budget required')
 j.status='pending' if action=='retry' else 'cancelled';j.save(update_fields=['status']);event(a,c,'agent.data.support_channel_operator',job=j.pk,operation=action,reason=reason);return j
