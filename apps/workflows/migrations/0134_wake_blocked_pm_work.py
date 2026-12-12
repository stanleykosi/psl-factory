from django.db import migrations
from django.db.models import Q
from django.utils import timezone

# 0133 stopped the PM-line reviews but matched a blocked work's finding exactly. A work blocked by a refused command stores its
# findings joined (factory.py), as on production: "['The specialist findings have not reached this department yet.']".
WAITING = ['The specialist findings have not reached this department yet.', 'The department source is queued for specialist review.',
           'The original specialist handoff was stopped.', 'Reconcile the original department source before consuming its findings.',
           'The source findings need a decision from the information reviewer.']
STOPPED = 'Not needed: hidden reviews removed from PM lines (11 Dec 2026).'


def wake(apps, schema_editor):
    """12 Dec 2026: revive work still blocked on a PM-line review that 0133 stopped (production: the Ogun SOW, work 7).

    Only in cases where 0133 stopped a review, only blocked non-review work, and only when its finding names a handoff wait.
    The worker carries on at its next run, as factory_progress.wake_waiting does. Work and history stay.
    """
    Work = apps.get_model('workflows', 'FactoryWork')
    Progress = apps.get_model('workflows', 'FactoryProgress')
    now = timezone.now()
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
