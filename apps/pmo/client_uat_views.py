"""Human-recorded client testing responses, with separate private proof access."""
from django.core.exceptions import PermissionDenied, ValidationError
from . import client_uat as domain


def _contact_visible(actor,case,pk):
    try:domain.contact(actor,case,pk)
    except (PermissionDenied,ValidationError):return False
    return True


TRI=[('','Not decided'),('yes','Yes'),('no','No')]
