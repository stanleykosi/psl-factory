from django.db import migrations
from django.utils import timezone


def wake(apps, schema_editor):
    """11 Dec 2026 (finding 51): a bid's department review that waited for a project manager no bid could have yet.

    Its background job was held, and a held job is only revived by a wake. The routing now reaches the PMO Lead, so revive
    exactly those jobs once; the worker carries on at its next run (the same update `factory_progress.wake_waiting` makes).
    """
    Progress = apps.get_model('workflows', 'FactoryProgress')
    now = timezone.now()
    Progress.objects.filter(status='held', work__status='waiting', work__cancel_requested=False,
                            work__definition='process-handoff/v1', work__native_station__process='P45',
                            work__finding__startswith='owner_needed: Waiting for a project manager').update(
        status='waiting', available_at=now, observation='', updated_at=now)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0130_weekly_report_week_scoped_heads')]
    operations = [migrations.RunPython(wake, migrations.RunPython.noop)]
