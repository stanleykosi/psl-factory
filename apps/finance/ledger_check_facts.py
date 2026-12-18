"""What the ledger check page shows about the supplied transaction, from records that already exist (FL2 board 1, gaps closed 15 Dec 2026).

Nothing here reads QuickBooks itself. The amount is the one a service-authenticated native QuickBooks read of this exact record kept
(apps/finance/quickbooks_read, mocked in tests); who supplied the record is the person who added it; what changed is the difference
between this capture and the one it replaces. Whatever no record gives is None ("Not recorded" on the page), never 0.
"""
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError

from . import quickbooks_read
from .month_books import ALL_POSTINGS, ALL_POSTINGS_WORDS

CHANGED = {
    'transaction_date': 'Transaction date', 'accounting_period': 'Accounting period', 'target_reference': 'QuickBooks record',
    'outcome': 'Reported as', 'incumbent_user_reference': 'Posted by', 'treatment_evidence_id': 'Treatment evidence',
    'posting_evidence_id': 'Posting evidence', 'provenance': 'Supporting records',
}
OUTCOMES = {'reported_posted': 'Reported as posted', 'uncertain': 'Uncertain'}


def name(user):
    return user.get_full_name() or user.get_username()


def supplied(evidence):
    """The person who added the supplied record and when."""
    return {'by': name(evidence.created_by), 'at': evidence.created_at}


def _words(key, value):
    if value in (None, '', []):
        return 'Not recorded'
    if key == 'outcome':
        return OUTCOMES.get(value, str(value))
    if key == 'provenance':
        return f'{len(value)} record{"" if len(value) == 1 else "s"}'
    if key == 'incumbent_user_reference' and value == ALL_POSTINGS:
        return ALL_POSTINGS_WORDS
    return str(value)


def changes(lineage):
    """None for a first capture; otherwise each field this capture changed from the one it replaces (empty when none differ)."""
    if lineage is None or lineage.predecessor_id is None:
        return None
    was, now = lineage.predecessor.payload, lineage.payload
    return [{'field': label, 'was': _words(key, was.get(key)), 'now': _words(key, now.get(key))}
            for key, label in CHANGED.items() if was.get(key) != now.get(key)]


def amount(case, lineage):
    """The invoice total a current native QuickBooks read of this lineage's record kept: {'value', 'currency', 'at'}, or None."""
    if lineage is None or not lineage.payload.get('target_reference'):
        return None
    for evidence in case.evidence.filter(kind=quickbooks_read.OBSERVATION).order_by('-pk')[:20]:
        try:
            _, stored = quickbooks_read.authentic(case, evidence.pk, quickbooks_read.OBSERVATION)
            seen = stored['observation']
            intent = seen['intent']
            total = Decimal(seen['amount']) if seen.get('amount') is not None else None
        except (ValidationError, KeyError, InvalidOperation, TypeError, ValueError):
            continue
        if (seen['status'] == 'observed_object' and total is not None and total.is_finite() and stored['link_status'] == 'current_at_capture'
                and intent['source_revision'] == str(lineage.pk) and intent['object_id'] == lineage.payload['target_reference']):
            return {'value': str(total), 'currency': seen.get('currency'), 'at': seen['observed_at']}
    return None
