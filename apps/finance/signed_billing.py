"""The project's billing record, made by itself when the client signs the SOW, and each billing stage's invoice from it.

13 Dec 2026 (design engineer). When the PM records the client's SOW as Signed, this service creates the project's billing
record (BillingCoverage) from the signed SOW and the billing split approved on Costing. No person checks it: the PM, PMO Lead,
Finance Lead and CEO approved the split and the client signed it. The PM gains no Finance permission; this deterministic
service writes the record with its own audit event ("created automatically from the signed SOW").

Each billing stage is one invoice. The stage billed on signing is ready to prepare as soon as the record exists; every other
stage is ready when PMO completes the milestone the confirmed plan puts it on, and only those milestones reach Finance.
An invoice is due on its milestone's planned end date (the date Planning shows), or on the issue date if later.
A stage billed on signing is due on the signing date, or the issue date if later. There is no payment window, payment term
or late fee (design engineer, 13 Dec 2026). The invoice bills the signed amount exactly and adds no tax.

Finance still prepares the invoice, the Finance Lead approves it, and recording payment stays Finance's.
"""
import hashlib
import json
import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Audit, Case, Evidence
from apps.core.services import bump, event, lock_case
from apps.identity.services import require

from .models import BillingCoverage, BillingPreparation, Handoff, Invoice, InvoiceIssue


PROTOCOL = 'signed-sow-billing/v1'
SOURCE = 'psl:' + PROTOCOL + ':'
EVIDENCE_KIND = 'billing_coverage'
KIND = 'sow_stage'                          # BillingPreparation.kind of one billing stage's invoice
BASIS = 'fixed_contract_by_milestone'       # BillingCoverage.amount_basis
IMPLEMENTATION = 'signed-sow-stage/v1'
CREATED = 'billing.coverage_created_from_signed_sow'
NOTE = 'Created automatically from the signed SOW.'


def _key(text, limit):
    """Letters, numbers and . _ : -, starting with a letter or number (the billing key rule); '' when nothing is left."""
    value = re.sub(r'[^A-Za-z0-9_.:-]+', '-', text or '').strip('-_.:')[:limit]
    return value.rstrip('-_.:')


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _day(value):
    return date.fromisoformat(value) if value else None


