"""Company-book evidence that feeds the existing Finance reports.

The application already owns one protected Intuit grant per organisation.
A report can use it only at that organisation's home, in a Finance Lead's
own scope. Reading the books does not approve a mapping or change an input.
"""
import logging
from datetime import date
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from adapters import case_uploads, quickbooks_close as adapter, quickbooks_movements, quickbooks_reports as qb
from apps.core.models import Case
from apps.core.read_observation import observed_value
from apps.core.services import event
from apps.documents.contracts import digest
from apps.identity.factory_access import finance_lead_membership
from . import intuit_connection as conn, ledger_layout, ledger_schedules as schedules, month_finished, report_inputs as inputs, revenue
from .report_calculations import money
from .report_models import ReportLedgerLayout, ReportLedgerReading, ReportLedgerSource, ReportPreparation

logger = logging.getLogger(__name__)
LANES = dict(accounts='company', units='company', receivables='receivables', forecast='forecast')
ERRORS = {
    'reconnect':'Ask an Admin to reconnect the company, then refresh the books.',
    'not_permitted':'The company did not allow this read. Ask an Admin to check access.',
    'rate_limit':'The accounting service is busy. Refresh the books later.',
    'period_mismatch':'The dates returned do not match this close. Check the month before refreshing.',
    'wrong_currency':'The records are not in naira. Ask Finance for the converted schedule and rate evidence.',
    'wrong_basis':'The accounts did not come back on an accrual basis. Check the company settings.',
    'unknown_account':'Some accounts do not match the chart. Check the account list before using the totals.',
    'invalid_amount':'Check the missing amount, sign or precision in the accounting records.',
    'no_data':'No statement was available for this period. Check the dates and the posted entries.',
    'unbalanced':'The trial balance does not reconcile. Check the debit and credit totals.',
    'monthly_difference':'The monthly amounts do not add up to the year total. Check the income statement.',
    'ledger_difference':'At least one income statement account differs from the trial balance. Check the postings.',
    'future_period':'These dates have not closed. Check later or supply a dated planning schedule.',
    'capacity':'The chart is larger than the accounting reader can verify in one pass. Use a checked schedule.',
    'partial':'Some records changed or are missing from the read. Refresh before using the totals.',
    'unavailable':'The books could not be verified. Refresh the records or supply the checked schedules.',
}


def company_key(cfg):
    return digest(['finance-company/1', cfg['tenant'], cfg['synthetic'], cfg['environment'], cfg['realm']])


def company_home(actor):
    cfg = conn.options()
    if not conn.ready(cfg):
        return None
    try:
        home = conn.home_for(cfg)
        grant(actor,home)
        return home
    except (PermissionDenied,ValidationError):
        return None


def grant(actor, case, *, lock=False):
    cfg = conn.options()
    if ((case.tenant, case.synthetic) != (cfg['tenant'],cfg['synthetic']) or
            not conn.ready(cfg) or not actor.is_authenticated or not finance_lead_membership(actor,case) or
            conn.home_for(cfg).pk != case.pk):
        raise PermissionDenied
    cfg, row = conn.managed_row(case, cfg, lock=lock)
    return cfg, row, grant_tag(case, row)


def grant_tag(case, row):
    return _tag(case, row.configuration, row.generation)


def _tag(case, configuration, generation):
    return digest(['finance-ledger/1', str(case.pk), configuration, str(generation)])


def company_grants(case, cfg):
    """Reading identities only. These never authorise a new provider request."""
    company = company_key(cfg)
    configuration = conn.fingerprint(cfg)
    current = conn.IntuitConnection.objects.filter(home=case).values_list('generation', flat=True).first()
    tags = {_tag(case, configuration, current)} if current else set()
    actions = ('finance.intuit_connected', 'finance.intuit_disconnected')
    for consent in case.audit.filter(action__in=actions).values_list('data', flat=True):
        if consent.get('company') == company:
            tags.add(consent['grant'])
        elif 'company' not in consent and consent.get('generation'):
            # Older events only logged the generation. Rebuild the exact
            # configuration-bound tag, never assume the case identifies a realm.
            tags.add(_tag(case, configuration, consent['generation']))
    return tags


def latest(case, period, kind):
    return ReportLedgerReading.objects.filter(case=case,period=period,lane=LANES[kind]).order_by('-pk').first()


