"""The fixed asset schedule worked out from the month's books (design engineer, 24 Dec 2026). The asset register is optional.

From the stored company read (never a new call to QuickBooks), Chidi takes the balances of the fixed asset accounts and the depreciation and
amortisation accounts and lays them out as PSL's own movement pages do: one column per type of asset and a total, cost, accumulated
depreciation, impairment and net. Chidi suggests each account's type from its own name; what the name does not make clear is left "Not placed
yet", first in the list, for the Finance Lead, who confirms the list once. An account that was 0 at both ends of the period is not asked about. The confirmed list is kept and reused: only new or renamed accounts are asked again.

Balances give the net change only, so nothing here is called additions or disposals. Depreciation is what QuickBooks recorded; nothing is
worked out from asset lives. An unknown balance stays unknown and so does every total it is part of.

Both records are ordinary append-only evidence on the organisation workspace, trusted only with the audit event this service writes:
the confirmed account list, and the schedule exactly as the Finance Lead reviewed it.
"""
import json
import re
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.models import Audit, Evidence
from apps.core.services import add_evidence, event, lock_case
from apps.documents.contracts import digest
from apps.identity.factory_access import finance_lead_membership

from . import ledger_layout, ledger_schedules, month_books, month_finished, report_ledger
from .report_models import ReportLedgerReading
from .rules import amount_text, number, total

PLACEMENTS = 'asset_account_types'
PLACEMENTS_SOURCE = 'psl:finance-asset-accounts/v1'
REVIEW = 'asset_movement_review'
REVIEW_SOURCE = 'psl:finance-asset-movement/v1'
CONFIRMED = 'finance.asset_accounts_confirmed'
REVIEWED = 'finance.asset_schedule_reviewed'
PROTOCOL = 'finance-asset-movement/v1'

TANGIBLE = (('leasehold', 'Leasehold improvement'), ('motor', 'Motor vehicle'), ('office', 'Office equipment'),
            ('furniture', 'Furniture and fittings'), ('right_of_use', 'Right of use asset'), ('building', 'Building'), ('land', 'Land'))
INTANGIBLE = (('software', 'Software'), ('brand', 'Brand'), ('goodwill', 'Goodwill'))
GROUPS = (('tangible', 'Property, plant and equipment', TANGIBLE, 'Depreciation', 'depreciation'),
          ('intangible', 'Intangible assets', INTANGIBLE, 'Amortisation', 'amortisation'))
TYPES = dict(TANGIBLE + INTANGIBLE)
GROUP_OF = {key: group for group, _, types, _, _ in GROUPS for key, _ in types}
# A depreciation expense account may cover a whole group, or both, without saying which type.
WHOLE = {'tangible': 'All tangible assets, not split by type', 'intangible': 'All intangible assets, not split by type',
         'both': 'Tangible and intangible together, not split'}
PARTS = {'cost': 'Cost', 'accumulated': 'Accumulated depreciation or amortisation', 'impairment': 'Impairment',
         'charge': 'Depreciation or amortisation for the year', 'outside': 'Not part of this schedule'}
BALANCE_PARTS = ('cost', 'accumulated', 'impairment')
EXPENSE_TYPES = {'Expense', 'Other Expense', 'Cost of Goods Sold'}
ASSET_TYPES = {'Fixed Asset', 'Other Asset'}
ASSET_LINES = {'equipment', 'intangibles'}  # the two balance sheet lines this schedule supports

WORDS = {
    'leasehold': r'leasehold', 'motor': r'motor|vehicle', 'office': r'office equip', 'furniture': r'furniture|fitting',
    'right_of_use': r'right[ -]of[ -]use|\brou\b', 'building': r'building', 'land': r'\bland\b', 'software': r'software|\bapps?\b|website|web portal|(?:internet|mobile|whatsapp) banking', 'brand': r'\bbrand',
    'goodwill': r'goodwill',
}
ACCUMULATED = re.compile(r'accumulated|accum\b|acc\.? ?dep|depreciation|amorti[sz]')
CHARGE = re.compile(r'depreciat|amorti[sz]')
# What a company may keep among its fixed or other assets that is neither equipment nor an intangible. Only ever a suggestion.
OUTSIDE = re.compile(r'receivable|placement|investment|eurobond|\bshares?\b|deferred tax|\bassociates?\b')

NOT_IN = 'Not in yet'
SPLIT_NOTE = 'QuickBooks gives the balances, so this is the net change. The split into additions, disposals and reclassifications is not in yet.'
BASIS = 'Depreciation is what QuickBooks has recorded. Nothing is recalculated from asset lives.'


# --- who, and which read --------------------------------------------------------------------------------------------------------------------

def lead(actor, case):
    if not finance_lead_membership(actor, case):
        raise PermissionDenied('The Finance Lead prepares and reviews the fixed asset schedule.')


def usable_read(actor, case, period):
    """(connection settings, the month's stored company read) when it is current and complete; else (None, None).
    Current means what every other line means by it: `month_books.current`."""
    found = month_books.current(actor, case, period)
    if not found or not found[1].payload.get('complete'):
        return None, None
    return found


# --- the account list -----------------------------------------------------------------------------------------------------------------------

