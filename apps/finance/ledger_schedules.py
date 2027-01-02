"""Human-reviewed column mapping and exact schedule materialisation."""
import csv
from decimal import Decimal
import io

from django.core.exceptions import ValidationError

from adapters.quickbooks_close import ASSETS, DEBTS, PROFIT
from apps.documents.contracts import digest
from . import ledger_layout, report_inputs as inputs
from .report_calculations import money
from .report_gaps import checked_unit, UNASSIGNED

COMPANY_ONLY = {'tax', 'revaluation', 'other_income', 'exchange_gain'}
CREDIT = {'other_income', 'exchange_gain', 'revaluation'}
PAY_GROUP = 'payroll'
SHARED = '@shared'
SOURCES = {'accounts':('costs','position'), 'units':('costs',), 'receivables':('control',), 'forecast':('banks',)}
CODES = set(inputs.COSTS) | {PAY_GROUP}
# What has to be read, and what has to agree, for each set of figures. A count of deposits or journal entries changes none of them.
ISSUES = {'costs': {'chart', 'closing', 'income'}, 'sales': {'chart', 'closing', 'income', 'sales'},
          'position': {'chart', 'closing', 'opening', 'balance', 'cash', 'controls'}}
CHECKS = {'costs': ('result', 'earnings'), 'sales': ('result', 'earnings'),
          'position': ('balanced', 'assets', 'banks', 'opening', 'closing', 'bridge', 'movement')}


# the words Connected books shows for a report line (LedgerPanel); figure labels keep generation.label
LINE_NAMES = dict(capital='Share capital', premium='Share premium', other_assets='Other assets', bank='Bank balances',
                  placements='Placements and investments', retained='Retained earnings', directors_balance='Directors’ balances',
                  associates='Investments in associates', intangibles='Intangible assets', revaluation='Revaluation',
                  baas_cost='BaaS cost', finance_charge='Finance charges', exchange_gain='Foreign exchange gain')


def line_name(code):
    from .generation import label
    return LINE_NAMES.get(code) or label(code)


def account_words(reading):
    """{'GL-...': the account as a person knows it}. A balance sheet account's name can name a bank or a person, and shared Finance work
    never holds it (materialise), so it is said by its number and type."""
    result = {}
    for a in reading.payload['accounts']:
        named = (a['number'], a['name']) if a['type'] in PROFIT else (a['number'], a['type']) if a['number'] else ('Account with no number',)
        result['GL-' + identity(a)] = ' '.join(filter(None, named)) if a['type'] in PROFIT else ' · '.join(named)
    return result


def require(ok, message):
    if not ok:
        raise ValidationError(message)


def identity(account):
    return digest(['books/account/1', account['id']])[:24]


OPENING_NOT_LISTED = 'opening_not_listed'
OPENING_NOT_LISTED_WORDS = 'Not in QuickBooks at the start of the year'
NOT_COUNTED = 'QuickBooks lists no opening balance, so this is not counted as ₦0 because '


def openings(data):
    """Each account's opening balance as every reader of a stored read must see it: {id: (amount, basis, words)}.

    QuickBooks leaves an account with nothing in it out of the opening trial balance. So a balance sheet account with a closing balance
    and no opening counts as 0 (design engineer, 24 Dec 2026) only when the read is complete, it is the company read, and the opening
    balances it does list, balance sheet and income and cost accounts together, add up to exactly zero. Otherwise the opening stays
    unknown and the words say why. A missing closing balance is never covered. The stored read is not changed."""
    listed = [Decimal(a['opening']) for a in data['accounts'] if a['opening'] is not None]
    if data.get('lane') != 'company':
        why = None
    elif data.get('complete') is not True:
        why = 'this month is not complete.'
    elif not listed:
        why = 'QuickBooks returned no opening balances.'
    elif sum(listed) != 0:
        why = 'the opening balances it does list do not add up to zero.'
    else:
        why = ''
    result = {}
    for a in data['accounts']:
        found = (a['opening'], '', '')
        if a['opening'] is None and a['closing'] is not None and a['type'] not in PROFIT and why is not None:
            found = (None, '', NOT_COUNTED + why) if why else ('0.00', OPENING_NOT_LISTED, OPENING_NOT_LISTED_WORDS)
        result[a['id']] = found
    return result


