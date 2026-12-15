"""Record, verify and apply a bank payment from the exact issued invoice."""
from decimal import Decimal
from io import BytesIO

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from adapters import case_uploads
from adapters.billing_usage import KEY
from apps.core.views import accessible_case
from apps.identity.services import active_case_grants, require
from . import bank_receipt_capture as domain, cash_reported_amount
from .models import CashVerification


class RevisionForm(forms.Form):
    revision=forms.IntegerField(min_value=1,widget=forms.HiddenInput)


class ReportForm(RevisionForm):
    customer=forms.RegexField(KEY,max_length=100,label='Received from')
    amount=forms.DecimalField(min_value=Decimal('0.00000001'),max_digits=32,
                              decimal_places=8,label='Amount received')
    currency=forms.RegexField(r'^[A-Z]{3}$',label='Currency')
    amount_basis=forms.ChoiceField(choices=[('', 'Choose basis'),('gross_including_tax','Gross including tax'),
        ('net_excluding_tax','Net excluding tax'),('unknown','Unknown')],label='Amount basis')
    received_at=forms.DateTimeField(label='Date and time in the bank',
        widget=forms.DateTimeInput(attrs={'type':'datetime-local'},format='%Y-%m-%dT%H:%M'))
    source=forms.RegexField(KEY,max_length=100,label='Bank source reference')
    transaction_ref=forms.RegexField(KEY,max_length=100,label='Bank transaction reference')
    locator=forms.RegexField(KEY,max_length=100,label='Statement reference')
    file=forms.FileField(label='Private bank statement (PDF)',widget=forms.ClearableFileInput(attrs={'accept':'.pdf,application/pdf'}))

    def facts(self):
        values=self.cleaned_data
        return {'customer':values['customer'],'source':values['source'],'transaction_ref':values['transaction_ref'],
                'amount':format(values['amount'],'f'),
                'currency':values['currency'],'amount_basis':values['amount_basis'],'received_at':values['received_at'].isoformat()}


class VerifyForm(RevisionForm):
    reported_amount_id=forms.IntegerField(required=False,min_value=1,widget=forms.HiddenInput)
    role=forms.ChoiceField(label='Your verification role')
    confirmed=forms.BooleanField(label='I checked the exact reported facts against the bank statement')
    locator=forms.RegexField(KEY,max_length=100,required=False,label='Verification statement reference')
    file=forms.FileField(label='Independent bank statement (PDF)',required=False,
                         widget=forms.ClearableFileInput(attrs={'accept':'.pdf,application/pdf'}))


class SupplyAmountForm(RevisionForm):
    amount=forms.DecimalField(label='Amount confirmed by the bank',min_value=Decimal('0.00000001'),
                              max_digits=32,decimal_places=8)
    locator=forms.RegexField(KEY,max_length=100,label='New statement reference')
    reason=forms.CharField(max_length=2000,label='How did the amount become known?',widget=forms.Textarea(attrs={'rows':2}))
    file=forms.FileField(label='New private bank statement (PDF)',
                         widget=forms.ClearableFileInput(attrs={'accept':'.pdf,application/pdf'}))


class AllocationForm(RevisionForm):
    role=forms.ChoiceField(label='Your allocation role')
    amount=forms.DecimalField(label='Amount to apply',min_value=Decimal('0.00000001'),max_digits=32,decimal_places=8)
    key=forms.CharField(max_length=100,widget=forms.HiddenInput)
    reason=forms.CharField(max_length=2000,label='Reason',widget=forms.Textarea(attrs={'rows':2}))


def case_actions(actor,case):
    from apps.identity.services import can
    return {action for action in (
        'evidence.add','finance.cash.record','finance.cash.verify','finance.cash.assign','finance.cash.allocate',
        'finance.short_payment.read','policy.read',
    ) if can(actor,case,action)}


def permitted_roles(actor,case,policy,action):
    try:return domain.roles_for(actor,case,policy,action)
    except (ValidationError,PermissionDenied):return []


def proof_access(actor,case,receipt,lot=None,*,supplement=None):
    if supplement:
        cash_reported_amount.authorize(supplement.actor,receipt)
    else:
        for action in ('evidence.add','finance.cash.record'):
            require(receipt.actor,case,action)
    if lot:
        for action in ('evidence.add','finance.cash.verify'):
            require(lot.actor,case,action)
    if actor.pk!=receipt.actor_id and (not lot or actor.pk!=lot.actor_id):
        if not permitted_roles(actor,case,domain.VERIFIER_POLICY,'finance.cash.verify'):
            raise PermissionDenied('Current bank proof authority is required.')


@login_required
@require_safe
@never_cache
def download(request,case_id,issue_id,receipt_id,kind):
    from apps.identity.factory_access import readable_cases
    actor=request.user
    case=get_object_or_404(readable_cases(actor),pk=case_id)
    issue=domain.issue_for(actor,case,issue_id)
    receipt=domain.read_receipt(case,issue,receipt_id)
    lot=(CashVerification.objects.filter(receipt=receipt,cashreversal__isnull=True).order_by('-pk').first()
         if kind=='verification' else None)
    supplement=cash_reported_amount.latest(receipt) if kind=='reported-amount' else None
    if (kind not in ('report','verification','reported-amount') or kind=='verification' and not lot
            or kind=='reported-amount' and not supplement):
        raise Http404('Bank proof unavailable.')
    proof_access(actor,case,receipt,lot,supplement=supplement)
    proof=domain.exact_proof(receipt,lot,supplement=supplement)
    if not proof:raise Http404('Bank proof unavailable.')
    try:contents=case_uploads.read(proof)
    except (ValidationError,OSError) as exc:raise Http404('Bank proof unavailable.') from exc
    response=FileResponse(BytesIO(contents),as_attachment=True,filename=proof.name,content_type='application/octet-stream')
    response['Cache-Control']='no-store'
    return response