def listed(account):
    """The accounts this schedule asks about: every asset account that could hold one, and depreciation and amortisation expense."""
    if account['type'] in ASSET_TYPES:
        return True
    return account['type'] in EXPENSE_TYPES and bool(CHARGE.search(account['name'].lower()))


def suggest(account, line=None):
    """(type of asset, what the account holds) from the account's own name and QuickBooks type; None for whatever they do not make clear.

    `line` is the balance sheet line the matched workbook gives the account, when there is one. It decides over the name, so this
    schedule and the balance sheet never count the same account in two places (P80)."""
    if account['type'] in ASSET_TYPES and line and line not in ASSET_LINES:
        return None, 'outside'
    name = account['name'].lower()
    matched = [key for key, pattern in WORDS.items() if re.search(pattern, name)]
    asset = matched[0] if len(matched) == 1 else None
    if account['type'] in EXPENSE_TYPES:
        if 'impair' in name:
            return None, None
        if asset is None and not matched:
            both = 'depreciat' in name and re.search(r'amorti[sz]', name)
            asset = 'both' if both else 'tangible' if 'depreciat' in name else 'intangible'
        return asset, 'charge'
    if line not in ASSET_LINES and not matched and OUTSIDE.search(name):
        return None, 'outside'
    if 'disposal' in name:  # what is held there depends on how it is posted
        return None, None
    part = 'impairment' if 'impair' in name else 'accumulated' if ACCUMULATED.search(name) else 'cost' if asset else None
    if part == 'accumulated' and not matched:  # one account for the whole group
        depreciation, amortisation = 'depreciat' in name, bool(re.search(r'amorti[sz]|intangible', name))
        asset = None if depreciation == amortisation else 'tangible' if depreciation else 'intangible'
    if line in ASSET_LINES and asset and not _fits(line, asset, part):
        return None, part
    return asset, part


def _fits(line, asset, part):
    if not line:
        return True
    if line not in ASSET_LINES:
        return part == 'outside'
    return part != 'outside' and GROUP_OF.get(asset, asset) == ('tangible' if line == 'equipment' else 'intangible')


def on_another_line(read, rows, layout):
    """The ids of the accounts left out of this schedule that the balance sheet itself keeps elsewhere: its matched workbook line is not
    equipment or intangibles or, with no line, the name says so (a receivable, a placement). QuickBooks may still file them under fixed assets."""
    by_id = {a['id']: a for a in read.payload['accounts']}
    found = set()
    for row in rows:
        if row['part'] == 'outside':
            line = _report_line(layout, by_id[row['id']], read.period)
            if (line not in ASSET_LINES) if line else suggest(by_id[row['id']])[1] == 'outside':
                found.add(row['id'])
    return found


def _trusted(case, kind, source, action):
    """This service's latest record of one kind: the evidence and the audit event written beside it, never evidence alone."""
    for row in Evidence.objects.filter(case=case, kind=kind, source=source).order_by('-version'):
        if Audit.objects.filter(case=case, action=action, data__evidence_id=row.pk, data__sha256=row.sha256).exists():
            return row, json.loads(row.body)
    return None, None


def confirmed(case, cfg):
    """The account list the Finance Lead confirmed for this company, by account id."""
    _, body = _trusted(case, PLACEMENTS, f'{PLACEMENTS_SOURCE}:{report_ledger.company_key(cfg)}', CONFIRMED)
    return body['accounts'] if body else {}


def _report_line(layout, account, period):
    return ledger_layout.POSITION_ROWS.get(ledger_layout.locate(layout, account, period)[0])


def accounts(read, saved, layout=None):
    """Every account the schedule asks about, with its confirmed placement, or Chidi's suggestion while it has none.

    A saved placement holds only while the account keeps its name and type. The accounts still to place come first."""
    rows, openings = [], ledger_schedules.openings(read.payload)
    for account in read.payload['accounts']:
        if not listed(account):
            continue
        kept = saved.get(account['id'])
        if not kept and empty(account, openings):
            continue
        line = _report_line(layout, account, read.period) if account['type'] in ASSET_TYPES else None
        fresh = (not kept or (kept['name'], kept['type']) != (account['name'], account['type'])
                 or ('line' in kept and kept['line'] != line) or not _fits(line, kept['asset'], kept['part']))
        asset, part = suggest(account, line) if fresh else (kept['asset'], kept['part'])
        rows.append({'id': account['id'], 'name': account['name'], 'number': account['number'], 'type': account['type'],
                     'asset': asset, 'part': part, 'confirmed': not fresh, 'placed': part == 'outside' or bool(asset and part),
                     'balance': _closing(read.payload, account, part),
                     'note': month_books.NO_POSTINGS_WORDS if _quiet_year(read.payload, account) else None})
    return sorted(rows, key=lambda row: row['placed'])


def empty(account, openings):
    """An asset account that was 0 at the start of the year and at the month end: it adds nothing to the schedule. Unknown is not empty."""
    opening = openings[account['id']][0]
    return (account['type'] in ASSET_TYPES and account['closing'] is not None and opening is not None
            and Decimal(account['closing']) == 0 and Decimal(opening) == 0)


