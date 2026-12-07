from apps.core.models import Evidence


def money(currency, value):
    whole, _, cents = value.partition('.')
    return (currency or '') + ' ' + format(int(whole), ',') + '.' + (cents + '00')[:2]


class LocalCommercialAdapter:
    """Read only exact local immutable evidence; no signature-provider authenticity claim."""
    def submission_fields(self, case, revision):
        sow = Evidence.objects.get(case=case, pk=revision.sources['sow'])
        plan = Evidence.objects.get(case=case, pk=revision.sources['plan'])
        summary = {'text': 'Commercial proposal revision '+str(revision.number)+'. '+revision.reason, 'evidence_ids': [revision.context_id]}
        # 4 Dec 2026: with a discount agreed with the client, the statement states the discounted total as the price.
        from apps.pmo.proposal_discount import current
        discount = current(revision)
        if discount:
            f = discount.figures
            off = (format(discount.value.normalize(), 'f') + '%') if discount.kind == 'percent' else money(f['currency'], f['discount_amount'])
            level = {'baseline': 'Baseline', 'floor': 'Floor'}.get(f.get('price_level'), 'standard')
            summary = {'text': summary['text'] + ' Agreed price: ' + money(f['currency'], f['price_after']) + f' (the {level} price '
                       + money(f['currency'], f['price_before']) + ' less a discount of ' + off + ' agreed with the client).',
                       'evidence_ids': [revision.context_id, discount.evidence_id]}
        return {
            'executive_summary': summary,
            'scope': {'text': sow.body, 'evidence_ids': [sow.pk]},
            'timeline': {'text': plan.body, 'evidence_ids': [plan.pk]},
            'risks': {'text': 'Unknown: this commercial packet does not capture a risk assessment. Human review must preserve this coverage limit.', 'evidence_ids': [sow.pk, plan.pk]},
            'dependencies': {'text': 'Unknown: dependencies have not been captured in this commercial packet. Human review must preserve this coverage limit.', 'evidence_ids': [sow.pk, plan.pk]},
            'status': {'text': 'Commercial proposal revision ' + str(revision.number) + ' prepared for outward review. Client acceptance and delivery progress are not established by this document.', 'evidence_ids': [revision.context_id]},
        }