def monthly_figures(data):
    """Each account's months as every report must read them: {id: [(amount or None, words)]}.

    QuickBooks leaves a month blank when nothing was posted. Such a month of a complete read counts as 0 (month_books.no_postings, the one
    rule), labelled, only for an account whose stated months already add up to its year to date. Months the read did not return are never
    added, and the stored read is not changed."""
    from .month_books import NO_POSTINGS_WORDS, no_postings
    quiet, result = {}, {}
    for a in data['accounts']:
        months = a.get('monthly') or []
        covered = None in months and sum(Decimal(v) for v in months if v is not None) == Decimal(a.get('closing') or 0)
        cells = []
        for index, value in enumerate(months):
            if value is None and covered:
                if index not in quiet:
                    quiet[index] = no_postings(data, index)
                cells.append(('0.00', NO_POSTINGS_WORDS) if a['id'] in quiet[index] else (None, ''))
            else:
                cells.append((value, ''))
        result[a['id']] = cells
    return result


def every_month(link):
    """A confirmed cost schedule holds a row for every account and month the read now gives a figure for."""
    figures, chosen = monthly_figures(link.reading.payload), {d['ref']: d['code'] for d in link.selection}
    held = {r['reference'] for r in link.batch.records}
    year = link.reading.period[:4]
    return all(f'GL-{identity(a)}-{year}-{month:02}' in held
               for a in link.reading.payload['accounts'] if chosen.get(identity(a), PAY_GROUP) != PAY_GROUP
               for month, (value, _) in enumerate(figures[a['id']], 1) if value is not None)


def schedule(row, source):
    category = row['type']
    if source == 'control':
        return category in ASSETS - {'Bank'} and row['closing'] is not None
    if source == 'banks':
        return category == 'Bank' and row['closing'] is not None
    if source == 'costs':
        return category in PROFIT - {'Income'} and bool(row['monthly'])
    if source == 'position':
        return category not in PROFIT and any(row[basis] is not None for basis in ('opening','closing'))
    return False


def complete_inventory(link, source):
    """Only a current, fully mapped company ledger can support structural zeros."""
    if source not in ('position','costs','sales'):
        return False
    data = link.reading.payload
    if data.get('lane') != 'company' or not data.get('complete') or ISSUES[source] & set(data.get('issues') or ()):
        return False
    accounts = data['accounts']
    closing = [Decimal(a['closing']) for a in accounts if a['closing'] is not None]
    profit = [a for a in accounts if a['type'] in PROFIT and a['monthly']]
    counts = data['counts']
    # "complete" by itself only indicates that the reporting period has ended.
    if (not closing or len(closing) != counts.get('trial') or sum(closing) != 0 or
            not profit or len(profit) != counts.get('profit')):
        return False
    if any(data.get('controls',{}).get('checks',{}).get(check) is False for check in CHECKS[source]):
        return False
    if source == 'sales':
        from .ledger_sales import complete_selection
        return complete_selection(link)
    selected = [a for a in accounts if schedule(a,source)]
    if not selected or {identity(a) for a in selected} != {item['ref'] for item in link.selection}:
        return False
    if source == 'position':
        opening = openings(data)
        return all(opening[a['id']][0] is not None and a['closing'] is not None for a in selected)
    months, figures = int(link.reading.period[-2:]), monthly_figures(data)
    return all(len(a['monthly']) == months and all(value is not None for value, _ in figures[a['id']]) for a in profit)


def options(row,source,template_row=None):
    if source == 'costs':
        return sorted(CODES)
    if source == 'position':
        if row['type'] in ASSETS:
            return ['bank','placements','other_assets','securities','associates','equipment','intangibles','deferred_tax']
        if row['type'] in DEBTS:
            choices = ['liabilities','tax_due']
            # In the supplied sheet the signed equity rows share account codes
            # with long-term liabilities. A Lead must resolve this, every time.
            if row['type']=='Long Term Liability' and template_row in (85,86):
                choices.append(ledger_layout.POSITION_ROWS[template_row])
            return choices
        if row['type']=='Equity':
            return ['capital','premium','retained','directors_balance','reserves']
    return []


def suggestion(row, source, template_row):
    if source == 'position':
        target = ledger_layout.POSITION_ROWS.get(template_row, '')
        if not target and row['type']=='Bank':
            target = 'bank'
    elif source == 'costs':
        target = ledger_layout.INCOME_ROWS.get(template_row, '')
        if target in inputs.PAY:
            target = PAY_GROUP
    else:
        return ''
    return target if target in options(row,source) else ''


def mapped_unit(account, maps, source):
    """The unit the confirmed account maps give an expense account: one unit, the shared pool, or none."""
    from .month_books import account_key
    if source != 'costs' or not maps:
        return ''
    rule = maps.get(account_key(account))
    if not rule:
        return ''
    return 'Company' if rule[0] == 'company' else rule[1] or ''


