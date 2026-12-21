"""Finance Lead review of posted sales, independent of operational fees and cash."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
import json
import re

from django.core.exceptions import ValidationError
from django.db import transaction

from adapters import case_uploads, quickbooks_close, quickbooks_reports as qb
from apps.core.services import event
from apps.documents.contracts import digest

from . import intuit_connection, ledger_layout, report_inputs as inputs, report_ledger
from .report_calculations import money
from .report_layout import Layout
from .report_models import ReportLedgerSource

COLUMNS = ('Journal','Line','Posted','Report line','Posted NGN','Customer','Product','Unit',
           'Date earned','Share NGN','Activity','Reference','Classification reference','Description')
SHEET = 'Sales review'
MAX_ROWS = 4000  # 14 fields per line, within the bounded worksheet reader.


def require(condition, message):
    if not condition:
        raise ValidationError(message)


def postings(read, layout):
    """Only map by a unique account number on the verified income statement."""
    if not layout or not read.payload.get('sales'):
        return []
    codes = {}
    for item in read.payload['accounts']:
        if item['type']=='Income' and item['monthly']:
            number, _ = ledger_layout.locate(layout,item,read.period)
            codes[item['id']] = ledger_layout.INCOME_ROWS.get(number)
    rows = []
    for raw in read.payload['sales']:
        code = codes.get(raw['account'])
        if code not in inputs.SALES:
            return []
        rows.append(dict(raw, code=code))
    return rows


def carry(read):
    """A prior classification is only a suggestion for the exact same journal line."""
    old = ReportLedgerSource.objects.filter(
        reading__case=read.case, reading__grant=read.grant, batch__source='sales',
        batch__case=read.case, batch__period__gte=read.period[:4]+'-01',
        batch__period__lte=read.period).select_related('batch').order_by('-batch__period','-pk').first()
    return old


def signature(row):
    return digest(['ledger-sale/v1',row])


def complete_selection(link):
    """Match the Lead's review to every reconciled posting, including split sales."""
    postings = link.reading.payload.get('sales')
    if not postings or len(postings) != len(link.selection):
        return False
    # accept() saves these in reading order after classify() checks each share
    # and every month. A normal sales upload has no such reviewed inventory.
    return all(choice.get('ref') == row['ref'] and choice.get('code') in inputs.SALES
               and choice.get('signature') == signature(dict(row, code=choice['code']))
               for row, choice in zip(postings, link.selection))


