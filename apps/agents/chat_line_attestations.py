"""Source signatures are supplied human facts. A chat confirmation cannot replace either signature."""
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.pmo import go_live_attestations

from .chat_line_reviews import evidence


def signature(text, limit=240):
    fields = ['source_system', 'source_reference', 'decision_id', 'decision_version', 'signer_reference', 'signed_at']
    values = [s.strip() for s in text.split('|')]
    if len(values) != len(fields):
        raise ValueError
    try:
        for item in values[:-1]:
            if len(item) > limit:
                raise ValueError
            go_live_attestations.identity(item)
        if go_live_attestations.instant(values[-1]) > timezone.now():
            raise ValueError
    except ValidationError:
        raise ValueError from None
    return dict(zip(fields, values))


def signed(f, name, limit=240):
    key = name.lower() + '_signature'
    result = f.field(key, name + ' signature', f'Enter the actual {name} signature details in this order, separated by |.\n'
                     'Source system | source reference | decision ID | decision version | signer reference | signed time with UTC offset',
                     parse=lambda text: signature(text, limit))
    f.facts[-1] = (name + ' signature', ' · '.join(result.values()))
    return result


def collect(f, proofs, *, nested=False):
    body = {}
    signers = {}
    for name in ('PM', 'Client'):
        choices = [r for r in proofs if r['id'] != body.get('pm_signature_id')]
        key = name.lower() + '_signature'
        body[key+'_id'] = evidence(f, choices, key+'_id', name+' signature evidence', kind='signature')
        signers[name] = signed(f, name, 160 if nested else 240)
        if not nested:
            body[key] = signers[name]
    if nested:
        body['signers'] = signers
    return body
