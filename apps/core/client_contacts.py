"""Contact records scoped to projects and exact native billing customers."""
import json
import re

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models.functions import Substr
from django.utils import timezone

from apps.finance.fixed_charge import case_access
from apps.finance.models import BillingCoverage
from apps.identity.services import require

from .evidence_access import public_evidence
from .models import ClientContactRevision, Evidence
from .services import bump, event, lock_case


READ = {'project': 'engagement.read', 'billing': 'finance.read'}
WRITE = {'project': 'engagement.capture', 'billing': 'finance.billing.register'}
PROOFS = {'project': ('engagement_source', 'rfp_outcome', 'policy_decision'), 'billing': ('billing_coverage', 'policy_decision')}
PROOF_WINDOW = 100
PROOF_LIMIT = 30
KIND_TITLES = {'engagement_source': 'Original client request', 'rfp_outcome': 'Bid outcome', 'policy_decision': 'Recorded decision',
               'billing_coverage': 'Billing coverage'}
SOW_WORDS = re.compile(r'\bSOW\b|statement of work', re.I)


def proof_title(kind, body):
    """A plain title built only from what the record itself says: the bid result, a decision reference, or its first line."""
    base = KIND_TITLES.get(kind, 'Project record')
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if isinstance(data, dict):
        outcome = data.get('outcome')
        if kind == 'rfp_outcome' and isinstance(outcome, str) and outcome.strip():
            return f'{base} · {outcome.strip().capitalize()}'
        reference = data.get('decision_reference')
        if isinstance(reference, str) and reference.strip():
            return f'{base} · {reference.strip()[:80]}'
        return base
    line = next((row.strip() for row in body.splitlines() if row.strip()), '')
    if kind == 'policy_decision' and line:
        return line.rstrip('.') if len(line) <= 80 else line[:77].rstrip() + '…'
    return base


def proof_choices(case, purpose):
    """The selectable proofs with a title and date: a won bid and a signed or approved SOW first, then newest first."""
    rows = ContactForm(case, purpose).fields['evidence'].queryset.annotate(head=Substr('body', 1, 400))
    out = []
    for row in rows:
        title = proof_title(row.kind, row.head)
        won = row.kind == 'rfp_outcome' and title.endswith('· Won')
        rank = 0 if won else 1 if SOW_WORDS.search(title) else 2
        day = timezone.localtime(row.created_at)
        out.append((rank, -row.pk, {'id': row.pk, 'kind': row.kind, 'version': row.version,
                                    'title': f'{title} · {day.day} {day:%b %Y}'}))
    return [item for _, _, item in sorted(out, key=lambda entry: entry[:2])[:PROOF_LIMIT]]


def customers(case):
    return BillingCoverage.objects.filter(case=case).order_by().values_list('customer', flat=True).distinct()


def authorize(actor, case, purpose):
    require(actor, case, 'case.read')
    require(actor, case, READ[purpose])
    if purpose == 'billing':
        case_access(actor, case)


class ContactForm(forms.Form):
    customer = forms.ChoiceField(label='Billing customer', required=False)
    client_name = forms.CharField(label='Client name', max_length=160)
    name = forms.CharField(label='Contact name', max_length=160)
    email = forms.EmailField(required=False)
    role = forms.CharField(label='Role at the client', max_length=100, required=False)
    evidence = forms.ModelChoiceField(queryset=Evidence.objects.none(), label='Evidence for this contact')
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)

    def __init__(self, case, purpose, data=None, initial=None):
        super().__init__(data, initial={'revision': case.revision, **(initial or {})}, auto_id=f'id_{purpose}_%s')
        self.fields['customer'].choices = [(name, name) for name in customers(case).order_by('customer')[:100]] if purpose == 'billing' else []
        if purpose == 'billing':
            self.fields['customer'].required = True
            self.fields['email'].required = True
        else:
            self.fields['customer'].widget = forms.HiddenInput()
        choices = public_evidence(case.evidence.filter(kind__in=PROOFS[purpose])).defer('body')
        self.fields['evidence'].queryset = choices.filter(pk__in=choices.order_by('-pk').values('pk')[:PROOF_WINDOW]).order_by('-pk')


@transaction.atomic
def save(actor, case, purpose, fields):
    authorize(actor, case, purpose)
    case = lock_case(actor, case.pk, WRITE[purpose], fields['revision'])
    authorize(actor, case, purpose)
    proof = fields['evidence']
    if not public_evidence(case.evidence.filter(pk=proof.pk, kind__in=PROOFS[purpose])).exists():
        raise ValidationError('Select evidence from this workspace.')
    customer = fields['customer']
    if purpose == 'project' and customer:
        raise ValidationError('Project contacts belong to this project.')
    if purpose == 'billing' and not customers(case).filter(customer=customer).exists():
        raise ValidationError('Choose a billing customer on this project.')
    records = ClientContactRevision.objects.filter(case=case, purpose=purpose, customer=customer)
    previous = records.order_by('-number').first()
    values = {key: fields[key] for key in ('client_name', 'name', 'email', 'role')}
    if previous and all(getattr(previous, k) == v for k, v in values.items()) and previous.evidence_id == proof.pk:
        return previous
    record = records.create(case=case, purpose=purpose, customer=customer, evidence=proof, actor=actor,
                            number=previous.number + 1 if previous else 1, **values)
    event(actor, case, 'client.contact_recorded', contact=record.pk, purpose=purpose)
    bump(case)
    return record