def layout_for(case, cfg):
    return ReportLedgerLayout.objects.filter(case=case,company=company_key(cfg)).order_by('-pk').first()


def fingerprint(case, period, lane, tag, payload):
    return digest(['finance-ledger-read/1',str(case.pk),period,lane,tag,payload])


def usable(read, tag):
    return bool(read and read.grant == tag and 'error' not in read.payload and
                read.fingerprint == fingerprint(read.case,read.period,read.lane,tag,read.payload))


def inspect_current(actor, case, period, kind):
    # A page asks this once per read; commands and workers are outside the memo, and the locking `grant` is never remembered.
    return observed_value(('ledger-current', actor.pk, case.pk, period, kind), lambda: _inspect_current(actor, case, period, kind))


def _inspect_current(actor, case, period, kind):
    try:
        cfg, _, tag = grant(actor,case)
    except (PermissionDenied,ValidationError):
        return None
    return cfg, tag, latest(case,period,kind)


def current_today(read, tag):
    today = timezone.now().astimezone(revenue.ZONE).date()
    return bool(usable(read, tag) and read.created_at.astimezone(revenue.ZONE).date() == today)


def needs_check(actor, case, period, kind):
    """A waiting run may predate a grant, today's posting date or a recovery."""
    current = inspect_current(actor, case, period, kind)
    return bool(current and not current_today(current[2], current[1]))


def _connected(cfg):
    """An Intuit outage while renewing access is not a reason to send anyone to an Admin."""
    row = conn.IntuitConnection.objects.filter(home=conn.home_for(cfg)).first()
    return conn.live_status(row, cfg) == 'connected'


def obtain(job):
    """No DB lock over an Intuit request. A superseded worker cannot publish a reply. Returns why the books could not be read.

    A press of "Prepare the draft" never stores a failed read over a usable one: the other reports go on working from that."""
    current = inspect_current(job.actor,job.case,job.period,job.kind)
    if not current:
        return
    cfg, tag, previous = current
    refresh = bool(job.findings.get('refresh_books'))
    today = timezone.now().astimezone(revenue.ZONE).date()
    if not refresh and current_today(previous, tag):
        return
    lane = LANES[job.kind]
    try:
        _, row, before = grant(job.actor,job.case)
        if before != tag:
            return
        token = conn.access_token(job.case,cfg,str(row.generation))
        company = (cfg['environment'], cfg['realm'])
        if lane == 'receivables':
            result = quickbooks_movements.capture(company, token, tag, job.period, today)
        else:
            result = adapter.capture(company, token, job.period, lane, today)
    except (qb.Unavailable, ValidationError) as exc:
        reason = str(exc) if isinstance(exc,qb.Unavailable) else 'unavailable' if _connected(cfg) else 'reconnect'
        result = {'error':reason if reason in ERRORS else 'unavailable'}
    with transaction.atomic():
        home = Case.objects.select_for_update().get(pk=job.case_id)
        owner = ReportPreparation.objects.select_for_update(of=('self',)).select_related('actor').filter(
            pk=job.pk,revision=job.revision,state='running',actor_id=job.actor_id).first()
        if not owner:
            return
        try:
            _, _, after = grant(owner.actor,home,lock=True)
        except (PermissionDenied,ValidationError):
            after = None
        if tag != after or latest(home,job.period,job.kind) != previous:
            event(job.actor,home,'finance.ledger_read_discarded',period=job.period,report=job.kind)
            return
        if 'error' in result and 'draft' in job.findings and usable(previous,tag):
            event(job.actor,home,'finance.ledger_read_failed',report=job.kind,period=job.period,reading=None,
                  error=result['error'])
            return result['error']
        signature = fingerprint(home,job.period,lane,tag,result)
        read = ReportLedgerReading.objects.create(case=home,actor=job.actor,period=job.period,
            lane=lane,grant=tag,fingerprint=signature,payload=result)
        event(job.actor,home,'finance.ledger_read_failed' if 'error' in result else 'finance.ledger_read',
              report=job.kind,period=job.period,reading=read.pk,signature=signature,
              through=result.get('through'),error=result.get('error'))
    if 'error' in result:
        return result['error']
    if lane == 'company':
        # 18 Dec 2026: Chidi makes the month's starting records for the Finance lines from this read. They never stop the report.
        from . import month_books
        try:
            month_books.after_read(job.actor,home,job.period)
        except Exception:  # noqa: BLE001 - the report preparation that read the books goes on; the hub offers the records again
            logger.warning('Starting records from read %s were not made',read.pk,exc_info=True)


