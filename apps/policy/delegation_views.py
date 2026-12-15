"""Workspace delegation setup backed by the versioned decision-rule service."""
from uuid import uuid4

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.core.evidence_access import public_evidence
from apps.core.services import bump, event, lock_case
from apps.core.presentation import role_name
from apps.identity.models import Grant
from apps.pmo.forms import OffsetTimestamp

from .impact import configuration
from .role_assignments import COMPONENT, assert_assigned, authorize_header, draft_delegations, eligibility, invoice_delegation_source
from .services import reference_values, resolve

SUBMISSION_ACTION = 'delegation.draft_submitted'


def assignments(actor, case):
    authorize_header(actor, case, COMPONENT)
    resolved = resolve(COMPONENT, case)
    if resolved.status != 'ACTIVE':
        return []
    return reference_values(configuration(actor, case.pk, resolved.configuration.pk))


class DelegationDraftForm(forms.Form):
    principal = forms.ModelChoiceField(queryset=None, label='From')
    delegate = forms.ModelChoiceField(queryset=None, label='To')
    role = forms.ChoiceField(label='Decision role')
    starts = OffsetTimestamp(label='Starts (include timezone)')
    ends = OffsetTimestamp(label='Ends (include timezone)')
    evidence = forms.ModelChoiceField(queryset=None, label='Recorded owner decision')
    effective = OffsetTimestamp(label='Draft effective from (include timezone)')
    source_configuration = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput)
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    submission_key = forms.UUIDField(required=False, widget=forms.HiddenInput)
    reason = forms.CharField(required=False, max_length=2000, label='Reason for the delegation')

    def __init__(self, case, source, members, role, data=None):
        super().__init__(data, initial={'role': role, 'source_configuration': source.pk if source else None,
                                       'revision': case.revision, 'submission_key': uuid4()})
        self.fields['role'].widget = forms.HiddenInput()
        self.fields['role'].choices = [(role, role)]
        self.case, self.members, self.role = case, members, role
        roles_by_person = {}
        for item in members:
            roles_by_person.setdefault(item['user_id'], set()).add(item['role'])
        people = get_user_model().objects.filter(is_active=True, grant__case=case, grant__active=True,
            grant__action='case.read', pk__in=roles_by_person).order_by('username', 'pk')
        self.fields['principal'].queryset = people.filter(
            pk__in=[person for person, assigned in roles_by_person.items() if role in assigned])
        self.fields['delegate'].queryset = people

        def person_label(user):
            name = user.get_full_name() or user.get_username()
            assigned = ', '.join(role_name(item) for item in sorted(roles_by_person[user.pk]))
            return f'{name} ({assigned})'

        for key in ('principal', 'delegate'):
            self.fields[key].label_from_instance = person_label
        self.fields['evidence'].queryset = public_evidence(case.evidence.filter(kind='policy_decision')).order_by('-pk')

    def clean(self):
        data = super().clean()
        if data.get('principal') and data.get('principal') == data.get('delegate'):
            self.add_error('delegate', 'Choose a different person.')
        for key in ('principal', 'delegate'):
            if person := data.get(key):
                assigned = eligibility(self.case, self.members, person.pk, active=person.is_active)
                if self.role not in assigned['roles'] or not assigned['eligible_role_bundle']:
                    self.add_error(key, f'Choose someone with a current {role_name(self.role).lower()} assignment.')
        if data.get('starts') and data.get('ends') and data['ends'] <= data['starts']:
            self.add_error('ends', 'Enter a time after the start.')
        return data


@transaction.atomic
def save(actor, case_id, data):
    case = lock_case(actor, case_id, 'policy.configure')
    source, records = invoice_delegation_source(actor, case)
    entry = {'role': data['role'], 'principal_id': data['principal'].pk, 'delegate_id': data['delegate'].pk,
             'valid_from': data['starts'].isoformat(), 'valid_until': data['ends'].isoformat()}
    key = data.get('submission_key')
    intent = dict(entry, evidence=data['evidence'].pk, effective=data['effective'].isoformat(),
                  source=data['source_configuration'])
    if data.get('reason'):
        intent['reason'] = data['reason']
    if key:
        previous = case.audit.filter(action=SUBMISSION_ACTION, actor=actor, data__key=str(key)).first()
        if previous:
            if previous.data['intent'] != intent:
                raise ValidationError('This submission already saved a different draft. Open a new form to make another draft.')
            return configuration(actor, case.pk, previous.data['configuration'])
    if case.revision != data['revision']:
        raise ValidationError('The workspace changed. Refresh before saving a new draft.')
    if data['source_configuration'] != (source.pk if source else None):
        raise ValidationError('Delegations changed. Review the current table before saving.')
    from apps.identity.services import can
    ids = {data['principal'].pk, data['delegate'].pk}
    if len(ids) != 2 or not (can(data['principal'], case, 'case.read') and can(data['delegate'], case, 'case.read')):
        raise ValidationError('Choose two distinct active people with access to this project.')
    members = assignments(actor, case)
    assert_assigned(data['principal'], case, members, data['role'])
    assert_assigned(data['delegate'], case, members, data['role'])
    if entry in records:
        raise ValidationError('That exact delegation is already recorded.')
    draft = draft_delegations(actor, case.pk, [*records, entry], data['evidence'].pk, data['effective'])
    if key:
        event(actor, case, SUBMISSION_ACTION, key=str(key), intent=intent, configuration=draft.pk)
    bump(case)
    return draft