def _choice(account_type, asset, part):
    if part == 'outside':
        return None, 'outside'
    if account_type in EXPENSE_TYPES:
        if part != 'charge' or asset not in {*TYPES, *WHOLE}:
            raise ValidationError('Choose the type of asset this depreciation or amortisation is for.')
    elif part not in BALANCE_PARTS or asset not in {*TYPES, 'tangible', 'intangible'}:
        raise ValidationError('Choose the type of asset and what the account holds.')
    elif part == 'cost' and asset not in TYPES:
        raise ValidationError('A cost account needs its own type of asset.')
    return asset, part


@transaction.atomic
def confirm(actor, case, period, choices, shown):
    """The Finance Lead's one press on the account list. `shown` is the list they saw, so a newer read is not confirmed unseen."""
    case = lock_case(actor, case.pk, 'evidence.add')
    lead(actor, case)
    cfg, read = usable_read(actor, case, period)
    if read is None:
        raise ValidationError(f'Chidi needs a complete read of {month_books.month_label(period)} from QuickBooks first.')
    saved = confirmed(case, cfg)
    layout = report_ledger.layout_for(case, cfg)
    rows = accounts(read, saved, layout)
    lines = {a['id']: _report_line(layout, a, period) for a in read.payload['accounts'] if a['type'] in ASSET_TYPES}
    if shown != pin_of_accounts(rows, read, layout):
        raise ValidationError('The account list changed. Check it again before confirming.')
    chosen = {c['id']: c for c in choices}
    if set(chosen) - {r['id'] for r in rows}:
        raise ValidationError('Refresh the account list.')
    kept, waiting = dict(saved), []
    for row in rows:
        pick = chosen.get(row['id'])
        asset, part = (pick.get('asset'), pick.get('part')) if pick else (row['asset'], row['part'])
        if not part or (part != 'outside' and not asset):
            waiting.append(row['name'])
            continue
        asset, part = _choice(row['type'], asset, part)
        line = lines.get(row['id'])
        if not _fits(line, asset, part):
            raise ValidationError(f'Choose a classification consistent with the balance sheet line for {row["name"]}.')
        kept[row['id']] = {'line': line, 'name': row['name'], 'type': row['type'], 'asset': asset, 'part': part}
    if waiting:
        raise ValidationError(f'Choose a place for {", ".join(waiting[:5])}{" and others" if len(waiting) > 5 else ""} first.')
    if kept == saved:
        return
    body = json.dumps({'protocol': PROTOCOL, 'accounts': kept}, sort_keys=True)
    row = add_evidence(actor, case.pk, PLACEMENTS, body, f'{PLACEMENTS_SOURCE}:{report_ledger.company_key(cfg)}')
    event(actor, case, CONFIRMED, evidence_id=row.pk, sha256=row.sha256, period=period)


def pin_of_accounts(rows, read, layout):
    return digest(['asset-confirm/v2', read.pk, read.fingerprint, layout.pk if layout else None, rows])


# --- the schedule ---------------------------------------------------------------------------------------------------------------------------

def _amount(raw, sign=1):
    return None if raw is None else Decimal(raw) * sign


def _closing(data, account, part):
    """The account's balance at the month end as the schedule shows it: cost positive, what is written off positive."""
    value = account['closing']
    if value is None and account['type'] in EXPENSE_TYPES and account['id'] in month_books.no_postings(data):
        value = '0'
    amount = _amount(value, -1 if part in ('accumulated', 'impairment') else 1)
    return None if amount is None else number(amount)


def _opening(openings, account, part):
    amount = _amount(openings[account['id']][0], -1 if part in ('accumulated', 'impairment') else 1)
    return None if amount is None else number(amount)


def _quiet_year(data, account):
    """Whether `_closing` shows 0 for an expense account only because nothing was posted to it."""
    return account['closing'] is None and account['type'] in EXPENSE_TYPES and account['id'] in month_books.no_postings(data)


def _quiet_month(data, account):
    """Whether `_month` shows 0 only because nothing was posted to the account this month."""
    index = int(data['period'][5:7]) - 1
    monthly = account.get('monthly') or []
    if len(monthly) > index:
        return monthly[index] is None
    return account['id'] in month_books.no_postings(data)


def _month(data, account):
    """The month's own figure of an expense account, from the month-by-month profit and loss."""
    index = int(data['period'][5:7]) - 1
    monthly = account.get('monthly') or []
    if len(monthly) > index:
        return monthly[index] if monthly[index] is not None else '0'  # a blank month in a reconciled account row is no activity
    return '0' if account['id'] in month_books.no_postings(data) else None


def _sum(values):
    """The total of known amounts; None when any part is unknown. Nothing to add is None too: there is no account for it."""
    if not values or any(v is None for v in values):
        return None
    return number(total(values))


def _minus(a, *rest):
    if a is None or any(v is None for v in rest):
        return None
    return number(total([a, *(str(-Decimal(v)) for v in rest)]))


def _cell(value, state=None):
    """An amount, or why there is none: 'unknown' (not in yet), 'none' (no account), 'unsplit' (not split by type)."""
    if state is None:
        state = 'amount' if value is not None else 'unknown'
    return {'state': state, 'amount': value if state == 'amount' else None, 'note': None}


