from django.conf import settings
from django.db import models
from apps.core.models import AppendOnly


class LedgerStationRecord(AppendOnly):
    """What a person recorded at one of the ledger line's later stations (FL2 Trial balance, Business units, Review unit totals).

    Append-only: a later record at the same station is the current one and the earlier ones stay as history."""
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT)
    work = models.ForeignKey('workflows.FactoryWork', on_delete=models.PROTECT, related_name='ledger_station_records')
    station = models.CharField(max_length=20)
    payload = models.JSONField()
    evidence = models.ForeignKey('core.Evidence', null=True, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['work', 'station', '-id'], name='ledger_station_latest')]