def amounts(total, stages):
    """Each stage's share of the signed price, the last stage taking the rounding (as Costing's Client signs station shows it)."""
    if not total.is_finite() or total <= 0 or not stages:
        raise ValidationError('Supply a positive signed price and a billing schedule.')
    out, given = [], Decimal('0.00')
    for i, row in enumerate(stages):
        if i == len(stages) - 1:
            amount = (total - given).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        else:
            amount = (total * Decimal(row['percent']) / 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if amount <= 0:
            raise ValidationError(f'Billing stage {i+1} would be zero or negative after rounding. Review the signed split.')
        given += amount
        out.append(amount)
    if given != total:
        raise ValidationError('Rounded billing stages must match the exact signed price.')
    return out


def planned_start(case):
    from apps.pmo.engagement_models import EngagementDetails

    return EngagementDetails.objects.filter(case=case).order_by('-pk').values_list('planned_start', flat=True).first()


def planned_end(start, end_week):
    """The date Planning shows a milestone due: the Friday of its last week when the plan starts on a Monday."""
    return start + timedelta(days=end_week * 7 - 3)


# The record made at signing.

def _body(case, response, document):
    from apps.pmo import plan_split, sow_document
    from apps.pmo.project_reference import project_reference

    pricing = document.payload['pricing']
    stages = list(pricing.get('billing_stages') or [])
    total = Decimal(pricing['total'])
    first = plan_split.initial_index(stages)
    client, project = sow_document.names(case)
    version = response.document_version
    signed_on = timezone.localdate(response.created_at)
    start = planned_start(case)
    weeks = int(document.payload['timeline']['weeks'])
    base = project_reference(case, 70)
    percent = sum((Decimal(row['percent']) for row in stages), Decimal(0))
    return {
        'protocol': PROTOCOL, 'note': NOTE, 'response': response.pk, 'revision': response.revision_id,
        'signature': {'id': response.evidence_id, 'sha256': response.evidence.sha256},
        'document_version': version.pk, 'document_number': version.number, 'sow': document.pk, 'sow_sha256': document.sha256,
        'client': client, 'project': project, 'reference': f'{base}-SOW', 'contract': f'{base}-SOW-v{version.number}',
        'customer': _key(client, 100) or base, 'service': _key(project, 100) or base,
        'currency': pricing['currency'], 'total': format(total, 'f'),
        'completeness': 'complete' if percent == 100 else 'partial',
        'stages': [{'position': i, 'name': row['name'], 'percent': row['percent'], 'trigger': row['trigger'],
                    'amount': format(amount, 'f'), 'on_signing': i == first}
                   for i, (row, amount) in enumerate(zip(stages, amounts(total, stages)))],
        'signed_on': signed_on.isoformat(), 'weeks': weeks, 'planned_start': start.isoformat() if start else None,
        # Months from the signing to the planned end; the plan's weeks count from its planned start, else from the signing.
        'planned_end': planned_end(start or signed_on, weeks).isoformat(),
    }


def create(case, response):
    """The project's billing record from this signed SOW: made once, by this service, with the PM who recorded the signature as its
    author. The record already on the project when there is one. None when the SOW is not PSL's structured SOW or has no split.

    Called with the case locked (commercial.capture_response, or the backfill command)."""
    from apps.pmo import sow_document

    if response.kind != 'signed' or response.revision.dossier.case_id != case.pk:
        return None
    existing = BillingCoverage.objects.filter(case=case).order_by('pk').first()
    if existing:
        return existing
    document = sow_document.for_version(response.document_version)
    if document is None or not document.payload.get('pricing', {}).get('billing_stages'):
        return None
    body = _body(case, response, document)
    text = json.dumps(body, sort_keys=True)
    version = (case.evidence.filter(kind=EVIDENCE_KIND).order_by('-version').values_list('version', flat=True).first() or 0) + 1
    actor = response.actor
    evidence = Evidence.objects.create(case=case, kind=EVIDENCE_KIND, version=version, body=text, source=SOURCE + str(response.pk),
                                       sha256=hashlib.sha256(text.encode()).hexdigest(), created_by=actor)
    event(actor, case, 'evidence.added', evidence=evidence.pk, kind=EVIDENCE_KIND, version=version, sha256=evidence.sha256)
    end = date.fromisoformat(body['planned_end'])
    first = f"{date.fromisoformat(body['signed_on']):%Y-%m}"
    coverage = BillingCoverage.objects.create(
        case=case, reference=body['reference'], version=1, customer=body['customer'], service=body['service'],
        contract=body['contract'], currency=body['currency'], amount_basis=BASIS, from_period=first,
        to_period=max(first, f'{end:%Y-%m}'), completeness=body['completeness'], evidence=evidence, actor=actor)
    event(actor, case, CREATED, coverage=coverage.pk, response=response.pk, evidence=evidence.pk,
          text='Billing record created automatically from the signed SOW.')
    bump(case)
    return coverage


def signed_responses():
    """Each project's latest recorded client signature that is its proposal's latest answer, newest first."""
    from apps.pmo.commercial_models import ClientResponse

    latest = {}
    for row in ClientResponse.objects.filter(kind='signed').select_related('revision__dossier__case').order_by('-pk'):
        case = row.revision.dossier.case
        if case.pk in latest or row.revision.responses.order_by('-pk').values_list('pk', flat=True).first() != row.pk:
            continue
        latest[case.pk] = row
    return list(latest.values())


def backfill(apply):
    """The projects with a signed PSL SOW and no billing record: [(case, response)]. With apply, each record is made (idempotent)."""
    from apps.pmo import sow_document

    out = []
    for response in signed_responses():
        case = response.revision.dossier.case
        if BillingCoverage.objects.filter(case=case).exists() or sow_document.for_version(response.document_version) is None:
            continue
        if apply:
            with transaction.atomic():
                if create(Case.objects.select_for_update().get(pk=case.pk), response) is None:
                    continue
        out.append((case, response))
    return out


def terms(coverage):
    """The signed-SOW terms of a record this service made, or None for a record a person registered (its reviewed terms apply)."""
    evidence = coverage.evidence
    if (evidence.kind != EVIDENCE_KIND or not evidence.source.startswith(SOURCE) or evidence.created_by_id != coverage.actor_id
            or hashlib.sha256(evidence.body.encode()).hexdigest() != evidence.sha256):
        return None
    try:
        value = json.loads(evidence.body)
    except ValueError:
        return None
    if (value.get('protocol') != PROTOCOL or evidence.source != SOURCE + str(value.get('response'))
            or [value.get(k) for k in ('contract', 'customer', 'currency')] != [coverage.contract, coverage.customer, coverage.currency]
            or coverage.amount_basis != BASIS):
        return None
    from apps.pmo.commercial_models import ClientResponse

    response = ClientResponse.objects.filter(pk=value['response'], kind='signed', revision__dossier__case_id=coverage.case_id,
                                             evidence_id=value['signature']['id'], evidence__sha256=value['signature']['sha256']).exists()
    made = Audit.objects.filter(case_id=coverage.case_id, action=CREATED, data__coverage=coverage.pk).exists()
    return value if response and made else None


def record(case):
    """The project's current billing record made from its signed SOW, with its terms: (coverage, terms), or (None, None)."""
    for coverage in BillingCoverage.objects.filter(case=case, evidence__source__startswith=SOURCE).select_related('evidence').order_by('-pk')[:3]:
        if BillingCoverage.objects.filter(case=case, reference=coverage.reference, version__gt=coverage.version).exists():
            continue
        value = terms(coverage)
        if value:
            return coverage, value
    return None, None


# Which milestones bill.

def bills(case, name):
    """Whether completing this milestone hands it to Finance (13 Dec 2026, design engineer: only billing milestones reach Finance).

    With a confirmed plan, a milestone reaches Finance only when the plan puts a billing stage on it, or a reviewed contract
    stage's completion rule names it. Without a confirmed plan every completed milestone still reaches Finance, as before."""
    from apps.policy.services import reference_values, resolve
    from apps.pmo.planning_revision import confirmed_milestones

    planned = confirmed_milestones(case)
    if not planned or any(row.name == name and row.billing_stage for row in planned):
        return True
    for stage in ('uat', 'completion'):
        rule = resolve(f'D12.{stage}_billing_predicate_ref', case)
        if rule.status == 'ACTIVE' and any(value.get('milestone_name') == name for value in reference_values(rule.configuration)):
            return True
    return False


def billing_handoffs(case):
    """Finance's milestone hand-offs that bill: a milestone the confirmed plan gives no billing stage is left out (one handed over
    before 13 Dec 2026 stays in its history)."""
    from apps.pmo.planning_revision import confirmed_milestones

    idle = [row.name for row in confirmed_milestones(case) if not row.billing_stage and not bills(case, row.name)]
    return Handoff.objects.filter(case=case).exclude(milestone__name__in=idle)


def stages(coverage, value):
    """Each billing stage of the signed SOW with where it stands: the planned milestone that bills it (None for the stage billed
    on signing, or before the plan places it), that milestone's planned end date, its completion and Finance's hand-off."""
    from apps.pmo.models import Milestone
    from apps.pmo.planning_revision import confirmed_milestones

    case = coverage.case
    planned = confirmed_milestones(case)
    start = planned_start(case)
    names = {m.name for m in planned}
    done = {m.name: m for m in Milestone.objects.filter(case=case, name__in=names)} if names else {}
    handoffs = {h.milestone_id: h for h in Handoff.objects.filter(case=case, milestone__in=done.values())} if done else {}
    used, rows = set(), []
    for stage in value['stages']:
        row = dict(stage, planned=None, plan_date=None, milestone=None, handoff=None)
        if stage['on_signing']:
            row['plan_date'] = _day(value['signed_on'])
        else:
            carrier = next((m for m in planned if m.pk not in used and m.billing_stage
                            and all(m.billing_stage.get(k) == stage[k] for k in ('name', 'percent', 'trigger'))), None)
            if carrier:
                used.add(carrier.pk)
                milestone = done.get(carrier.name)
                row.update(planned=carrier, plan_date=planned_end(start, carrier.end_week) if start else None, milestone=milestone,
                           handoff=handoffs.get(milestone.pk) if milestone else None)
        row['ready'] = stage['on_signing'] or row['handoff'] is not None
        rows.append(row)
    return rows


def position_for(coverage, handoff):
    """The stage an invoice start bills: the one billed on signing when no hand-off is given, else the stage on the hand-off's
    milestone. None for a record a person registered. Refused, in words, when there is no such stage."""
    value = terms(coverage)
    if value is None:
        return None
    rows = stages(coverage, value)
    if handoff is None:
        row = next((r for r in rows if r['on_signing']), None)
        if row is None:
            raise ValidationError('The signed SOW bills nothing on signing. Choose a completed milestone instead.')
        return row['position']
    row = next((r for r in rows if r['milestone'] and r['milestone'].pk == handoff.milestone_id), None)
    if row is None:
        raise ValidationError(f'“{handoff.milestone.name}” bills nothing in the signed SOW, so there is no invoice to prepare for it.')
    return row['position']


def obligation(case_id, coverage, position, replaces=None):
    """One obligation per billing stage of the signed SOW; a correction's replacement is its own, naming the voided issue."""
    identity = {'case': str(case_id), 'customer': coverage.customer, 'contract': coverage.contract, 'kind': KIND,
                'stage': position, 'usage': None}
    if replaces is not None:
        identity['replaces'] = replaces
    return _digest(identity)


# One billing stage's invoice: its preparation and due date.

def _snapshot(coverage, value, position, handoff, prepared_on, replaces=None):
    rows = stages(coverage, value)
    if not 0 <= position < len(rows):
        raise ValidationError('Choose a billing stage of the signed SOW.')
    row = rows[position]
    carrier = row['planned']
    start = planned_start(coverage.case)
    return {'implementation': IMPLEMENTATION, 'coverage': coverage.pk, 'coverage_version': coverage.version,
            'coverage_evidence_hash': coverage.evidence.sha256, 'stage': position,
            'stage_terms': {k: row[k] for k in ('name', 'percent', 'trigger', 'amount', 'on_signing')},
            'handoff': handoff.pk if handoff else None, 'handoff_payload_hash': _digest(handoff.payload) if handoff else None,
            'stage_milestone': row['milestone'].pk if row['milestone'] else None,
            'planned_milestone': {'id': carrier.pk, 'name': carrier.name, 'end_week': carrier.end_week} if carrier else None,
            'planned_start': start.isoformat() if start else None, 'plan_date': row['plan_date'].isoformat() if row['plan_date'] else None,
            'signed_on': value['signed_on'], 'prepared_on': prepared_on.isoformat(),
            **({'replaces': replaces} if replaces is not None else {})}


def _result(coverage, value, snapshot):
    stage = value['stages'][snapshot['stage']]
    expected = amounts(Decimal(value['total']), value['stages'])
    if any(Decimal(row['amount']) != calculated for row, calculated in zip(value['stages'], expected)):
        raise ValidationError('The stored billing stages do not reconcile to the signed price.')
    findings = []
    if snapshot['stage_terms'] != {k: stage[k] for k in ('name', 'percent', 'trigger', 'amount', 'on_signing')}:
        findings.append('The signed SOW’s billing stage changed; prepare the invoice again.')
    prepared = date.fromisoformat(snapshot['prepared_on'])
    plan = _day(snapshot['plan_date'])
    if stage['on_signing']:
        if snapshot['handoff'] is not None:
            findings.append(f'“{stage["name"]}” is billed on signing; it has no milestone hand-off.')
    elif snapshot['handoff'] is None or snapshot['stage_milestone'] is None:
        findings.append(f'“{stage["name"]}” bills when its milestone is complete; choose that milestone from Finance’s inbox.')
    # 'sent' is the historical stored basis for a date floored at issue.
    # Keep the stored key stable. A later copy does not move the due date.
    due = max(plan, prepared) if plan else prepared
    basis = 'signing' if stage['on_signing'] and plan >= prepared else 'planned_end' if plan and plan >= prepared else 'sent'
    return {'status': 'held' if findings else 'prepared', 'findings': findings,
            'lines': [{'stage': stage['name'], 'total': stage['amount']}], 'total': None if findings else stage['amount'],
            'currency': value['currency'],
            # The signed stage amount is the whole amount payable: no tax is added to it.
            'amount_basis': 'gross_including_tax', 'coverage_completeness': coverage.completeness, 'usage_completeness': None,
            'due_date': due.isoformat(), 'due_basis': basis,
            'invoice_issued': False, 'ledger_posted': False, 'cash_received': False, 'release_authorized': False}


@transaction.atomic
def prepare(actor, case_id, coverage_id, position, handoff_id, expected, *, replaces=None):
    """Finance's preparation of one billing stage's invoice: the signed amount and the due date from the plan.

    `replaces` (PSL's invoice rules, 14 Dec 2026): the voided issued invoice of this stage that a correction replaces."""
    from .billing import exact

    case = lock_case(actor, case_id, 'finance.billing.prepare', expected)
    require(actor, case, 'finance.read')
    coverage = exact(case, BillingCoverage, coverage_id)
    handoff = exact(case, Handoff, handoff_id) if handoff_id else None
    value = terms(coverage)
    if value is None:
        raise ValidationError('This billing record was not made from a signed SOW.')
    if replaces is not None:
        from .invoice_replacements import replaceable
        replaceable(case, coverage, position, replaces)
    snapshot = _snapshot(coverage, value, position, handoff, timezone.localdate(), replaces)
    result = _result(coverage, value, snapshot)
    key = _digest({'case': str(case.pk), 'kind': KIND, 'snapshot': snapshot})
    old = BillingPreparation.objects.filter(operation_key=key).first()
    if old:
        return old
    row = BillingPreparation.objects.create(case=case, coverage=coverage, handoff=handoff, kind=KIND, snapshot=snapshot,
                                            result=result, operation_key=key, actor=actor)
    event(actor, case, 'billing.prepared', preparation=row.pk, status=result['status'])
    bump(case)
    return row


def ensure_current(row):
    """The preparation still matches its record, stage and hand-off. Its due date stays the one worked out when it was prepared."""
    from .billing import coverage_current

    require(row.actor, row.case, 'finance.billing.prepare')
    require(row.actor, row.case, 'finance.read')
    coverage, snapshot = row.coverage, row.snapshot
    value = terms(coverage)
    if (value is None or snapshot.get('implementation') != IMPLEMENTATION or not coverage_current(coverage)
            or snapshot['coverage'] != coverage.pk or snapshot['coverage_evidence_hash'] != coverage.evidence.sha256
            or snapshot['handoff'] != row.handoff_id
            or (row.handoff_id and _digest(row.handoff.payload) != snapshot['handoff_payload_hash'])
            or not 0 <= snapshot['stage'] < len(value['stages']) or _result(coverage, value, snapshot) != row.result):
        raise ValidationError('Billing preparation is stale; rebuild against current exact evidence and policy')
    if row.result['status'] != 'prepared':
        raise ValidationError(row.result['findings'])


def due(invoice, issue=None):
    """The registered due date stays fixed when Finance later dispatches a copy."""
    issue = issue if issue is not None else InvoiceIssue.objects.filter(invoice=invoice).first()
    issued = timezone.localdate(issue.created_at) if issue else None
    if invoice.preparation.kind != KIND or issued is None:
        return invoice.due_date
    return max(invoice.due_date, issued) if invoice.due_date else issued


def invoices_by_stage(coverage, invoices):
    """The invoices of each billing stage of this record ({position: [invoice]}), from the invoices a reader may see."""
    out = {}
    for invoice in invoices:
        prep = invoice.preparation
        if prep.kind == KIND and prep.coverage_id == coverage.pk:
            out.setdefault(prep.snapshot['stage'], []).append(invoice)
    return out


def factory_step(work, kind, latest):
    """ACT06 and ACT08 of an invoice for a signed-SOW billing stage: match the hand-off, then prepare and draft."""
    from apps.finance import invoices

    case = work.case
    handoff = (Handoff.objects.select_related('milestone__evidence').get(case=case, pk=work.request['handoff'])
               if work.request.get('handoff') is not None else None)
    if handoff:
        if (handoff.payload['evidence_sha256'] != handoff.milestone.evidence.sha256
                or handoff.payload['evidence_id'] != handoff.milestone.evidence_id):
            raise ValidationError('Native PMO handoff/evidence mismatch')
        if latest.get('completion') and latest['completion'].pk != handoff.milestone.evidence_id:
            raise ValidationError('COMPLETION_SOURCE_CONFLICT: current completion evidence differs from the native PMO milestone; source-owned correction is required')
    if kind == 'ACT06':
        return {'handoff': handoff.pk if handoff else None, 'stage': work.request['position'],
                'completion_evidence': handoff.milestone.evidence_id if handoff else None, 'matched': True}
    p = prepare(work.execution_actor, case.pk, work.request['coverage'], work.request['position'],
                handoff.pk if handoff else None, case.revision)
    work.preparation = p
    if p.result['status'] != 'prepared':
        work.status = 'blocked'
        work.finding = '; '.join(p.result['findings'])[:300]
        return {'preparation': p.pk, 'blocked': True, 'finding': work.finding}
    ensure_current(p)
    case.refresh_from_db()
    i = invoices.draft(work.execution_actor, case.pk, p.pk, work.request['reference'], date.fromisoformat(p.result['due_date']), case.revision)
    work.invoice = i
    # PSL's invoice rules (14 Dec 2026): the stage's identity is declared with the draft (apps/finance/invoice_identity.py).
    from .invoice_identity import bind_stage
    bind_stage(work.execution_actor, i)
    case.refresh_from_db()
    return {'preparation': p.pk, 'invoice': i.pk, 'amount': i.payload['amount'], 'due_date': p.result['due_date']}


def on_signing(work):
    """True for invoice work on the stage billed on signing: it has no milestone, so no completion proof is asked for."""
    return work.request.get('stage') == KIND and work.request.get('handoff') is None


def required_kinds(work, kinds):
    """The sources the invoice work requires; the stage billed on signing rests on the signature, not on a milestone's completion."""
    if not on_signing(work):
        return list(kinds)
    from apps.core.evidence_access import INVOICE_MILESTONE_PROOF

    return [kind for kind in kinds if kind not in ('completion', INVOICE_MILESTONE_PROOF)]


def stage_sources(work, records):
    """A stage invoice reads its own milestone's completion, not the project's newest one: later milestones keep completing
    while an earlier stage is invoiced."""
    if work.request.get('stage') != KIND or work.request.get('handoff') is None:
        return records
    from apps.core.evidence_access import public_evidence

    handoff = Handoff.objects.select_related('milestone').get(pk=work.request['handoff'], case=work.case)
    own = list(public_evidence(Evidence.objects.filter(case=work.case, pk=handoff.milestone.evidence_id)))
    return own + [e for e in records if e.kind != 'completion']


def aging_kinds(work, kinds):
    """The sources whose age limit applies. A completed milestone is a lasting fact: a stage of the signed SOW may be invoiced any
    day after it, so its completion never goes stale."""
    if work.request.get('stage') != KIND:
        return list(kinds)
    return [kind for kind in kinds if kind != 'completion']


def stage_invoice(invoice):
    """(coverage terms, stage) of a signed-SOW stage invoice, or (None, None)."""
    prep = invoice.preparation
    if prep.kind != KIND:
        return None, None
    value = terms(prep.coverage)
    return (value, value['stages'][prep.snapshot['stage']]) if value else (None, None)


def latest_invoices(coverage):
    """Every invoice of this record's stages, newest first (for readers who see no invoice list of their own)."""
    from .invoice_numbers import with_register

    rows = Invoice.objects.filter(case=coverage.case, preparation__coverage=coverage, preparation__kind=KIND)
    return list(with_register(rows).select_related('preparation').order_by('-pk')[:40])