def import_template(actor, case, file):
    if not file.name.lower().endswith('.xlsx'):
        raise ValidationError('Choose the original management workbook (.xlsx).')
    grant(actor,case)
    raw = file.read(case_uploads.LIMIT+1)
    if not 0 < len(raw) <= case_uploads.LIMIT:
        raise ValidationError('Choose the April reference workbook up to 5 MB.')
    index = ledger_layout.extract(raw)
    with transaction.atomic():
        home = Case.objects.select_for_update().get(pk=case.pk)
        cfg, _, _ = grant(actor,home,lock=True)
        return ledger_layout.register(home, company_key(cfg),index,actor)


def existing_sources(active):
    ids = [b.pk for b in active.values() if b]
    if not ids:
        return {}
    return {r.batch.source:r for r in ReportLedgerSource.objects.filter(batch_id__in=ids)
            .select_related('reading','batch')}


def answers_more(one, two, source):
    """The later read says something about these figures the earlier one could not: an item now read, or a check that now fails or no
    longer does. What was made from the earlier read is then behind, although no amount moved."""
    if schedules.ISSUES.get(source, set()) & (set(one.get('issues') or ()) - set(two.get('issues') or ())):
        return True
    before, after = (p.get('controls', {}).get('checks', {}) for p in (one, two))
    return any((after.get(k) is False and before.get(k) is not False) or (before.get(k) is False and after.get(k) is True)
               for k in schedules.CHECKS.get(source, ()))


def unchanged(before, after, source):
    """A later read holding the same money leaves what was made from an earlier one current (as the ledger approval does)."""
    if before.fingerprint == after.fingerprint:
        return True
    one, two = before.payload, after.payload
    if (before.grant != after.grant or 'error' in one or 'error' in two or not two.get('complete')
            or not month_finished.same(one, two) or answers_more(one, two, source)):
        return False
    first, second = (p.get('controls', {}).get('values', {}) for p in (one, two))
    if any(first[k] is not None and second[k] is not None and Decimal(first[k]) != Decimal(second[k]) for k in first.keys() & second.keys()):
        return False
    return source != 'sales' or one.get('sales') == two.get('sales')


def linkage(case, period, kind, active):
    """Invalidate a pending decision when a checked source has changed.

    A reviewed copy survives disconnection as a dated business record.
    New source decisions always need active consent. No live GET from a view.
    """
    links = existing_sources(active)
    if not links:
        return {}, None, {}
    last = latest(case,period,kind)
    marker = last.fingerprint if last else None
    current = dict.fromkeys(links, marker)   # the reading each schedule must come from to be used
    if last and kind in ('accounts','units'):
        current = {s: l.reading.fingerprint if unchanged(l.reading, last, s) else marker for s,l in links.items()}
        if all(current[s] == l.reading.fingerprint for s,l in links.items()):
            marker = max(links.values(), key=lambda l: l.reading_id).reading.fingerprint
    return links, [marker,sorted((s,l.pk,l.reading.fingerprint) for s,l in links.items())], current



def previous_choices(case,period,grant_tag,sources):
    rows = ReportLedgerSource.objects.filter(batch__case=case,batch__source__in=sources,
        batch__period__lte=period,reading__grant=grant_tag).order_by('batch__source','-batch__period','-pk')
    choices = {}
    for source,values in rows.values_list('batch__source','selection').distinct('batch__source'):
        choices[source] = {item['ref']:item for item in values}
    return choices