class Review:
    def __init__(self, read, layout, previous, prior):
        self.read = read
        self.prior = str(prior.pk if prior else 0)
        self.rows = postings(read,layout)
        self.suggestions = defaultdict(list)
        if previous:
            for value in previous.batch.records:
                if value.get('posting'):
                    self.suggestions[value['posting']].append(value)
        self.pin = digest(['finance-sales/v1',str(read.case_id),read.period,read.fingerprint,
                           layout.pk if layout else None, self.prior, previous.pk if previous else None])
        self.by_reference = {digest([self.pin,r['ref']])[:24]: r for r in self.rows}
        require(len(self.rows)==len(self.by_reference),'Check repeated sales references before using this sheet.')

    def preview(self, accepted):
        count = len(self.rows)
        copied = sum(signature(r) in self.suggestions for r in self.rows)
        if not self.read.payload.get('sales'):
            message = 'Refresh the books or supply the sales breakdown. No complete list of posted sales is available.'
        elif not count:
            message = 'Match each income account to a sales line in the April reference or supply the sales file.'
        else:
            message = (f'{count} posted sales lines agree with the monthly accounts. '
                       f'{copied} have matching earlier choices to check. '
                       'Confirm who earned each amount and when. Keep the posting and its customer split together.')
        return dict(count=count, carried=copied, pin=self.pin, message=message, accepted=accepted,
                    products=inputs.PRODUCTS, units=list(inputs.UNITS))

    def workbook(self, notes=None):
        book = Layout()
        book.row(SHEET,1,COLUMNS,True)
        book.choices[SHEET] = {'G':inputs.PRODUCTS, 'H':inputs.UNITS}
        n = 1
        for ref, item in self.by_reference.items():
            for old in self.suggestions.get(signature(item)) or [{}]:
                n += 1
                require(n<=MAX_ROWS+1,'Use the full sales input file for this many splits.')
                book.row(SHEET,n,[
                    item['journal'],item['line'],item['date'],item['code'],Decimal(item['amount']),
                    old.get('customer',''),old.get('product',''),old.get('unit',''),old.get('date',item['date']),
                    Decimal(old.get('posted_amount',item['amount'])),old.get('activity',''),
                    ref,old.get('classification_ref',''),(notes or {}).get(item['ref'],'')])
        raw = book.render()
        require(len(raw)<=case_uploads.LIMIT,'Use the sales input file for this volume.')
        return raw

    def classify(self, rows):
        """Every share keeps the sign of its posting. Reconcile each line before any aggregation."""
        require(2 <= len(rows) <= MAX_ROWS+1 and tuple(rows[0]) == COLUMNS,
                'Use the downloaded sales review headings and keep every posting.')
        records = []
        totals = defaultdict(Decimal)
        parts = defaultdict(int)
        seen = set()
        activity_refs = set()
        for n, fields in enumerate(rows[1:], 2):
            prefix = f'Sales row {n}. '
            require(len(fields)==len(COLUMNS),prefix+'Check the number of columns.')
            journal,line,day,code,gross,customer,product,unit,earned,share,activity,ref,basis,_ = (
                cell.strip() for cell in fields)
            item = self.by_reference.get(ref)
            require(item is not None,
                    prefix+'This posting does not belong to the current sheet. Download the latest version.')
            require([journal,line,day,code]==[item[k] for k in ('journal','line','date','code')],
                    prefix+'Keep the journal, line, date and report heading unchanged.')
            for amount in [gross,share]:
                require(re.fullmatch(r'-?[0-9]{1,16}(\.[0-9]{1,2})?',amount),
                        prefix+'Use naira amounts with up to two decimal places.')
            total, value = Decimal(gross),Decimal(share)
            require(total==Decimal(item['amount']) and value and (value>0)==(total>0),
                    prefix+'Keep the posted amount and use the same sign for each share.')
            require(customer and len(customer)<=120 and len(activity)<=100 and len(basis)<=120 and
                    not re.search(r'[\x00-\x1f]',customer+activity+basis),prefix+'Check the customer and references.')
            require(product in inputs.PRODUCTS, prefix+'Choose a listed product.')
            require(unit in inputs.UNITS, prefix+'Choose a listed reporting unit.')
            try:
                valid = date.fromisoformat(earned).isoformat()==earned and earned[:7]==day[:7]
            except ValueError:
                valid = False
            require(valid, prefix+'Use a date earned in the posted month or supply the adjusted sales file.')
            key = ref,customer.casefold(),product,unit,earned,activity.upper()
            require(key not in seen,prefix+'Combine repeated shares for this customer, date, product and unit.')
            seen.add(key)
            if activity:
                require(activity.upper() not in activity_refs,prefix+'Use each service activity only once.')
                activity_refs.add(activity.upper())
            totals[ref] += value
            parts[ref] += 1
            records.append(dict(date=earned,reference=f'Sale-{ref}-{parts[ref]}',customer=customer,code=code,
                product=product,unit=unit,quantity='',rate='',activity=activity,classification_ref=basis,
                journal=journal,journal_line=line,
                posted_amount=money(value),posting=signature(item),posted_date=day))
        for ref, item in self.by_reference.items():
            label = f"Journal {item['journal']} line {item['line']}"
            require(ref in totals, label+' is missing. Keep every posting.')
            require(totals[ref]==Decimal(item['amount']), label+' does not add up. Check the shares.')
        expected = {self.read.period[:4]+f'-{i:02}' for i in range(1,int(self.read.period[5:])+1)}
        require({row['date'][:7] for row in records}==expected,
                'A month has no posted activity. Supply a sales file confirming the quiet months or the missing entries.')
        return records


