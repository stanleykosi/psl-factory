"""HR reviews a correction reference and a successor it is authorized to supply."""

from django.core.exceptions import PermissionDenied, ValidationError

from apps.identity.services import require

from . import hrfinance as hr


def reviewer(actor, case):
    for action in ('hrfinance.read', 'hrfinance.respond'):
        require(actor, case, action)
    try:
        hr.authority(actor, case, 'respond')
    except ValidationError as exc:
        raise PermissionDenied('A configured HR correction reviewer is required') from exc
