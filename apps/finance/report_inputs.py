"""Finance imports v1. Whole-source replacement, explicit coverage, no inferred journal policy."""
import csv
import hashlib
import io
import re
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404

from adapters import case_uploads
from apps.core.services import event
from apps.documents.contracts import digest
from apps.policy.finance_validators import FINANCE_KEY_MAX
from . import revenue
from .report_books import Book, MAIN, xml
from .report_calculations import period_start, period_after
from .report_models import ReportInput

POOL_TOKEN_MAX = FINANCE_KEY_MAX + 1  # leading @
FIELD_LIMITS = {'customer': 120, 'unit': POOL_TOKEN_MAX, 'pool': POOL_TOKEN_MAX}

# Classification follows the supplied Notes 1–4, income detail and position rows.
NOTES = {
    9:'baas', 10:'pos_finance', 11:'development', 12:'maintenance', 13:'it', 14:'implementation',
    18:'baas_cost', 19:'development_cost', 20:'discount', 21:'implementation_cost',
    28:'other_income', 29:'exchange_gain', 31:'finance_charge',
    36:'salary', 37:'paye', 38:'employee_pension', 39:'employer_pension', 40:'allowances',
    46:'promotion', 47:'audit', 48:'infrastructure', 49:'consultancy', 50:'subscriptions',
    51:'legal', 52:'rent', 53:'repairs', 54:'strategy', 55:'insurance', 56:'travel', 57:'directors', 58:'other_expenses',
}
PRODUCTS = ['verification','account_creation','qr','inward','outward','lending','pos','it','development',
            'maintenance','implementation','bill_payments','pos_finance','direct_debit','subscription',
            'retainer','engineering','security','core_banking']
UNITS = ('BaaS','IT Services','SaaS','Bank')
POSITION = {8:'bank',9:'other_assets',10:'securities',11:'associates',12:'equipment',13:'intangibles',
            14:'deferred_tax',20:'tax_due',21:'liabilities',26:'capital',27:'premium',28:'retained',
            30:'directors_balance',31:'reserves'}
CASH = {11:'sale_gain_adjustment',13:'disposal_loss',23:'tax_paid',28:'sale_proceeds',29:'investments',
        30:'derecognition',31:'equipment_purchased',32:'intangibles_purchased',39:'other_financing'}
