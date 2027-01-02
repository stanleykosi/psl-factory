"""Management accounts and the Business-unit report go ahead and list what is missing (design engineer, 23 Dec 2026).

The words for each missing input, what Setup and the account maps already say about units, and the one press that uses the books' figures.
Nothing here works out a missing figure: a detailed input, once in, replaces the books' total for the months it covers.
"""
from decimal import Decimal
from types import SimpleNamespace

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from apps.core.read_budget import ReadLimit
from apps.core.read_observation import observation_scope, read_observation
from apps.core.services import event
from apps.documents.contracts import digest
from . import month_finished, report_inputs as inputs, revenue
from .report_models import ReportEdition, ReportLedgerReading, ReportLedgerSource, ReportPreparation

# Editions built with these rules carry their own list. An approved edition without them is read as it was signed.
RULES = 'listed-gaps/v4'   # v3: a month with no postings in QuickBooks counts as ₦0; v4: earlier months use the reported month's units
CARRY_RULES = (RULES,)   # the versions whose earlier months use the reported month's units: a next version that still does is added here
PLAIN_RULES = ('listed-gaps/v3', RULES)   # the versions whose saved actions are in plain words
MAPPED_RULES = ('listed-gaps/v2', *PLAIN_RULES)   # the versions whose pin holds the account maps
KINDS = ('accounts', 'units')
POSTED = 'posted'
UNASSIGNED = '@unassigned'   # an amount the account maps do not give to one unit: listed apart, never split
TOTAL_NOTE = 'Total from QuickBooks, split not in yet'
REGISTER_NOTE = 'Depreciation is what QuickBooks has recorded. The fixed asset register is not in yet.'
MAPPED_NOTE = 'Only the accounts mapped to this unit. Amounts not given to a unit are listed apart.'
UNSPLIT = 'Not split yet'
# the ways a figure says it waits for a listed input; anything else beside a figure is a problem, not a gap
WAITING = ('Not in yet · waiting for', 'Can’t be worked out yet · waiting for', 'Can’t be worked out yet · a month is missing a part')
# (what is missing, who supplies it), in the order the list shows them
WORDS = {
    'sales': ('Sales by customer and product', 'Finance'),
    'pay': ('HR’s payroll', 'HR'),
    'costs': ('Expenses from QuickBooks', 'Finance Lead'),
    'assignment': ('Business unit assignments', 'Finance Lead'),
    'split': ('How shared costs are divided', 'Finance'),
    'position': ('Opening and closing balances', 'Finance Lead'),
    'cash': ('Cash adjustments', 'Finance'),
    'budget': ('Approved budget for the year', 'Finance'),
    'register': ('Fixed asset register', 'Finance'),
    'schedules': ('Supporting schedules', 'Finance'),
}
PHRASES = {
    'sales': 'the sales by customer and product', 'pay': 'HR’s payroll', 'costs': 'the expenses from QuickBooks',
    'split': 'the split of shared costs', 'position': 'the opening and closing balances', 'cash': 'the cash adjustments',
    'budget': 'the approved budget',
}
LINE_INPUTS = {'register': 'ppe', 'schedules': 'schedules'}
BOOKS_ASSETS = 'asset_books'
BOOKS_ASSET_NOTE = 'What QuickBooks has recorded, checked on the reviewed fixed asset schedule.'


def waiting_for(sources, *, total=False):
    """The words beside a figure with no amount: which input it waits for. A total from an incomplete set is never worked out."""
    names = [PHRASES[s] for s in PHRASES if s in sources]
    if not names:
        return 'Not in yet · no record for this figure'
    words = ' and '.join(names) if len(names) < 3 else ', '.join(names[:-1]) + ' and ' + names[-1]
    return ('Can’t be worked out yet · waiting for ' if total else 'Not in yet · waiting for ') + words


def missing_items(keys, *, used=(), bank=None):
    """The "What's not in yet" list: what is missing, what the report does instead and who supplies it. `bank` is where the closing
    bank cash comes from, 'books' or 'file'; None says it is not in either."""
    instead = {
        'sales': ('Income is the total QuickBooks has recorded, not split by customer or product.' if 'sales' in used
                  else 'Income lines that need it are not filled.'),
        'pay': ('Staff costs are the total QuickBooks has recorded. Nothing is split by unit.' if 'pay' in used
                else 'Staff costs are not filled, so no profit is worked out from them.'),
        'costs': 'Expense lines are not filled.',
        'assignment': 'Unassigned amounts are listed separately. Confirm their treatment before approval.',
        'split': 'Shared costs are shown as one amount. Lines that would hold a share of them are not filled.',
        'position': 'Balance sheet lines that need them are not filled.',
        'cash': 'Cash flow lines that need them are not filled. ' + {
            'books': 'Closing bank cash comes from the books.', 'file': 'Closing bank cash comes from the balances supplied.',
            None: 'Closing bank cash is not in yet.'}[bank],
        'budget': 'Budget columns read “Not in yet”.',
        'register': REGISTER_NOTE,
        'schedules': 'Balances come straight from the books.',
    }
    return [dict(key=k, what=WORDS[k][0], instead=instead[k], who=WORDS[k][1]) for k in WORDS if k in keys]


