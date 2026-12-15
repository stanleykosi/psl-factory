from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.models import Case
from apps.core.presentation import workspace_name
from .factory_progress import set_progress


class StartWithBackground(forms.Form):
    background = forms.BooleanField(required=False, initial=True, disabled=True, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        workspace = self.fields.get('case')
        if isinstance(workspace, forms.ModelChoiceField) and workspace.queryset.model is Case:
            workspace.label = workspace.label or 'Workspace'
            workspace.label_from_instance = workspace_name


def enroll(request, work, background):
    if background:
        try:
            set_progress(request.user, work.pk, work.revision, True, initial=True)
        except (ValidationError, PermissionDenied):
            messages.info(request, 'Work was recorded. Check its current owner or recovery step before continuing in background.')
