"""Create a private, passive workbook snapshot without re-executing user formulae."""
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace
from defusedxml.common import DefusedXmlException
from django.core.exceptions import ValidationError
from xml.etree import ElementTree as ET

from adapters import case_uploads
from .report_books import Book

NS = 'http://schemas.openxmlformats.org/package/2006/relationships'
CONTENT = 'http://schemas.openxmlformats.org/package/2006/content-types'


def pack(root):
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)


EXPORT_FORMAT = 'finance-review/figures-v3'
NOT_IN = 'What’s not in yet'
NO_POSTINGS = 'No postings'
MONTH_NOTES = 'Earlier months'


def _review_sheets(row):
    """Only a server-generated edition can attest to the supporting sheet schemas."""
    from .generation import workbook_key
    pin = row.result.get('source_pin')
    if not pin or row.key != workbook_key(row.case_id, pin, row.sha256):
        return {}
    if row.kind == 'receivables':
        return {'GL': 'H', 'Book comparison': 'C', 'Open invoices': 'I',
                'Invoice Report': 'H', 'Source bills': 'J', 'Source settlements': 'F'}
    if row.kind in ('accounts', 'units') and 'Service checks' in row.result['sheets']:
        return {'Service checks': 'K', 'Source sales': 'J'}
    return {}


def build(data, view, *, review_sheets=None):
    # Rebuild passive cells only. Uploaded reports contribute reviewed figures
    # even if their sheet names imitate the generator's reconciliation schedules.
    from .report_layout import Layout
    from .report_gaps import months_text
    book = Book(data)
    layout = Layout()
    month = months_text([view['period']])
    cells = {}
    headings = {}
    if view.get('not_in'):
        # The workbook opens with what is missing, before any figure.
        top = 1
        if view.get('provisional'):
            layout.row(NOT_IN, 1, ['Provisional: approved with the items below not in'], True)
            top = 2
        layout.row(NOT_IN, top, ['What is not in yet', 'What the report does instead', 'Who supplies it'], True)
        for n, item in enumerate(view['not_in'], top+1):
            layout.row(NOT_IN, n, [item['what'], item['instead'], item['who']])
    if view.get('no_postings'):
        layout.row(NO_POSTINGS, 1, ['Account', 'Months counted as ₦0'], True)
        for n, item in enumerate(view['no_postings'], 2):
            layout.row(NO_POSTINGS, n, [item['account'], item['months']])
    if view.get('month_notes'):
        layout.row(MONTH_NOTES, 1, ['How the earlier months are worked out'], True)
        for n, words in enumerate(view['month_notes'], 2):
            layout.row(MONTH_NOTES, n, [words])
    for figure in view['figures']:
        sheet, address = figure['source'].rsplit('!', 1)
        generated = view.get('generated', {}).get(sheet, {}).get(address)
        value = book.value(sheet, address) if generated is None else Decimal(generated)
        if figure['amount'] is None:
            value = None
        elif not isinstance(value, Decimal):
            raise ValidationError('Check the numeric source for the exported figure.')
        layout.set(sheet, address, value)
        cells[sheet, address] = value
        column = address.rstrip('0123456789')
        row = address[len(column):]
        label = figure['label'].removeprefix(figure['section']+' · ')
        headings.setdefault((sheet,'A'+row),label)
        headings.setdefault((sheet,column+'1'),figure['section'])
        thousands = sheet in ('Income statement', 'Notes 1-4', 'BalanceSheet', 'Statement of Cashflows')
        units = "Amounts in thousands (NGN '000)" if thousands else "Amounts in NGN"
        headings[sheet,'A1'] = month + ' · ' + units
    for (sheet, address), heading in headings.items():
        if (sheet,address) not in cells:
            layout.set(sheet,address,heading)

    for sheet in book.paths:
        name, _, page = sheet.rpartition(' ')
        base = name if page.isdecimal() and name.startswith(('Source ', 'Service checks', 'Open invoices', 'Invoice Report', 'GL')) else sheet
        last = (review_sheets or {}).get(base)
        if not last:
            continue
        for address, (value, formula) in book.read(sheet).items():
            column = address.rstrip('0123456789')
            if len(column) == 1 and column <= last and not formula:
                layout.set(sheet, address, value)
        layout.set(sheet, 'A1', book.label(sheet, 'A1') + ' · Amounts in NGN')
        layout.heading.add((sheet, 1))
        if base.startswith('Source '):
            layout.heading.add((sheet, 2))

    review = 'Finance review'
    layout.row(review, 1, [review, month, view['state']+(', provisional' if view.get('provisional') else ''), 'Version '+str(view['version']),
                           view['sha256'], EXPORT_FORMAT], True)
    layout.row(review, 2, ['Source values', 'Reviewed amounts and generated totals', 'NGN', 'Private Finance copy'])
    layout.row(review, 3, ['Check','Description','Difference','Result','Follow-up'], True)
    for n, check in enumerate(view['checks'], 4):
        layout.row(review, n, ['Comparison', check['label'], check['difference'],
                               'Matches' if check['passed'] else 'Review', '' if check['passed'] else check['action']])
    header = 4 + len(view['checks'])
    layout.row(review, header, ['Section','Figure','Naira','Source','Evidence needed or supplied','Qualification'], True)
    for n, f in enumerate(view['figures'], header+1):
        layout.row(review, n, [f['section'], f['label']+' · '+f['basis'], f['amount'],
                               f['source'], f['support'] or f['gap'], f.get('note', '')])
    result = layout.render()
    copy = Book(result)
    if list(copy.paths) != list(layout.sheets) or any(
            copy.value(sheet, addr) != expected for (sheet, addr), expected in cells.items()):
        raise ValidationError('Check the exported figures and sheet list.')
    return result


def snapshot(row,view):
    if view['state']=='approved':
        for approval in row.actions.all():
            if approval.action=='approved' and 'publication' in approval.payload:
                return verified_copy(approval.payload['publication'])
    try:
        return build(case_uploads.read(row),dict(view,generated=row.result.get('generated',{})),
                     review_sheets=_review_sheets(row))
    except (DefusedXmlException,ET.ParseError,KeyError,ValueError) as exc:
        raise ValidationError('This workbook cannot be safely exported. Check the workbook structure.') from exc


def verified_copy(receipt):
    data = case_uploads.read(SimpleNamespace(**receipt))
    if len(data)!=receipt['size'] or sha256(data).hexdigest()!=receipt['sha256']:
        raise ValidationError('The approved workbook could not be verified. Contact the administrator.')
    # Historical downloads also use this path. Never silently rewrite a sealed
    # approval, or serve a pre-projection package containing unreviewed sources.
    if Book(data).value('Finance review', 'F1') != EXPORT_FORMAT:
        raise ValidationError('This older workbook needs a new reviewed export before download.')
    return data


def publish(row,view):
    """Seal and read back the approved private workbook before committing its approval."""
    from apps.documents.contracts import digest
    try:
        data = snapshot(row,dict(view,state='approved'))
        if len(data)>case_uploads.LIMIT:
            raise ValidationError('The reviewed workbook exceeds private file storage limits.')
        checksum = sha256(data).hexdigest()
        key = digest(['finance-publication/v1',str(row.case_id),row.pk,view['pin'],checksum])
        receipt = dict(key=key,sha256=checksum,size=len(data))
        case_uploads.put(key,data)
        verified_copy(receipt)
        return receipt
    except OSError as exc:
        raise ValidationError('Approval paused. The private workbook could not be saved and verified. Retry this version.') from exc
