"""The management accounts line's stations that people work (FL3 boards, 14 Dec 2026): Line up (send for review), Adjustments, Notes,
Balance sheet, Budget, Income breakdown and Publish. The factory's own steps (mapping, reviews, the report and its receipts) stay in
factory_accounting; this module holds what a person records, with who and when. Nothing is posted to QuickBooks. A figure the records do not
hold is None, never 0. A rule PSL has not set (statement layout, presentation units, budget owner, recipients, the allowed difference) is
named in `held` and never guessed."""
import json
import re
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.core.services import add_evidence, bump, event, lock_case
from apps.identity.services import require
from .models import AccountsStationRecord, FinanceAdjustment, FinanceBudget
from . import analysis, performance
from .rules import decimal, number

DEFINITION = 'finance-accounts/v1'
BUILT = ('lineup', 'adjustments', 'notes', 'balance', 'budget', 'breakdown')
# who may record each station: the case action that already guards the same record elsewhere in Finance
ACTION = {'lineup': 'finance.source', 'adjustments': 'finance.adjust', 'notes': 'finance.source', 'balance': 'finance.source',
          'budget': 'finance.budget', 'breakdown': 'finance.source', 'publish': 'document.publish'}
HELD = {
    'lineup': ['Accounting basis'],
    'adjustments': ['Allowed difference'],
    'notes': ['Presentation units, rounding', 'Sign convention for debit liabilities'],
    'balance': ['Statement layout', 'Equity treatment'],
    'budget': ['Budget owner', 'Percentage definitions'],
    'breakdown': ['Duplicate and extra-income rules'],
    'publish': ['Recipients and the accounting basis'],
}


def clean(value, what, limit=160, required=True):
    if not isinstance(value, str) or (required and not value.strip()) or len(value) > limit:
        raise ValidationError(f'{what}: write up to {limit} characters.')
    return value.strip()


def amount(value, what):
    """An exact decimal string, or None for a figure the person does not know (never 0)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return number(decimal(value.strip() if isinstance(value, str) else value))


def total(values):
    return None if not values or any(v is None for v in values) else number(sum((Decimal(v) for v in values), Decimal(0)))


def latest(work, station):
    return AccountsStationRecord.objects.filter(work=work, station=station).select_related('actor').order_by('-version').first()


def shown(record):
    if record is None:
        return None
    return {'version': record.version, 'data': record.data, 'by': record.actor.get_full_name() or record.actor.username, 'at': record.created_at}


def worked(work):
    """The work was lined up through these stations: only then does the factory wait for the Finance Lead's publish decision."""
    return AccountsStationRecord.objects.filter(work=work, station='lineup').exists()


def awaiting_publish(work):
    return worked(work) and not AccountsStationRecord.objects.filter(work=work, station='publish').exists()


def progress(work):
    """The stations that have a record (the line's station row)."""
    return set(AccountsStationRecord.objects.filter(work=work).values_list('station', flat=True))


def can(actor, work, station):
    try:
        require(actor, work.case, ACTION[station])
        return True
    except PermissionDenied:
        return False


def mapping_of(work):
    from apps.workflows import factory_accounting as native
    try:
        source = native.source_for(work)
        return source, native.current_run(work, source, 'mapping')
    except (ValidationError, PermissionDenied):
        return None, None


def notes_of(run):
    """One note per report line from the mapped rows: its total (None when any account in it has no known amount) and the accounts with no
    report line, which are never put anywhere."""
    groups, open_rows = {}, []
    for row in run.result['rows'] if run else []:
        line = row.get('report_line')
        if line is None or not str(line).strip():
            open_rows.append({'account': row['account'], 'amount': row['amount']})
            continue
        groups.setdefault(line, []).append(row['amount'])
    notes = [{'name': name, 'accounts': len(values), 'total': total(values), 'unknown': sum(v is None for v in values)} for name, values in sorted(groups.items())]
    return notes, open_rows


def adjustments_of(work, source, ids):
    """Every reporting adjustment on the source, the ones this work uses marked `selected`."""
    rows = []
    for adjustment in FinanceAdjustment.objects.filter(source=source).order_by('pk'):
        try:
            net = total([line['amount'] for line in adjustment.lines])
        except (KeyError, TypeError):
            net = None
        rows.append({'id': adjustment.pk, 'selected': adjustment.pk in ids, 'reference': adjustment.reference, 'kind': adjustment.kind, 'note': adjustment.note,
                     'lines': adjustment.lines, 'balances': net is not None and Decimal(net) == 0, 'net': net})
    return rows


