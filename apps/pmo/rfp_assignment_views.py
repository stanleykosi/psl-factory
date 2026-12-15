"""Assign the accountable PM using the currently approved nomination choices."""

from django import forms


class AssignmentForm(forms.Form):
    intake = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    candidate = forms.TypedChoiceField(label='Project manager', coerce=int)
    role = forms.ChoiceField(label='Assignment role')
    reason = forms.CharField(max_length=4000, widget=forms.Textarea(attrs={'rows': 3}))

    def __init__(self, bid, roles, people, data=None):
        super().__init__(data, initial={'intake': bid.current_intake_id, 'revision': bid.case.revision})
        self.fields['candidate'].choices = [('', 'Choose a project manager'),
            *((person.pk, person.get_full_name() or person.username) for person in people)]
        self.fields['role'].choices = [(role, role) for role in roles]
