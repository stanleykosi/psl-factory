"""PSL's invoice numbers and how each issued invoice reached the client (design engineer, 14 Dec 2026, on PSL's behalf).

An issued invoice carries one client-facing number, PSL-INV-<year>-<running number>, from one series across all clients of
the organisation. A draft has none. A correction is a new invoice with a new number that names the one it replaces.
Each send is recorded: by email from PSL Factory, or by hand after downloading the PDF. Sending the same invoice again
is a copy of it, never a new invoice.
"""
from django.conf import settings
from django.db import models

from apps.core.models import AppendOnly


class InvoiceNumber(AppendOnly):
    tenant = models.CharField(max_length=100)
    synthetic = models.BooleanField()
    year = models.PositiveIntegerField()
    sequence = models.PositiveIntegerField()
    number = models.CharField(max_length=40)
    issue = models.OneToOneField('finance.InvoiceIssue', on_delete=models.PROTECT, related_name='number')
    replaces = models.OneToOneField('self', null=True, on_delete=models.PROTECT, related_name='replaced_by')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['tenant', 'synthetic', 'number'], name='invoice_number_once'),
            models.UniqueConstraint(fields=['tenant', 'synthetic', 'year', 'sequence'], name='invoice_number_sequence_once'),
        ]

    def __str__(self):
        return self.number


class InvoiceSend(models.Model):
    """One send of an issued invoice. A PSL Factory email moves from pending to sent, failed or unknown (an uncertain
    send is reconciled by Finance before another is tried); a send recorded by hand is sent when it is recorded."""
    KINDS = [('email', 'Sent by email from PSL Factory'), ('recorded', 'Sent by hand and recorded')]
    HOW = [('email', 'Email'), ('portal', 'Client portal'), ('by_hand', 'By hand'), ('whatsapp', 'WhatsApp'),
           ('courier', 'Courier'), ('other', 'Other')]
    STATUSES = [('pending', 'Sending'), ('sent', 'Sent'), ('failed', 'Not sent'), ('unknown', 'Not known yet')]
    case = models.ForeignKey('core.Case', on_delete=models.PROTECT, related_name='+')
    issue = models.ForeignKey('finance.InvoiceIssue', on_delete=models.PROTECT, related_name='sends')
    kind = models.CharField(max_length=10, choices=KINDS)
    how = models.CharField(max_length=10, choices=HOW)
    sent_to = models.CharField(max_length=160)
    address = models.CharField(max_length=300, blank=True)
    sent_on = models.DateField()
    copy = models.BooleanField()
    pdf_sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=10, choices=STATUSES)
    receipt = models.CharField(max_length=200, blank=True)
    error = models.CharField(max_length=300, blank=True)
    operation_key = models.UUIDField(unique=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(kind='email', how='email') | models.Q(kind='recorded', status='sent'),
                                              name='invoice_send_kind_status')]