def balance_of(data):
    parts = {key: total([row['amount'] for row in data.get(key, [])]) for key in ('assets', 'liabilities', 'equity')}
    other = total([parts['liabilities'], parts['equity']])
    gap = None if parts['assets'] is None or other is None else number(Decimal(parts['assets']) - Decimal(other))
    return {**parts, 'liabilities_and_equity': other, 'difference': gap}


def budget_of(record, notes, period):
    """The saved budget against the notes by name; a line with no matching note has no actual, never 0."""
    if record is None:
        return None
    budget = FinanceBudget.objects.filter(pk=record.data['budget']).first()
    if budget is None:
        return None
    rows = []
    actual = {n['name']: n['total'] for n in notes}
    for row in budget.rows:
        if row.get('scope') != 'company' or row.get('period') != period:
            continue
        have = actual.get(row['metric'])
        planned = row['amount']
        gap = None if have is None or planned is None else number(Decimal(have) - Decimal(planned))
        rows.append({'line': row['metric'], 'actual': have, 'budget': planned, 'difference': gap})
    return {'reference': budget.reference, 'version': budget.number, 'rows': rows, 'findings': budget.findings, 'approved': True,
            'rows_without_unit': sum(1 for r in budget.rows if r.get('scope') == 'bu' and not r.get('bu'))}


def breakdown_of(data):
    rows = {}
    for row in data.get('rows', []):
        rows[row['client']] = rows.get(row['client'], []) + [row['amount']]
    result = [{'client': client, 'amount': total(values)} for client, values in rows.items()]
    return {'rows': result, 'total': total([r['amount'] for r in result]), 'moves': data.get('moves', [])}


def read(actor, work, observed=None):
    source, run = mapping_of(work)
    notes, open_rows = notes_of(run)
    period = run.result['period'] if run else None
    current = AccountsStationRecord.objects.filter(work=work).select_related('actor').order_by('station', '-version').distinct('station')
    versions = {record.station: record for record in current}
    records = {s: versions.get(s) for s in (*BUILT, 'publish')}
    lineup = records['lineup']
    ids = records['adjustments'].data['adjustment_ids'] if records['adjustments'] else []
    if source is not None and not ids:
        from apps.workflows import factory_accounting as native
        try:
            ids = native.inputs(work)['adjustment_ids']
        except ValidationError:
            ids = []
    balance = records['balance'].data if records['balance'] else None
    breakdown = records['breakdown'].data if records['breakdown'] else None
    state = (observed or {}).get('state') or {}
    reviews = state.get('reviews') or []
    reviewed = bool(reviews) and all(r['review']['valid'] for r in reviews)
    missing = [s for s in BUILT if s != 'lineup' and records[s] is None]
    why = ('Save every station before publishing. Still needed · ' +
           ', '.join(dict(AccountsStationRecord.STATIONS)[s] for s in missing) + '.' if missing else
           None if reviewed and state.get('document') else 'Every review must be approved and the report drafted first.')
    return {
        'worked': bool(lineup), 'records': {s: shown(r) for s, r in records.items()},
        'can': {s: can(actor, work, s) for s in ACTION}, 'held': HELD,
        'accounting_basis': source.accounting_basis if source else None, 'period': period,
        'unmatched': open_rows, 'mapped_rows': len(run.result['rows']) if run else None,
        'report_lines': sorted({r['report_line'] for r in run.result['rows'] if r.get('report_line')}) if run else [],
        'notes': notes, 'adjustments': adjustments_of(work, source, ids) if source else [],
        'available_adjustments': list(FinanceAdjustment.objects.filter(source=source).order_by('pk').values_list('pk', flat=True)) if source else [],
        'balance': balance_of(balance) if balance else None,
        'budget': budget_of(records['budget'], notes, period), 'breakdown': breakdown_of(breakdown) if breakdown else None,
        'publish_ready': why is None, 'publish_why_not': why,
    }


def stopped(work):
    return work.cancel_requested or work.status in ('verified', 'cancelled', 'followup_needed')


def start(actor, work_id, station):
    from apps.workflows.models import FactoryWork
    work = FactoryWork.objects.select_for_update(of=('self',)).select_related('case', 'source_head').get(pk=work_id, definition=DEFINITION)
    if stopped(work):
        raise ValidationError('This work is stopped.')
    case = lock_case(actor, work.case_id, ACTION[station])
    return work, case


