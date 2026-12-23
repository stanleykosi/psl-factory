from django import forms

from apps.core.evidence_access import public_evidence
from apps.identity.models import Grant

from . import staff


class DepartureForm(forms.Form):
    reason = forms.CharField(max_length=1000, widget=forms.Textarea(attrs={'rows': 4}))
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)

    def __init__(self, scope, data=None, *, actor):
        """Build choices only from the inventory returned by prepare_departure."""
        case, items = scope['case'], scope['items']
        super().__init__(data, initial={'revision': case.revision})
        if items:
            self.fields['evidence'] = forms.ChoiceField(label='Reassignment evidence',
                choices=[(record.pk, str(record)) for record in public_evidence(case.evidence.all()).defer('body').order_by('-pk')[:30]])
            from django.contrib.auth import get_user_model
            from apps.policy.role_assignments import eligibility

            _, values = staff.role_context(actor, case)
            original = eligibility(case, values, items[0].current.owner_id)
            owners = Grant.objects.filter(case=case, action='action.own', active=True).values('user_id')
            visible = Grant.objects.filter(case=case, action='case.read', active=True).values('user_id')
            accounts = get_user_model().objects.filter(is_active=True, pk__in=owners).filter(pk__in=visible).exclude(
                pk=items[0].current.owner_id)
            allowed = []
            for user in accounts.order_by('username', 'pk').iterator(chunk_size=200):
                current = eligibility(case, values, user.pk)
                if current['eligible_role_bundle'] and set(current['roles']).intersection(original['roles']):
                    allowed.append((user.pk, user.get_full_name() or user.username))
            for item in items:
                self.fields[f'reassign_{item.pk}'] = forms.ChoiceField(choices=allowed, label=item.current.description)