def months_text(months):
    """'November 2026', 'January to October 2026', 'March, April and June to November 2026'."""
    from .books_rules import month_label
    years = {}
    for period in sorted(set(months)):
        runs = years.setdefault(period[:4], [])
        if runs and int(runs[-1][1][5:]) + 1 == int(period[5:]):
            runs[-1][1] = period
        else:
            runs.append([period, period])

    def joined(parts):
        return parts[0] if len(parts) == 1 else ', '.join(parts[:-1]) + ' and ' + parts[-1]

    def name(period):
        return month_label(period).rsplit(' ', 1)[0]
    def words(a, b):   # three or more in a row read 'to'; two are two items
        return [f'{name(a)} to {name(b)}'] if int(b[5:]) - int(a[5:]) > 1 else [name(a)] if a == b else [name(a), name(b)]
    return joined([joined([w for a, b in runs for w in words(a, b)]) + ' ' + year for year, runs in years.items()])


# --- what Setup and the account maps already say ----------------------------------------------------------------------------------------

def _units():
    from .books_rules import unit_key
    found = {unit_key(u): u for u in inputs.UNITS}
    found[unit_key('Core Banking')] = 'Bank'   # PSL's unit sheet heads Core Banking "Bank"
    return found


POLICY_INVALID = '*'


def _rule(case, component):
    from apps.policy.services import NO_ACTIVATED_VERSION, reference_values, resolve
    result = resolve(component, case)
    if result.status == 'ACTIVE':
        return reference_values(result.configuration)
    return [] if result.status == 'MISSING' and result.reason == NO_ACTIVATED_VERSION else None


def _scoped_status(case, component):
    from .books_rules import connection, entity
    rows = _rule(case, component)
    if rows is None:
        return 'INVALID', []
    live = connection(case)
    if not live:
        return 'ACTIVE', []
    company = entity(live['realm'])
    return 'ACTIVE', [r for r in rows if r['entity'] == company]


def _scoped(case, component):
    return _scoped_status(case, component)[1]


def _monthly(rows, months, key):
    """An ambiguous effective rule is never resolved by query order."""
    found = {m: {} for m in months}
    for row in rows:
        for month in months:
            if row['from_period'] <= month <= row['to_period']:
                group = found[month]
                name = row[key]
                group[name] = None if name in group else row
    return found


def pool_allows(rules, unit, account, metric):
    """A supplied split can fill a missing pool, but cannot override an effective rule."""
    if POLICY_INVALID in rules:
        return False
    pool = unit[1:]
    if pool not in rules:
        return True
    rule = rules[pool]
    return bool(rule and rule['metric'] == metric and account not in rule['excluded_accounts'])


def checked_unit(unit, account, code, rules):
    if unit.startswith('@') and not pool_allows(rules, unit, account, posting_metric(code)):
        return UNASSIGNED
    return unit


def posting_metric(code):
    if code in inputs.SALES or code == 'sales_total':
        return 'revenue'
    if code in inputs.PAY or code == 'staff_total':
        return 'staff_cost'
    return 'direct_cost' if code in inputs.DIRECT else 'opex'


def year_to(period):
    return [f'{period[:4]}-{m:02d}' for m in range(1, int(period[5:]) + 1)]


def _carried(found, months, *, each=False, kept=()):
    """An earlier month with nothing of its own uses the reported month's (design engineer, 2 Jan 2027). `months` end with the reported
    month; `each` looks at every pool apart, except those a supplied split file covers (`kept`). An ambiguous rule is never carried, and a
    month's own rule is never replaced."""
    reported = {name: rule for name, rule in found[months[-1]].items() if rule}
    for month in months[:-1]:
        if each or not found[month]:
            found[month] = {**{name: rule for name, rule in reported.items() if (month, f'@{name}') not in kept}, **found[month]}
    return found


def monthly_rules(case, months, *, carry=True):
    from .month_books import MAPS
    from .books_rules import POOLS_RULE
    units = _units()
    maps_status, map_rows = _scoped_status(case, MAPS)
    pools_status, pool_rows = _scoped_status(case, POOLS_RULE)
    maps = _monthly(map_rows, months, 'account')
    pools = _month_pools(case, pool_rows, months, carry)
    if carry:
        maps = _carried(maps, months)
    if maps_status == 'INVALID' or pools_status == 'INVALID':
        for month in months:
            pools[month][POLICY_INVALID] = None
    for month, accounts in maps.items():
        for account, rule in accounts.items():
            if not rule:
                continue
            treatment = rule['treatment']
            unit = None
            if treatment == 'direct':
                unit = units.get(rule['bu'])
            elif treatment == 'company':
                unit = 'Company'
            elif treatment == 'pool':
                token = '@' + rule['pool']
                if pool_allows(pools[month], token, account, rule['metric']):
                    unit = token
            accounts[account] = (treatment, unit, rule['report_line'])
    return maps, pools


def account_maps(case, period):
    """Account treatments in force for this company and month."""
    return monthly_rules(case, [period])[0][period]


def year_rules(case, period, *, carry=True):
    return monthly_rules(case, year_to(period), carry=carry)


def supplied_split(case, period):
    """The (month, pool) pairs a supplied split file covers. Its percentages win over anything carried."""
    batch = inputs.current(case, period).get('split')
    return {(r['date'][:7], r['pool']) for r in batch.records if r.get('pool')} if batch else set()