def receivables_advice(counts, start, end):
    """What Finance adds for the receivables report, beside what QuickBooks holds. A count that was not read is said, never shown as 0."""
    from .report_gaps import months_text
    month, last = months_text([start[:7]]), date.fromisoformat(end)
    day = f'{last.day} {last:%B %Y}'

    def many(key, one):
        found = counts[key]
        return f"{found or 'no'} {one}{'' if found == 1 else 's'}"

    if 'Invoice' not in counts:
        bills = f"I couldn't read how many customer invoices QuickBooks has for {month}. "
    else:
        bills = f"QuickBooks has {many('Invoice', 'customer invoice')} for {month}. "
        if not counts['Invoice']:
            bills += "That doesn't mean nobody owes money. "
    if 'ageRows' not in counts:
        bills += "I couldn't read its list of unpaid customer entries. "
    elif counts['ageRows']:
        bills += f"Its list of what customers owe at {day} has {many('ageRows', 'line')}, and I have only that number, not the details. "
    else:
        bills += f'Its list of what customers owe at {day} is empty. '
    if 'Payment' in counts and 'CreditMemo' in counts:
        paid = (f"QuickBooks has {many('Payment', 'customer payment')} and {many('CreditMemo', 'credit note')} for {month}, "
                "but I can't see which invoice each one belongs to. ")
    else:
        paid = f"I couldn't read all the customer payments and credit notes QuickBooks has for {month}. "
    return {
        'control': 'Choose only the accounts that hold what customers owe. Leave out staff loans and other balances.',
        'bills': bills + (f'Add every invoice still unpaid at {day}, old or new, once each, with the customer, invoice number, amount and '
                          'due date.'),
        'settlements': paid + 'Add each payment, correction and amount of tax a customer held back, against its invoice.',
    }


def advice(read, kind):
    data = read.payload
    counts = data['counts']
    start, end = data['start'], data['through']
    if kind in ('accounts','units'):
        monthly = monthly_summary(data)
        uncovered = ', '.join(row['month'] for row in monthly if row['sales'] is None or row.get('note'))
        messages = {
            'sales': (f"I matched {counts['profit']} income and expense rows to the trial balance. "
                      "Supply the customer and product split of earned sales, including reviewed fees. "
                      "Do not add the posted income to those same sales."),
            'costs': 'Review the monthly expenses and other income below. Check the classification and any shared costs.',
            'pay': 'Ask HR for monthly team totals separating net pay, deductions, pensions and allowances. '
                   'Reconcile those amounts to the staff costs in the books.',
            'split': 'Provide monthly shares for each shared cost pool. The shares must add back to the full cost.',
            'position': 'Review opening and closing accounts, including prior profit, cash and placements.',
            'cash': 'Confirm cash adjustments for tax paid, purchases, disposals and investment or financing changes. '
                    'A change in an asset balance alone does not prove a cash payment.',
            'budget': ('No budget was returned. Supply the approved monthly targets for the year.'
                       if counts.get('Budget')==0 else 'Confirm the approved monthly targets for the year.'),
        }
        if data.get('sales'):
            messages['sales'] = (f"I reconciled {len(data['sales'])} sales postings by account and month. "
                                 "Review the customer, product, unit and date earned in the sales sheet or "
                                 "provide the adjusted sales file. Count each sale once.")
        if uncovered:
            messages['sales'] += (f" No posted sales were found for {uncovered}. "
                                  "Check unposted fees and journal entries before closing.")
        if kind == 'units' and counts.get('classified') == 0:
            messages['sales'] += ' No journal lines this month identify a business unit. Include the approved team for each sale.'
        return messages
    if kind=='receivables':
        return receivables_advice(counts, start, end)
    return {
        'banks': f'Review bank balances at {end}. Include only money available to spend at the start of the plan.',
        'plan': 'Provide expected amounts and dates for five months, including spending and payments already made. '
                'Link customer collections to the prior approved receivables. Past cash flow is not a forecast.',
    }


def pin(read, layout, active, past, maps):
    return digest(['finance-ledger-review/2',read.pk,read.fingerprint,layout.pk if layout else None,
                   {s:b.pk if b else None for s,b in active.items()},past,maps])


def control_summary(data):
    """The displayed amounts stay inside the authorised company view."""
    controls = data.get('controls',{})
    checks = controls.get('checks',{})
    if not checks:
        return []
    labels = dict(balanced='balance sheet totals',assets='assets',banks='bank balances',
                  result='balance sheet earnings',earnings='cash flow earnings',
                  movement='cash movements',bridge='opening to closing cash',
                  opening='opening bank balances',closing='closing bank balances')
    broken = [labels[k] for k,v in checks.items() if v is False]
    unknown = [labels[k] for k,v in checks.items() if v is None]
    messages = [f"{sum(v is True for v in checks.values())} of {len(checks)} balance sheet and cash flow checks agree."]
    if broken:
        messages.append("Differences to investigate before signing off: "+', '.join(broken)+'.')
    if unknown:
        messages.append("No comparable amount for "+', '.join(unknown)+'.')
    amounts = controls.get('values',{})
    def show(key):
        v = amounts.get(key)
        return 'unavailable' if v is None else f"₦{Decimal(v):,.2f}"
    if 'assets' in amounts:
        messages.append(f"Total assets {show('assets')}. Liabilities and equity {show('other_side')}.")
    if 'opening' in amounts:
        messages.append(f"Bank cash since 1 January: opening {show('opening')}, operations {show('operating')}, "
                        f"investing {show('investing')}, financing {show('financing')}, closing {show('closing')}. "
                        "Check any placements separately. This is past cash, not a forecast.")
    return messages


