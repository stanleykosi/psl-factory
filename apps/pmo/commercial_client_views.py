from uuid import uuid4

from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.utils import timezone

from adapters import commercial_rework as rework_contract
from apps.agents.models import AgentJob, CaseUpload
from apps.core.evidence_access import public_evidence
from apps.documents.models import PublicationReceipt
from apps.policy.services import active_component, reference_values
from . import commercial_rework as rework, signatures
from .commercial_forms import SignaturePacketForm


class ResponseForm(forms.Form):
    operation_key = forms.UUIDField(widget=forms.HiddenInput)
    predecessor = forms.IntegerField(required=False, widget=forms.HiddenInput)
    receipt = forms.ModelChoiceField(queryset=PublicationReceipt.objects.none(), label='Version the client received')
    client_name = forms.CharField(max_length=160, label='Who responded')
    party_ref = forms.ChoiceField(required=False, label='Owner-confirmed signer, if already known')
    responded_at = forms.DateTimeField(label='When they responded', widget=forms.DateTimeInput(
        format='%Y-%m-%dT%H:%M:%S', attrs={'type': 'datetime-local', 'step': '1'}))
    outcome = forms.ChoiceField(label='What they did', choices=[('signed', 'Signed'),
        ('changes_requested', 'Asked for changes'), ('declined', 'Declined')])
    proofs = forms.ModelMultipleChoiceField(queryset=CaseUpload.objects.none(), label='Private proof files',
        widget=forms.CheckboxSelectMultiple)
    genuine = forms.BooleanField(label='I checked that this response genuinely came from the named client.')
    note = forms.CharField(max_length=4000, label='Response note or reason for correcting the earlier record',
                          widget=forms.Textarea(attrs={'rows': 2}))

    def __init__(self, *args, actor, case, revision, **kwargs):
        super().__init__(*args, auto_id='client-response-%s', **kwargs)
        receipts = PublicationReceipt.objects.filter(publication__version__commercialdocumentbinding__revision=revision,
            publication__version__audience='client') if revision else PublicationReceipt.objects.none()
        self.fields['receipt'].queryset = receipts.filter(pk__in=receipts.order_by('-pk').values('pk')[:50]).select_related('publication__version__document').order_by('-pk')
        self.fields['receipt'].label_from_instance = lambda row: str(row.publication.version) + ' · Delivered ' + timezone.localtime(row.created_at).strftime('%d %b %Y, %H:%M:%S')
        uploads = CaseUpload.objects.filter(case=case, actor=actor)
        self.fields['proofs'].queryset = uploads.filter(pk__in=uploads.order_by('-pk').values('pk')[:50]).order_by('-pk')
        self.fields['proofs'].label_from_instance = lambda row: row.name
        try:
            rules = reference_values(active_component('D11.client_signature_contract', case))[0]
            parties = [(p['party_ref'], p['display_name']) for p in rules['parties'] if 'sow' in p['documents']]
        except ValidationError:
            parties = []
        self.fields['party_ref'].choices = [('', 'Eligibility not confirmed yet'), *parties]


class RevisionForm(forms.Form):
    operation_key = forms.UUIDField(widget=forms.HiddenInput)
    predecessor = forms.IntegerField(required=False, widget=forms.HiddenInput)
    job = forms.ChoiceField(label='Reviewed planning draft')
    scope = forms.CharField(label='Revised scope for human review', max_length=20000, widget=forms.Textarea)
    note = forms.CharField(label='What you checked and changed', max_length=4000, widget=forms.Textarea(attrs={'rows': 2}))
    confirmed = forms.BooleanField(label='I checked this wording against the client request and selected project sources.')

    def __init__(self, *args, case, approved_jobs, **kwargs):
        super().__init__(*args, auto_id='commercial-revision-%s', **kwargs)
        self.fields['job'].choices = [('', 'Select a reviewed draft'), *[
            (job.pk, job.upload.name) for job, _ in approved_jobs]]
        for kind in rework_contract.SOURCE_KINDS:
            available = public_evidence(case.evidence.filter(kind=kind))
            retained = self.initial.get(kind)
            scope = Q(pk__in=available.order_by('-version').values('pk')[:25])
            if retained:
                scope |= Q(pk=retained)
            field = forms.ModelChoiceField(queryset=available.filter(scope).only('pk', 'version').order_by('-version'),
                                           required=False, label=kind.replace('_', ' ').capitalize(),
                                           empty_label='Unknown or not yet confirmed')
            field.label_from_instance = lambda row: f'Version {row.version}'
            self.fields[kind] = field


