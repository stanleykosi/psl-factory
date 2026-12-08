"""8 Dec 2026: a Costing work blocked only because the project has no SOW sending set up carries on.

Sending the SOW is optional configuration now: where it is not set up, the work waits for the project's PM to record the send
instead of stopping. A work already stopped on exactly the missing recipient grants or storage rule is made ready again and its
background request is queued, so it reaches that wait the next time it runs. Nothing else is touched; the history stays.
"""
from django.db import migrations
from django.db.models import Q
from django.utils import timezone

MISSING = ('D11.recipient_grant_refs: MISSING', 'D11.template_storage_retention_rules: MISSING')


def resume(apps, schema_editor):
    Work = apps.get_model('workflows', 'FactoryWork')
    Progress = apps.get_model('workflows', 'FactoryProgress')
    Audit = apps.get_model('core', 'Audit')
    now = timezone.now()
    blocked = Q()
    for text in MISSING:
        blocked |= Q(finding__contains=text)
    for work in Work.objects.filter(blocked, definition='commercial/v1', status='blocked', cancel_requested=False,
                                    lease_until__isnull=True):
        Work.objects.filter(pk=work.pk, revision=work.revision).update(status='ready', finding='', observation_hash='', revision=work.revision + 1)
        Progress.objects.filter(work_id=work.pk, status='held').update(status='queued', token=None, observation='', available_at=now)
        Audit.objects.create(case_id=work.case_id, actor_id=work.actor_id, action='factory.resumed_sow_sending_optional',
                             data={'work': work.pk, 'finding': work.finding[:200]})


class Migration(migrations.Migration):
    dependencies = [('workflows', '0118_phase2_workflow_indexes'), ('core', '0009_phase2_audit_indexes')]
    operations = [migrations.RunPython(resume, migrations.RunPython.noop)]
