from django.db import migrations
from django.utils import timezone

FINDING = 'Not needed: bid review removed (11 Dec 2026). The PMO Lead assigns the project manager straight after the RFP is logged.'


def stop(apps, schema_editor):
    """11 Dec 2026: a logged RFP no longer waits for a specialist review before its project manager is assigned.

    Stop the P45 handoffs already made so that none of them blocks an assignment or keeps a reviewer's decision open. The
    work and its history stay; only work still open is touched (finished, cancelled and in-flight-effect work is left as it is).
    """
    Work = apps.get_model('workflows', 'FactoryWork')
    Progress = apps.get_model('workflows', 'FactoryProgress')
    Task = apps.get_model('workflows', 'HumanTask')
    Event = apps.get_model('workflows', 'TaskEvent')
    now = timezone.now()
    open_work = Work.objects.filter(definition='process-handoff/v1', native_station__process='P45', cancel_requested=False).exclude(
        status__in=['verified', 'cancelled', 'followup_needed', 'waiting_effect'])
    for work in open_work:
        for task in Task.objects.filter(case_id=work.case_id, status='open', factory_key__startswith=f'factory:{work.pk}:'):
            Event.objects.create(task=task, actor_id=work.actor_id, action='factory.wait_cancelled', data={'work': work.pk})
            task.status = 'returned'
            task.revision += 1
            task.save(update_fields=['status', 'revision'])
        Progress.objects.filter(work=work).update(status='paused', observation='', updated_at=now)
        Work.objects.filter(pk=work.pk).update(status='cancelled', cancel_requested=True, finding=FINDING, lease_until=None, status_changed_at=now,
                                               revision=work.revision + 1)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0131_wake_rfp_review_waiting_for_pm')]
    operations = [migrations.RunPython(stop, migrations.RunPython.noop)]
