"""A single accepted billing partition. Never pass the collective import to a model."""
from decimal import Decimal, localcontext

from django.core.exceptions import ValidationError

from apps.identity.services import require


KIND = 'invoice_usage_check'
PROCESSES = frozenset({'F29'})
CHECKS = {
    'A03': 'Compare the stated draft with the accepted usage and current pricing calculation.',
    'A05': 'Check quantities, rates, net, tax and total. Use the recorded rounded amounts.',
    'A07': 'Check the acceptance, coverage version, preparation and pricing decisions for this draft.',
}


def applies(work):
    return bool(work.definition == 'pmo-finance/v1' and work.request.get('usage_review') == 'v1'
                and work.preparation_id and work.preparation.kind == 'usage')


def task(role):
    return ('Check only this usage preparation. A project milestone is not the basis of this bill. '
            'Compare the saved draft with the proposed bill. They represent the same charge. '
            'Approval, posting, delivery and payment are separate checks outside this source. '
            'Do not infer them or require a future receipt to validate the preparation. ' + CHECKS[role])


def checked_draft(work, prep, chosen, gross):
    """Tie the review to the exact saved document, including every priced line."""
    from apps.finance import invoices

    invoice = work.invoice
    if (invoice.case_id != work.case_id or invoice.preparation_id != prep.pk
            or invoice.obligation_key != work.business_key):
        raise ValidationError('The saved invoice is outside this billing preparation.')
    invoices.current(invoice)
    result = prep.result
    due = invoice.due_date.isoformat() if invoice.due_date else None
    expected = {
        'document_type': 'invoice', 'reference': chosen['reference'], 'version': invoice.version,
        'due_date': chosen['due_date'], 'preparation': prep.pk, 'preparation_key': prep.operation_key,
        'customer': prep.coverage.customer, 'contract': prep.coverage.contract,
        'currency': result['currency'], 'amount': format(Decimal(result['total']), 'f'),
        'source_basis': prep.coverage.amount_basis, 'amount_basis': 'gross_including_tax',
        'lines': result['lines'], 'coverage_completeness': prep.coverage.completeness,
        'usage_completeness': result['usage_completeness'],
    }
    if (invoice.reference != chosen['reference'] or due != chosen['due_date']
            or invoice.currency != result['currency'] or invoice.amount_basis != expected['amount_basis']
            or invoice.amount != gross or invoice.amount != Decimal(result['total'])
            or any(invoice.payload.get(key) != value for key, value in expected.items())):
        raise ValidationError('The saved invoice differs from the accepted usage and priced lines.')
    return (f'Saved draft {invoice.pk} v{invoice.version} · {invoice.reference} · due {due or "unknown"} · '
            f'{len(result["lines"])} matching lines · gross including tax {invoice.currency} {gross}')


def reading(work, actor):
    from apps.workflows.factory_invoice_intake import check, selection
    require(actor, work.case, 'finance.read')
    prep = check(work, actor)
    terms, usage, result = prep.coverage, prep.usage, prep.result
    if (prep.case_id != work.case_id or terms.case_id != work.case_id or not usage
            or usage.coverage_id != terms.pk or not usage.collective_acceptance_id
            or usage.evidence.case_id != work.case_id):
        raise ValidationError('The accepted usage and current billing agreement must match.')
    chosen = selection(work)
    rows = result['lines']
    periods = sorted({row['period'] for row in rows})
    if not periods:
        raise ValidationError('The accepted usage has no priced rows.')
    with localcontext() as ctx:
        ctx.prec = 512
        net, tax, gross = [sum(Decimal(row[key]) for row in rows) for key in ('net', 'tax', 'total')]
    policies = prep.snapshot['policies']
    lines = [
        f"Usage bill {chosen['reference']} · due {chosen.get('due_date') or 'unknown'} · {result['currency']}",
        f"Coverage {terms.pk} v{terms.version} · {terms.customer} · {terms.service} · {terms.contract}",
        f"Coverage period {terms.from_period} to {terms.to_period} · basis {terms.amount_basis}",
        f"Accepted usage {usage.pk} · acceptance {usage.collective_acceptance_id} · "
        f"{len(rows)} rows · {periods[0]} to {periods[-1]}",
        f"Preparation {prep.pk} · preparer {prep.actor_id} · price decision "
        f"{policies['D08.effective_price_rule_refs']['id']} · tax and rounding decision "
        f"{policies['D08.tax_tier_rounding_rules']['id']}",
        f"Full partition · net {net} · tax {tax} · sum of rounded line totals {gross}",
        f"Proposed invoice total {result['currency']} {result['total']}",
    ]
    if work.invoice_id:
        lines.append(checked_draft(work, prep, chosen, gross))
    if len(rows) <= 32:
        lines.extend(
            f"{r['period']} · {r['quantity']} {r['unit']} at {r['rate']} · net {r['net']} · "
            f"tax {r['tax']} · line amount {r['total']}" for r in rows
        )
    else:
        groups = {}
        with localcontext() as ctx:
            ctx.prec = 512
            for row in rows:
                key = row['period'], row['unit'], row['rate']
                count, quantity, amount = groups.get(key, (0, Decimal(0), Decimal(0)))
                groups[key] = count + 1, quantity + Decimal(row['quantity']), amount + Decimal(row['total'])
        lines.append('Grouped totals. The billing service checked all rows. Do not claim individual row review.')
        if len(groups) <= 32:
            lines.extend(
                f"{period} · {count} rows · {quantity} {unit} at {rate} · rounded total {amount}"
                for (period, unit, rate), (count, quantity, amount) in sorted(groups.items())
            )
        else:
            lines.append(f'{len(groups)} price groups. Only full partition totals are shown.')
    if any(len(line) > 1000 or len(line.splitlines()) != 1 for line in lines) or sum(map(len, lines)) > 12000:
        raise ValidationError('The current billing evidence cannot fit in a bounded review.')
    return usage.evidence, KIND, {str(i): value for i, value in enumerate(lines, 1)}