def _month_pools(case, rows, months, carry):
    pools = _monthly(rows, months, 'pool')
    if carry and len(months) > 1:
        _carried(pools, months, each=True, kept=supplied_split(case, months[-1]))
    return pools


@read_observation   # one read: Setup's rules are asked for once, not once for each comparison
def carried(case, period):
    """What the year's earlier months may take from the reported month: the months with its account maps, and the (month, pool) pairs
    with its percentages."""
    months = year_to(period)
    own, used = (year_rules(case, period, carry=c)[0] for c in (False, True))
    before, after = (split_policy(case, months, carry=c)[0] for c in (False, True))
    return {m for m in months if used[m] and not own[m]}, after.keys() - before.keys()


def month_notes(period, units, split):
    """One line for each thing earlier months took from the reported month. `units` and `split` are the months whose amounts did."""
    when, notes = months_text([period]) + '’s', []
    if units:
        notes.append(f'{months_text(units)} use{"s" if len(units) == 1 else ""} {when} business units.')
    if split:
        notes.append(f'Shared costs for {months_text(split)} are divided with {when} percentages.')
    return notes


def _placed(case, period, found, by_month, pools):
    """(month, unit or pool, whether the account maps chose it) for each amount with money that a unit report made now would place."""
    from .ledger_schedules import COMPANY_ONLY, PAY_GROUP, identity, monthly_figures
    from .month_books import account_key
    batches, months, result = inputs.current(case, period), sorted(by_month), set()
    accounts = {identity(a): a for a in found['read'].payload['accounts']}
    books = ['costs'] if 'costs' in found['used'] else []
    for row in found['rows'] if books else ():
        if row['source'] != 'costs' or row['code'] in COMPANY_ONLY | {PAY_GROUP}:
            continue
        key = account_key(accounts[row['ref']])
        rules = {m: by_month[m].get(key) for m in months}
        for month, value in zip(months, row['months']):
            unit = (rules[month] or (None, None))[1] if any(rules.values()) else row['unit']
            if Decimal(value or 0):
                result.add((month, checked_unit(unit or UNASSIGNED, key, row['code'], pools[month]), any(rules.values())))
    income = income_plan(found['read'], found['layout'], period, by_month, batches)
    figures = monthly_figures(found['read'].payload)
    for account in income['accounts']:
        key, code = account_key(account), income['codes'][account['id']]
        if code not in (*inputs.SALES, 'sales_total'):
            continue
        for month in income['made']:
            unit = (by_month[month].get(key) or (None, None))[1]
            if Decimal(figures[account['id']][int(month[5:]) - 1][0] or 0):
                result.add((month, checked_unit(unit or UNASSIGNED, key, code, pools[month]), True))
    for source in ('sales', 'costs', 'pay'):   # files as supplied; a books schedule the draft would leave out is not one
        if source in batches and source not in books and source not in found['withheld']:
            result |= {(r['date'][:7], r['unit'], False) for r in batches[source].records
                       if r.get('unit') and Decimal(r.get('amount') or 1)}
    return {row for row in result if row[1] not in (UNASSIGNED, 'Company')}


def card_notes(case, period, found):
    """The same lines before the press, for the amounts a report made now would use."""
    by_month, pools = year_rules(case, period)
    placed, (units, split) = _placed(case, period, found, by_month, pools), carried(case, period)
    return month_notes(period, {m for m, _, mapped in placed if mapped and m in units},
                       {m for m, unit, _ in placed if (m, unit) in split})


def split_policy(case, months, *, carry=True):
    """Effective weights and exclusions, keyed by month and exact pool token."""
    from .books_rules import POOLS_RULE
    from .month_books import MAPS
    units, found, excluded = _units(), {}, {}
    maps_status, _ = _scoped_status(case, MAPS)
    pools_status, pool_rows = _scoped_status(case, POOLS_RULE)
    pools = _month_pools(case, pool_rows, months, carry)
    for month, rules in pools.items():
        for pool, rule in rules.items():
            key = month, '@' + pool
            if not rule:
                excluded[key] = set(inputs.UNITS)  # ambiguous policy
                continue
            if rule['excluded_bu_keys']:
                excluded[key] = {units[b] for b in rule['excluded_bu_keys'] if b in units}
            if rule['method'] != 'fixed_weights':
                continue
            if any(w['bu'] in rule['excluded_bu_keys'] for w in rule['weights']):
                continue
            weights = {units.get(w['bu']): Decimal(w['weight']) for w in rule['weights']}
            if None not in weights and len(weights) == len(rule['weights']) and sum(weights.values()) > 0:
                found[key] = weights
    if maps_status == 'INVALID' or pools_status == 'INVALID':
        for month in months:
            pools[month][POLICY_INVALID] = None
    return found, excluded, pools


def setup_split(case, months):
    return split_policy(case, months)[0]