def put(work, case, actor, station, expected, data, **facts):
    """Appends the next version; `expected` is the version the person was looking at (0 for none)."""
    top = AccountsStationRecord.objects.filter(work=work, station=station).aggregate(v=Max('version'))['v'] or 0
    if top != expected:
        raise ValidationError('STALE_VERSION: this station was saved by someone else; refresh the page.')
    record = AccountsStationRecord.objects.create(work=work, station=station, version=top + 1, data=data, actor=actor)
    event(actor, case, f'finance.accounts_station_{station}', work=work.pk, record=record.pk, version=record.version, ledger_posted=False, **facts)
    case.refresh_from_db(fields=['revision'])
    bump(case)
    return record


def wake(work):
    from apps.workflows.factory_progress import wake_waiting
    work.revision += 1
    work.save(update_fields=['revision', 'updated_at'])
    wake_waiting(work.pk)


@transaction.atomic
def send_for_review(actor, work_id, expected_version, expected_revision, choices):
    """Line up: the person's choice for each account with no report line (a report line, or left open for the reviewer), then the work goes
    to the Finance reviewer. The approved mapping in Setup does not change."""
    work, case = start(actor, work_id, 'lineup')
    if work.revision != expected_revision:
        raise ValidationError('STALE_VERSION: accounting work changed; refresh the page.')
    _, run = mapping_of(work)
    if run is None:
        raise ValidationError('Chidi has not finished lining up the accounts.')
    lines = {r['report_line'] for r in run.result['rows'] if r.get('report_line')}
    _, open_rows = notes_of(run)
    accounts = {r['account'] for r in open_rows}
    if not isinstance(choices, list) or {c.get('account') for c in choices if isinstance(c, dict)} != accounts or len(choices) != len(accounts):
        raise ValidationError('Choose a report line, or leave it open for the reviewer, for every account with no report line.')
    data = []
    for c in choices:
        line = c.get('report_line')
        if line is not None and line not in lines:
            raise ValidationError('Choose a report line the approved mapping already has.')
        data.append({'account': c['account'], 'report_line': line})
    record = put(work, case, actor, 'lineup', expected_version, {'choices': data}, open=sum(c['report_line'] is None for c in data))
    wake(work)
    return record


def adjustment_rows(case, actor, source, new):
    """New reporting adjustments the person adds, each with the schedule or invoice behind it, through the Finance service that checks them."""
    made = []
    for row in new:
        reference = clean(row.get('reference'), 'Adjustment name', 100)
        why = clean(row.get('why'), 'What is behind it', 2000)
        lines = [{'account': clean(line.get('account'), 'Account', 100), 'amount': number(decimal(line.get('amount')))} for line in row.get('lines', [])]
        evidence = add_evidence(actor, case.pk, 'finance_adjustment', why, f'psl:accounts-station-adjustment/{reference}', case.revision)
        case.refresh_from_db(fields=['revision'])
        made.append(analysis.adjustment(actor, case.pk, source.pk, reference, row.get('kind'), lines, evidence.pk, why, case.revision).pk)
        case.refresh_from_db(fields=['revision'])
    return made


