from django.db import migrations
from django.utils import timezone

# The milestone hand-off to Finance: native_stations.NO_REVIEW_FINANCE on 13 Dec 2026.
PM_LINES = ['F34']
FINDING = 'Not needed: hidden review removed from the milestone hand-off to Finance (13 Dec 2026).'
# What a command that consumes a handoff says while it waits for one; each is cleared by this removal.
WAITING = ['The specialist findings have not reached this department yet.', 'The department source is queued for specialist review.',
           'The original specialist handoff was stopped.', 'Reconcile the original department source before consuming its findings.',
           'The source findings need a decision from the information reviewer.']


def stop(apps, schema_editor):
    """13 Dec 2026: no hidden review on the milestone hand-off to Finance (design engineer: "Remove the hidden review", finding 68).

    Stop the hand-offs already made, as 0133 did for the PM lines, and revive any work that was waiting on one. The completed
    milestone stays in Finance's inbox; Finance still prepares and decides the invoice. Work and history stay.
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
    dependencies = [('workflows', '0135_wake_pm_source_review_work')]
    operations = [migrations.RunPython(stop, migrations.RunPython.noop)]