@read_observation
def lines_in(case, period):
    """Which of the lines a report goes ahead without have finished for the month.

    One read: a finished line is checked again in full, and without the observation that asks for the same rules and access over and over
    (15 seconds on the live books in January 2027, where a page is given up on after 30)."""
    from apps.workflows import factory_ppe, factory_schedules
    from . import asset_books
    from .month_hub import work_for
    result = []
    for key, line in LINE_INPUTS.items():
        work = work_for(case, period, line)
        if work is None or work.status != 'verified':
            continue
        station = factory_ppe if line == 'ppe' else factory_schedules
        try:
            current = station.projection(work.actor, work)
        except (ValidationError, PermissionDenied, ReadLimit):
            continue
        if not current['readiness_changed']:
            result.append(key)
    # 24 Dec 2026: the schedule reviewed from the books closes the fixed asset gap too; a register's per-asset check comes on top.
    books = asset_books.reviewed(case, period)
    if books and not books[1]:
        result.append(BOOKS_ASSETS)
        if 'register' not in result:
            result.append('register')
    return result


def arrived(case, row, found=None, *, changed=False):
    """The inputs a saved edition was waiting for that are in now. `found` is the Finance Lead's plan; `changed` says the records are
    newer than the edition."""
    waiting = [item['key'] for item in row.result.get('not_in', ())]
    if not waiting:
        return []
    batches = inputs.current(case, row.period)
    have = set(lines_in(case, row.period)) if set(waiting) & set(LINE_INPUTS) else set()
    for key in ('sales', 'pay', 'costs', 'split', 'position', 'cash', 'budget'):
        batch = batches.get(key)
        # an input already used by that edition (but incomplete) is new only as a later version
        if batch and batch.pk != row.result.get('input_ids', {}).get(key):
            have.add(key)
    if 'split' in waiting and row.kind == 'units' and row.result.get('setup_split') != split_mark(case, row.period):
        if setup_split(case, [row.period]):
            have.add('split')
    if row.kind == 'units' and set(waiting) & {'assignment', 'split'}:
        # Neither is in while any month still lacks it. Only the plan knows which accounts have no unit.
        short = unit_gaps(case, row.period, found)
        if 'split' in short:
            have.discard('split')
        if found and changed and 'assignment' not in short:
            have.add('assignment')
    return [key for key in waiting if key in have]


def split_mark(case, period, *, carry=True):
    found, excluded, pools = split_policy(case, year_to(period), carry=carry)
    weights = [[m, sorted((u, str(w)) for u, w in v.items())] for m, v in sorted(found.items())]
    limits = [[month, pool, rule['metric'], rule['method'], sorted(rule['excluded_accounts'])]
              for month, rules in sorted(pools.items()) for pool, rule in sorted(rules.items()) if rule]
    invalid = [month for month, rules in sorted(pools.items()) if POLICY_INVALID in rules]
    if limits or excluded or invalid:
        parts = [weights, [[k, sorted(v)] for k, v in sorted(excluded.items())], limits]
        if invalid:
            parts.append(['invalid', invalid])
        return digest(parts)
    return None


# --- why a figure will not be filled ----------------------------------------------------------------------------------------------------

BOOKS_UNREAD = ('QuickBooks’ balance sheet or cash flow statement could not be read, so the balances can’t be checked. '
                'Read the books again.')
PLURAL = {'sales', 'costs', 'assignment', 'position', 'cash', 'schedules'}   # "Cash adjustments are in", "HR’s payroll is in"
# the checks that mean something is not there yet, which a hold says as missing rather than as a difference
UNIT_INPUTS = {WORDS['assignment'][0], WORDS['split'][0], inputs.SPECS['split'][0]}


def account_name(account):
    return ' '.join(filter(None, (account['number'], account['name'])))


def names_text(names, limit=3):
    names = list(names)
    if len(names) > limit:
        names = names[:limit] + [f'{len(names) - limit} more']
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def no_figure(payload, accounts, months):
    """Which accounts QuickBooks gives no figure for, and in which months; '' when every month is known."""
    from .ledger_schedules import monthly_figures
    figures, grouped = monthly_figures(payload), {}
    for a in accounts:
        cells = figures[a['id']]
        unknown = [m for m in months if int(m[5:]) > len(cells) or cells[int(m[5:]) - 1][0] is None]
        if unknown:
            grouped.setdefault(months_text(unknown), []).append(account_name(a))
    return ' '.join(f'QuickBooks gives no figure for {names_text(names)} in {when}, so no total is worked out.'
                    for when, names in grouped.items())


def balances_missing(payload):
    """The accounts on the balance sheet with no closing balance, or an opening one that cannot be counted as nothing."""
    from .ledger_schedules import NOT_COUNTED, openings, schedule
    held = [a for a in payload['accounts'] if schedule(a, 'position')]
    opening, reasons, unlisted = openings(payload), [], {}
    closing = [account_name(a) for a in held if a['closing'] is None]
    if closing:
        reasons.append(f'QuickBooks lists no closing balance for {names_text(closing)}, and a missing closing balance is never '
                       'counted as ₦0.')
    for a in held:
        value, _, words = opening[a['id']]
        if value is None:
            unlisted.setdefault(words.removeprefix(NOT_COUNTED) if words else '', []).append(account_name(a))
    for why, names in unlisted.items():
        reasons.append(f'QuickBooks lists no opening balance for {names_text(names)}'
                       + (f', so this is not counted as ₦0 because {why}' if why else '.'))
    return reasons