def _labelled(cell, quiet):
    """A ₦0 that stands for nothing posted says so (design engineer, 22 Dec 2026), as the schedules do."""
    if quiet and cell['state'] == 'amount':
        cell['note'] = month_books.NO_POSTINGS_WORDS
    return cell


def _part(placed, data, keys, part, of):
    """One balance figure over the accounts of one kind: a cell that says why when there is no amount."""
    rows = [a for a, p in placed if p['part'] == part and p['asset'] in keys]
    if not rows:
        return _cell(None, 'none')
    return _cell(_sum([of(a) for a in rows]))


def _counted_note(accounts, openings):
    """What an opening figure says when the shared rule counted any of it as ₦0."""
    counted = sum(openings[a['id']][1] == ledger_schedules.OPENING_NOT_LISTED for a in accounts)
    if not counted:
        return None
    words = ledger_schedules.OPENING_NOT_LISTED_WORDS
    if counted == len(accounts):
        return words
    return f'Includes {counted} account{"s" if counted != 1 else ""} counted as ₦0: {words}'


def _group(placed, data, openings, group, title, types, word, lower):
    """One of PSL's two movement tables: its columns by type that has an account, then the total."""
    keys = [key for key, _ in types]
    balances = [p for _, p in placed if p['part'] in BALANCE_PARTS and (p['asset'] == group or p['asset'] in keys)]
    charges = [p for _, p in placed if p['part'] == 'charge' and (p['asset'] in (group, 'both') or p['asset'] in keys)]
    if not balances and not charges:
        return None
    present = [key for key in keys if any(p['asset'] == key for p in balances + charges)]
    unsplit_charge = any(p['asset'] in (group, 'both') for p in charges)
    both = any(p['asset'] == 'both' for p in charges)
    unsplit_parts = {p['part'] for p in balances if p['asset'] == group}
    has_impairment = any(p['part'] == 'impairment' for p in balances)

    def column(key, label, members):
        is_total = key == 'total'
        opening = {part: _part(placed, data, members, part, lambda a, part=part: _opening(openings, a, part)) for part in BALANCE_PARTS}
        closing = {part: _part(placed, data, members, part, lambda a, part=part: _closing(data, a, part)) for part in BALANCE_PARTS}
        if not is_total:
            for part in unsplit_parts:  # an account for the whole group is in the total only
                opening[part] = closing[part] = _cell(None, 'unsplit')
        for part in BALANCE_PARTS:
            if opening[part]['state'] == 'amount':
                opening[part]['note'] = _counted_note([a for a, p in placed if p['part'] == part and p['asset'] in members], openings)
        change = {part: _difference(closing[part], opening[part]) for part in BALANCE_PARTS}
        charged = [a for a, p in placed if p['part'] == 'charge' and p['asset'] in members]
        if both or (unsplit_charge and not is_total):
            charge = month = _cell(None, 'unsplit')
        else:
            charge = month = _cell(None, 'none')
            if charged:
                charge = _labelled(_cell(_sum([_closing(data, a, 'charge') for a in charged])), all(_quiet_year(data, a) for a in charged))
                month = _labelled(_cell(_sum([_month(data, a) for a in charged])), all(_quiet_month(data, a) for a in charged))
        net = {}
        for name, at in (('opening', opening), ('closing', closing)):
            if 'unsplit' in {at[p]['state'] for p in BALANCE_PARTS}:
                net[name] = _cell(None, 'unsplit')
            elif all(at[p]['state'] == 'none' for p in BALANCE_PARTS):
                net[name] = _cell(None, 'none')
            elif any(at[p]['state'] == 'unknown' for p in BALANCE_PARTS):
                net[name] = _cell(None)
            else:  # an account that does not exist takes nothing away
                net[name] = _cell(_minus(at['cost']['amount'] or '0', at['accumulated']['amount'] or '0', at['impairment']['amount'] or '0'))
        if net['opening']['state'] == 'amount':
            net['opening']['note'] = _counted_note([a for a, p in placed if p['part'] in BALANCE_PARTS and p['asset'] in members], openings)
        other = change['accumulated']
        if charge['state'] == 'unsplit':
            other = _cell(None, 'unsplit')
        elif charge['state'] != 'none' or other['state'] != 'none':
            if other['state'] == 'unsplit':
                pass
            elif 'unknown' in (other['state'], charge['state']):
                other = _cell(None)
            else:
                other = _cell(_minus(other['amount'] or '0', charge['amount'] or '0'))
        cells = {
            'cost_opening': opening['cost'], 'cost_change': change['cost'], 'cost_closing': closing['cost'],
            'accumulated_opening': opening['accumulated'], 'charge': charge, 'accumulated_other': other,
            'accumulated_closing': closing['accumulated'],
            'net_opening': net['opening'], 'net_closing': net['closing'], 'month_charge': month,
        }
        if has_impairment:
            cells.update(impairment_opening=opening['impairment'], impairment_change=change['impairment'],
                         impairment_closing=closing['impairment'])
        return {'key': key, 'label': label, 'cells': cells}

    columns = [column(key, TYPES[key], {key}) for key in present]
    columns.append(column('total', 'Total', {group, *present}))

    rows = [('Cost', None), ('cost_opening', 'Opening balance'), ('cost_change', 'Change in the year (added less taken out)'),
            ('cost_closing', 'Closing balance'), (f'Accumulated {lower}', None), ('accumulated_opening', 'Opening balance'),
            ('charge', f'{word} for the year'), ('accumulated_other', 'Other change'), ('accumulated_closing', 'Closing balance')]
    if has_impairment:
        rows += [('Impairment', None), ('impairment_opening', 'Opening balance'), ('impairment_change', 'Change in the year'),
                 ('impairment_closing', 'Closing balance')]
    rows += [('Net', None), ('net_opening', 'Opening'), ('net_closing', 'Closing'),
             (f'{word} in {month_books.month_label(data["period"]).split(" ")[0]}', None), ('month_charge', 'This month'),
             ('charge', 'Year so far')]
    lines = [{'heading': key, 'key': None, 'label': None} if label is None else {'heading': None, 'key': key, 'label': label}
             for key, label in rows]
    return {'key': group, 'title': title, 'columns': columns, 'lines': lines, 'empty': NO_ACCOUNT}


