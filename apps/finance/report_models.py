from django.conf import settings
from django.db import models

from apps.core.models import AppendOnly


class ReportPreparation(models.Model):
    """One active subscription to source changes per workspace, report and period."""
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    kind = models.CharField(max_length=20)
    period = models.CharField(max_length=7)
    state = models.CharField(max_length=16)
    edition = models.ForeignKey('ReportEdition', null=True, on_delete=models.PROTECT)
    available = models.DateTimeField()
    revision = models.PositiveIntegerField(default=1)
    findings = models.JSONField(default=dict)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['case','period','kind'], name='finance_preparation_scope')]
        indexes = [models.Index(fields=['state','available'], name='finance_preparation_due')]


class ReportInput(AppendOnly):
    """One attested, replaceable set of records. Old versions remain reproducible."""
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    period = models.CharField(max_length=7)
    source = models.CharField(max_length=24)
    version = models.PositiveIntegerField()
    key = models.CharField(max_length=64)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    records = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['case','period','source','version'], name='finance_input_version')]


class ReportEdition(AppendOnly):
    """One immutable calculation. Corrections append a new edition under the case lock."""
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    period = models.CharField(max_length=7)
    kind = models.CharField(max_length=20)
    version = models.PositiveIntegerField()
    name = models.CharField(max_length=160)
    key = models.CharField(max_length=64)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    result = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['case','period','kind','version'], name='finance_report_edition')]


class ReportAction(AppendOnly):
    edition = models.ForeignKey(ReportEdition, on_delete=models.PROTECT, related_name='actions')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=20)
    reason = models.TextField()
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)


class ReportLedgerReading(AppendOnly):
    """A point-in-time projection. A new read never replaces previous evidence."""
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    period = models.CharField(max_length=7)
    lane = models.CharField(max_length=16)
    grant = models.CharField(max_length=64)
    fingerprint = models.CharField(max_length=64)
    payload = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['case','period','lane','-id'], name='finance_period_reading')]


class ReportLedgerSource(AppendOnly):
    """Finance's acceptance of exactly one schedule from one reading."""
    batch = models.OneToOneField(ReportInput, on_delete=models.PROTECT, related_name='ledger_source')
    reading = models.ForeignKey(ReportLedgerReading, on_delete=models.PROTECT)
    selection = models.JSONField()
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)


class ReportLedgerLayout(AppendOnly):
    """Suggestions from the supplied workbook. No amounts, formulas, names or authority."""
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    company = models.CharField(max_length=64)
    sha256 = models.CharField(max_length=64)
    rows = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['case','company','-id'], name='finance_ledger_layout')]


class RevenueEntry(AppendOnly):
    """Events are distinct from issued invoices and verified payment allocations."""
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    day = models.DateField()
    unit = models.CharField(max_length=30)
    service = models.CharField(max_length=60)
    reference = models.CharField(max_length=100)
    customer = models.CharField(max_length=120)
    evidence = models.CharField(max_length=400)
    quantity = models.DecimalField(max_digits=20, decimal_places=4)
    rate = models.DecimalField(max_digits=22, decimal_places=6, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['case','reference'], name='finance_revenue_source')]
        indexes = [models.Index(fields=['case','day'],name='revenue_scope_date')]


class RevenueDecision(AppendOnly):
    entry = models.OneToOneField(RevenueEntry, on_delete=models.PROTECT, related_name='decision')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    accepted = models.BooleanField()
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