def unit_gaps(case, period, found=None):
    """What the Business-unit report still lacks in any month of the year, in words: {'assignment': ..., 'split': ...}.

    Account maps and the split are read from Setup (and a supplied split file). The Finance Lead, who has the read, is also told how many
    accounts with money in a mapped month have no business unit."""
    from .books_rules import POOLS
    from .ledger_schedules import COMPANY_ONLY, PAY_GROUP, identity
    from .month_books import account_key
    by_month, rules_by_month = year_rules(case, period)
    months = sorted(by_month)
    maps_text, result = 'Set them in Setup › Finance rules › Management accounts.', {}
    unmapped = [m for m in months if not by_month[m]]
    assignment = [f'Account maps are missing for {months_text(unmapped)}. {maps_text}'] if unmapped else []
    if found:
        accounts = {identity(a): account_key(a) for a in found['read'].payload['accounts']}
        income = income_plan(found['read'], found['layout'], period, by_month, inputs.current(case, period))
        codes = {identity(a): income['codes'][a['id']] for a in income['accounts']}
        short = {}
        for row in found['rows']:
            key = accounts[row['ref']]
            rules = [by_month[m].get(key) for m in months]
            if row['source'] == 'costs':
                if row['code'] in COMPANY_ONLY | {PAY_GROUP} or row['unit'] not in ('', UNASSIGNED) and not any(rules):
                    continue   # no unit needed, or chosen by hand
            elif codes.get(row['ref']) not in (*inputs.SALES, 'sales_total'):
                continue   # other income sits at company level; an account with no line gives no income total at all
            missing = tuple(m for i, (m, rule) in enumerate(zip(months, rules))
                            if (row['source'] == 'costs' or m in income['made']) and by_month[m] and not (rule and rule[1]) and i < len(row['months']) and Decimal(row['months'][i] or 0))
            if missing:
                short[missing] = short.get(missing, 0) + 1
        for missing, count in short.items():
            assignment.append(f'{count} account{"s have" if count != 1 else " has"} no business unit for {months_text(missing)}. '
                              'Choose it in Setup › Finance rules › Management accounts.')
    if assignment:
        result['assignment'] = ' '.join(assignment)
    weights = set(setup_split(case, months)) | supplied_split(case, period)
    needed = ({(m, unit) for m, unit, _ in _placed(case, period, found, by_month, rules_by_month)} if found else
              {(m, rule[1]) for m in months for rule in (by_month[m] or by_month[period]).values()
               if rule and rule[1] and rule[2] != 'staff_cost'})   # staff costs stay one total until HR's payroll, which is listed
    pay = inputs.current(case, period).get('pay')
    paid = {r['date'][:7] for r in pay.records} if pay else set()
    pools = {}
    for month, pool in needed - weights:
        if pool.startswith('@') and pool != UNASSIGNED:
            pools.setdefault((pool, split_step(rules_by_month[month], pool, month in paid)), set()).add(month)
    if pools:
        result['split'] = ' '.join(split_missing(pool, found_months, dict(POOLS), step=step) for (pool, step), found_months in sorted(pools.items()))
    return result


def pool_name(pool, names=None):
    from .books_rules import POOLS
    key = pool[1:]
    return (names or dict(POOLS)).get(key) or key.replace('-', ' ')


def split_step(rules, pool, paid):
    """What closes a missing split: 'setup', or for a pool Setup divides by salaries or headcount, 'hr' until the month's payroll is in and
    'file' after it, because this report does not work percentages out from payroll."""
    if (rules.get(pool[1:]) or {}).get('method', 'fixed_weights') == 'fixed_weights':
        return 'setup'
    return 'file' if paid else 'hr'


def split_missing(pool, months, names=None, *, step='setup'):
    name = pool_name(pool, names)
    if step != 'setup':
        said = f'The split of {name[0].lower() + name[1:]} for {months_text(months)} uses salaries or headcount'
        return f'{said}, so it waits for HR’s payroll.' if step == 'hr' else (
            f'{said}, which this report can’t work out from the payroll yet. Supply the percentages in a split file.')
    return (f'The split of {name[0].lower() + name[1:]} is missing for {months_text(months)}. '
            'Set it in Setup › Finance rules › Business unit splits.')


# --- the one press ----------------------------------------------------------------------------------------------------------------------

