"""Project Money and Milestones, from exact contract and settlement records."""
from decimal import Decimal, localcontext
from urllib.parse import urlencode

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, OuterRef, Sum
from django.http import Http404
from django.urls import reverse
from django.utils.dateparse import parse_datetime

from apps.core.evidence_access import public_evidence
from apps.core.read_budget import ReadBudget, ReadLimit, limit_queries
from apps.identity.services import require
from apps.pmo.models import Baseline, Milestone
from apps.policy.services import reference_values, resolve

from . import cash, corrections
from .fixed_charge import preparation_access
from .models import BillingCoverage, Invoice, InvoiceIssue


STAGES = {'signed_sow': 'Signed agreement', 'uat': 'User acceptance testing', 'completion': 'Completion'}


def expected_milestone(case, coverage, stage):
    if stage == 'signed_sow':
        return None
    predicate = resolve(f'D12.{stage}_billing_predicate_ref', case)
    if predicate.status == 'ACTIVE':
        rule = reference_values(predicate.configuration)[0]
        if rule['coverage_id'] == coverage.pk:
            return rule['milestone_name']
    return None


def terms(case):
    contract = resolve('D12.contract_version_ref', case)
    if contract.status != 'ACTIVE':
        return {}, None, None, None
    contract_binding = reference_values(contract.configuration)[0]
    baseline = Baseline.objects.filter(case=case, signed_id=contract_binding['signed_evidence_id'],
        signed__sha256=contract_binding['signed_sha256'], signed__in=public_evidence(case.evidence.all())
    ).select_related('signed').first()
    if not baseline:
        return {}, None, None, None
    coverage_id = contract_binding['coverage_id']
    stage_policy = resolve('D12.stage_terms', case)
    configuration = stage_policy.configuration if stage_policy.status == 'ACTIVE' else None
    values = reference_values(configuration) if configuration else []
    rows = {item['stage']: item for item in values if item['coverage_id'] == coverage_id}
    return rows, baseline, coverage_id, configuration


def invoice_rows(actor, case, budget):
    issued = InvoiceIssue.objects.filter(obligation_key=OuterRef('obligation_key'))
    current = Invoice.objects.filter(case=case).select_related(
        'preparation__coverage', 'preparation__handoff__milestone', 'invoiceissue', 'invoicedelivery',
    ).filter(invoiceissue__isnull=False)
    drafts = Invoice.objects.filter(case=case).annotate(known_issue=Exists(issued)).filter(known_issue=False)
    # Draft versions are per reference. The newest draft for the obligation wins across references.
    current_draft_ids = drafts.order_by('obligation_key', '-pk').distinct('obligation_key').values('pk')
    drafts = Invoice.objects.filter(pk__in=current_draft_ids).select_related('preparation__coverage', 'preparation__handoff__milestone')
    result = []
    for invoice in budget.take(current.order_by('-pk'), 35) + budget.take(drafts.order_by('-pk'), 35):
        try:
            preparation_access(actor, invoice.preparation)
        except (PermissionDenied, ValidationError):
            continue
        result.append(invoice)
    return result


def balance(invoice, budget, *, include_sources=True):
    issue = getattr(invoice, 'invoiceissue', None)
    if not issue:
        return None, None, [], []
    accepted = corrections.accepted(issue)
    recorded = cash.allocations(issue=issue)
    entries = budget.take(accepted if include_sources else accepted.only('payload', 'correction__kind'), 75)
    allocations = budget.take(recorded.select_related('lot__receipt').order_by('pk'), 150) if include_sources else []
    with localcontext() as context:
        context.prec = 512
        face = invoice.amount + sum((Decimal(item.payload['signed_delta']) for item in entries), Decimal(0))
        paid = (sum((item.amount for item in allocations), Decimal(0)) if include_sources
                else recorded.aggregate(total=Sum('amount'))['total'] or Decimal(0))
        return paid, face - paid if face >= paid else None, entries, allocations


def projection(actor, case, figure=None, *, include_change_links=False):
    require(actor, case, 'finance.read')
    budget = ReadBudget()
    try:
        with limit_queries(400):
            records, baseline, scope, configuration = terms(case)
            cover = BillingCoverage.objects.filter(case=case, pk=scope).first() if scope else None
            invoices = invoice_rows(actor, case, budget)
            signed = None
            if cover is None:
                # 10 Dec 2026 (finding 43): without reviewed stage terms, the plan's milestones show the signed SOW's own billing split.
                from apps.pmo.sow_document import signed_price

                try:
                    signed = signed_price(actor, case)
                except (PermissionDenied, ValidationError):
                    signed = None
            result = build(case, records, baseline, cover, invoices, figure, budget, configuration, signed)
    except ReadLimit:
        return {'rows': [], 'limited': True}
    if include_change_links:
        from apps.pmo.change_stage_links import READ_ACTIONS, decorate, require_access

        require_access(actor, case, READ_ACTIONS)
        decorate(case, result, baseline, cover, configuration)
    return result


