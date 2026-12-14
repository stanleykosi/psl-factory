from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from .models import WorkAccessRequest


MAX_REFERENCE = (1 << 63) - 1


def access_requested(actor, work_id):
    if not get_user_model().objects.filter(pk=actor.pk, is_active=True).exists():
        raise PermissionDenied
    return WorkAccessRequest.objects.filter(requester=actor, work_reference=work_id).exists()


@transaction.atomic
def record_access_request(actor, work_id):
    if not get_user_model().objects.select_for_update().filter(pk=actor.pk, is_active=True).first():
        raise PermissionDenied
    requests = WorkAccessRequest.objects.filter(requester=actor)
    if requests.filter(work_reference=work_id).exists():
        return True
    # Bound writes from guessed links without querying their targets.
    if requests.filter(created_at__gte=timezone.now() - timedelta(hours=1)).count() >= 10:
        return False
    requests.create(requester=actor, work_reference=work_id)
    return True
