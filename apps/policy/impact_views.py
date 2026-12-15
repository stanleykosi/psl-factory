from django.core.exceptions import PermissionDenied
from apps.core.models import Case
from adapters import policy_impact as adapter
from .scopes import authorized


def choices(actor,case):
    result=[]
    for key in adapter.REGISTRY:
        try:adapter.authorize(actor,case,key)
        except PermissionDenied:continue
        result.append((key,key))
    return result