@transaction.atomic
def save(actor, work_id, station, expected_version, payload):
    """Record the Adjustments, Notes, Balance sheet, Budget or Income breakdown station. What the factory or the mapping knows is computed
    here; the client's figures are used only where the person is the source (the balance sheet lines, the breakdown rows, the movements)."""
    if station not in BUILT[1:]:
        raise ValidationError('Choose one of the accounts stations.')
    work, case = start(actor, work_id, station)
    if not worked(work):
        raise ValidationError('Send the accounts for review first.')
    source, run = mapping_of(work)
    if source is None or run is None:
        raise ValidationError('Chidi has not finished lining up the accounts.')
    if station == 'adjustments':
        from apps.workflows import factory_accounting as native
        ids = list(payload['adjustment_ids'])
        ids += adjustment_rows(case, actor, source, payload.get('new', []))
        if len(set(ids)) != len(ids) or FinanceAdjustment.objects.filter(source=source, pk__in=ids).count() != len(ids):
            raise ValidationError('Choose reporting adjustments that belong to this source.')
        if sorted(ids) != native.inputs(work)['adjustment_ids']:
            work = native.recheck(actor, work.pk, work.revision, source.pk, ids, 'Adjustments changed at the Adjustments station')
        moves = [{'label': clean(m.get('label'), 'Movement', 160), 'change': amount(m.get('change'), 'Movement'),
                  'reason': clean(m.get('reason', ''), 'Reason', 2000, required=False)} for m in payload.get('movements', [])]
        data = {'adjustment_ids': sorted(ids), 'movements': moves}
    elif station == 'notes':
        notes, open_rows = notes_of(run)
        data = {'notes': notes, 'unmatched': open_rows, 'remark': clean(payload.get('remark', ''), 'Remark', 2000, required=False)}
    elif station == 'balance':
        data = {}
        for key in ('assets', 'liabilities', 'equity'):
            data[key] = [{'label': clean(r.get('label'), 'Line', 160), 'amount': amount(r.get('amount'), r.get('label'))} for r in payload.get(key, [])]
        if not any(data.values()):
            raise ValidationError('Add at least one line to the balance sheet.')
    elif station == 'budget':
        text, approval = payload['file_text'], clean(payload.get('approval'), 'Approval of this budget version', 2000)
        reference = clean(payload.get('reference'), 'Budget version', 100)
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}', reference):
            raise ValidationError('Name the budget version with letters, numbers, dots, dashes or colons.')
        evidence = add_evidence(actor, case.pk, 'finance_budget', text, f'psl:accounts-station-budget/{reference}', case.revision)
        approved = add_evidence(actor, case.pk, 'finance_budget_approval', approval, f'psl:accounts-station-budget-approval/{reference}', case.revision + 1)
        case.refresh_from_db(fields=['revision'])
        budget = performance.capture_budget(actor, case.pk, reference, 'monthly', timezone.now(), payload['completeness'], evidence.pk, approved.pk,
                                            case.revision, accounting_basis=source.accounting_basis or None)
        data = {'budget': budget.pk, 'reference': reference}
    else:
        rows = [{'client': clean(r.get('client') or NO_CLIENT, 'Client', 160), 'amount': amount(r.get('amount'), 'Income')} for r in payload.get('rows', [])]
        moves = []
        for m in payload.get('moves', []):
            if m.get('kind') not in ('moved', 'reclassified'):
                raise ValidationError('Extra income is not added here. It needs its own approval.')
            moves.append({'to': clean(m.get('to'), 'Client', 160), 'amount': number(decimal(m.get('amount'))), 'kind': m['kind'],
                          'why': clean(m.get('why'), 'Why', 2000)})
        if not rows:
            raise ValidationError('Add at least one income row.')
        data = {'rows': apply_moves(rows, moves), 'moves': moves, 'trial_balance_income': amount(payload.get('trial_balance_income'), 'Income in the trial balance')}
    return put(work, case, actor, station, expected_version, data)


NO_CLIENT = 'No client yet'


def apply_moves(rows, moves):
    """A move takes the amount out of "No client yet" and puts it on the named client: the total never changes, so nothing is added."""
    rows = [dict(r) for r in rows]
    for m in moves:
        gap = next((r for r in rows if r['client'] == NO_CLIENT and r['amount'] is not None), None)
        if gap is None or Decimal(gap['amount']) < Decimal(m['amount']):
            raise ValidationError('A move can only take what is still under “No client yet”.')
        gap['amount'] = number(Decimal(gap['amount']) - Decimal(m['amount']))
        target = next((r for r in rows if r['client'] == m['to']), None)
        if target is None:
            rows.append({'client': m['to'], 'amount': m['amount']})
        elif target['amount'] is None:
            raise ValidationError('That client’s income is not known yet; a move cannot be added to it.')
        else:
            target['amount'] = number(Decimal(target['amount']) + Decimal(m['amount']))
    return [r for r in rows if not (r['client'] == NO_CLIENT and r['amount'] is not None and Decimal(r['amount']) == 0)]


@transaction.atomic
def publish(actor, work_id, expected_version, expected_revision, observed):
    """The Finance Lead's decision to publish. The factory then sends the PDF and checks every receipt."""
    work, case = start(actor, work_id, 'publish')
    if work.revision != expected_revision:
        raise ValidationError('STALE_VERSION: accounting work changed; refresh the page.')
    if not worked(work):
        raise ValidationError('Send the accounts for review first.')
    now = read(actor, work, observed)
    if not now['publish_ready']:
        raise ValidationError(now['publish_why_not'])
    record = put(work, case, actor, 'publish', expected_version, {'published': True})
    wake(work)
    return record
