"""Explicit human confirmation of a source billing identity before Finance Lead approval."""
import json

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.services import add_evidence, lock_case
from apps.finance import invoices, obligations
from apps.identity.factory_access import finance_lead_membership as invoice_lead
from apps.finance.models import InvoiceIssue, InvoiceJob

from . import factory, factory_routing
from .models import FactoryWork, HumanTask, TaskEvent


def identity_state(invoice):
    if obligations.latest(invoice):
        try:
            obligations.current(invoice)
        except (ValidationError, PermissionDenied):
            return 'held'
        return 'ready'
    if InvoiceIssue.objects.filter(invoice=invoice).exists():
        return 'held'
    try:
        obligations.contract(invoice.case)
    except (ValidationError, PermissionDenied):
        return 'setup_required'
    return 'needs_reference'


@transaction.atomic
def confirm_reference(actor, work_id, task_id, expected, reference):
    work = FactoryWork.objects.select_for_update(of=('self',)).select_related('case', 'invoice').get(
        pk=work_id, definition='pmo-finance/v1')
    task = HumanTask.objects.select_for_update().get(pk=task_id, case=work.case, kind='factory_review')
    case = lock_case(actor, work.case_id, 'finance.invoice.draft')
    if not invoice_lead(actor, case) or task.claimed_by_id != actor.pk:
        raise PermissionDenied('Only the Finance Lead holding this decision can confirm its billing reference.')
    if (task.status != 'open' or task.revision != expected or task.context.get('work') != work.pk
            or work.cancel_requested or work.status not in ('ready', 'waiting')
            or work.lease_until and work.lease_until > timezone.now()):
        raise ValidationError('STALE_VERSION: Open the current invoice decision.')
    factory.assert_review_task_current(work, task)
    routing = factory_routing.require_ready(work, actor)
    invoice = work.invoice
    invoices.current(invoice)
    if identity_state(invoice) != 'needs_reference' or InvoiceJob.objects.filter(invoice=invoice).exists():
        raise ValidationError('Review the current billing reference and billing rules before continuing.')
    _, _, policy = obligations.contract(case)
    body = obligations.declaration(invoice, policy['namespace'], reference)
    evidence = add_evidence(actor, case.pk, 'invoice_identity', json.dumps(body, sort_keys=True),
                            f'role-work:finance:invoice:{invoice.pk}:identity', case.revision)
    case.refresh_from_db(fields=['revision'])
    obligations.bind(actor, case.pk, invoice.pk, reference, evidence.pk, case.revision)
    # The new identity changes the decision packet. Keep the original claim as history.
    packet = invoices.review_packet(invoice)
    fresh = factory.task(work, 'factory_review', {'work': work.pk, 'packet': packet, 'routing_at_creation': routing})
    TaskEvent.objects.create(task=task, actor=actor, action='factory.packet_superseded',
        data={'invoice': invoice.pk, 'replacement_packet_hash': invoices.digest(packet), 'replacement_task': fresh.pk})
    task.status = 'returned'
    task.revision += 1
    task.save(update_fields=['status', 'revision'])
    work.revision += 1
    work.save(update_fields=['revision'])
    return factory.claim_task(actor, fresh.pk, fresh.revision)