SALES = list(NOTES.values())[:6]
DIRECT = [NOTES[k] for k in range(18,22)]
PAY = list(NOTES.values())[13:18]
OTHER = ['depreciation','amortisation','impairment','revaluation','tax','shared_services']
COSTS = [v for v in NOTES.values() if v not in SALES+PAY]+OTHER
DUE = ['opening','invoice','debit','credit','receipt','reversal','withholding','writeoff','void']
SPECS = {
    'sales': ('Sales earned','customer code product unit quantity rate activity classification_ref',
              'Use the reporting unit on the sales record. For a checked fee, enter its activity reference and '
              'leave quantity and rate blank. If the service team and reporting unit differ, include the record '
              'that explains the assignment in classification_ref. For other sales, give quantity and price. '
              'Use 1 for a fixed fee. A sample row is 2026-04-03,SALE1,Example,baas,verification,BaaS,10,100,,'),
    'costs': ('Expenses and other income','account code unit amount',
              'Use signed expense amounts, positive for costs. Include depreciation, other income and tax. Use Company for company-only lines.'),
    'pay': ('Staff costs from HR','code unit amount',
            'Use team totals only. Separate net salary, deductions, employer pension and allowances without counting gross pay again.'),
    'split': ('How shared costs are divided','pool unit weight',
              'Use the agreed weights for each month. A pool starts with @ in the unit field. Use the same name here.'),
    'position': ('Opening and closing balances','basis account code amount',
                 'Use opening at 1 January and closing at month end. Supply normal positive balances, net of adjustments. Include bank and placements separately.'),
    'cash': ('Historical cash adjustments','code amount',
             'Year to date. Use positive cash in and negative cash out. Include non-cash adjustments with their effect on cash.'),
    'budget': ('Monthly targets','code amount','Monthly plan for the whole year. Use the same classifications as sales, costs and pay.'),
    'bills': ('Customer invoices and opening debts','customer invoice due type amount tax',
              'List each unpaid invoice once, with its customer and invoice number. For a new invoice, give the fee before tax and the tax separately. To use an invoice made in the factory, write factory in the type column, with the customer, the issue date and the invoice number or the original work reference. Leave the amount, tax and due date empty. Its corrections and payments are included automatically.'),
    'settlements': ('Payments and corrections','customer invoice type amount',
                    'Include all activity through the cutoff. Add a row with the month-end date and reference complete to confirm the full population. Use a dated none row if the reporting month has no activity. Enter positive amounts against the original bill. Separate cash applied, accepted withholding and corrections.'),
    'control': ('Customer debt in the ledger','account amount',
                'List the separate month-end balances of the receivable accounts. These are an independent check.'),
    'banks': ('Available opening cash','account amount','Enter the spendable opening balance of each account on the first day of the plan.'),
    'plan': ('Expected receipts and spending','direction line description amount received customer invoice',
             'Use one dated line per expectation. Enter amounts already settled separately as positive amounts. Only line 3 allows a negative net BaaS amount after deductions. Do not list those deductions again. For open bills use the prior month’s approved balance by customer and invoice.'),
    # Made only by the Finance Lead's use of the books (report_gaps), never uploaded.
    'posted': ('Income and staff totals from QuickBooks', 'account unit code amount',
               'The books’ own totals, used until the detailed sales and pay files are in.'),
}
CODES = dict(posted=SALES+['sales_total','other_income','exchange_gain','staff_total'],
             sales=SALES, costs=COSTS, pay=PAY, budget=SALES+COSTS+PAY,
             position=list(POSITION.values())+['placements'], cash=list(CASH.values()))
REQUIRED = dict(accounts=['sales','costs','pay','position','cash','budget'],
                units=['sales','costs','pay'], receivables=['bills','settlements','control'],
                forecast=['banks','plan'])
IN = {3:'BaaS net income',4:'Retainers and project delivery',5:'Other receipts',6:'Group retainers',
      7:'Other retainers',8:'API receipts',9:'Software receivables',10:'Contract receivables',
      11:'Group software receivables',12:'Other software receivables',13:'Interest and cashback',14:'Financing'}
OUT = {17:'Gross salary',18:'Contract costs',19:'Shared services',20:'Legal',21:'Suppliers',22:'Licences',
       23:'Cards',24:'Application tax',25:'Loan repayments',26:'Bonus',27:'VAT',28:'Withholding',
       29:'Tax payments',30:'Payroll deductions',31:'Rent',32:'Other expenses and consulting'}


def columns(source):
    return ['date','reference',*SPECS[source][1].split()]


def guide(source):
    help_text = SPECS[source][2]
    if source in CODES:
        help_text += ' Include explicit zeros for inactive classifications. Missing amounts stay unknown.'
    if source in ('sales','costs','pay'):
        help_text += ' Cover each reporting unit and month, or use a dated none row for a month with no activity.'
    if source in CODES:
        help_text += ' Codes — '+', '.join(CODES[source])+'.'
    if source=='sales':
        help_text += ' Products — '+', '.join(PRODUCTS)+'.'
    if source in ('sales','costs','pay','split'):
        help_text += ' Units — '+', '.join(UNITS)+'.'
    if source=='position':
        help_text += ' Basis — opening or closing.'
    if source in ('bills','settlements'):
        help_text += ' Types — '+', '.join(DUE[:2]+['factory'] if source=='bills' else DUE[2:])+'.'
    if source=='plan':
        help_text += ' Directions — in or out. Lines — '+', '.join(f'{k} {v}' for k,v in (IN|OUT).items())+'.'
    return help_text


def current(case, period):
    return {s.source:s for s in ReportInput.objects.filter(case=case,period=period)
            .order_by('source','-version').distinct('source')}


MAX_RECORDS = 10_000


def row_limit(source):
    # Include the header and room for one possible settlement declaration.
    return MAX_RECORDS + (2 if source == 'settlements' else 1)