def _difference(closing, opening):
    if 'unsplit' in (closing['state'], opening['state']):
        return _cell(None, 'unsplit')
    if closing['state'] == opening['state'] == 'none':
        return _cell(None, 'none')
    return _cell(_minus(closing['amount'], opening['amount']))


def money(amount):
    value = Decimal(amount)
    return ('−₦' if value < 0 else '₦') + f'{abs(value):,.2f}'


def checks(data, openings, placed, unplaced, tables, elsewhere):
    """The checks shown to the person. `blocks` is only for what does not add up to the books; a difference to explain never blocks."""
    month = month_books.month_label(data['period'])
    result = []
    fixed = [a for a in data['accounts'] if a['type'] == 'Fixed Asset']
    books = data.get('controls') or {}
    statement = (books.get('values') or {}).get('fixed_assets')
    assets_agree = (books.get('checks') or {}).get('assets')
    # QuickBooks groups by account type, while the schedule groups by
    # classification. Remove only the included Other Asset contributions
    # from the combined net before checking the Fixed Asset subtotal.
    nets = [table['columns'][-1]['cells']['net_closing'] for table in tables]
    other = [a['closing'] for a, p in placed if a['type'] == 'Other Asset' and p['part'] in BALANCE_PARTS]
    amounts = [cell['amount'] for cell in nets if cell['state'] != 'none']
    subtotal = _sum([a['closing'] for a in fixed]) if fixed else '0'
    control = statement if statement is not None else subtotal
    outside = [a for a, p in placed if a['type'] == 'Fixed Asset' and p['part'] == 'outside'
               and (a['closing'] is None or Decimal(a['closing']) != 0)]
    left_out = [a for a in outside if a['id'] not in elsewhere]
    other_lines = [a for a in outside if a['id'] in elsewhere]
    # Empty accounts are omitted from the table. A charge can still be
    # present, with no balance cells to sum. Require positive evidence of zero.
    if (not amounts and fixed and control is not None and subtotal is not None
            and all(empty(a, openings) or a['id'] in elsewhere for a in fixed)):
        amounts = ['0']
    held = _minus(_sum(amounts), *other)
    # What the balance sheet keeps on another line is part of QuickBooks' fixed asset total and not of this schedule.
    apart = _sum([a['closing'] for a in other_lines]) if other_lines else '0'
    accounted = None if held is None or apart is None else number(total([held, apart]))
    title = 'Fixed assets agree with the balance sheet'
    if any(a['type'] == 'Fixed Asset' for a in unplaced):
        state, text = 'differs', 'Some fixed asset accounts are not placed yet.'
    elif not fixed and not placed:
        state, text = 'differs', 'QuickBooks has no fixed asset accounts in this read.'
    elif assets_agree is not True:
        state, text = 'differs', 'The balance sheet of this read does not agree with its own accounts. Read the books again.'
    elif left_out:
        state, text = 'differs', 'Fixed assets left out of the schedule: ' + ', '.join(a['name'] for a in left_out) + '.'
    elif accounted is None or subtotal is None:
        state, text = 'differs', f'QuickBooks gave no balance at the end of {month} for a fixed asset account.'
    elif Decimal(control) != Decimal(accounted) or Decimal(subtotal) != Decimal(accounted):
        state = 'differs'
        comparison = control if Decimal(control) != Decimal(accounted) else subtotal
        text = (f'The schedule shows {money(held)}' + (f' and {money(apart)} is on other balance sheet lines' if other_lines else '')
                + f'. The books show {money(comparison)}, a difference of {money(_minus(comparison, accounted))}.')
    else:
        state = 'agrees'
        if statement is None:
            text = ('The balance sheet of this read agrees with its accounts. It has no separate fixed asset total; '
                    f'the fixed asset accounts add up to {money(accounted)}.')
        else:
            text = f'Both show {money(statement)}.'
        if other_lines:
            text += (f' That includes {money(apart)} the balance sheet shows on other lines, so it is not in this schedule: '
                     f'{", ".join(a["name"] for a in other_lines)}.')
    result.append({'key': 'books', 'title': title, 'state': state, 'blocks': state != 'agrees', 'text': text})

    charged = [a for a, p in placed if p['part'] == 'charge']
    written = [(a, p) for a, p in placed if p['part'] == 'accumulated']
    charge = _sum([_closing(data, a, 'charge') for a in charged]) if charged else None
    before = _sum([_opening(openings, a, 'accumulated') for a, _ in written]) if written else None
    after = _sum([_closing(data, a, 'accumulated') for a, _ in written]) if written else None
    change = _minus(after, before)
    title = 'Depreciation and amortisation agree with the change in the accumulated balances'
    if not charged and not written:
        state, text = 'not_checked', 'There is no depreciation or amortisation account and no accumulated balance to compare.'
    elif (charged and charge is None) or (written and change is None):
        state, text = 'not_checked', 'Not checked: a balance is not in yet.'
    else:
        charge, change = charge or '0', change or '0'
        if Decimal(charge) == Decimal(change):
            state, text = 'agrees', f'Both show {money(charge)} for the year.'
        else:
            state = 'differs'
            text = (f'The income statement shows {money(charge)}. The accumulated balances changed by {money(change)}. Difference: '
                    f'{money(_minus(change, charge))}. Nothing is adjusted; a disposal or a journal can explain it.')
    result.append({'key': 'charge', 'title': title, 'state': state, 'blocks': False, 'text': text})
    return result


