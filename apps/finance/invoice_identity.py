"""The identity of an invoice for a signed-SOW billing stage (PSL's invoice rules, 14 Dec 2026, rule 3).

One obligation per billing stage of the signed SOW: its identity key is the billing record and the stage, and a correction's
replacement names the issued invoice it replaces. The key is a fact of the signed record, not a judgement, so whoever
drafts the invoice declares it with the draft when the organisation's identity rule (D08.obligation_namespace) is in
force; the binding goes through the existing evidence-bound service (apps/finance/obligations.bind) unchanged. Without the
rule in force nothing is bound and issuing still asks for the identity, as before.
"""
import json

from django.core.exceptions import ValidationError

from apps.core.services import add_evidence

from . import obligations, signed_billing


def key(invoice):
    prep = invoice.preparation
    base = f'sow:{prep.coverage_id}:stage:{prep.snapshot["stage"]}'
    replaces = prep.snapshot.get('replaces')
    return f'{base}:replaces:{replaces}' if replaces else base


def bind_stage(actor, invoice):
    """Bind a signed-stage invoice's identity at draft; None when it is not one or the identity rule is not in force."""
    if invoice.preparation.kind != signed_billing.KIND:
        return None
    if obligations.latest(invoice):
        return obligations.current(invoice)
    try:
        _, _, value = obligations.contract(invoice.case)
    except ValidationError:
        return None
    body = obligations.declaration(invoice, value['namespace'], key(invoice))
    proof = add_evidence(actor, invoice.case_id, 'invoice_identity', json.dumps(body),
                         f'psl:signed-sow-stage-identity:{invoice.pk}')
    return obligations.bind(actor, invoice.case_id, invoice.pk, key(invoice), proof.pk, None)