def within_record_limit(source, records):
    return len(records) <= MAX_RECORDS or (
        source == 'settlements' and len(records) == MAX_RECORDS + 1
        and any(row.get('population_complete') for row in records))


def read_rows(source, file, raw, *, headings=None):
    headings = headings or columns(source)
    if file.name.lower().endswith('.csv'):
        try:
            rows = []
            max_rows = row_limit(source)
            remaining = min(120_000, max_rows * len(headings))
            # A row of millions of commas can exhaust memory inside csv.reader
            # before it yields even one list. Bound the encoded record first.
            record_size = 0
            def lines():
                nonlocal record_size
                for line in io.StringIO(raw.decode('utf-8-sig'), newline=''):
                    # A quoted field may span many physical lines in one CSV record.
                    record_size += len(line)
                    if record_size > 4096 * len(headings):
                        raise ValidationError('CSV record exceeds the input width limit.')
                    yield line
            for row in csv.reader(lines(), strict=True):
                record_size = 0
                remaining -= len(row)
                if len(row) > len(headings) or remaining < 0 or len(rows) >= max_rows:
                    raise ValidationError('Check the column count and the 10,000-record CSV limit.')
                rows.append(row)
            return rows
        except (UnicodeError,csv.Error) as exc:
            raise ValidationError('Choose a UTF-8 CSV with the downloaded headings.') from exc
    if not file.name.lower().endswith('.xlsx'):
        raise ValidationError('Choose CSV or Excel (.xlsx).')
    book = Book(raw)
    if len(book.paths)!=1:
        raise ValidationError('Use one worksheet per input file.')
    props = xml(book.archive.read('xl/workbook.xml')).find(MAIN+'workbookPr')
    epoch = date(1904,1,1) if props is not None and props.get('date1904') in ('1','true') else date(1899,12,30)
    rows = {}
    for address,(value,formula) in book.read(next(iter(book.paths))).items():
        if formula or len(address)>6 or not address[1:].isdigit() or not 'A'<=address[0]<chr(65+len(headings)):
            raise ValidationError('Use plain records in the requested columns, without formulas.')
        n = int(address[1:])
        if n>1 and isinstance(value,Decimal) and headings[ord(address[0])-65] in ('date','due','Posted','Date earned'):
            if value!=int(value) or not 61<=value<=100000:
                raise ValidationError(f'Check the Excel date in {address}.')
            value = (epoch+timedelta(days=int(value))).isoformat()
        rows.setdefault(n,['']*len(headings))[ord(address[0])-65] = str(value if value is not None else '')
    return [rows[n] for n in sorted(rows)]


def closing_date(start):
    return start.replace(day=monthrange(start.year,start.month)[1]).isoformat()


def off_date_balances(batches,start):
    """Old extracts could contain a mix of closing dates. Withhold each affected total in full."""
    end = closing_date(start)
    return [source for source in ('control','position') if batches.get(source) and
            any(row['date']!=end for row in batches[source].records
                if source=='control' or row['basis']=='closing')]