def current(actor, case_id, period, kind, pin, *, lock):
    from .preparation import scope
    require(kind in ('accounts','units'),'Choose management accounts or business-unit financials.')
    case = scope(actor,case_id,period,kind,lock=lock)
    cfg, grant, tag = report_ledger.grant(actor,case,lock=lock)
    read = report_ledger.latest(case,period,kind)
    require(report_ledger.usable(read,tag),'Refresh the books before reviewing sales.')
    active = inputs.current(case,period).get('sales')
    review = Review(read, report_ledger.layout_for(case,cfg), carry(read), active)
    require(review.pin==pin and review.rows,'STALE_VERSION: Download the current sales review sheet and check the new figures.')
    return review, cfg, grant, active


def download(actor, case_id, period, kind, data):
    review, cfg, grant, _ = current(actor,case_id,period,kind,data['pin'],lock=False)
    notes = None
    if data['descriptions']:
        # Only on a specific request, outside the transaction. The worksheet is
        # a private response. Neither stored source rows nor model messages get notes.
        try:
            token = intuit_connection.access_token(review.read.case,cfg,str(grant.generation))
            notes = quickbooks_close.sales_descriptions((cfg['environment'],cfg['realm']),token,review.read.payload)
        except (qb.Unavailable, ValidationError) as exc:
            raise ValidationError('Could not verify journal descriptions. Refresh the books or download without them.') from exc
    raw = review.workbook(notes)
    with transaction.atomic():
        checked, _, _, _ = current(actor,case_id,period,kind,data['pin'],lock=True)
        event(actor,checked.read.case,'finance.sales_sheet_downloaded',reading=checked.read.pk,
              period=period,lines=len(checked.rows),descriptions=notes is not None)
    return raw


def accept(actor, case_id, period, kind, file, data):
    from . import reports
    require(data.get('coverage')=='all-postings-reviewed' and 0<len(data['note'].strip())<=800,
            'Confirm the complete sales breakdown and give a review reference.')
    current(actor,case_id,period,kind,data['pin'],lock=False)
    require(file.name.lower().endswith('.xlsx'),'Choose the completed sales review workbook.')
    raw = file.read(case_uploads.LIMIT+1)
    require(0<len(raw)<=case_uploads.LIMIT,'Choose the completed workbook up to 5 MB.')
    rows = inputs.read_rows('sales', file, raw, headings=COLUMNS)
    with transaction.atomic():
        review, _, _, previous = current(actor,case_id,period,kind,data['pin'],lock=True)
        read = review.read
        require(read.payload['complete'],'Wait until the period is closed to confirm sales.')
        require(data['prior']==review.prior,'STALE_VERSION: Review the latest sales file.')
        reports.correction_target(actor,read.case,period,kind,data.get('corrects'),editing=True)
        records = review.classify(rows)
        # Store the reviewed facts, not the uploaded worksheet or the optional descriptions.
        clean = json.dumps(dict(format='psl.posted-sales/1',period=period,reading=read.fingerprint,
                                rows=records),sort_keys=True,separators=(',',':')).encode()
        batch = inputs.save_batch(actor,read.case,period,'sales',previous,clean,records)
        source = ReportLedgerSource.objects.create(batch=batch,reading=read,reason=data['note'].strip(),
            selection=[dict(ref=r['ref'],signature=signature(r),code=r['code']) for r in review.rows])
        event(actor,read.case,'finance.ledger_schedule_confirmed',reading=read.pk,source='sales',
              batch=batch.pk,version=batch.version,postings=len(review.rows),records=len(records),decision=source.pk,
              corrects=data.get('corrects'))
    return batch
