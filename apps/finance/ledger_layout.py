"""Read the supplied management workbook's layout without executing Excel.

The row numbers describe PSL's April 2026 format. They are suggestions, never
an instruction to post, reclassify, include an account or approve a report.
"""
import hashlib
import hmac
import re
import secrets
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.core.models import Case
from apps.core.services import event
from .report_books import Book
from .report_models import ReportLedgerLayout

REFERENCE_PERIOD = '2026-04'
# Notes 1–4 and the direct links in the income statement. Deductions are
# broken out of gross pay in the supplied file. Never manufacture that split.
INCOME_ROWS = {
    89:'other_income', 90:'baas', 91:'baas_cost', 92:'discount', 93:'implementation_cost',
    94:'development_cost', 95:'pos_finance', 96:'maintenance', 97:'development',
    98:'implementation', 99:'it', 100:'other_income', 101:'finance_charge',
    102:'salary', 103:'employer_pension', **dict.fromkeys(range(104,113), 'allowances'),
    **dict.fromkeys(range(113,117), 'promotion'), 117:'audit', 121:'infrastructure',
    122:'strategy', 123:'legal', 124:'consultancy', 125:'subscriptions', 126:'repairs',
    127:'insurance', 128:'impairment', 129:'consultancy', 130:'rent', 132:'strategy',
    133:'other_expenses', 134:'other_expenses', 135:'other_expenses', 136:'exchange_gain', 137:'other_expenses',
    138:'other_expenses', 139:'other_expenses', 140:'travel', 141:'directors',
    142:'amortisation', 143:'depreciation', 155:'tax',
}
# Notes 5–11 and BalanceSheet. Lines without a clear reference stay open.
POSITION_ROWS = {
    **dict.fromkeys([*range(3, 8), *range(150,154), 165], 'bank'),
    **dict.fromkeys(range(8,15), 'placements'),
    # Notes 5–7, row 11. Both investments enter the cash group in the supplied
    # layout. Nothing here grants permission to spend them in the forecast.
    16:'placements', 17:'placements',
    **dict.fromkeys([15, *range(37,49), *range(52,60), 144, 154, 158, 163], 'other_assets'),
    **dict.fromkeys(range(18,27), 'equipment'),
    27:'deferred_tax', **dict.fromkeys(range(28,37), 'intangibles'),
    49:'associates', 50:'securities', 51:'securities',
    **dict.fromkeys([*range(60,85), 145, 146, 157, 159], 'liabilities'),
    85:'capital', 86:'premium', 87:'retained', 88:'reserves',
}


def tag(salt, *values):
    return hmac.new(bytes.fromhex(salt), '|'.join(str(v) for v in values).encode(), 'sha256').hexdigest()[:24]


def minor_units(value):
    return int((Decimal(value)*100).to_integral_value(rounding=ROUND_HALF_UP))


def extract(raw):
    book = Book(raw)
    cells = book.read('Trial Balance')
    notes = book.read('Notes 1-4')
    def val(ref):
        return cells.get(ref, (None,''))[0]
    if (str(val('A1')).strip() != 'GL Code' or val('G1') != 'Unadjusted balances'
            or str(val('G2')).strip() != '30 April 2026' or val('J1') != 'Movement'):
        raise ValidationError('Use the original April 2026 management workbook with the Trial Balance sheet.')
    for row, target in [(9,90),(10,95),(11,97),(12,96),(13,99),(14,98),(18,91),(31,101)]:
        formula = notes.get('G'+str(row), (None,''))[1].replace('$','')
        if not re.search(r"'Trial Balance'!J"+str(target)+r'(?![0-9])', formula):
            raise ValidationError('The references in Notes 1-4 have changed. Check the workbook layout.')
    salt = secrets.token_hex(20)
    rows = {}
    for i in range(3,169):
        value, formula = cells.get(f'A{i}', (None,''))
        code = str(value).strip()
        if formula or not re.fullmatch('[0-9]{3,9}', code) or tag(salt, code) in rows:
            raise ValidationError(f'Check the unique account number on Trial Balance row {i}.')
        cached = val(f'G{i}')
        rows[tag(salt, code)] = [i, tag(salt, code, minor_units(cached)) if isinstance(cached,Decimal) else '']
    return dict(salt=salt, rows=rows, sha256=hashlib.sha256(raw).hexdigest())


def verify_index(index):
    if (not isinstance(index, dict) or set(index) != {'salt','rows','sha256'}
            or not re.fullmatch('[0-9a-f]{40}', str(index['salt']))
            or not re.fullmatch('[0-9a-f]{64}', str(index['sha256']))
            or not isinstance(index['rows'], dict) or len(index['rows']) != 166):
        raise ValidationError('Check the management reference file.')
    numbers = set()
    for key, pair in index['rows'].items():
        if (not re.fullmatch('[0-9a-f]{24}', key) or not isinstance(pair,list) or len(pair)!=2
                or type(pair[0]) is not int or not 3 <= pair[0] <= 168 or pair[0] in numbers
                or not isinstance(pair[1],str) or not re.fullmatch('(?:[0-9a-f]{24})?', pair[1])):
            raise ValidationError('Check the management reference rows.')
        numbers.add(pair[0])


@transaction.atomic
def register(home, company, index, actor=None):
    """A deployment can supply the original template index. Revisions are lead-reviewed."""
    verify_index(index)
    case = Case.objects.select_for_update().get(pk=home.pk)
    existing = ReportLedgerLayout.objects.filter(case=case, company=company).order_by('-pk').first()
    if existing and existing.sha256 == index['sha256']:
        return existing
    if existing and not actor:
        raise ValidationError('A different template is already installed. Review it with Finance.')
    obj = ReportLedgerLayout.objects.create(case=case, company=company, actor=actor,
        rows={'salt':index['salt'],'rows':index['rows']}, sha256=index['sha256'])
    if actor:
        event(actor,case,'finance.layout_indexed',version=obj.pk,sha256=obj.sha256)
    return obj


def locate(layout, account, period):
    if not layout or not account['unique']:
        return None, ''
    salt = layout.rows['salt']
    code = account['number']
    row, reference = layout.rows['rows'].get(tag(salt,code), (None, ''))
    if period != REFERENCE_PERIOD or not reference or account['closing'] is None:
        return row, ''
    same = hmac.compare_digest(reference,tag(salt,code,minor_units(account['closing'])))
    return row, 'matches' if same else 'different'
