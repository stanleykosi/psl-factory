"""Sign-in validation and scoped work discovery shared by the API and assistants."""

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UsernameField
from django.core.exceptions import ValidationError

from apps.workflows.factory_views import visible


def discoverable_work(actor, *, case_id=None):
    # Payroll and business-unit work require record-specific source or
    # aggregate-recipient checks. Their native workbenches own that discovery,
    # except payroll work on a project whose payroll access rule names this person
    # as a reader (3 Dec 2026: HR prepares and reviews it there; the rule is that check).
    from apps.identity.factory_access import PAYROLL_READ, payroll_reader_cases
    works=visible(actor,case_id=case_id)
    named=payroll_reader_cases(actor,PAYROLL_READ).values('pk')
    return works.exclude(definition__in=['finance-payroll/v1', 'finance-bu/v1'])|works.filter(
        definition='finance-payroll/v1',case_id__in=named)


class FactorySignInForm(AuthenticationForm):
    username = UsernameField(max_length=254, label='Work email or sign-in name',
                             widget=forms.TextInput(attrs={'autofocus': True, 'autocomplete': 'username'}))
    remember = forms.BooleanField(required=False, label='Keep me signed in')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].max_length = 254
        self.fields['username'].widget.attrs['maxlength'] = 254

    def clean(self):
        identifier = self.cleaned_data.get('username', '')
        if '@' in identifier:
            users = get_user_model()._default_manager
            if not users.filter(username=identifier).exists():
                names = list(users.filter(email__iexact=identifier).order_by('pk').values_list('username', flat=True)[:2])
                if len(names) == 1:
                    self.cleaned_data['username'] = names[0]
        return super().clean()