def assignments_current(link, by_month, *, pools=None, rows=None):
    """Check stored allocations against today's effective rules for each posting month."""
    from .month_books import account_key
    accounts = {'GL-' + identity(a): account_key(a) for a in link.reading.payload['accounts']}
    manual = {'GL-' + d['ref']: d['unit'] for d in link.selection if 'monthly_units' not in d}
    if rows is None:
        rows = link.batch.records
    for row in rows:
        if row['code'] in COMPANY_ONLY | {'staff_total'}:
            continue
        month = row['date'][:7]
        ref = row['reference'].removesuffix('-' + month)
        account = accounts.get(ref)
        if link.batch.source == 'costs' and ref in manual and not any(account in m for m in by_month.values()):
            unit = manual[ref]
        else:
            rule = by_month[month].get(account)
            unit = (rule and rule[1]) or UNASSIGNED
        if row['unit'] != checked_unit(unit, account, row['code'], (pools or {}).get(month, {})):
            return False
    return True


def projection(reading, layout, kind, past, *, maps=None, pools=None):
    from .month_books import account_key
    payload = reading.payload
    result = []
    opening, figures = openings(payload), monthly_figures(payload)
    for item in payload['accounts']:
        ref = identity(item)
        template_row, comparison = ledger_layout.locate(layout,item,reading.period)
        source = next((s for s in SOURCES[kind] if schedule(item,s)), '')
        if not source and not (payload['lane']=='company' and item['type']=='Income' and item['monthly']):
            continue
        choices = options(item,source,template_row)
        code = suggestion(item,source,template_row)
        old = past.get(source,{}).get(ref)
        reused = bool(old and choices == options(item,source) and old.get('signature') == classification(item) and
                      (old['code'] in choices or not choices))
        if reused:
            code = old['code']
        elif not code and source == 'costs' and maps:
            if (maps.get(account_key(item)) or (None, None, None))[2] == 'staff_cost':
                code = PAY_GROUP
        unit = mapped_unit(item, maps, source)
        if reused and 'monthly_units' not in old and old['unit'] != UNASSIGNED and account_key(item) not in (maps or {}):
            unit = checked_unit(old['unit'], account_key(item), code, pools or {})
        if code in COMPANY_ONLY | {PAY_GROUP}:
            unit = ''
        entry = dict(ref=ref, name=item['name'], number=item['number'], category=item['type'],
            opening=opening[item['id']][0], opening_basis=opening[item['id']][1], opening_words=opening[item['id']][2],
            closing=item['closing'], months=[value for value, _ in figures[item['id']]],
            months_words=[words for _, words in figures[item['id']]], source=source,
            options=choices, code=code, unit=unit,
            reused=reused, template=template_row, comparison=comparison, journal=item['journal'])
        result.append(entry)
    return result


def classification(item):
    return digest([item[k] for k in ('name','number','type','unique')])


def encode(source, records):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=inputs.columns(source))
    writer.writeheader()
    writer.writerows(records)
    return stream.getvalue().encode('utf-8')


def selected(read, source, decisions, *, layout=None):
    require(isinstance(decisions,list) and 0 < len(decisions) <= 1000,
            'Choose the accounts that belong in this schedule.')
    candidates = {identity(r):r for r in read.payload['accounts'] if schedule(r,source)}
    selected_rows = {}
    for choice in decisions:
        ref, code, unit = choice['ref'], choice['code'], choice['unit']
        require(ref in candidates and ref not in selected_rows, 'Use each listed account only once.')
        account = candidates[ref]
        prior = {'ref':ref,'code':code,'unit':unit,'signature':classification(account)}
        if source in ('costs','position'):
            template_row = ledger_layout.locate(layout,account,read.period)[0] if layout else None
            eligible = options(account,source,template_row)
            require(code in eligible, 'Check how each account is classified.')
            if eligible != options(account,source):
                prior.update(reviewed_template_row=template_row,account_type=account['type'])
        else:
            require(code == '', 'Select accounts without changing their values.')
        if source=='costs' and code not in COMPANY_ONLY | {PAY_GROUP}:
            require(unit in (*inputs.UNITS, 'Company') or (unit.startswith('@') and 1 < len(unit) <= inputs.POOL_TOKEN_MAX), 'Select a business unit or shared cost for each expense.')
        else:
            require(not unit, 'Only assign business units to operating costs.')
        selected_rows[ref] = prior
    if source in ('costs','position'):
        require(set(candidates)==set(selected_rows),'Review every listed account before using the schedule.')
    return [(candidates[k],selected_rows[k]) for k in sorted(selected_rows)]


