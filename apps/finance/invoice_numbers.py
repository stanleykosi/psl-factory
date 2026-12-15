"""PSL's invoice numbers (design engineer, 14 Dec 2026, on PSL's behalf; PSL delegated the format to us).

PSL-INV-<year>-<4-digit running number>, e.g. PSL-INV-2026-0001: one series for the whole organisation across all clients,
never reused, the year taken from the issue date (Africa/Lagos), assigned once when the invoice is first issued. A draft has
no number. The running number starts again at 0001 each year (our reading of "year from the issue date"; the year keeps
every number distinct). A correction is a new invoice with a new number that names the number it replaces.

Two issues can never get the same number: each assignment takes a transaction lock on the organisation's series before
reading the last number, and the database refuses a repeated number or running number.
"""
from django.db import connection
from django.db.models import OuterRef, Subquery
from django.utils import timezone

from .models import InvoiceNumber, InvoiceSend

PREFIX = 'PSL-INV'
SERIES_LOCK = 74124


def text(year, sequence):
    return f'{PREFIX}-{year}-{sequence:04d}'


def of_issue(issue):
    return InvoiceNumber.objects.filter(issue=issue).first()


def of_invoice(invoice):
    """The client-facing number of an issued invoice, or None for a draft."""
    return InvoiceNumber.objects.filter(issue__invoice=invoice).values_list('number', flat=True).first()


def reference(invoice):
    """Show the registered number when issued. The work reference stays an alias."""
    printed = getattr(getattr(invoice, 'invoiceissue', None), 'number', None)
    return printed.number if printed else invoice.reference


def confirmed_dates():
    # Delivery to the internal register is a different receipt. A pending,
    # failed or indeterminate client send cannot establish a sent date.
    return InvoiceSend.objects.filter(status='sent', copy=False).order_by('sent_on', 'pk').values('sent_on')


def with_register(invoices):
    """Load the display identity and first confirmed client send in one bounded read."""
    dates = confirmed_dates().filter(issue_id=OuterRef('invoiceissue__pk'), case_id=OuterRef('case_id'))
    return invoices.select_related('invoiceissue__number').annotate(client_sent_on=Subquery(dates[:1]))


def sent_on(invoice):
    if hasattr(invoice, 'client_sent_on'):
        return invoice.client_sent_on
    return confirmed_dates().filter(issue__invoice=invoice, case_id=invoice.case_id).values_list('sent_on', flat=True).first()


def replaced(invoice):
    """The issued invoice number this invoice's preparation names as replaced, or None."""
    issue_id = (invoice.preparation.snapshot or {}).get('replaces')
    return InvoiceNumber.objects.filter(issue_id=issue_id).first() if issue_id else None


def assign(issue):
    """The issue's number, assigned now when it has none. The caller owns the transaction that creates the issue."""
    existing = of_issue(issue)
    if existing:
        return existing
    case = issue.invoice.case
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(%s, hashtext(%s))', [SERIES_LOCK, f'{case.tenant}:{case.synthetic}'])
    year = timezone.localdate(issue.created_at).year
    last = InvoiceNumber.objects.filter(tenant=case.tenant, synthetic=case.synthetic, year=year).order_by(
        '-sequence').values_list('sequence', flat=True).first() or 0
    if last >= 9999:
        raise ValueError('The year has used all 9,999 invoice numbers; PSL to confirm a longer running number.')
    return InvoiceNumber.objects.create(tenant=case.tenant, synthetic=case.synthetic, year=year, sequence=last + 1,
                                        number=text(year, last + 1), issue=issue, replaces=replaced(issue.invoice))
