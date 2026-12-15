from io import BytesIO

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from adapters.reminders import ATTACHMENT_LIMIT, invoice_pdf, verify_message
from apps.agents.models import CaseUpload
from apps.core.views import accessible_case
from apps.identity.models import Grant

from . import reminders


class DraftForm(forms.Form):
    subject = forms.CharField(max_length=180)
    body = forms.CharField(max_length=10000, label='Message', widget=forms.Textarea(attrs={'rows': 8}))
    attachment = forms.ModelChoiceField(queryset=CaseUpload.objects.none(), required=False, label='Issued invoice PDF')
    attachment_checked = forms.BooleanField(required=False, label='I checked that this PDF is for this issued invoice')

    def __init__(self, actor, case, *args, **kwargs):
        super().__init__(*args, **kwargs)
        choices = CaseUpload.objects.filter(case=case, actor=actor, name__iendswith='.pdf', size__lte=ATTACHMENT_LIMIT)
        self.fields['attachment'].queryset = choices.filter(pk__in=choices.order_by('-pk').values('pk')[:50]).order_by('-pk')
        self.fields['attachment'].label_from_instance = lambda upload: upload.name

    def clean(self):
        fields = super().clean()
        if fields.get('attachment') is not None and not fields.get('attachment_checked'):
            self.add_error('attachment_checked', 'Check the exact invoice before attaching its PDF.')
        return fields


@login_required
@require_safe
@never_cache
def download(request, case_id, issue_id, draft_id, file_kind):
    from apps.identity.factory_access import readable_cases

    case = get_object_or_404(readable_cases(request.user), pk=case_id)
    try:
        issue = reminders.exact(request.user, case, issue_id)
    except ValidationError as exc:
        raise Http404 from exc
    draft = get_object_or_404(issue.reminder_drafts.select_related('attachment', 'dispatch'), pk=draft_id)
    try:
        if file_kind == 'pdf' and draft.attachment_id:
            if not getattr(draft, 'dispatch', None) and draft.attachment.actor_id != request.user.pk:
                from apps.identity.services import can
                if not (can(request.user, case, 'finance.reminder.send') or can(request.user, case, 'finance.reminder.confirm')):
                    raise PermissionDenied('Only the uploader or a Finance reminder releaser can download an unsent attachment.')
            data = invoice_pdf(draft.attachment)
            filename, content_type = f'invoice-{issue.pk}.pdf', 'application/octet-stream'
        elif file_kind == 'email' and case.synthetic:
            row = get_object_or_404(reminders.PaymentReminderMailboxMessage.objects.select_related(
                'dispatch__draft__contact', 'dispatch__draft__attachment'), dispatch__draft=draft,
                dispatch__mode='synthetic_mailbox', dispatch__receipt__delivered=True)
            data = bytes(row.message)
            verify_message(row.dispatch, data, row.sha256)
            filename, content_type = f'reminder-{draft.pk}.eml', 'application/octet-stream'
        else:
            raise Http404
    except (OSError, ValidationError) as exc:
        raise Http404('The checked file is currently unavailable.') from exc
    response = FileResponse(BytesIO(data), as_attachment=True, filename=filename, content_type=content_type)
    response['Cache-Control'] = 'no-store'
    return response
