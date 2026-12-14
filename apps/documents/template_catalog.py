"""Template version list with the same protected reads as owner review."""
from io import BytesIO

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from adapters.case_uploads import read
from apps.core.read_budget import ReadBudget, ReadLimit
from apps.identity.factory_access import readable_cases

from .models import Template, TemplateFile
from .contracts import FIELDS, PMO_DOCUMENT_TYPES, validate_template
from .template_access import visible_templates
from . import template_uploads


class FileForm(forms.Form):
    proof = forms.ModelChoiceField(queryset=None, label='Owner evidence for this version')
    file = forms.FileField(label='Word, Excel or PDF file')
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    request_key = forms.UUIDField(widget=forms.HiddenInput)


class UploadForm(FileForm):
    previous = forms.ModelChoiceField(queryset=Template.objects.none(), label='Template to revise')
    field_order = ['previous', 'proof', 'file']


SECTIONS = [(field, field.replace('_', ' ').capitalize()) for field in FIELDS]
AUDIENCES = ('internal', 'client', 'management')


class NewTemplateForm(FileForm):
    name = forms.CharField(max_length=160, label='Template name')
    document_type = forms.ChoiceField(choices=[(kind, kind.replace('_', ' ').capitalize()) for kind in sorted(PMO_DOCUMENT_TYPES)],
                                      label='Document type')
    required = forms.MultipleChoiceField(choices=SECTIONS, label='Required sections')
    internal = forms.MultipleChoiceField(choices=SECTIONS, required=False, label='Internal sections')
    client = forms.MultipleChoiceField(choices=SECTIONS, required=False, label='Client sections')
    management = forms.MultipleChoiceField(choices=SECTIONS, required=False, label='Management sections')
    field_order = ['name', 'document_type', 'required', *AUDIENCES, 'proof', 'file']

    def clean(self):
        values = super().clean()
        if self.errors:
            return values
        values['definition'] = {'document_type': values.pop('document_type'), 'required_fields': values.pop('required'),
                                'audience_fields': {audience: values[audience] for audience in AUDIENCES if values[audience]}}
        for audience in AUDIENCES:
            values.pop(audience)
        validate_template(values['definition'])
        return values


def recent_proofs(case):
    proofs = template_uploads.proofs(case)
    return proofs.filter(pk__in=proofs.order_by('-pk').values('pk')[:25]).order_by('-pk')


@login_required
@require_safe
@never_cache
def download(request, case_id, template_id):
    case = get_object_or_404(readable_cases(request.user), kind='project', pk=case_id)
    try:
        candidates = visible_templates(request.user, case, candidate_ids=[template_id], budget=ReadBudget())
        attachment = get_object_or_404(TemplateFile.objects.select_related('upload', 'template'), case=case, template__in=candidates)
        if attachment.upload.case_id != case.pk or attachment.upload.actor_id != attachment.template.created_by_id:
            raise Http404
        data = read(attachment.upload)
    except (ValidationError, OSError, ReadLimit):
        from apps.core.factory_api.http import error
        return error(503, 'file_unavailable', 'The template file is temporarily unavailable. Please try again.')
    return FileResponse(BytesIO(data), as_attachment=True, filename=attachment.filename, content_type='application/octet-stream')
