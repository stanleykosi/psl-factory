from django.db import migrations
from django.utils import timezone

# The PM-line processes (process map module pmo.*) that have a native station: native_stations.no_handoff_processes() on 11 Dec 2026.
PM_LINES = ['P01', 'P02', 'P08', 'P09', 'P17', 'P18', 'P19', 'P21', 'P22', 'P23', 'P24', 'P25', 'P27', 'P29', 'P30', 'P31', 'P38', 'P45',
            'P51', 'P54', 'P55', 'P56', 'P58', 'P63']
FINDING = 'Not needed: hidden reviews removed from PM lines (11 Dec 2026).'
# What a command that consumes a handoff says while it waits for one; each is cleared by this removal.
WAITING = ['The specialist findings have not reached this department yet.', 'The department source is queued for specialist review.',
           'The original specialist handoff was stopped.', 'Reconcile the original department source before consuming its findings.',
           'The source findings need a decision from the information reviewer.']


def stop(apps, schema_editor):
    """11 Dec 2026: no hidden department review on any PM line (design engineer: "Remove from PM lines").

    Stop the handoffs already made, as 0132 did for bid intake, and revive the work that was waiting on one: its blocked work
    is made ready and its background job is queued again, so it carries on to the PMO Lead's review by itself. Work and history stay.
    """
    Work = apps.get_model('workflows', 'FactoryWork')
    Progress = apps.get_model('workflows', 'FactoryProgress')
    Task = apps.get_model('workflows', 'HumanTask')
    Event = apps.get_model('workflows', 'TaskEvent')
    now = timezone.now()
    cases = set()
    open_work = Work.objects.filter(definition='process-handoff/v1', native_station__process__in=PM_LINES, cancel_requested=False).exclude(
        status__in=['verified', 'cancelled', 'followup_needed', 'waiting_effect'])
    for work in open_work:
        cases.add(work.case_id)
        for task in Task.objects.filter(case_id=work.case_id, status='open', factory_key__startswith=f'factory:{work.pk}:'):
            Event.objects.create(task=task, actor_id=work.actor_id, action='factory.wait_cancelled', data={'work': work.pk})
            task.status = 'returned'
            task.revision += 1
            task.save(update_fields=['status', 'revision'])
        Progress.objects.filter(work=work).update(status='paused', observation='', updated_at=now)
        Work.objects.filter(pk=work.pk).update(status='cancelled', cancel_requested=True, finding=FINDING, lease_until=None, status_changed_at=now,
                                               revision=work.revision + 1)
    waiting = Work.objects.filter(case_id__in=cases, status='blocked', cancel_requested=False, finding__in=WAITING).exclude(
        definition='process-handoff/v1')
    for work in waiting:
        Work.objects.filter(pk=work.pk).update(status='ready', finding='', lease_until=None, status_changed_at=now, revision=work.revision + 1)
        Progress.objects.filter(work=work, status__in=['held', 'waiting']).update(status='waiting', available_at=now, observation='', updated_at=now)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0132_stop_rfp_review_handoffs')]
    operations = [migrations.RunPython(stop, migrations.RunPython.noop)]