def parse(source,period,file,raw,*,from_books=False):
    start = period_start(period)
    end = closing_date(start)
    header = columns(source)
    records = read_rows(source,file,raw)
    headings = [v.strip().lower() for v in records[0]] if records else []
    # A blank trailing workbook cell and a short CSV header both occur in the original sales template.
    legacy = source=='sales' and headings in (header[:-1],header[:-1]+[''])
    if (not legacy and headings!=header) or not 2 <= len(records) <= row_limit(source):
        raise ValidationError('Use the exact headings and 1 to 10,000 rows. For no activity use a dated none record.')
    seen = set()
    parsed = []
    markers = ('none', 'complete') if source == 'settlements' else ('none',)
    for n,row in enumerate(records[1:],2):
        def require(ok, message):
            if not ok:
                raise ValidationError(f'Row {n}. {message}')
        if 2<=len(row)<len(header) and row[1].strip().lower() in markers and not any(row[2:]):
            row += ['']*(len(header)-len(row))
        if source=='sales' and len(row)==len(header)-1:
            row.append('')
        require(len(row)==len(header),'Check the column count.')
        require(not legacy or not row[-1].strip(),'Add the classification_ref heading above the last column.')
        d = {k:v.strip() for k,v in zip(header,row)}
        require(all(len(v)<=FIELD_LIMITS.get(key, 100) and not re.search(r'[\x00-\x1f]',v)
                    for key,v in d.items()),'Use short, plain text.')
        try:
            day = date.fromisoformat(d['date'])
        except ValueError as exc:
            raise ValidationError(f'Row {n}. Use a date such as 2026-04-01.') from exc
        month = day.isoformat()[:7]
        require(day.isoformat()==d['date'],'Use YYYY-MM-DD dates.')
        if source=='plan':
            require(period<=month<=period_after(start,4),'Use one of the five forecast months.')
        elif source=='budget':
            require(day.year==start.year,'Use this budget year.')
        elif source=='banks':
            require(day==start,'Use the first day of the forecast.')
        elif source=='control' or (source=='position' and d['basis']=='closing'):
            require(d['date']==end,f'Use the month-end balance on {end}.')
        elif source=='position':
            require(d['basis']=='opening' and day==start.replace(month=1),
                    f'Use opening at {start.year}-01-01 or closing at {end}.')
        else:
            require(month<=period and (day.year==start.year or source in ('bills','settlements')),
                    'This item is outside the period.')
        reference = d['reference'].lower()
        declaration = source == 'settlements' and reference == 'complete' and not any(row[2:])
        marker = reference == 'none' or declaration
        if declaration:
            require(d['date'] == end, 'Confirm coverage with just the month-end date and complete.')
            d['reference'] = 'complete'
            d['population_complete'] = True
        elif marker:
            require(source not in ('banks','position','control','split') and not any(row[2:]),
                    'A none row only needs date and reference.')
            require(source not in ('bills','settlements') or month == period,
                    'Confirm no activity for the selected reporting month.')
            d['reference']='none'
        ident = (month if marker else '',d['reference'].casefold())
        require(d['reference'] and ident not in seen,'Supply a unique record reference.')
        seen.add(ident)
        if not marker:
            optional = {'sales':{'quantity','rate','activity','classification_ref'},'plan':{'customer','invoice','amount'}}.get(source,set())
            if source=='bills' and d['type']=='factory':
                optional = {'due','amount','tax'}
                require(not any(d[k] for k in optional),'The Factory supplies the due date and gross amount.')
            for k,v in d.items():
                require(v or k in optional, f'Supply {k}.')
                if v and k in ('amount','received','tax','rate','quantity','weight'):
                    places = 6 if k in ('quantity','weight','rate') else 2
                    require(re.fullmatch(r'-?[0-9]{1,13}(\.[0-9]{1,'+str(places)+'})?',v),f'Check {k} precision.')
                    signed_net = source=='plan' and d['direction']=='in' and d['line']=='3' and k=='amount'
                    if (source in ('plan','settlements','bills','split') or k=='rate') and not signed_net:
                        require(Decimal(v)>=0 and (k!='weight' or Decimal(v)>0),f'Check {k} sign.')
            if source in CODES:
                require(d['code'] in CODES[source],'Choose a listed code.')
            if 'unit' in d:
                company = d.get('code') in ('other_income','exchange_gain','revaluation','tax')
                require(d['unit']=='Company' if company else d['unit'] in UNITS or
                        ((source=='posted' or (source=='costs' and from_books)) and d['unit']=='Company') or
                        (source in ('pay','costs','posted') and d['unit'].startswith('@') and len(d['unit']) > 1),
                        'Use Company for this line.' if company else 'Choose a reporting unit from '+', '.join(UNITS)+'.')
            if source=='sales':
                require(d['product'] in PRODUCTS, 'Choose a product listed for this report.')
                if d['activity']:
                    require(not d['quantity'] and not d['rate'],
                            'Leave quantity and rate blank. The checked activity supplies both.')
                else:
                    require(d['quantity'] and d['rate'], 'Give quantity and price or link a checked activity.')
            if source=='split':
                require(d['pool'].startswith('@') and len(d['pool']) > 1,'Use a pool name starting with @.')
            if source in ('bills','settlements'):
                require(d['type'] in (DUE[:2]+['factory'] if source=='bills' else DUE[2:]),'Check the record type.')
                require(d['type']!='opening' or Decimal(d['tax'])==0,'Opening debts already include tax.')
                if source=='bills' and d['type']!='factory':
                    try:
                        date.fromisoformat(d['due'])
                    except ValueError as exc:
                        raise ValidationError(f'Row {n}. Supply the due date.') from exc
            if source=='plan':
                require(d['direction'] in ('in','out') and d['line'] in {str(i) for i in (IN if d['direction']=='in' else OUT)},
                        'Choose a line for this direction.')
                require((d['customer'] and d['invoice'] and d['direction']=='in' and not d['amount'])
                        or (not d['invoice'] and not d['customer'] and d['amount']),
                        'Link a customer and invoice or supply a planned amount, never both.')
        parsed.append(d)
    if not within_record_limit(source, parsed):
        raise ValidationError('Use up to 10,000 records for one Finance source.')
    months = {r['date'][:7] for r in parsed if r['reference']=='none'}
    if any(r['date'][:7] in months and r['reference']!='none' for r in parsed):
        raise ValidationError('Remove the none marker from months with records.')
    if any(r.get('population_complete') for r in parsed) and not any(
            r['date'][:7] == period and not r.get('population_complete') for r in parsed):
        raise ValidationError('Use a dated none row for a month with no activity.')
    return parsed


