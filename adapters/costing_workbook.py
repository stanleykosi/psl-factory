"""Read the inputs in PSL's supplied costing template without executing its formulas."""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from django.core.exceptions import ValidationError

from apps.pmo.rate_card import CENT, DEFAULT_CONTINGENCY_BASE, DEFAULT_CONTINGENCY_RATE, MARGINS, checked
from .upload_text import excel_parts, excel_value


NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
CELL = re.compile(r'([A-Z]+)([1-9][0-9]*)')
MONTHLY = re.compile(r'(.+?)\s+Monthly Rate\s+[(](?:₦|NGN)[)]', re.IGNORECASE)


def period(value):
    for style in ('%B %Y', '%b %Y'):
        try:
            return datetime.strptime(value, style).strftime('%B %Y')
        except ValueError:
            continue
    return None


def read(content):
    try:
        sheets, strings = excel_parts(content)
        by_name = dict(sheets)
        if len(by_name) != len(sheets):
            raise ValueError
        table = cells(by_name['Rate Card'], strings)
        settings = cells(by_name['Project Cost Calculator'], strings, {'A8', 'B8'})
    except (BadZipFile, IndexError, KeyError, ParseError, ValueError, OSError):
        raise ValidationError('Use PSL’s Excel costing template with its Rate Card and Project Cost Calculator tabs.') from None

    selected = period(settings.get('B8', ''))
    if not selected or settings.get('A8', '').casefold() != 'rate period':
        raise ValidationError('Choose the official rate period in Project Cost Calculator cell B8.')
    if table.get('A12', '').casefold() != 'role':
        raise ValidationError('The Rate Card needs the Role heading in cell A12.')
    monthly_periods = {}
    for ref, value in table.items():
        column, row = CELL.fullmatch(ref).groups()
        if row == '12' and (heading := MONTHLY.fullmatch(' '.join(value.split()))):
            monthly_periods[column] = period(heading[1])
    columns = [column for column, month in monthly_periods.items() if month == selected]
    if len(columns) != 1:
        raise ValidationError('The Rate Card needs one monthly naira column for the selected rate period.')
    days = number(table, 'B9', 'Working days per month', max_value=31)
    if not days or days != days.to_integral_value():
        raise ValidationError('Working days per month must be a whole number from 1 to 31.')

    column, roles, monthly = columns[0], [], {}
    role_rows = set()
    for ref in table:
        prefix, row = CELL.fullmatch(ref).groups()
        if int(row) > 12 and (prefix in monthly_periods or (prefix == 'A' and table[ref])):
            role_rows.add(int(row))
    for row in sorted(role_rows):
        name = table.get(f'A{row}')
        if not name:
            raise ValidationError(f'Rate Card row {row} has a rate without a role name. Fill in cell A{row}.')
        key = re.sub(r'[^a-z0-9]+', '_', name.casefold()).strip('_')
        if len(name) > 80 or len(key) > 60:
            raise ValidationError(f'Shorten the role name in Rate Card cell A{row}.')
        amount = number(table, f'{column}{row}', f'{name} monthly rate')
        monthly[key] = str(amount)
        daily = (amount / days).quantize(CENT, rounding=ROUND_HALF_UP)
        roles.append({'key': key, 'name': name, 'daily_rate': format(daily, 'f')})

    card = checked({'currency': 'NGN', 'roles': roles,
                    'margins': {key: str(number(table, f'B{row}', label, max_value=1))
                                for row, (key, label) in enumerate(MARGINS, 6)},
                    'contingency': {'rate': DEFAULT_CONTINGENCY_RATE, 'base': DEFAULT_CONTINGENCY_BASE}},
                   require_contingency=True)
    return card, {'period': selected, 'working_days': int(days), 'monthly_rates': monthly}


def cells(sheet, strings, only=None):
    values = {}
    seen = set()
    for cell in sheet.iter(NS + 'c'):
        ref = cell.get('r', '')
        if only is not None and ref not in only:
            continue
        if not CELL.fullmatch(ref) or ref in seen:
            raise ValueError
        seen.add(ref)
        if cell.find(NS + 'f') is not None:
            # A formula occupies its input cell. Its cached result cannot supply the rate or role.
            values[ref] = ''
        elif cell.get('t') in (None, 'n', 's', 'inlineStr', 'str'):
            value = excel_value(cell, strings).strip()
            if value:
                values[ref] = value
        elif cell.findtext(NS + 'v'):
            values[ref] = ''
    return values


def number(values, cell, label, *, max_value=Decimal('1000000000000')):
    value = values.get(cell, '')
    try:
        amount = Decimal(value) if len(value) <= 40 and re.fullmatch(r'[0-9]+(?:[.][0-9]+)?', value) else None
    except InvalidOperation:
        amount = None
    if amount is None or not 0 <= amount <= max_value:
        raise ValidationError(f'{label}: enter a number in Rate Card cell {cell}.')
    return amount