def schedule(read, rows, layout):
    """The movement schedule from one read and the account list: PSL's two tables, the checks and what is not in yet."""
    data = read.payload
    by_id = {a['id']: a for a in data['accounts']}
    placed = [(by_id[r['id']], {'asset': r['asset'], 'part': r['part']}) for r in rows if r['placed']]
    unplaced = [by_id[r['id']] for r in rows if not r['placed']]
    openings = ledger_schedules.openings(data)  # the shared rule for accounts not listed at the start of the year
    tables = [t for t in (_group(placed, data, openings, *group) for group in GROUPS) if t]
    unknown = {}
    for account, part in placed:
        amount, _, words = openings[account['id']]
        if part['part'] in BALANCE_PARTS and amount is None:
            unknown.setdefault(words or 'QuickBooks lists neither an opening nor a closing balance for it.', []).append(account['name'])
    missing = [f'Opening balance for {", ".join(sorted(names))}: {NOT_IN.lower()}. {words}' for words, names in sorted(unknown.items())]
    return {'tables': tables, 'checks': checks(data, openings, placed, unplaced, tables, on_another_line(read, rows, layout)), 'missing': missing, 'notes': [SPLIT_NOTE, BASIS]}


FIGURES_VERSION = 4


def figures_digest(result, rows, read, company):
    """Exactly what an approval press is for: the books' amounts, where each account goes and the figures of the tables, never our own words
    or checks. Whether an approved month still stands is `_changed`'s question, not this one's."""
    by_id = {a['id']: a for a in read.payload['accounts']}
    balances = []
    for row in sorted(rows, key=lambda r: r['id']):
        account = by_id[row['id']]
        details = {key: value for key, value in row.items() if key != 'line'}
        balances.append([dict(details, balance=amount_text(row['balance'])),
                         amount_text(account['opening']), amount_text(account['closing'])])
    tables = [[t['key'], [[c['key'], {k: [cell['state'], amount_text(cell['amount'])] for k, cell in c['cells'].items()}] for c in t['columns']]]
              for t in result['tables']]
    books = read.payload.get('controls') or {}
    control = [amount_text((books.get('values') or {}).get('fixed_assets')), (books.get('checks') or {}).get('assets')]
    return digest([f'asset-figures/v{FIGURES_VERSION}', company, read.period, read.payload['through'], balances, tables, control])


def _company(case):
    # A stored read belongs to a company even after token expiry or revocation.
    # Disconnect clears configuration but retains the consent generation.
    from . import intuit_connection as conn
    cfg = conn.options()
    if not cfg['realm'] or not cfg['environment'] or (case.tenant, case.synthetic) != (cfg['tenant'], cfg['synthetic']):
        return None
    return cfg


def review_record(case, period):
    cfg = _company(case)
    if not cfg:
        return None, None
    company = report_ledger.company_key(cfg)
    row, record = _trusted(case, REVIEW, f'{REVIEW_SOURCE}:{company}:{period}', REVIEWED)
    if record:
        return (row, record) if record.get('company') == company else (None, None)
    # Legacy reviews carry a reading id. Never infer a realm from the case alone.
    row, record = _trusted(case, REVIEW, f'{REVIEW_SOURCE}:{period}', REVIEWED)
    if record and ReportLedgerReading.objects.filter(case=case, pk=record['read_id'], period=period,
                                                      lane='company', grant__in=report_ledger.company_grants(case, cfg)).exists():
        return row, record
    return None, None


