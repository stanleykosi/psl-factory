"""Closed dispatch to native factory publication contracts, never an unbound fallback."""
from django.core.exceptions import ValidationError
from .models import FactoryWork


# Closed registry. Lazy imports keep native station dependencies acyclic.
PUBLICATION_MODULES = {
    'pmo-minutes/v1': '.factory_minutes',
    'pmo-escalation/v1': '.factory_escalation',
    'pmo-leadership-report/v1': '.factory_leadership',
    'pmo-weekly-report/v1': '.factory_reporting',
    'finance-forecast/v1': '.factory_forecast',
    'pmo-emergency/v1': '.factory_emergency',
    'pmo-change/v1': '.factory_change',
    'rfp-response/v1': '.factory_rfp',
    'commercial/v1': '.factory_commercial',
    'finance-accounts/v1': '.factory_accounting',
    'delivery-handover/v1': '.factory_handover',
    'delivery-go-live/v1': '.factory_go_live',
}


def publication_scope(actor, case, version, work_id):
    from importlib import import_module
    name = FactoryWork.objects.filter(pk=work_id, case=case).values_list('definition', flat=True).first()
    module = PUBLICATION_MODULES.get(name)
    if not module:
        raise ValidationError('No registered factory publication contract for this work')
    return import_module(module, __package__).publication_scope(actor, case, version, work_id)