def sales_lines(items, period, earned):
    """Explain this month's posted amounts by reference line, outside the recognised-sales total."""
    from .generation import label
    index = int(period[5:])-1
    by_line = {}
    for item in items:
        if item['category'] != 'Income' or not item['months']:
            continue
        code = ledger_layout.INCOME_ROWS.get(item['template'])
        if code in inputs.SALES:
            by_line.setdefault(code,[]).append(item)

    result = []
    for number,code in inputs.NOTES.items():
        if code not in inputs.SALES:
            continue
        rows = by_line.get(code,[])
        values = [r['months'][index] for r in rows if len(r['months']) > index]
        posted = -sum(Decimal(v) for v in values) if values and None not in values else None
        detail = earned.get(code) if earned else None
        delta = posted-detail if posted is not None and detail is not None else None
        name = {'pos_finance':'POS financing'}.get(code,label(code))
        result.append(dict(title=name,code=code,notes=number,template=rows[0]['template'] if len(rows)==1 else None,
                           posted=money(posted),earned=money(detail),difference=money(delta)))
    return result


def present(actor, case, period, kind, active, *, earned=None):
    current = inspect_current(actor,case,period,kind)
    if not current:
        return None
    cfg, tag, read = current
    if not read or read.grant != tag:
        return dict(state='pending',message='Prepare the report to read the connected company records.')
    if not usable(read,tag):
        return dict(state='failed',message=ERRORS.get(read.payload.get('error'),ERRORS['unavailable']))
    layout = layout_for(case,cfg)
    prior = previous_choices(case,period,tag,schedules.SOURCES[kind])
    from .report_gaps import year_rules
    maps, pools = year_rules(case, period) if 'costs' in schedules.SOURCES[kind] else ({}, {})
    items = schedules.projection(read,layout,kind,prior,maps=maps.get(period),pools=pools.get(period))
    data = read.payload
    totals = data['counts']
    status = (f"Checked {totals['trial']} trial balance accounts through {data['through']}. "
              "The figures are in naira and use accrual accounting.")
    if not data['complete']:
        status += ' This period is still open. Review the figures again after the close.'
    if data['issues']:
        status += ' Some supporting counts are unavailable. They are not treated as zero.'
    summaries = []
    if 'JournalEntry' in totals:
        summaries.append(f"{totals['JournalEntry']} journal entries in {data['start'][:7]}.")
    if 'lines' in totals:
        summaries.append(f"{totals['lines']} journal lines. {totals['customer']} identify a customer and "
                         f"{totals['classified']} have a class or department.")
    if 'profit' in totals:
        summaries.append(f"{totals['profit']} income and expense accounts reconciled by month.")
    summaries.extend(control_summary(data))
    if kind == 'receivables' and 'movement_marks' in data:
        available = len(data['movement_marks'])
        summaries.append(f'I verified the movement lists for {available} of {len(items)} possible accounts. '
                         'Select the accounts that track customer debt. The draft compares entries only '
                         'when all selected accounts have verified details.')
    if all(k in totals for k in ('Deposit','Purchase','Transfer')):
        summaries.append(f"{totals['Deposit']} deposits, {totals['Purchase']} purchases and "
                         f"{totals['Transfer']} transfers recorded separately in {data['start'][:7]}. "
                         "Journal entries are checked separately.")
    conflicts = [str(r['template']) for r in items if r['source']=='position'
                 and r['category']=='Long Term Liability' and r['template'] in (85,86)]
    if conflicts:
        summaries.append("Review Trial Balance rows "+', '.join(conflicts)+
                         ". The reference shows equity and the books show debt. Check the reclassification evidence.")
    if kind in ('accounts','units') and layout:
        linked = sum(bool(r['template']) for r in items)
        changes = sum(r['comparison']=='different' for r in items)
        summaries.append(f"{linked} accounts in this view match the workbook by account number.")
        if changes:
            summaries.append(f"{changes} balances differ from the April reference. Check any later adjustments before use.")
    detail = []
    if kind in ('accounts','units') and layout:
        detail = sales_lines(items,period,earned)
        unassigned = sum(1 for item in items if item['category']=='Income'
                         and ledger_layout.INCOME_ROWS.get(item['template']) not in inputs.SALES)
        if unassigned:
            summaries.append(f"{unassigned} income accounts have no unique reference line. "
                             "Check the account numbers before comparing the split.")
    reviews = existing_sources(active)
    def reviewed_from(source):
        if source not in reviews:
            return False
        older = reviews[source].reading
        return unchanged(older, read, source) if kind in ('accounts','units') else older.fingerprint == read.fingerprint
    extra = {}
    if kind in ('accounts','units') and layout and (data.get('sales') or 'sales' in data['issues']):
        from . import ledger_sales
        accepted = reviewed_from('sales')
        sheet = ledger_sales.Review(read,layout,ledger_sales.carry(read),active.get('sales'))
        extra['sales_review'] = sheet.preview(accepted)
    return dict(**extra,state='ready',message=status,through=data['through'],observed=read.created_at.isoformat(),
        reading=read.pk,pin=pin(read,layout,active,prior,(maps, pools)),complete=data['complete'],has_layout=bool(layout),
        summaries=summaries,rows=items,amounts=monthly_summary(data),income_lines=detail,
        schedules=[dict(source=s, title=inputs.SPECS[s][0], guidance=advice(read,kind)[s],
                        accepted=reviewed_from(s))
                   for s in schedules.SOURCES[kind]],
        guidance=[dict(source=s,message=message) for s,message in advice(read,kind).items()
                  if s in active and not active.get(s)])


