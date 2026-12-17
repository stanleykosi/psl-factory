from django.conf import settings
from django.db import models

from apps.core.models import AppendOnly


class AccountsStationRecord(AppendOnly):
    """What a person recorded at one of the management-accounts stations (FL3), newest version last. The factory's own records (mapping,
    reviews, publication) are not copied here; this holds the person's choices, saves and decisions, and who made them and when. The
    two attached files (the accounts workbook and the income detail) are records too: a replacement is the next version."""
    STATIONS = [('lineup', 'Line up'), ('adjustments', 'Adjustments'), ('notes', 'Notes'), ('balance', 'Balance sheet'),
                ('budget', 'Budget'), ('breakdown', 'Income breakdown'), ('publish', 'Publish'),
                ('workbook', 'Accounts workbook'), ('income_detail', 'Income detail')]
    work = models.ForeignKey('workflows.FactoryWork', on_delete=models.PROTECT, related_name='+')
    station = models.CharField(max_length=20, choices=STATIONS)
    version = models.PositiveIntegerField()
    data = models.JSONField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['work', 'station', 'version'], name='accounts_station_version')]