def plan(actor, case, period, kind):
    """What one press would take from the books, or None when there is no usable, complete read. Changes nothing."""
    from . import generation, ledger_schedules as schedules, report_ledger as ledger
    current = ledger.inspect_current(actor, case, period, kind)
    if not current:
        return None
    cfg, tag, read = current
    if not read or not ledger.usable(read, tag) or not read.payload.get('complete') or read.payload.get('lane') != 'company':
        return None
    layout = ledger.layout_for(case, cfg)
    batches = inputs.current(case, period)
    linked = ledger.existing_sources({k: batches.get(k) for k in (*schedules.SOURCES[kind], POSTED)})
    past = ledger.previous_choices(case, period, tag, schedules.SOURCES[kind])
    by_month, pools = year_rules(case, period)
    maps = by_month[period]
    # Carry the manual choice into materialisation. A pool may exclude it in only some months.
    rows = schedules.projection(read, layout, kind, past, maps=maps)
    controls = read.payload.get('controls', {}).get('checks', {})
    accept, left, used, classified = {}, {}, [], {}
    accounts = rows if kind == 'accounts' else schedules.projection(read, layout, 'accounts', past, maps=maps)
    for source in schedules.SOURCES['accounts']:
        chosen = [r for r in accounts if r['source'] == source]
        classified[source] = [dict(ref=r['ref'], code=r['code'], unit=(r['unit'] or UNASSIGNED) if source == 'costs'
                                   and r['code'] not in schedules.COMPANY_ONLY | {schedules.PAY_GROUP} else '') for r in chosen]
    for source in schedules.SOURCES[kind]:
        link = linked.get(source)
        if batches.get(source) and (not link or (ledger.unchanged(link.reading, read, source) and
                (source != 'costs' or schedules.assignments_current(link, by_month, pools=pools) and schedules.every_month(link)))):
            if link:
                used.append(source)
            continue   # a supplied file wins; a schedule already used from this reading stays
        decisions = classified[source]
        reasons = []
        if any(controls.get(k) is False for k in schedules.CHECKS[source]):
            reasons.append('The accounting statements disagree.')
        missing = sum(1 for d in decisions if not d['code'])
        if missing:
            reasons.append(f'{missing} account{"s need" if missing != 1 else " needs"} a report line. Choose it in Connected books.')
        if source == 'position':
            reasons.extend(balances_missing(read.payload))
        if not reasons:
            try:
                schedules.materialise(read, source, decisions, layout=layout, by_month=by_month, pools=pools)
            except ValidationError as exc:
                reasons.append(exc.messages[0])
        if reasons:
            left[source] = ' '.join(reasons)
            continue
        accept[source] = decisions
        used.append(source)
    # Only what will be filled for the month and the year is named as from the books; anything else says why.
    filled = []
    months = [f'{period[:4]}-{m:02d}' for m in range(1, int(period[5:]) + 1)]
    unread = schedules.ISSUES['position'] - {'chart', 'closing', 'opening'}
    for source in schedules.SOURCES[kind]:
        link = linked.get(source)
        if batches.get(source) and not link:
            continue
        if source in accept:
            link = SimpleNamespace(reading=read, selection=classified[source])
        if source in used and schedules.complete_inventory(link, source):
            filled.append(source)
            continue
        if source == 'costs':
            more = no_figure(read.payload, [a for a in read.payload['accounts']
                                            if a['type'] in schedules.PROFIT and a['monthly']], months)
        else:
            more = BOOKS_UNREAD if unread & set(read.payload.get('issues') or ()) else ''
        if more:
            left[source] = ' '.join(filter(None, (left.get(source), more)))
        left.setdefault(source, 'QuickBooks’ accounts don’t add up to its totals, so no total is worked out. Read the books again.')
    records, totals, short, other_short = _posted(case, period, kind, read, layout, batches, by_month, pools, classified['costs'], linked.get('costs'))
    left.update(short)
    old = linked.get(POSTED)
    # Saved income records stay only while their accounts still match today's maps: a renumbered account has to be posted again.
    post = bool(records) and not (old and ledger.unchanged(old.reading, read, POSTED) and batches[POSTED].records == records
                                  and schedules.assignments_current(old, by_month, pools=pools))
    active = generation.active_inputs(case, period, kind, gap_rules=RULES)
    edition = ReportEdition.objects.filter(case=case, period=period, kind=kind).order_by('-version').values_list('pk', flat=True).first()
    # The reading itself is not named: a later one holding the same money is the same draft. What the card says about it is.
    pin = digest(['finance-gap-draft/v3', edition, month_finished.figures(read.payload), by_month, layout.pk if layout else None, accept,
                  records, {k: v.pk if v else None for k, v in active.items()}, split_mark(case, period), used, left, filled, totals,
                  other_short])
    return dict(pin=pin, read=read, layout=layout, accept=accept, left=left, used=used, filled=filled, totals=totals,
                other_short=other_short, withheld=[s for s in linked if s not in used],
                posted=records if post else None, rows=rows, by_month=by_month, pools=pools)