def monthly_summary(payload):
    if payload['lane'] != 'company':
        return []
    result = []
    figures = schedules.monthly_figures(payload)
    for index in range(int(payload['period'][5:])):
        rows = [(a, *figures[a['id']][index]) for a in payload['accounts']
                if index < len(figures[a['id']]) and figures[a['id']][index][0] is not None]
        amounts = [Decimal(value) for _, value, _ in rows]
        income = [(Decimal(value), words) for a, value, words in rows if a['type']=='Income']
        row = dict(month=payload['period'][:4]+f'-{index+1:02}',
                   sales=money(-sum(v for v, _ in income)) if income else None,
                   profit=money(-sum(amounts)) if amounts and income else None)
        if income and all(words for _, words in income):
            row['note'] = income[0][1]
        result.append(row)
    return result


@transaction.atomic
def accept(actor, case_id, period, kind, body):
    from . import preparation, reports
    case = preparation.scope(actor,case_id,period,kind,lock=True)
    cfg, _, tag = grant(actor,case,lock=True)
    source = body['source']
    if source not in schedules.SOURCES[kind]:
        raise ValidationError('Choose an accounting schedule for this report.')
    read = latest(case,period,kind)
    if not usable(read,tag):
        raise ValidationError('Refresh the accounting records first.')
    checks = read.payload.get('controls',{}).get('checks',{})
    if any(checks.get(k) is False for k in schedules.CHECKS.get(source, ())):
        raise ValidationError('The accounting statements disagree. Check the totals, refresh the books '
                              'or supply the reconciled schedule separately.')
    layout = layout_for(case,cfg)
    from .generation import active_inputs
    active = active_inputs(case,period,kind)
    past = previous_choices(case,period,tag,schedules.SOURCES[kind])
    from .report_gaps import year_rules
    maps, pools = year_rules(case, period) if 'costs' in schedules.SOURCES[kind] else ({}, {})
    if body['pin'] != pin(read,layout,active,past,(maps, pools)):
        raise ValidationError('STALE_VERSION: Reload the latest accounts and review the changes.')
    reports.correction_target(actor,case,period,kind,body.get('corrects'),editing=True)
    note = body['note'].strip()
    if not note or not body['confirmed']:
        raise ValidationError('Confirm the accounts and give your review reference.')
    raw, selected = schedules.materialise(read,source,body['selection'],layout=layout,by_month=maps, pools=pools, manual=True, past=past.get(source))
    batch = inputs.replace(actor,case_id,period,source,ContentFile(raw,name=source+'.csv'),body['prior'],
                           new_provenance=True)
    ReportLedgerSource.objects.create(batch=batch,reading=read,selection=selected,reason=note)
    event(actor,case,'finance.ledger_schedule_confirmed',reading=read.pk,source=source,
          batch=batch.pk,version=batch.version,layout=layout.pk if layout else None,records=len(batch.records),
          corrects=body.get('corrects'))
    return batch