def _books(case, period, record):
    """(the read that was signed, the newest complete read of the same books), or None when either no longer serves."""
    cfg = _company(case)
    if not cfg:
        return None
    company = report_ledger.company_key(cfg)
    if record.get('company', company) != company:
        return None
    reads = ReportLedgerReading.objects.filter(case=case, period=period, lane='company',
                                                payload__complete=True).exclude(payload__has_key='error')
    original = reads.filter(pk=record['read_id']).first()
    if not original or not report_ledger.usable(original, original.grant):
        return None
    tags = report_ledger.company_grants(case, cfg)
    if 'company' not in record and original.grant not in tags:
        return None
    read = reads.filter(grant__in=tags | {original.grant}).order_by('-pk').first()
    return (original, read) if read and report_ledger.usable(read, read.grant) else None


def _changed(case, period, record):
    books = _books(case, period, record)
    if not books:
        return True
    original, read = books
    # QuickBooks' own figures only, by account id: the signed accounts and any asset or depreciation account that holds money. Names,
    # numbers, where today's list places them and the workbook layout are not in it, so none of those reopens a signed month.
    ids = {row['id'] for row in record['accounts']}
    ids |= {a['id'] for source in (original, read) for a in source.payload['accounts'] if listed(a)}
    before, after = ({key: value for key, value in month_finished.figures(source.payload).items() if key in ids}
                     for source in (original, read))
    return before != after


def list_changed(case, period):
    """Whether the newest account list confirmed on this month's own page since its review places a signed account somewhere else, or puts
    an account with money this month into a schedule that was signed without it.
    Only the type of asset and what the account holds count: a new name, number or workbook line reopens nothing."""
    row, record = review_record(case, period)
    if not record:
        return False
    signed = Audit.objects.filter(case=case, action=REVIEWED, data__evidence_id=row.pk).order_by('-pk').values_list('pk', flat=True).first()
    lists = Evidence.objects.filter(case=case, kind=PLACEMENTS,
                                    source=f'{PLACEMENTS_SOURCE}:{report_ledger.company_key(_company(case))}')
    pressed = Audit.objects.filter(case=case, action=CONFIRMED, pk__gt=signed, data__period=period,
                                   data__evidence_id__in=list(lists.values_list('pk', flat=True))).order_by('-pk').first()
    if not pressed:
        return False
    placed = json.loads(lists.get(pk=pressed.data['evidence_id']).body)['accounts']
    if any((placed[a['id']]['asset'], placed[a['id']]['part']) != (a['asset'], a['part'])
           for a in record['accounts'] if a['id'] in placed):
        return True
    books = _books(case, period, record)
    if not books:
        return False
    known, held = {a['id'] for a in record['accounts']}, month_finished.figures(books[1].payload)
    return any(a['id'] in placed and placed[a['id']]['part'] != 'outside' and a['id'] in held
               for a in books[1].payload['accounts'] if a['id'] not in known and listed(a))


def reviewed(case, period):
    """(the signed record, whether the month needs approval again, when it was signed), or None."""
    row, record = review_record(case, period)
    return (record, list_changed(case, period) or _changed(case, period, record), row.created_at) if record else None


def hold(rows, result):
    """Why the schedule cannot be approved yet, or None."""
    waiting = sum(not r['confirmed'] for r in rows)
    if waiting:
        return 'Confirm the account list first.'
    if not result['tables']:
        return 'There is no fixed asset account to review.'
    blocked = next((c for c in result['checks'] if c['blocks']), None)
    return blocked['text'] if blocked else None


@transaction.atomic
def approve(actor, case, period, pin):
    """The Finance Lead's review, of exactly the figures they saw; they may review what they prepared, and no reason is needed."""
    case = lock_case(actor, case.pk, 'evidence.add')
    lead(actor, case)
    cfg, read = usable_read(actor, case, period)
    if read is None:
        raise ValidationError(f'Chidi needs a complete read of {month_books.month_label(period)} from QuickBooks first.')
    done = reviewed(case, period)
    if done and not done[1] and pin == done[0]['figures']:  # pressed again on the schedule already signed
        return
    layout = report_ledger.layout_for(case, cfg)
    rows = accounts(read, confirmed(case, cfg), layout)
    result = schedule(read, rows, layout)
    waiting = hold(rows, result)
    if waiting:
        raise ValidationError(waiting)
    company = report_ledger.company_key(cfg)
    figures = figures_digest(result, rows, read, company)
    if pin != figures:
        raise ValidationError('The figures changed. Check them again before approving.')
    body = json.dumps({'protocol': PROTOCOL, 'company': company, 'period': period, 'read_id': read.pk, 'checked_at': read.created_at.isoformat(),
                       'through': read.payload['through'], 'figures': figures, 'figures_version': FIGURES_VERSION, 'reviewed_by': actor.get_full_name() or actor.username,
                       'accounts': rows, 'schedule': result}, sort_keys=True)
    if len(body) > 100000:
        raise ValidationError('This schedule is too large to keep as one record.')
    row = add_evidence(actor, case.pk, REVIEW, body, f'{REVIEW_SOURCE}:{company}:{period}')
    event(actor, case, REVIEWED, evidence_id=row.pk, sha256=row.sha256, period=period)


