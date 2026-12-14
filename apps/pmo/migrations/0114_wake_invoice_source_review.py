import json

from django.conf import settings
from django.db import migrations
from django.utils import timezone

WAITING = 'The source findings need a decision from the information reviewer.'
KEEPS = {'P41'}


def wake(apps, schema_editor):
    """13 Dec 2026: invoice preparation (P34) no longer waits for an in-work source review (design engineer).

    specialist_packets.no_source_review now skips P34 too; this wakes waiting or blocked work whose finding is the reviewer
    wait and whose open packets are all on PMO processes, as workflows 0135 did for the other PM lines. The worker continues
    at its next run. Packets and history stay; the Finance Lead still approves the invoice.
    """
    Work = apps.get_model('workflows', 'FactoryWork')
    Progress = apps.get_model('workflows', 'FactoryProgress')
    Packet = apps.get_model('agents', 'SpecialistPacket')
    rows = json.loads((settings.BASE_DIR / 'contracts/process-map.json').read_text(encoding='utf-8'))['rows']
    pmo = {row['id'] for row in rows if row['department'] == 'PMO'} - KEEPS
    now = timezone.now()
    for work in Work.objects.filter(status__in=['waiting', 'blocked'], finding__contains=WAITING, cancel_requested=False):
        open_packets = set(Packet.objects.filter(work_id=work.pk, consumed_at=None, superseded_by=None).values_list('process', flat=True))
        if not open_packets or not open_packets <= pmo:
            continue
        Work.objects.filter(pk=work.pk).update(status='ready', finding='', lease_until=None, status_changed_at=now, revision=work.revision + 1)
        Progress.objects.filter(work=work, status__in=['held', 'waiting']).update(status='waiting', available_at=now, observation='', updated_at=now)


class Migration(migrations.Migration):
    # The workflows state is the one the wake reads (as in workflows 0135). It sits in PMO, whose line P34 is: a workflows number
    # would clash with open PR #360, and an app ordered before identity would move workflows 0103 ahead of its staff table.
    dependencies = [('pmo', '0113_planned_milestone'), ('agents', '0025_specialist_reading_provenance'),
                    ('workflows', '0136_stop_finance_milestone_handoffs')]
    operations = [migrations.RunPython(wake, migrations.RunPython.noop)]