def revision_context(actor, case, metadata, proof_files, post=None):
    pending, approved = [], []
    for job in AgentJob.objects.filter(upload__in=proof_files, actor=actor, role='A04').select_related('upload'):
        if job.status == 'reviewed':
            try:
                job, _, advice = rework.reviewed_job(actor, case, metadata, job.pk)
            except (PermissionDenied, ValidationError):
                continue
            approved.append((job, advice))
        else:
            pending.append(job)
    head = rework.latest(case)
    saved, prepared = None, None
    if head:
        try:
            value, source, _, _ = rework.read(actor, case, head)
            if source.pk == metadata.pk:
                saved = value
                prepared = rework.prepared(case, head)
        except (PermissionDenied, ValidationError):
            pass
    initial = {'operation_key': uuid4(), 'predecessor': head.pk if head else None}
    if saved:
        initial.update(job=saved['job'], scope=saved['scope'], note=saved['note'])
        initial.update({kind: pin['id'] if pin else None for kind, pin in saved['sources'].items()})
    elif len(approved) == 1:
        initial['job'] = approved[0][0].pk
    form = RevisionForm(post, case=case, approved_jobs=approved, initial=initial) if approved and not prepared else None
    return {'approved': approved, 'pending': pending, 'form': form, 'head': head,
            'saved': saved, 'prepared': prepared}


def signature_form(case, response, data=None):
    previous = signatures.latest(case)
    form = SignaturePacketForm(data, case=case, initial={'operation_key': str(uuid4()),
        'predecessor': previous.pk if previous else None, 'sow_signature': response.evidence_id,
        'commercial_revision': response.revision_id})
    form.auto_id = 'document-signatures-%s'
    for name in ['operation_key', 'predecessor', 'commercial_revision']:
        form.fields[name].widget = forms.HiddenInput()
    form.fields['sow_signature'].disabled = True
    form.fields['sow_signature'].label = 'Recorded statement-of-work signature proof'
    form.fields['prd'].label = 'Product requirements document'
    form.fields['note'].label = 'What you checked'
    # Source choices load bounded authorised metadata, never every historical body.
    for name, kind, retained in [('prd', 'prd', previous.sources['prd']['id'] if previous else None),
                                 ('prd_signature', 'signature', previous.signatures.get('prd', {}).get('evidence_id') if previous else None),
                                 ('sow_signature', 'signature', response.evidence_id)]:
        available = public_evidence(case.evidence.filter(kind=kind))
        limit = 25 if kind == 'prd' else 50
        selected = Q(pk__in=available.order_by('-pk').values('pk')[:limit])
        if retained:
            selected |= Q(pk=retained)
        if name == 'sow_signature':
            selected = Q(pk=response.evidence_id)
        form.fields[name].queryset = available.filter(selected).only('pk', 'version', 'kind', 'source', 'created_at').order_by('-pk')
        form.fields[name].label_from_instance = lambda row: 'Version ' + str(row.version) + ' · Recorded ' + timezone.localtime(row.created_at).strftime('%d %b %Y, %H:%M:%S')
    try:
        rules = reference_values(active_component('D11.client_signature_contract', case))[0]
    except ValidationError:
        rules = None
    for kind, title in [('sow', 'Statement of work'), ('prd', 'Product requirements')]:
        form.fields[kind + '_signature'].label = title + ' signature evidence'
        form.fields[kind + '_locator'].label = title + ' signature location in the proof'
        form.fields[kind + '_verified'].label = 'I personally checked the ' + title.lower() + ' signature.'
        parties = [(p['party_ref'], p['display_name']) for p in rules['parties'] if kind in p['documents']] if rules else []
        methods = [(method, method) for method in rules['methods']] if rules else []
        form.fields[kind + '_party'] = forms.ChoiceField(required=False, label=title + ' signer',
            choices=[('', 'Owner has not confirmed / not selected'), *parties])
        form.fields[kind + '_method'] = forms.ChoiceField(required=False, label=title + ' proof method',
            choices=[('', 'Owner has not confirmed / not selected'), *methods])
    return form