def read(actor, case, period):
    """The page: the account list, the schedule with its checks, and what was reviewed. While a reviewed month stands, the page shows what
    was signed; `current_accounts` is then today's list, for changing it."""
    lead(actor, case)
    cfg, current = usable_read(actor, case, period)
    row, record = review_record(case, period)
    result = {'period': period, 'month': month_books.month_label(period), 'company': case.title, 'accounts': [], 'current_accounts': [],
              'accounts_pin': None,
              'schedule': None, 'pin': None, 'hold': None, 'through': None, 'checked_at': None, 'reviewed': None,
              'choices': {'types': [{'value': k, 'label': v} for k, v in TYPES.items()],
                          'whole': [{'value': k, 'label': v} for k, v in WHOLE.items()],
                          'parts': [{'value': k, 'label': v} for k, v in PARTS.items()]}}
    if current is not None:
        layout = report_ledger.layout_for(case, cfg)
        rows = accounts(current, confirmed(case, cfg), layout)
        figures = schedule(current, rows, layout)
        # Send layout constraints only on the editable projection, outside
        # historical evidence and the figures digest.
        by_id = {a['id']: a for a in current.payload['accounts']}
        editable = [dict(row, line=_report_line(layout, by_id[row['id']], period) if row['type'] in ASSET_TYPES else None)
                    for row in rows]
        result.update(accounts=editable, accounts_pin=pin_of_accounts(rows, current, layout), schedule=figures, pin=figures_digest(figures, rows, current, report_ledger.company_key(cfg)),
                      hold=hold(rows, figures), through=current.payload['through'], checked_at=current.created_at)
    if record:
        relisted = list_changed(case, period)
        changed = relisted or _changed(case, period, record)
        result['reviewed'] = {'by': record['reviewed_by'], 'at': row.created_at, 'through': record['through'], 'changed': changed,
                              'list_changed': relisted}
        if current is None or not changed:
            result['hold'] = 'Read the books again before approving changes.' if changed else None
            if current is not None:
                result['current_accounts'] = result['accounts']
            result.update(accounts=record['accounts'], schedule=record['schedule'], pin=record['figures'],
                          through=record['through'], checked_at=record['checked_at'])
    if current is None and not record:
        result['hold'] = f'Chidi needs a complete read of {result["month"]} from QuickBooks first.'
    return result


# --- Excel ----------------------------------------------------------------------------------------------------------------------------------

SHEETS = {'tangible': 'PPE movement', 'intangible': 'Intangible asset movement'}
NO_ACCOUNT = 'QuickBooks has no account for this'
CELL_WORDS = {'unknown': NOT_IN, 'none': 'No account', 'unsplit': 'Not split by type'}
CHECK_WORDS = {'agrees': 'Agrees', 'differs': 'Differs', 'not_checked': 'Not checked'}


def _sections(table):
    """The table's lines under their headings."""
    sections = []
    for line in table['lines']:
        if line['key'] is None:
            sections.append((line, []))
        else:
            sections[-1][1].append(line)
    return sections


def workbook(actor, case, period):
    """The schedule as Excel in PSL's layout, values only, with its checks."""
    from .report_layout import Layout
    page = read(actor, case, period)
    if not page['schedule']:
        raise ValidationError(page['hold'] or 'There is no schedule to download.')
    record = page['reviewed']
    since = 'the account list was changed' if record and record['list_changed'] else 'the books last changed'
    status = (f'Reviewed by {record["by"]}' + (f', before {since}' if record['changed'] else '')) if record else 'Not reviewed yet'
    book = Layout()
    for table in page['schedule']['tables']:
        sheet = SHEETS[table['key']]
        book.row(sheet, 1, [f'{page["company"]}: {table["title"]}, {page["month"]}'], True)
        book.row(sheet, 2, [f'From QuickBooks, through {page["through"]}. {status}.'])
        book.row(sheet, 4, ['', *(c['label'] for c in table['columns']), 'Note'], True)
        n = 5
        for heading, lines in _sections(table):
            book.row(sheet, n, [heading['heading']], True)
            n += 1
            if all(c['cells'][line['key']]['state'] == 'none' for line in lines for c in table['columns']):
                book.row(sheet, n, [NO_ACCOUNT])
                n += 1
                continue
            for line in lines:
                cells = [c['cells'][line['key']] for c in table['columns']]
                said = {}
                for c, v in zip(table['columns'], cells):
                    if v['note']:
                        said.setdefault(v['note'], []).append(c['label'])
                book.row(sheet, n, [line['label'], *(Decimal(v['amount']) if v['state'] == 'amount' else CELL_WORDS[v['state']] for v in cells),
                                    '; '.join(f'{", ".join(labels)}: {note}' for note, labels in said.items())])
                n += 1
    book.row('Checks', 1, ['Check', 'Result', 'Detail'], True)
    notes = [(c['title'], CHECK_WORDS[c['state']], c['text']) for c in page['schedule']['checks']]
    notes += [('Not in yet', '', text) for text in page['schedule']['missing']] + [('Note', '', text) for text in page['schedule']['notes']]
    for n, row in enumerate(notes, 2):
        book.row('Checks', n, list(row))
    return book.render()
