import json

from django.conf import settings
from django.db import migrations
from django.db.models import Q
from django.utils import timezone

STOPPED = 'Not needed: hidden reviews removed from Finance steps (13 Dec 2026).'
# What a command that consumes a handoff or a source review says while it waits. A refused command stores its findings joined
# ("['…']", factory.py), so match by containment as 0134 does.
WAITING = ['The specialist findings have not reached this department yet.', 'The department source is queued for specialist review.',
           'The original specialist handoff was stopped.', 'Reconcile the original department source before consuming its findings.',
           'The source findings need a decision from the information reviewer.']
SOURCE_REVIEW = 'The source findings need a decision from the information reviewer.'


def stop(apps, schema_editor):
    """13 Dec 2026 (design engineer: "Yes, all Finance"): no hidden review on any Finance step.

    1. Stop the open Finance hand-off reviews, as 0133/0136 did for PMO and F34.
    2. Revive work in those cases that was blocked waiting for one.
    3. Revive work held by an in-work source review whose open packets are all on PMO or Finance processes, as 0135 did.
    Work, packets and history stay; the worker carries on at its next run.
    """
    Work = apps.get_model('workflows', 'FactoryWork')
    Progress = apps.get_model('workflows', 'FactoryProgress')
    Task = apps.get_model('workflows', 'HumanTask')
    Event = apps.get_model('workflows', 'TaskEvent')
    Packet = apps.get_model('agents', 'SpecialistPacket')
    rows = json.loads((settings.BASE_DIR / 'contracts/process-map.json').read_text(encoding='utf-8'))['rows']
    finance = [row['id'] for row in rows if row['department'] == 'Finance']
    exempt = {row['id'] for row in rows if row['department'] in ('PMO', 'Finance')} - {'P41', 'P34'}  # P34: its own wake on the invoicing branch
    now = timezone.now()

    def wake(work):
        Work.objects.filter(pk=work.pk).update(status='ready', finding='', lease_until=None, status_changed_at=now, revision=work.revision + 1)
        Progress.objects.filter(work=work, status__in=['held', 'waiting']).update(status='waiting', available_at=now, observation='', updated_at=now)

    for work in Work.objects.filter(definition='process-handoff/v1', native_station__process__in=finance, cancel_requested=False).exclude(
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
    for work in Work.objects.filter(mentions, case_id__in=cases, status='blocked', cancel_requested=False).exclude(definition='process-handoff/v1'):
        wake(work)

    for work in Work.objects.filter(status__in=['waiting', 'blocked'], finding__contains=SOURCE_REVIEW, cancel_requested=False).exclude(
            definition='process-handoff/v1'):
        open_packets = set(Packet.objects.filter(work_id=work.pk, consumed_at=None, superseded_by=None).values_list('process', flat=True))
        if open_packets and open_packets <= exempt:
            wake(work)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0136_stop_finance_milestone_handoffs'), ('agents', '0025_specialist_reading_provenance')]
    operations = [migrations.RunPython(stop, migrations.RunPython.noop)]