def materialise(read, source, decisions, *, layout=None, by_month=None, pools=None, manual=False, past=None):
    """Input rows use the normal import validators, versioning, storage and wake-up path."""
    rows = selected(read,source,decisions,layout=layout)
    records = []
    first = read.period+'-01'
    opening = read.period[:4]+'-01-01'
    day = read.payload['through']
    require(read.payload['complete'],'Wait for the full period before accepting the accounting values.')
    start_of_year, figures = openings(read.payload), monthly_figures(read.payload)
    for account, choice in rows:
        code = choice['code']
        ref = 'GL-'+choice['ref']
        # A schedule published into shared Finance work contains no bank name,
        # personal label, journal memo, provider credential or unrestricted id.
        label = 'Ledger account '+choice['ref'][:10]
        if source in ('banks','control'):
            records.append(dict(date=first if source=='banks' else day,reference=ref,account=label,
                                amount=account['closing']))
        elif source=='costs':
            if code == PAY_GROUP:
                continue
            from .month_books import account_key
            key = account_key(account)
            unit = choice['unit'] or 'Company'
            restored = False
            if by_month and code not in COMPANY_ONLY and any(key in maps for maps in by_month.values()):
                assignments = {m: mapped_unit(account, maps, source) or UNASSIGNED for m, maps in by_month.items()}
                if manual:
                    require(unit == assignments[read.period], 'Review the unit or pool in the current account maps.')
                choice['monthly_units'] = assignments
            elif manual and pools and unit == UNASSIGNED and code not in COMPANY_ONLY:
                old = (past or {}).get(choice['ref']) or {}
                old_unit = old.get('unit', '')
                if ('monthly_units' not in old and old.get('signature') == choice['signature']
                        and old.get('code') == code and old_unit.startswith('@') and old_unit != UNASSIGNED
                        and checked_unit(old_unit, key, code, pools[read.period]) == UNASSIGNED):
                    unit = old_unit
                    choice['unit'] = old_unit
                    restored = True
            for index, (value, words) in enumerate(figures[account['id']],1):
                if value is None:
                    continue
                period = f'{first[:4]}-{index:02}'
                assigned = choice.get('monthly_units', {}).get(period, unit)
                if pools and assigned.startswith('@'):
                    checked = checked_unit(assigned, key, code, pools[period])
                    if manual and not restored and period == read.period:
                        require(checked == assigned, 'This pool excludes the account or uses a different metric.')
                    assigned = checked
                n = Decimal(value)*(-1 if code in CREDIT else 1) + 0
                records.append(dict(date=period+'-01',reference=f'{ref}-{period}',account=f'{label} · {words}' if words else label,
                                    unit=assigned,code=code,amount=money(n)))
        else:
            sign = -1 if account['type'] in DEBTS | {'Equity'} else 1
            found, basis_of_opening, why = start_of_year[account['id']]
            for basis, stamp, value in [('opening',opening,found),('closing',day,account['closing'])]:
                require(value is not None, ' '.join(filter(None, (
                    'Supply both balances for each mapped account, including explicit zeros.', why if basis == 'opening' else
                    'QuickBooks lists no closing balance for one, and a missing closing balance is never counted as ₦0.'))))
                named = label
                if basis == 'opening' and basis_of_opening == OPENING_NOT_LISTED:
                    named = f'{label} · {OPENING_NOT_LISTED_WORDS}'
                # Adding 0 keeps a zero debt from being written as -0.00.
                records.append(dict(date=stamp,basis=basis,reference=f'{ref}-{basis}',account=named,code=code,
                                    amount=money(Decimal(value)*sign + 0)))
    if source=='position':
        # Last year's result is a separate opening-equity component, never
        # part of current-year income. The closing result comes from the build.
        previous = [Decimal(a['opening']) for a in read.payload['accounts']
                    if a['type'] in PROFIT and a['opening'] is not None]
        if previous:
            records.append(dict(date=opening,basis='opening',reference='GL-prior-result',
                                account='Prior year result',code='retained',amount=money(-sum(previous))))
        for basis in ('opening','closing'):
            require(any(r['basis']==basis and r['code']=='bank' for r in records),
                    'Map the bank balances for both dates or supply a separate reconciled schedule.')
    require(records,'No usable amounts were found. Supply a checked schedule.')
    return encode(source,records),[choice for _,choice in rows]
