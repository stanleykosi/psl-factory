"""Passive PSL reporting layouts. Use the presentation rows, never copy historical customer records."""
from collections import defaultdict
import json
from pathlib import Path
from decimal import Decimal
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from django.core.exceptions import ValidationError
from .report_books import MAIN, REL, Book, CELL_LIMIT
from .report_export import pack, NS, CONTENT

# Only widths and row emphasis from the four Finance files. Never retain source data or relationships.
FORMAT = json.loads(Path(__file__).with_name('report_format.json').read_text(encoding='utf8'))

STYLES = b'''<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="1"><numFmt numFmtId="164" formatCode="#,##0.00#########;[Red](#,##0.00#########);0.00"/></numFmts>
<fonts count="3"><font><sz val="10"/><name val="Calibri"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="10"/><name val="Calibri"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF233B50"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="5"><xf xfId="0" numFmtId="0" fontId="0" fillId="0" borderId="0"/>
<xf xfId="0" numFmtId="164" fontId="0" fillId="0" borderId="0" applyNumberFormat="1"/>
<xf xfId="0" numFmtId="0" fontId="1" fillId="2" borderId="0" applyFont="1" applyFill="1"/>
<xf xfId="0" numFmtId="0" fontId="2" fillId="0" borderId="0" applyFont="1"/>
<xf xfId="0" numFmtId="164" fontId="2" fillId="0" borderId="0" applyFont="1" applyNumberFormat="1"/></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'''


