"""Client copies of an issued invoice. A register receipt is not evidence of a client email."""
from datetime import date

from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.core import workbench
from apps.core.services import event
from apps.finance import invoice_sends
from apps.finance.fixed_charge import preparation_access
from apps.finance.models import InvoiceIssue, InvoiceSend
from apps.identity.services import can, require

from .http import BOOLEAN, ID, TEXT, array, choice, endpoint, nullable, obj


HOW = choice(*(k for k,_ in InvoiceSend.HOW))
STATE = choice(*(k for k,_ in InvoiceSend.STATUSES))
DAY = {'type':'string','format':'date'}
PIN = {**TEXT,'pattern':'^[a-f0-9]{64}$'}
DETAIL = obj(dict(revision=PIN,copy=BOOLEAN,configured=BOOLEAN,recipient=nullable({'type':'string'}),
                  address=nullable(TEXT),latest=nullable(obj(dict(id=ID,status=STATE,how=HOW,
                  recipient={'type':'string'},address={'type':'string'},date=DAY,copy=BOOLEAN)))))
AMOUNTS = obj(dict(basis=choice('not_applied','itemised','unitemised'),
                   net=nullable(TEXT),tax=nullable(TEXT)))
CHECK = obj(dict(steps=array(obj(dict(role=choice('A03','A05','A07'),assessment=TEXT,focus=array(TEXT)))),
                 findings=array(obj(dict(issue=TEXT,evidence=TEXT))),reviewed=BOOLEAN))
REVIEW = obj(dict(customer=TEXT,service=TEXT,contract=TEXT,stage=nullable(TEXT),
                  due_date=nullable(DAY),amounts=AMOUNTS,check=CHECK,
                  charges=array(obj(dict(period=TEXT,unit=TEXT,rate=TEXT,count=ID,quantity=TEXT,total=TEXT)))),
             optional=('check',))
PRINT = obj(dict(number=nullable(TEXT),replaces=nullable(TEXT),periods=array(TEXT),amounts=AMOUNTS,
                 pdf=BOOLEAN,delivery=nullable(DETAIL),hold=nullable(TEXT)),optional=('periods',))
COMMAND = {'oneOf':[
    obj(dict(action=choice('email'),revision=PIN)),
    obj(dict(action=choice('record'),revision=PIN,how=HOW,recipient={**TEXT,'maxLength':160},
             address={'type':'string','maxLength':300},date=DAY)),
    obj(dict(action=choice('reconcile'),send_id=ID,sent=BOOLEAN,note={**TEXT,'maxLength':300})),
]}


def printable(actor,invoice,issue):
    number = getattr(issue,'number',None)
    info = dict(number=number.number if number else None,
                replaces=number.replaces.number if number and number.replaces_id else None,
                periods=invoice_sends.billed_periods(invoice),amounts=invoice_sends.amounts(invoice),
                pdf=False,delivery=None,hold=None)
    if not issue:
        return info
    if not number:
        info['hold'] = 'Issued before automatic numbering. Use the original invoice reference.'
        return info
    try:
        checked = invoice_sends._issue(invoice.case,issue.pk)
    except ValidationError as exc:
        info['hold'] = exc.messages[0]
        # A later correction blocks a new PDF or send. Never hide an earlier
        # delivery that still needs reconciling from authorised Finance staff.
        if (can(actor,invoice.case,'case.read') and can(actor,invoice.case,invoice_sends.ACTION)
                and issue.sends.filter(kind='email',status__in=['unknown','pending']).exists()):
            info['delivery'] = invoice_sends.delivery_state(issue)
        return info
    info['pdf'] = can(actor,invoice.case,'case.read')
    if info['pdf'] and can(actor,invoice.case,invoice_sends.ACTION):
        info['delivery'] = invoice_sends.delivery_state(checked)
    return info


def issued(actor,case_id,invoice_id):
    case = get_object_or_404(workbench.granted(actor,['finance.read']),pk=case_id,kind='project')
    require(actor,case,'case.read')
    issue = get_object_or_404(InvoiceIssue.objects.select_related('invoice__preparation'),
                              invoice__case=case,invoice_id=invoice_id)
    preparation_access(actor,issue.invoice.preparation)
    return case,issue


@endpoint(response={'type':'string','format':'binary'},media_type='application/pdf',
          summary='Download the issued invoice or a marked copy after a confirmed client send')
def download(request,case_id,invoice_id):
    case,issue = issued(request.user,case_id,invoice_id)
    name,raw = invoice_sends.pdf(request.user,case.pk,issue.pk)
    event(request.user,case,'invoice.pdf_downloaded',issue=issue.pk,copy=name.endswith('-copy.pdf'))
    response = HttpResponse(raw,content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{name}"'
    return response


@endpoint(method='POST',request=COMMAND,response=obj(dict(id=ID,status=STATE,copy=BOOLEAN)),
          summary='Email a confirmed invoice contact, record a manual send, or reconcile an uncertain email')
def dispatch(request,case_id,invoice_id,*,body):
    actor = request.user
    case,issue = issued(actor,case_id,invoice_id)
    require(actor,case,invoice_sends.ACTION)
    if body['action']=='email':
        row = invoice_sends.send_email(actor,case.pk,issue.pk,expected=body['revision'])
    elif body['action']=='record':
        sent_on = date.fromisoformat(body['date'])
        if sent_on < timezone.localdate(issue.created_at):
            raise ValidationError('The client send cannot predate issue.')
        row = invoice_sends.record_sent(actor,case.pk,issue.pk,body['how'],body['recipient'],
                                      sent_on,body['address'],expected=body['revision'])
    else:
        row = invoice_sends.settle(actor,case.pk,body['send_id'],body['sent'],body['note'],issue_id=issue.pk)
    return dict(id=row.pk,status=row.status,copy=row.copy)
