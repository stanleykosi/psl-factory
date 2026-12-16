from django import forms

from apps.core.models import Evidence


class SignaturePacketForm(forms.Form):
    prd = forms.ModelChoiceField(queryset=Evidence.objects.none(), label='Exact current PRD document version')
    predecessor = forms.IntegerField(required=False, widget=forms.HiddenInput)
    operation_key = forms.CharField(max_length=100, label='Unique capture reference')
    note = forms.CharField(max_length=4000, widget=forms.Textarea(attrs={'rows': 2}))

    def __init__(self, *args, case, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import CommercialRevision, CommercialCase
        self.fields['commercial_revision'] = forms.ModelChoiceField(queryset=CommercialRevision.objects.filter(dossier__case=case), required=False, label='Exact commercial revision, including the adopted version for reaffirmation')
        self.fields['commercial_revision'].initial = CommercialCase.objects.filter(case=case).values_list('current_id', flat=True).first()
        self.fields['prd'].queryset = case.evidence.filter(kind='prd')
        for kind in ['sow', 'prd']:
            title = kind.upper()
            self.fields[kind + '_signature'] = forms.ModelChoiceField(queryset=case.evidence.filter(kind='signature'), required=False, label=title + ' signature evidence')
            self.fields[kind + '_party'] = forms.CharField(max_length=200, required=False, label=title + ' actual owner-eligible signer reference')
            self.fields[kind + '_method'] = forms.CharField(max_length=200, required=False, label=title + ' evidence method')
            self.fields[kind + '_locator'] = forms.CharField(max_length=500, required=False, label=title + ' signature location within evidence')
            self.fields[kind + '_verified'] = forms.BooleanField(required=False, label='I checked this exact ' + title + ' signature reference as a human; no provider verification is claimed')

    def clean(self):
        data = super().clean()
        signatures = {}
        for kind in ['sow', 'prd']:
            evidence = data.get(kind + '_signature')
            details = [data.get(kind + '_' + field) for field in ['party', 'method', 'locator']]
            if evidence:
                if data.get(kind + '_verified') and not all(details):
                    raise forms.ValidationError('Identify the actual party, method and signature location for each selected document signature')
                signatures[kind] = {'evidence_id': evidence.pk, 'party_ref': details[0] or None, 'method': details[1] or None,
                                    'locator': details[2] or None, 'human_verified': data.get(kind + '_verified', False)}
            elif any(details) or data.get(kind + '_verified'):
                raise forms.ValidationError('Select evidence for the entered signature details')
        data['signatures'] = signatures
        return data