def settlement_coverage(batch):
    return {r['date'][:7] for r in batch.records
            if r['reference'] == 'none' or r.get('population_complete')} if batch else set()


@transaction.atomic
def replace(actor,case_id,period,source,file,prior,*,new_provenance=False):
    if source not in SPECS:
        raise ValidationError('Select a Finance input.')
    if source=='posted' and not new_provenance:
        raise ValidationError('These totals come from the books. Prepare the report to use them.')
    case = get_object_or_404(revenue.finance_cases(actor).select_for_update(),pk=case_id)
    before = current(case,period).get(source)
    if before and before.actor_id!=actor.pk and not revenue.finance_cases(actor,True).filter(pk=case.pk).exists():
        raise PermissionDenied()
    raw = file.read(case_uploads.LIMIT+1)
    if not raw or len(raw)>case_uploads.LIMIT:
        raise ValidationError('Choose an input file up to 5 MB.')
    sha = hashlib.sha256(raw).hexdigest()
    if before and before.sha256==sha and not new_provenance:
        # Replaying a previously accepted early closing must not look successful.
        if off_date_balances({source:before},period_start(period)):
            raise ValidationError(f'Use month-end balances dated {closing_date(period_start(period))}.')
        return before
    if str(before.pk if before else 0)!=prior:
        raise ValidationError('STALE_VERSION: Reload before replacing another input.')
    records = parse(source,period,file,raw,from_books=new_provenance)
    return save_batch(actor,case,period,source,before,raw,records)


def save_batch(actor,case,period,source,before,raw,records):
    """Store an already validated batch under the caller's locked Finance scope."""
    if not records or not within_record_limit(source, records) or not raw or len(raw) > case_uploads.LIMIT:
        raise ValidationError('Use up to 10,000 records and 5 MB for one Finance source.')
    sha = hashlib.sha256(raw).hexdigest()
    key = digest(['finance-input/v1',str(case.pk),source,period,sha])
    try:
        case_uploads.put(key,raw)
    except OSError as exc:
        raise ValidationError('Private storage is unavailable. Retry the same file.') from exc
    item = ReportInput.objects.create(case=case,period=period,source=source,actor=actor,key=key,
        version=before.version+1 if before else 1,sha256=sha,size=len(raw),records=records)
    event(actor,case,'finance.input_received',source=source,period=period,version=item.version,sha256=sha)
    from .preparation import changed
    changed(case,period,source)
    return item
