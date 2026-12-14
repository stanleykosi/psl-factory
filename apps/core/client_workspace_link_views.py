from django import forms

from apps.finance.client_billing import current_coverages


class ProposalForm(forms.Form):
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    action = forms.ChoiceField(label='Change', choices=[('link', 'Link to a client'), ('unlink', 'Remove the link')])
    coverage = forms.ModelChoiceField(queryset=None, required=False, label='Current billing coverage')
    issuer = forms.CharField(required=False, max_length=100, label='Customer register code')
    reference = forms.CharField(required=False, max_length=100, label='Client reference in that register')
    name = forms.CharField(required=False, max_length=160, label='Client name in that register')
    source = forms.CharField(max_length=500, label='Original record or decision reference')

    def __init__(self, case, data=None):
        super().__init__(data, initial={'revision': case.revision})
        rows = current_coverages(case).order_by('customer', 'reference', 'pk')
        self.fields['coverage'].queryset = rows.filter(pk__in=rows.values('pk')[:100])
        self.fields['coverage'].label_from_instance = lambda row: f'{row.customer} · {row.reference}'
