from django.db import migrations
from django.db.models import Q
from django.utils import timezone

# 0133 stopped the PM-line reviews but matched a blocked work's finding exactly. A work blocked by a refused command stores its
# findings joined (factory.py), as on production: "['The specialist findings have not reached this department yet.']".
WAITING = ['The specialist findings have not reached this department yet.', 'The department source is queued for specialist review.',
           'The original specialist handoff was stopped.', 'Reconcile the original department source before consuming its findings.',
           'The source findings need a decision from the information reviewer.']
STOPPED = 'Not needed: hidden reviews removed from PM lines (11 Dec 2026).'
# 12 Dec 2026: the exemption covers the whole PMO department; these ten shared PMO steps were not stopped by 0133.
SHARED_PMO = ['P04', 'P05', 'P10', 'P11', 'P12', 'P13', 'P15', 'P20', 'P52', 'P53']


def wake(apps, schema_editor):
    """12 Dec 2026: stop open reviews on the ten shared PMO steps, then revive work still blocked on a stopped PMO review
    (production: the Ogun SOW, work 7).

    Only in cases where 0133 stopped a review, only blocked non-review work, and only when its finding names a handoff wait.
    The worker carries on at its next run, as factory_progress.wake_waiting does. Work and history stay.
    """
    Work = apps.get_model('workflows', 'FactoryWork')
    Progress = apps.get_model('workflows', 'FactoryProgress')
    Task = apps.get_model('workflows', 'HumanTask')
    Event = apps.get_model('workflows', 'TaskEvent')
    now = timezone.now()
    # Stop open reviews on the shared PMO steps, exactly as 0133 did for the PM lines.
    for work in Work.objects.filter(definition='process-handoff/v1', native_station__process__in=SHARED_PMO, cancel_requested=False).exclude(
            status__in=['verified', 'cancelled', 'followup_needed', 'waiting_effect']):
        for task in Task.objects.filter(case_id=work.case_id, status='open', factory_key__startswith=f'factory:{work.pk}:'):
            Event.objects.create(task=task, actor_id=work.actor_id, action='factory.wait_cancelled', data={'work': work.pk})
            task.status = 'returned'
            task.revision += 1
            task.save(update_fields=['status', 'revision'])
        Progress.objects.filter(work=work).update(status='paused', observation='', updated_at=now)
        Work.objects.filter(pk=work.pk).update(status='cancelled', cancel_requested=True, finding=STOPPED, lease_until=None, status_changed_at=now,
                                               revision=work.revision + 1)
    cases = Work.objects.filter(definition='process-handoff/v1', status='cancelled', finding=STOPPED).values('case_id')
    mentions = Q()
    for message in WAITING:
        mentions |= Q(finding__contains=message)
    waiting = Work.objects.filter(mentions, case_id__in=cases, status='blocked', cancel_requested=False).exclude(definition='process-handoff/v1')
    for work in waiting:
        Work.objects.filter(pk=work.pk).update(status='ready', finding='', lease_until=None, status_changed_at=now, revision=work.revision + 1)
        Progress.objects.filter(work=work, status__in=['held', 'waiting']).update(status='waiting', available_at=now, observation='', updated_at=now)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0133_stop_pm_line_handoffs')]
    operations = [migrations.RunPython(wake, migrations.RunPython.noop)]
