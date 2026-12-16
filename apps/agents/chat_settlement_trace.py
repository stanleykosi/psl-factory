"""Join current receipt evidence to the already authorised invoice register."""
from apps.finance.cash import allocations


def attach(rows, result, cases):
    by_invoice = {r['pk']: (r['project_id'], fact) for r, fact in zip(rows, result)}
    # One bounded query. Ignore reversed applications and reversed verifications.
    entries = allocations().filter(
        issue__invoice_id__in=by_invoice, lot__receipt__case__in=cases,
    ).select_related('issue', 'lot__receipt').order_by('-pk')
    for fact in result:
        fact['applied_receipts'] = []
    for index, item in enumerate(entries[:21]):
        project, fact = by_invoice[item.issue.invoice_id]
        receipt = item.lot.receipt
        if index == 20:
            for row in result:
                row['partial_receipt_history'] = True
            break
        if str(receipt.case_id) != str(project):
            fact['partial_receipt_history'] = True
            continue
        fact['applied_receipts'].append(dict(
            receipt=receipt.transaction_ref, recorded_at=receipt.created_at.isoformat(),
            verified_at=item.lot.created_at.isoformat(), applied_at=item.created_at.isoformat(),
            applied_amount=format(item.amount, 'f'),
        ))