def col(i):
    return (col((i-1)//26) if i>26 else '') + chr(65+(i-1)%26)


class Layout:
    def __init__(self):
        self.sheets = defaultdict(lambda:defaultdict(dict))
        self.heading = set()
        self.choices = defaultdict(dict)
        self.pages = {}

    def paginate(self, sheet, width, headers=1):
        # Reserve space for all header rows, even when some cells are blank.
        self.pages[sheet] = (CELL_LIMIT // width - headers, headers)

    def page(self, sheet, n):
        if sheet not in self.pages:
            return sheet, n
        capacity, headers = self.pages[sheet]
        if n <= headers:
            return sheet, n
        page, offset = divmod(n - headers - 1, capacity)
        if not page:
            return sheet, n
        target = f'{sheet} {page+1}'
        if target not in self.sheets:
            for row in range(1, headers+1):
                self.sheets[target][row] = self.sheets[sheet][row].copy()
                if (sheet, row) in self.heading:
                    self.heading.add((target, row))
        return target, offset + headers + 1

    def set(self, sheet, address, value):
        column = address.rstrip('0123456789')
        sheet, n = self.page(sheet, int(address[len(column):]))
        self.sheets[sheet][n][column] = value

    def row(self, sheet, n, values, header=False):
        sheet, n = self.page(sheet, n)
        if header:
            self.heading.add((sheet,n))
        for i,v in enumerate(values,1):
            self.sheets[sheet][n][col(i)] = v

    def sheet_xml(self,name):
        root = ET.Element(MAIN+'worksheet')
        view = ET.SubElement(ET.SubElement(root,MAIN+'sheetViews'),MAIN+'sheetView',workbookViewId='0',showGridLines='0')
        ET.SubElement(view, MAIN+'pane', ySplit='1',topLeftCell='A2',state='frozen')
        cols = ET.SubElement(root,MAIN+'cols')
        widths = defaultdict(lambda:21)
        template = FORMAT.get(name,{})
        for j,width in enumerate(template.get('widths',[]),1):
            widths[col(j)] = width
        occupied = set()
        data = ET.SubElement(root,MAIN+'sheetData')
        for n,items in sorted(self.sheets[name].items()):
            head = (name,n) in self.heading
            bold = n in template.get('bold',[])
            line = ET.SubElement(data,MAIN+'row',r=str(n),ht='21' if head else '16',customHeight='1')
            for c,v in sorted(items.items(), key=lambda x:(len(x[0]),x[0])):
                if v is None:
                    continue
                numeric = isinstance(v,(Decimal,int))
                occupied.add(c)
                cell = ET.SubElement(line,MAIN+'c',r=c+str(n),t='n' if numeric else 'inlineStr',
                                     s=('4' if bold else '1') if numeric else '2' if head else '3' if bold else '0')
                if numeric:
                    widths[c] = max(widths[c],len(f'{v:,.2f}')+4)
                    ET.SubElement(cell,MAIN+'v').text = format(v,'f') if isinstance(v,Decimal) else str(v)
                else:
                    ET.SubElement(ET.SubElement(cell,MAIN+'is'),MAIN+'t').text = str(v)
                    widths[c] = max(widths[c],min(75,len(str(v))+5))
        for i in range(1, max([sum((ord(c)-64)*26**j for j,c in enumerate(reversed(k))) for k in widths] or [1])+1):
            hidden = name=='INCOME LINE' and i>2 and col(i) not in occupied
            ET.SubElement(cols,MAIN+'col',min=str(i),max=str(i),width=str(widths[col(i)]),customWidth='1',
                          hidden='1' if hidden else '0')
        if choices := self.choices.get(name):
            # Choice lists contain fixed template labels only. Never interpolate source text into formula1.
            last = max(self.sheets[name])
            ET.SubElement(root,MAIN+'autoFilter',ref=f'A1:{col(len(self.sheets[name][1]))}{last}')
            validations = ET.SubElement(root,MAIN+'dataValidations',count=str(len(choices)))
            for column, options in choices.items():
                labels = ','.join(options)
                if len(labels)>253 or any(not v or not v.replace('_','').replace(' ','').isalnum() for v in options):
                    raise ValidationError('Check the choices in the Finance template.')
                title = self.sheets[name][1][column]
                rule = ET.SubElement(validations,MAIN+'dataValidation',type='list',allowBlank='1',
                                     showErrorMessage='1',errorTitle=title,error='Choose a value from the list.',
                                     showInputMessage='1',promptTitle=title,prompt='Choose from the list.',
                                     sqref=f'{column}2:{column}{last}')
                ET.SubElement(rule,MAIN+'formula1').text = '"'+labels+'"'
        return pack(root)

    def render(self):
        out = BytesIO()
        types = ET.Element('Types',xmlns=CONTENT)
        ET.SubElement(types,'Default',Extension='rels',ContentType='application/vnd.openxmlformats-package.relationships+xml')
        ET.SubElement(types,'Default',Extension='xml',ContentType='application/xml')
        root = ET.Element('Relationships',xmlns=NS)
        rels = ET.Element('Relationships',xmlns=NS)
        book = ET.Element(MAIN+'workbook')
        tabs = ET.SubElement(book,MAIN+'sheets')
        with ZipFile(out,'w',ZIP_DEFLATED) as archive:
            def part(path,key,kind,raw):
                ET.SubElement(types,'Override',PartName='/xl/'+path,
                    ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.'+kind+'+xml')
                ET.SubElement(root if kind=='sheet.main' else rels,'Relationship',Id=key,
                    Type=REL[1:-1]+'/'+('officeDocument' if kind=='sheet.main' else kind),
                    Target='xl/'+path if kind=='sheet.main' else path)
                archive.writestr('xl/'+path,raw)
            for i,name in enumerate(self.sheets,1):
                key = f'rId{i}'
                ET.SubElement(tabs,MAIN+'sheet',{'name':name,'sheetId':str(i),REL+'id':key})
                part(f'worksheets/sheet{i}.xml',key,'worksheet',self.sheet_xml(name))
            part('styles.xml','styles','styles',STYLES)
            part('workbook.xml','main','sheet.main',pack(book))
            archive.writestr('_rels/.rels',pack(root))
            archive.writestr('xl/_rels/workbook.xml.rels',pack(rels))
            archive.writestr('[Content_Types].xml',pack(types))
        raw = out.getvalue()
        if len(raw)>5242880:
            raise ValidationError('The private report exceeds 5 MB. Consolidate the source extracts.')
        book = Book(raw)
        for sheet in book.paths:
            book.read(sheet)
            book.cache.clear()
        return raw