def _posted(case, period, kind, read, layout, batches, maps, pools, costs, costs_link):
    """Income and staff totals for the months the detailed sales and pay files do not cover, carried apart from those files."""
    from . import ledger_layout, ledger_schedules as schedules
    from .month_books import account_key
    from .report_calculations import money
    from .report_ledger import unchanged
    year, last = period[:4], int(period[5:])
    months = [f'{year}-{m:02d}' for m in range(1, last + 1)]

    def needed(source):
        batch = batches.get(source)
        have = {r['date'][:7] for r in batch.records} if batch else set()
        return [m for m in months if m not in have]

    records, totals = [], []
    figures = schedules.monthly_figures(read.payload)

    def cell(account, index):
        return figures[account['id']][index] if index < len(figures[account['id']]) else (None, '')

    def add(month, account, unit, code, sign):
        ref = 'GL-' + schedules.identity(account)
        value, words = cell(account, int(month[5:]) - 1)
        label = 'Ledger account ' + ref[3:13]
        records.append(dict(date=month + '-01', reference=f'{ref}-{month}', account=f'{label} · {words}' if words else label, unit=unit,
                            code=code, amount=money(Decimal(value) * sign + 0)))

    def covered(group, wanted, made, accounts):
        """A total is named only when every month that needs one has it; otherwise say which account and month do not."""
        if wanted and set(wanted) <= made:
            totals.append(group)
        elif wanted:
            left[group] = no_figure(read.payload, accounts, wanted) or 'QuickBooks returned no figure for this.'

    plan = income_plan(read, layout, period, maps, batches)
    income, codes, left = plan['accounts'], plan['codes'], {}
    wanted = needed('sales')
    for month in plan['made']:
        for account in income:
            code = codes[account['id']]
            # The unit stays month by month: the month's own map, or the reported month's when it has none (`_carried`).
            treatment, unit, _ = maps[month].get(account_key(account)) or (None, None, None)
            if code in ('other_income', 'exchange_gain') or treatment == 'company':
                unit = 'Company'
            unit = checked_unit(unit or UNASSIGNED, account_key(account), code, pools[month])
            add(month, account, unit, code, -1)
    # Other income rides on the same records: with a month's income total not worked out, it is not worked out either.
    other_short = bool(income and set(wanted) - set(plan['made']))
    if plan['unplaced']:
        left['sales'] = plan['why']
    else:
        covered('sales', wanted, set(plan['made']), income)
    # Staff accounts are the ones the expense classification marks as payroll. Unless every expense account is classified, a total
    # could leave one out, so there is none.
    if costs_link and unchanged(costs_link.reading, read, 'costs'):
        costs = costs_link.selection
    wanted = needed('pay')
    if costs and all(d['code'] for d in costs):
        staff = {d['ref'] for d in costs if d['code'] == schedules.PAY_GROUP}
        accounts = [a for a in read.payload['accounts'] if schedules.identity(a) in staff]
        made = set()
        for month in wanted:
            index = int(month[5:]) - 1
            if not accounts or any(cell(a, index)[0] is None for a in accounts):
                continue
            made.add(month)
            for account in accounts:
                add(month, account, 'Company', 'staff_total', 1)
        if accounts:
            covered('pay', wanted, made, accounts)
        elif wanted:
            left['pay'] = 'No account is marked as staff costs. Choose it in Connected books.'
    elif wanted:
        left['pay'] = 'Staff costs can be worked out once every expense account has a report line.'
    return records, totals, left, other_short


def income_plan(read, layout, period, maps, batches):
    """The books' income accounts as a draft uses them: each one's report line, the months that need and can have a total, and why
    not when a month cannot."""
    from . import ledger_layout, ledger_schedules as schedules
    from .month_books import account_key
    months = [f'{period[:4]}-{m:02d}' for m in range(1, int(period[5:]) + 1)]
    batch = batches.get('sales')
    wanted = [m for m in months if not batch or m not in {r['date'][:7] for r in batch.records}]
    figures = schedules.monthly_figures(read.payload)
    accounts = [a for a in read.payload['accounts'] if a['type'] == 'Income' and a['monthly']]

    def value(account, month):
        cells, index = figures[account['id']], int(month[5:]) - 1
        return cells[index][0] if index < len(cells) else None

    def line_code(account):
        """One line all year in one report: the workbook's, else the reported month's map, else the latest earlier month's."""
        template = ledger_layout.locate(layout, account, read.period)[0] if layout else None
        code = ledger_layout.INCOME_ROWS.get(template)
        if code in (*inputs.SALES, 'other_income', 'exchange_gain'):
            return code
        rules = (maps[m].get(account_key(account)) for m in reversed(months))
        line = next((rule[2] for rule in rules if rule), None)
        if line is not None:
            return 'other_income' if line == 'other' else 'sales_total'
        # With no money in it the line does not matter; with money it is never guessed.
        return None if any(Decimal(value(account, m) or 0) for m in wanted) else 'sales_total'

    codes = {a['id']: line_code(a) for a in accounts}
    unplaced = sum(1 for code in codes.values() if code is None)
    made, why = [], ''
    if unplaced and wanted:
        why = (f'{unplaced} income account{"s need" if unplaced != 1 else " needs"} a report line. '
               'Choose it in Setup › Finance rules › Management accounts.')
    elif accounts:
        made = [m for m in wanted if all(value(a, m) is not None for a in accounts)]
        if len(made) < len(wanted):
            why = no_figure(read.payload, accounts, wanted)
    return dict(accounts=accounts, codes=codes, unplaced=bool(unplaced and wanted), made=made, why=why)


def from_books(found):
    """The plain lines that tell the Finance Lead, before the press, which figures come from the books."""
    words = []
    through = found['read'].payload['through']
    if 'costs' in found['filled']:
        words.append('Direct costs, expenses and depreciation' if found['other_short']
                     else 'Direct costs, expenses, depreciation and other income')
    if 'position' in found['filled']:
        words.append('Opening and closing balances, including bank cash')
    if 'sales' in found['totals']:
        words.append('Income, as a total')
    if 'pay' in found['totals']:
        words.append('Staff costs, as a total')
    return words, through


def other_running(kind):
    """Why one report is not pressed while the other is being prepared: both save the same schedules."""
    from .report_calculations import TITLES
    return f'Chidi is preparing the {TITLES[kind].lower()} from the same figures. Press this when it is done.'


def _day(at):
    at = at.astimezone(revenue.ZONE)
    return f'{at.day} {at:%B %Y}'


def _month(period):
    from .books_rules import month_label
    return month_label(period)


def figures_changed(period, read):
    """QuickBooks' figures are no longer those of `read`, said before anything is drafted from them."""
    return (f'QuickBooks’ figures for {_month(period)} changed since they were read on {_day(read.created_at)}. '
            'Check the new figures first, under Ledger checks.')


