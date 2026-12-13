"""Create a private, passive workbook snapshot without re-executing user formulae."""
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace
from io import BytesIO
import re
from zipfile import ZipFile, ZIP_DEFLATED
from defusedxml.common import DefusedXmlException
from django.core.exceptions import ValidationError
from xml.etree import ElementTree as ET

from adapters import case_uploads
from .report_books import Book, MAIN, REL, xml

NS = 'http://schemas.openxmlformats.org/package/2006/relationships'
CONTENT = 'http://schemas.openxmlformats.org/package/2006/content-types'


def pack(root):
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)


def fill(tab, entries):
    """Keep the template's existing styles and place only proven, missing numeric totals."""
    grid = tab.find(MAIN+'sheetData')
    if grid is None:
        raise ValidationError('This sheet has no data area.')
    cells = {c.get('r'):c for c in grid.iter(MAIN+'c')}
    for address, amount in entries.items():
        cell = cells.get(address)
        if cell is None:
            col, number = re.fullmatch(r'([A-Z]+)(\d+)',address).groups()
            row = grid.find(f"{MAIN}row[@r='{number}']")
            if row is None:
                index = next((i for i,r in enumerate(grid) if int(r.get('r','0'))>int(number)),len(grid))
                row = ET.Element(MAIN+'row',r=number)
                grid.insert(index,row)
            def column(c):
                letters = c.get('r','').rstrip('0123456789')
                return (len(letters),letters)
            index = next((i for i,c in enumerate(row) if column(c)>(len(col),col)),len(row))
            cell = ET.Element(MAIN+'c',r=address)
            row.insert(index,cell)
        for child in list(cell):
            cell.remove(child)
        cell.set('t','n')
        ET.SubElement(cell,MAIN+'v').text = amount


def build(data, view):
    # Keep the native sheet order, dimensions, widths, styles, merged cells, labels,
    # numbers, scale, and cached results. No executable content or external references.
    book = Book(data)
    source = book.archive
    target = BytesIO()
    workbook = ET.Element(MAIN+'workbook')
    sheets = ET.SubElement(workbook,MAIN+'sheets')
    types = ET.Element('Types',xmlns=CONTENT)
    ET.SubElement(types,'Default',Extension='rels',ContentType='application/vnd.openxmlformats-package.relationships+xml')
    ET.SubElement(types,'Default',Extension='xml',ContentType='application/xml')
    root = ET.Element('Relationships',xmlns=NS)
    relation = REL[1:-1]+'/'
    ET.SubElement(root,'Relationship',Id='rId1',Type=relation+'officeDocument',Target='xl/workbook.xml')
    rels = ET.Element('Relationships',xmlns=NS)

    def part(path, kind):
        ET.SubElement(types,'Override',PartName='/xl/'+path,
                      ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.'+kind+'+xml')

    def link(path, kind, key):
        ET.SubElement(rels,'Relationship',Id=key,Type=relation+kind,Target=path)

    with ZipFile(target,'w',ZIP_DEFLATED) as out:
        part('workbook.xml','sheet.main')
        existing = xml(source.read('xl/workbook.xml')).find(MAIN+'sheets')
        for kind in ('styles','sharedStrings'):
            path = kind+'.xml'
            if 'xl/'+path in source.namelist():
                xml(source.read('xl/'+path))
                out.writestr('xl/'+path,source.read('xl/'+path))
                link(path,kind,kind)
                part(path,kind)
        def append(name,tab,state='visible'):
            index = str(len(sheets)+1)
            path = 'worksheets/sheet'+index+'.xml'
            key = 'rId'+index
            ET.SubElement(sheets,MAIN+'sheet',{'name':name,'sheetId':index,'state':state,REL+'id':key})
            out.writestr('xl/'+path,pack(tab))
            part(path,'worksheet')
            link(path,'worksheet',key)

        for original in existing:
            name = original.attrib['name']
            tab = xml(source.read(book.paths[name]))
            clean = ET.Element(MAIN+'worksheet')
            for n in tab:
                if n.tag in {MAIN+t for t in ('dimension','sheetFormatPr','cols','sheetData','mergeCells','pageMargins')}:
                    clean.append(n)
            for cell in clean.iter(MAIN+'c'):
                for child in list(cell):
                    if child.tag not in (MAIN+'v',MAIN+'is'):
                        cell.remove(child)
            if name in view.get('generated',{}):
                fill(clean,view['generated'][name])
            append(name,clean,original.get('state','visible'))
        note = ET.Element(MAIN+'worksheet')
        cols = ET.SubElement(note,MAIN+'cols')
        for i,width in enumerate((24,46,24,34,70),1):
            ET.SubElement(cols,MAIN+'col',min=str(i),max=str(i),width=str(width),customWidth='1')
        grid = ET.SubElement(note,MAIN+'sheetData')
        def record(*values):
            n = str(len(grid)+1)
            row = ET.SubElement(grid,MAIN+'row',r=n)
            for col,v in zip('ABCDE',values):
                cell = ET.SubElement(row, MAIN+'c',r=col+n,t='inlineStr')
                ET.SubElement(ET.SubElement(cell,MAIN+'is'),MAIN+'t').text = str(v or '')
        record('Finance review',view['period'],view['state'],'Version '+str(view['version']),view['sha256'])
        record('Source values','Saved values and generated totals','NGN','Private Finance copy')
        record('Check','Description','Difference','Result','Follow-up')
        for check in view['checks']:
            record('Comparison',check['label'],check['difference'],'Matches' if check['passed'] else 'Review',check['action'] if not check['passed'] else '')
        record('Section','Figure','Naira','Source','Evidence needed or supplied')
        for f in view['figures']:
            record(f['section'],f['label']+' · '+f['basis'],f['amount'],f['source'],f['support'] or f['gap'])
        append('Finance review',note)
        out.writestr('[Content_Types].xml',pack(types))
        out.writestr('_rels/.rels',pack(root))
        out.writestr('xl/_rels/workbook.xml.rels',pack(rels))
        out.writestr('xl/workbook.xml',pack(workbook))
    result = target.getvalue()
    copy = Book(result)
    if list(copy.paths) != list(book.paths)+['Finance review']:
        raise ValidationError('Check the output sheet list.')
    for f in view['figures']:
        sheet,addr = f['source'].rsplit('!',1)
        computed = view.get('generated',{}).get(sheet,{}).get(addr)
        expected = book.value(sheet,addr) if computed is None else Decimal(computed)
        if expected != copy.value(sheet,addr):
            raise ValidationError('Check the exported figures.')
    return result


def snapshot(row,view):
    if view['state']=='approved':
        for approval in row.actions.all():
            if approval.action=='approved' and 'publication' in approval.payload:
                return verified_copy(approval.payload['publication'])
    try:
        return build(case_uploads.read(row),dict(view,generated=row.result.get('generated',{})))
    except (DefusedXmlException,ET.ParseError,KeyError,ValueError) as exc:
        raise ValidationError('This workbook cannot be safely exported. Check the workbook structure.') from exc


def verified_copy(receipt):
    data = case_uploads.read(SimpleNamespace(**receipt))
    if len(data)!=receipt['size'] or sha256(data).hexdigest()!=receipt['sha256']:
        raise ValidationError('The approved workbook could not be verified. Contact the administrator.')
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