def check_statement(run, tx):
    """Tie posted figures to detailed schedules exactly once, in naira."""
    if not run.ledger:
        return
    from . import report_gaps as gaps
    from .report_statements import RULES, bucket, op_total, waits
    item = next(run.ledger[k] for k in ('costs','position','sales','posted') if k in run.ledger)
    read = item.reading
    salaries = set()
    if 'costs' in run.ledger:
        salaries = {s['ref'] for s in run.ledger['costs'].selection if s['code']==schedules.PAY_GROUP}
    months = monthly_summary(read.payload)
    figures = schedules.monthly_figures(read.payload)
    sales, profit, pay_compared = [], [], []
    waiting = dict(sales=set(), profit=set(), pay=set())   # what the months with nothing to compare are waiting for
    for index, result in enumerate(months):
        month = result['month']
        cells, _ = bucket(tx,[month],run)
        # Income accounts on the other-income line are posted income too, when the books' own totals stand in for the sales file.
        extra = sum(v for m,r,v,_ in tx if m==month and r.get('books') and r['code'] in ('other_income','exchange_gain')
                    and month not in run.detail_months.get('sales',()))
        for key, row, compared in [('sales',9,sales), ('profit',29,profit)]:
            books = Decimal(result[key]) if result[key] is not None else None
            worked = op_total(cells,RULES[row])
            if key=='sales' and worked is not None:
                worked += extra
            compared.append((month, worked, books, ()))
            if worked is None:
                waiting[key] |= waits(cells,RULES[row])
        if salaries:
            payroll = [Decimal(figures[a['id']][index][0]) for a in read.payload['accounts']
                       if schedules.identity(a) in salaries and figures[a['id']][index][0] is not None]
            pay = op_total(cells,RULES[20])
            pay_compared.append((month, -pay if pay is not None else None, sum(payroll) if payroll else None, ()))
            if pay is None:
                waiting['pay'] |= waits(cells,RULES[20])
    for key, ending, compared, action in (
            ('sales', 'earned sales less ledger', sales, 'Check customer, product and project entries against posted income. '
                                                         'Do not add the journal amount to the same sale.'),
            ('profit', 'profit after tax less ledger', profit, 'Check costs, payroll, tax and adjustments against the posted result.'),
            ('pay', 'payroll less ledger', pay_compared, 'Match the team totals to the staff accounts. Count each deduction only once.')):
        blank = run.check_months(ending, compared, action)
        why = [run.income_why if k=='sales' and run.income_why else
               f'{gaps.WORDS[k][0]} {"are" if k in gaps.PLURAL else "is"} not in yet.' for k in gaps.WORDS if k in waiting[key]]
        if blank and why:
            run.result.setdefault('check_why', {})[blank] = why


def check_position(run, positions):
    """Compare the approved balance classifications with the independent statement totals."""
    source = run.ledger.get('position')
    if not source:
        return
    values = source.reading.payload.get('controls',{}).get('values',{})
    for key, number, text in [('assets',16,'total assets'),('other_side',35,'liabilities and equity')]:
        if values.get(key) is not None:
            run.check('Closing '+text+' less balance sheet',positions['closing'][number],Decimal(values[key]),
                      'Check the classifications and any closing adjustments against the company balance sheet.')
    # The reference report groups placements with cash. The provider cash
    # statement reports bank cash only, so compare like with like.
    for basis in ('opening','closing'):
        if values.get(basis) is not None:
            banks = [Decimal(r['amount']) for r in run.rows['position']
                     if r['basis']==basis and r['code']=='bank']
            run.check(basis.title()+' banks less cash flow',sum(banks) if banks else None,Decimal(values[basis]),
                      'Reconcile bank accounts separately from placements and other investments.')