def unread(error, kept):
    """A press that could not read QuickBooks again: when, why in the app's words, and that the earlier reading stays."""
    from .report_ledger import ERRORS
    now = timezone.now().astimezone(revenue.ZONE)
    words = f'Chidi could not read QuickBooks on {now.day} {now:%B} at {now:%H:%M}. {ERRORS[error]}'
    return f'{words} The reading of {_day(kept.created_at)} is kept.' if kept else words


def behind(edition, *, checked, lead):
    """Why a saved version has fallen behind, and the next step: (what changed, what to do). The card, the report page and Chidi say
    these words. Whether a version is behind is decided by `generation.outdated`, never here."""
    from . import report_ledger as ledger
    readings = {v['reading'] for v in edition.result.get('ledger_sources', {}).values()}
    last = ledger.latest(edition.case, edition.period, edition.kind)
    # a read that failed after the draft's own changed no figure and no record: reading again is what helps
    if readings and last and last.pk > max(readings) and 'error' in last.payload:
        why = ledger.ERRORS.get(last.payload['error'], ledger.ERRORS['unavailable'])
        return (f'The last read of QuickBooks for {_month(edition.period)}, on {_day(last.created_at)}, failed. {why}',
                'Read the books again.' if lead else 'The Finance Lead can read the books again.')
    newer = None
    for read in ReportLedgerReading.objects.filter(case_id=edition.case_id, pk__in=readings).order_by('-pk'):
        newer = month_finished.changed_since(read)
        if newer:
            break
    news = (f'QuickBooks’ figures for {_month(edition.period)} changed since this version. They were read again on '
            f'{_day(newer.created_at)}.' if newer else 'The records changed since this version.')
    if not lead:
        step = 'The Finance Lead can make an updated version.'
    elif checked:
        step = 'Make an updated version to use them.'
    elif newer:
        step = 'Check the new figures first, under Ledger checks, then make an updated version.'
    else:
        step = 'Finish the ledger checks, then make an updated version.'
    return news, step


@read_observation   # the plan and the ledger check ask for the same rules and access over and over; nothing is saved inside
def ready(actor, case, period, kind, pin):
    """What a press may draft from, as (the latest version, the plan), or why not."""
    from . import reports
    from .month_hub import ledger_checked
    old = ReportEdition.objects.filter(case=case, period=period, kind=kind).order_by('-version').first()
    if old and reports.status(old) == 'submitted':
        raise ValidationError('Return the version under review before making another.')
    found = plan(actor, case, period, kind)
    if not found:
        raise ValidationError('Read the books for the whole month first.')
    if found['pin'] != pin:
        raise ValidationError('STALE_VERSION: The books or the records changed. Look at the latest before preparing.')
    if not ledger_checked(actor, case, period, found['read']):
        raise ValidationError('Finish the ledger checks for this reading of the books first.')
    return old, found


def press(actor, case_id, period, kind, pin):
    """The Finance Lead's one press: a quick look, then the report's own preparation does the work. Reading QuickBooks and drafting
    never sit inside the press, which the site gives up on after 30 seconds."""
    from . import preparation, report_ledger as ledger
    if kind not in KINDS:
        raise ValidationError('This report is not prepared this way.')
    case = preparation.scope(actor, case_id, period, kind)
    ledger.grant(actor, case)
    running = preparation.presses(case, period, [kind]).first()
    if running:
        return preparation.describe(running, actor)
    _, found = ready(actor, case, period, kind, pin)
    return preparation.request_draft(actor, case_id, period, kind, pin, found['read'])


@transaction.atomic
def draft(actor, case_id, period, kind, pin):
    """The draft a press asked for: record that they used the books' figures, then prepare it. Their rights are checked again here."""
    from . import generation, ledger_schedules as schedules, preparation, reports, report_ledger as ledger
    case = preparation.scope(actor, case_id, period, kind, lock=True)
    ledger.grant(actor, case, lock=True)
    old, found = ready(actor, case, period, kind, pin)
    read, layout = found['read'], found['layout']
    batches = inputs.current(case, period)

    def use(source, raw, selection):
        batch = inputs.replace(actor, case_id, period, source, ContentFile(raw, name=source + '.csv'),
                               str(batches[source].pk if source in batches else 0), new_provenance=True)
        ReportLedgerSource.objects.create(batch=batch, reading=read, selection=selection,
                                          reason='Used the books’ figures to prepare the draft.')
        event(actor, case, 'finance.ledger_schedule_confirmed', reading=read.pk, source=source, batch=batch.pk,
              version=batch.version, layout=layout.pk if layout else None, records=len(batch.records))

    for source, decisions in found['accept'].items():
        raw, selection = schedules.materialise(read, source, decisions, layout=layout, by_month=found['by_month'], pools=found['pools'])
        use(source, raw, selection)
    if found['posted']:
        use(POSTED, schedules.encode(POSTED, found['posted']), [])
    run = generation.Run(case, period, kind, actor)
    row = generation.generate(actor, case_id, period, kind, {'pin': run.pin, 'prior': str(old.pk if old else 0)})
    ReportPreparation.objects.filter(case=case, period=period, kind=kind).update(
        state=reports.status(row), edition=row, findings={})
    return row