def build(case, records, baseline, cover, invoices, figure, budget, configuration, signed=None):
    from django.utils import timezone

    from . import invoice_state, signed_billing

    rows = []
    selected = None
    as_of = timezone.localdate()
    finance_url = reverse('finance_settlement', args=[case.pk])
    money_url = reverse('design_project_tab', args=[case.pk, 'money'])
    contract_url = reverse('commercial', args=[case.pk])
    grouped = {}
    for invoice in invoices:
        prep = invoice.preparation
        if cover and prep.coverage_id == cover.pk and prep.kind in STAGES:
            grouped.setdefault(prep.kind, []).append(invoice)

    def add(key, label, amount, currency, completion, attached, sources, *, due_date=None, contract_stage=False,
            missing_reason=None, expected_name=None, billing_stage=None, position=None, state=None):
        nonlocal selected
        lines = []
        for invoice in attached:
            paid, owed, corrections_used, allocations = balance(invoice, budget)
            # 13 Dec 2026: the one plain invoice state, from these same records.
            lines.append({'reference': invoice.reference, 'version': invoice.version, 'at': invoice.created_at,
                          'currency': invoice.currency, 'paid': paid, 'owed': owed, 'invoice': invoice,
                          'status': 'Delivered' if hasattr(invoice, 'invoicedelivery') else 'Issued' if paid is not None else 'Draft',
                          'state': invoice_state.of_invoice(invoice, as_of, balance=(paid, owed, corrections_used))})
            if key == figure:
                sources = sources + [{'label': f'Invoice {invoice.reference} · version {invoice.version}', 'url': finance_url,
                                      'record_kind': 'invoice', 'record_id': invoice.pk, 'reference': invoice.reference,
                                      'issue_id': invoice.invoiceissue.pk if hasattr(invoice, 'invoiceissue') else None}]
                sources += [{'label': f'Accepted {item.correction.kind} · {item.correction.reference}',
                             'url': reverse('finance_corrections', args=[case.pk]), 'record_kind': 'correction',
                             'record_id': item.correction_id, 'reference': item.correction.reference} for item in corrections_used]
                sources += [{'label': f'Applied receipt {item.lot.receipt.transaction_ref} · {invoice.currency} {item.amount:f}',
                             'url': finance_url, 'record_kind': 'cash-lot', 'record_id': item.lot_id,
                             'reference': item.lot.receipt.transaction_ref} for item in allocations]
        has_figure = amount is not None or bool(sources)
        item = {'key': key, 'label': label, 'amount': amount, 'currency': currency, 'completion': completion, 'invoices': lines,
                'due_date': due_date, 'contract_stage': contract_stage,
                'url': money_url + '?' + urlencode({'figure': key}) if has_figure else None,
                'sources': sources, 'missing_reason': missing_reason, 'expected_name': expected_name,
                'billing_stage': billing_stage, 'position': position,
                'state': state if state is not None or not attached else next(
                    line['state'] for line in lines if line['invoice'] is invoice_state.current(attached))}
        rows.append(item)
        if key == figure and has_figure:
            selected = item

    if cover:
        for stage, label in STAGES.items():
            attached = grouped.get(stage, [])
            expected_name = expected_milestone(case, cover, stage)
            milestones = Milestone.objects.filter(case=case, evidence__in=public_evidence(case.evidence.all()))
            completion = milestones.filter(name=expected_name).first() if expected_name else None
            if not completion:
                completion = milestones.filter(pk__in=[item.preparation.handoff.milestone_id for item in attached
                                                       if item.preparation.handoff_id]).order_by('-completed_at', '-pk').first()
            record = records.get(stage, {})
            sources = [{'label': f'Signed agreement · recorded signature {baseline.signed_id}', 'url': contract_url,
                        'at': baseline.signed.created_at, 'record_kind': 'agreement', 'record_id': baseline.signed_id}]
            if record:
                sources.append({'label': f'Reviewed contract stage terms · version {configuration.revision}',
                                'url': reverse('finance_billing', args=[case.pk]),
                                'at': parse_datetime(configuration.envelope['effective_from']),
                                'record_kind': 'reviewed-terms', 'record_id': configuration.pk})
            if completion:
                sources.append({'label': f'Completion proof · {completion.name}', 'url': reverse('case', args=[case.pk]),
                                'at': completion.completed_at, 'record_kind': 'milestone', 'record_id': completion.pk,
                                'reference': completion.name})
            amount = record.get('amount')
            reason = None
            if amount is None:
                reason = 'The reviewed stage terms do not state an amount.' if record else 'There are no current reviewed terms for this stage.'
            due = amount is not None and (completion or stage == 'signed_sow')
            pending = None if attached else invoice_state.state(
                'ready' if due else 'waiting', due_date=record.get('due_date'),
                detail='Ready to prepare.' if due else reason or 'Bills when its milestone is complete.')
            add(stage, label, amount, cover.currency, completion, attached, sources,
                due_date=record.get('due_date'), contract_stage=True, missing_reason=reason, expected_name=expected_name, state=pending)

    else:
        # No signed stage terms are bound yet: the milestones of the plan the PM confirmed are the project's delivery milestones, each with the
        # billing stage it carries. Amounts come only from reviewed stage terms, so they stay unknown here.
        from apps.pmo.planning_revision import confirmed_milestones

        from apps.pmo.commercial_stations import approved_price

        try:
            currency = approved_price(case)[1]
        except ValidationError:
            currency = ''
        done = Milestone.objects.filter(case=case, evidence__in=public_evidence(case.evidence.all()))
        # 13 Dec 2026: the billing record made when the client signed carries each stage's amount, invoices and plain state.
        auto, value = signed_billing.record(case)
        stage_rows = signed_billing.stages(auto, value) if auto else []
        staged = signed_billing.invoices_by_stage(auto, invoices) if auto else {}
        grouped.update({('stage', position): attached for position, attached in staged.items()})
        signed_source = [{'label': 'From the signed SOW', 'url': contract_url, 'at': auto.created_at, 'record_kind': 'agreement',
                          'record_id': value['signature']['id']}] if auto else []
        for row in stage_rows:
            if row['on_signing']:
                attached = staged.get(row['position'], [])
                add(f'stage-{auto.pk}-{row["position"]}', row['name'], Decimal(row['amount']), value['currency'], None, attached,
                    signed_source, due_date=row['plan_date'], contract_stage=True, expected_name=None,
                    billing_stage={key: row[key] for key in ('name', 'percent', 'trigger')},
                    state=None if attached else invoice_state.of_stage(row, None, value['currency'], as_of))
        by_planned = {row['planned'].pk: row for row in stage_rows if row['planned']}
        for number, planned in enumerate(confirmed_milestones(case), start=1):
            stage = planned.billing_stage
            # The signed SOW's split row for this milestone's billing stage; a milestone with no billing stage keeps no amount.
            share = next((row for row in (signed or {}).get('split', []) if stage and all(row[key] == stage.get(key) for key in ('name', 'percent', 'trigger'))), None)
            sources = [{'label': 'From the signed SOW', 'url': contract_url, 'at': signed['signed_at'], 'record_kind': 'agreement',
                        'record_id': signed['signed_id']}] if share else []
            row = by_planned.get(planned.pk)
            attached = staged.get(row['position'], []) if row else []
            amount = share['amount'] if share else Decimal(row['amount']) if row else None
            add(f'planned-{planned.pk}', planned.name, amount, signed['currency'] if share else value['currency'] if row else currency,
                done.filter(name=planned.name).order_by('-pk').first(), attached,
                sources or (signed_source if row else []), contract_stage=True, due_date=row['plan_date'] if row else None,
                missing_reason=None if row else 'PSL to confirm: the amount comes from the reviewed stage terms of the signed agreement.' if stage else 'No billing stage',
                expected_name=planned.name, billing_stage=stage and {key: stage.get(key) for key in ('name', 'percent', 'trigger')}, position=number,
                state=None if attached or not row else invoice_state.of_stage(row, None, value['currency'], as_of))

    grouped_ids = {item.pk for values in grouped.values() for item in values}
    for invoice in invoices:
        if invoice.pk not in grouped_ids:
            add(f'invoice-{invoice.pk}', invoice.reference, invoice.amount, invoice.currency, None, [invoice],
                [{'label': 'Recorded billing preparation', 'url': reverse('finance_billing', args=[case.pk]),
                  'record_kind': 'preparation', 'record_id': invoice.preparation_id}])
    if figure and selected is None:
        raise Http404('The selected figure is unavailable for this project.')
    return {'rows': rows, 'selected': selected, 'finance_url': finance_url}
