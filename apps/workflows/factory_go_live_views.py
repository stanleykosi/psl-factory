"""One console for actual go-live sources, native review, delivery and human sign-off."""
from django import forms
from apps.pmo.go_live_attestations import PURPOSE, pin


class SignerForm(forms.Form):
    source_system = forms.CharField(label='Source system', max_length=160)
    source_reference = forms.CharField(label='Source reference', max_length=160)
    decision_id = forms.CharField(label='Decision reference', max_length=160)
    decision_version = forms.CharField(label='Decision version', max_length=160)
    signer_reference = forms.CharField(label='Signer reference', max_length=160)
    signed_at = forms.DateTimeField(label='Signed at', widget=forms.DateTimeInput(
        attrs={'type': 'datetime-local', 'step': '1'}))

    def declaration(self, evidence):
        return {**self.cleaned_data, 'signed_at': self.cleaned_data['signed_at'].isoformat(),
                'purpose': PURPOSE, 'evidence': pin(evidence)}
