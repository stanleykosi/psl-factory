"""Bounded, read-only Office XML reader. Never execute workbook code or follow links."""
import io
import posixpath
import re
from decimal import Decimal, InvalidOperation
from zipfile import BadZipFile, ZipFile

from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException
from django.core.exceptions import ValidationError
from xml.etree.ElementTree import ParseError

MAIN = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
CELL_LIMIT = 6 * (10_000 + 2)  # settlements, header and completion declaration
ADDRESS = re.compile(r'[A-Z]{1,3}[1-9]\d{0,6}')
REFERENCE = re.compile(r"(?<![A-Za-z0-9_.])(?:(?:'([^']+)'|([A-Za-z][A-Za-z0-9_.]*))!)?([A-Z]{1,3}[1-9]\d{0,6})(?![A-Za-z0-9_(])")


def xml(data):
    return fromstring(data, forbid_dtd=True)


def content(node):
    return ''.join(part.text or '' for part in node.iter(MAIN+'t'))[:512]


class Book:
    def __init__(self, raw):
        try:
            self.archive = z = ZipFile(io.BytesIO(raw))
            files = z.infolist()
            if (len(files) > 750 or sum(item.file_size for item in files) > 65_000_000 or
                    len(set(z.namelist())) != len(files) or
                    any(item.file_size > 12_000_000 or item.flag_bits & 1 for item in files) or
                    any(name.lower().endswith(('.bin', '.vba', '.exe')) and
                        not re.fullmatch(r'xl/printerSettings/printerSettings\d+\.bin',name) for name in z.namelist())):
                raise ValueError()
            rels = {n.get('Id'): posixpath.normpath(posixpath.join('xl', n.get('Target'))).lstrip('/')
                    for n in xml(z.read('xl/_rels/workbook.xml.rels')) if not n.get('TargetMode')}
            sheets = xml(z.read('xl/workbook.xml')).find(MAIN+'sheets')
            self.paths = {s.attrib['name']: rels[s.attrib[REL+'id']] for s in sheets}
            if len(self.paths) != len(sheets) or len(sheets) > 150 or any(
                    not re.fullmatch(r'xl/worksheets/sheet\d+\.xml', p) for p in self.paths.values()):
                raise ValueError()
            self.shared = [content(n) for n in xml(z.read('xl/sharedStrings.xml'))] if 'xl/sharedStrings.xml' in z.namelist() else []
            self.cache = {}
        except (BadZipFile, ParseError, KeyError, DefusedXmlException, TypeError, ValueError, RuntimeError) as exc:
            raise ValidationError('Choose a readable, unencrypted .xlsx report in the supplied format.') from exc

    def read(self, sheet):
        if sheet not in self.paths:
            raise ValidationError(f'The report needs the {sheet} sheet.')
        if sheet in self.cache:
            return self.cache[sheet]
        try:
            cells = {}
            for cell in xml(self.archive.read(self.paths[sheet])).iter(MAIN+'c'):
                address = cell.get('r', '')
                value = cell.findtext(MAIN+'v')
                typ = cell.get('t', 'n')
                formula = cell.findtext(MAIN+'f')
                if formula == '':
                    formula = '(shared formula)'
                if typ == 'inlineStr':
                    value = content(cell)
                elif value is not None and typ == 's':
                    if not value.isdecimal():
                        raise ValueError()
                    value = self.shared[int(value)]
                elif value and typ == 'n':
                    value = Decimal(value)
                    if not value.is_finite() or abs(value) >= 10**22 or value.as_tuple().exponent < -100:
                        raise ValueError()
                if formula is None and (value is None or typ == 'n' and value == ''):
                    continue
                if not ADDRESS.fullmatch(address) or address in cells or len(cells) >= CELL_LIMIT:
                    raise ValueError()
                cells[address] = (value, (formula or '')[:512])
            self.cache[sheet] = cells
            return cells
        except (BadZipFile, ParseError, IndexError, DefusedXmlException, InvalidOperation, ValueError, KeyError) as exc:
            raise ValidationError(f'Check cell formats and duplicate addresses in {sheet}.') from exc

    def blank(self, sheet, address):
        return address not in self.read(sheet)

    def unresolved(self, sheet, address):
        value, formula = self.read(sheet).get(address, (None, ''))
        return bool(formula) and not isinstance(value, Decimal)

    def value(self, sheet, address):
        return self.read(sheet).get(address, (None, ''))[0]

    def label(self, sheet, address):
        return str(self.value(sheet, address) or '').strip().replace('\n', ' ')[:150]

    def trace(self, sheet, address):
        """Show internal precedents up to the source boundary. Never dereference external workbooks."""
        result, seen = [], set()
        def visit(tab, cell, depth):
            if (tab, cell) in seen or depth > 5 or len(result) >= 28:
                return
            seen.add((tab, cell))
            value, formula = self.read(tab).get(cell, (None, ''))
            if '[' in formula or ']' in formula:
                result.append(f'{tab}!{cell} · linked workbook required')
                return
            if not formula:
                status = 'entered amount' if isinstance(value, Decimal) else 'missing or non-numeric'
                result.append(f'{tab}!{cell} · {status}')
                return
            result.append(f'{tab}!{cell} = {formula}')
            clean = formula.replace('$', '')
            for match in REFERENCE.finditer(clean):
                target = match[1] or match[2] or tab
                if target not in self.paths or clean[match.start()-1:match.start()] == ':':
                    continue
                visit(target, match[3], depth + 1)
                extent = re.match(r":(?:'[^']+'!)?([A-Z]+)(\d+)", clean[match.end():])
                if extent and match[3].startswith(extent[1]) and match[3][len(extent[1]):].isdigit():
                    start = int(match[3][len(extent[1]):])
                    for n in range(start+1, min(int(extent[2])+1, start+28)):
                        visit(target, extent[1]+str(n), depth+1)
        visit(sheet, address, 0)
        if len(result) == 28:
            result.append('Further detail in the source range.')
        return result
