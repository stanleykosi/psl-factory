from django import forms


class DecisionForm(forms.Form):
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    verdict = forms.ChoiceField(choices=[('confirm', 'Confirm this proposed version'),
                                       ('return', 'Return for changes')])
    note = forms.CharField(max_length=2000, label='Reason', widget=forms.Textarea(attrs={'rows': 3}))
    evidence = forms.ModelChoiceField(queryset=None, label='Decision proof')

    def __init__(self, case, *args, own=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['evidence'].queryset = case.evidence.filter(kind='p14_review').order_by('-pk')
        if own:
            self.fields['verdict'].choices = [('withdraw', 'Withdraw this proposed version')]
