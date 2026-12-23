"""Run a competing claim at the boundary between native and factory commits."""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from apps.documents.models import PublicationJob
from apps.workflows import factory
from apps.workflows.models import FactoryWork


def assert_competing_claim_preserved(test, actor, work, job):
    # Exercise each station's actual adapter and native service. Roll back this
    # branch so the fixture also completes the normal recovery path.
    advanced = False

    def before_lock(execute, sql, params, many, context):
        nonlocal advanced
        if (not advanced and 'FROM "workflows_factorywork"' in sql and 'FOR UPDATE' in sql and
                PublicationJob.objects.filter(pk=job.pk, status='confirmed').exists()):
            advanced = True
            FactoryWork.objects.filter(pk=work.pk).update(
                fence=F('fence') + 1, lease_until=timezone.now() + timedelta(minutes=1))
        return execute(sql, params, many, context)

    with transaction.atomic():
        with connection.execute_wrapper(before_lock), test.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            factory.reconcile(actor, work.pk, work.revision)
        test.assertTrue(advanced)
        test.assertTrue(PublicationJob.objects.filter(pk=job.pk, status='confirmed').exists())
        transaction.set_rollback(True)
