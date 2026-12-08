"""Bounded text extraction from case uploads."""
from io import BytesIO
from pathlib import PurePath
import posixpath
import re
from zipfile import BadZipFile, ZipFile
import zlib
from xml.etree import ElementTree

from django.core.exceptions import ValidationError

TEXT_LIMIT = 16000
DOCUMENT_LIMIT = 180000
XML_LIMIT = 2 * 1024 * 1024
_CHUNK = 65536


def _read_bounded(stream, remaining):
    chunks, total = [], 0
    while True:
        chunk = stream.read(min(_CHUNK, remaining - total + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > remaining:
            raise ValidationError('The document has too much embedded content.')
        chunks.append(chunk)
    return b''.join(chunks)


def xml_parts(data, select):
    try:
        with ZipFile(BytesIO(data)) as archive:
            parts = [part for part in archive.infolist() if select(part.filename)]
            if len(parts) > 32 or sum(part.file_size for part in parts) > XML_LIMIT:
                raise ValidationError('The document has too much embedded content.')
            remaining = XML_LIMIT
            for part in parts:
                with archive.open(part) as stream:
                    payload = _read_bounded(stream, remaining)
                remaining -= len(payload)
                if b'\x00' in payload or b'<!DOCTYPE' in payload.upper() or b'<!ENTITY' in payload.upper():
                    raise ValidationError('Unsupported document markup.')
                yield part.filename, ElementTree.fromstring(payload)
    except (BadZipFile, zlib.error, ElementTree.ParseError, RuntimeError, OSError) as exc:
        raise ValidationError('The document could not be read. Upload a valid file.') from exc


def word(data):
    ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    for _, root in xml_parts(data, lambda name: name == 'word/document.xml'):
        for paragraph in root.iter(ns + 'p'):
            yield ''.join(node.text or '' for node in paragraph.iter(ns + 't'))


def excel_parts(data):
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    parts = dict(xml_parts(data, lambda name: name in ('xl/sharedStrings.xml', 'xl/workbook.xml', 'xl/_rels/workbook.xml.rels')
                          or name.startswith('xl/worksheets/sheet') and name.endswith('.xml')))
    strings = [''.join(t.text or '' for t in entry.iter(ns + 't'))
               for entry in parts.pop('xl/sharedStrings.xml', ())]
    book = parts.pop('xl/workbook.xml', ())
    relationships = parts.pop('xl/_rels/workbook.xml.rels', ())
    targets = {rel.get('Id'): posixpath.normpath(posixpath.join('xl', rel.get('Target', ''))).lstrip('/')
               for rel in relationships}
    titles = {targets.get(el.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')): el.get('name')
              for el in book.iter(ns + 'sheet')} if book else {}
    return [(titles.get(name) or PurePath(name).stem, sheet) for name, sheet in sorted(parts.items())], strings


def excel_value(cell, strings):
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    value = cell.findtext(ns + 'v', '')
    if cell.get('t') == 's' and value:
        try:
            index = int(value)
            if index < 0 or index >= len(strings):
                raise ValueError('Invalid Excel string reference.')
            value = strings[index]
        except (IndexError, ValueError) as exc:
            raise ValidationError('The spreadsheet contains an invalid shared text reference.') from exc
    elif cell.get('t') == 'inlineStr':
        value = ''.join(t.text or '' for t in cell.iter(ns + 't'))
    return value


def excel(data):
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    sheets, strings = excel_parts(data)
    for title, sheet in sheets:
        yield title
        for row in sheet.iter(ns + 'row'):
            values = []
            for cell in row.findall(ns + 'c'):
                formula = cell.findtext(ns + 'f')
                value = excel_value(cell, strings)
                if formula:
                    value = f'={formula} (stored value: {value or "unavailable"})'
                if value:
                    values.append(f'{cell.get("r", "?")}: {value}')
            if values:
                yield title + ' | ' + ' | '.join(values)


def slides(data):
    parts = xml_parts(data, lambda name: re.fullmatch(r'ppt/slides/slide\d+\.xml', name))
    for name, slide in sorted(parts, key=lambda part: int(re.search(r'\d+', part[0]).group())):
        yield PurePath(name).stem
        for paragraph in slide.iter('{http://schemas.openxmlformats.org/drawingml/2006/main}p'):
            yield ''.join(n.text or '' for n in paragraph.iter('{http://schemas.openxmlformats.org/drawingml/2006/main}t'))


def pdf(data):
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted or len(reader.pages) > 20:
            raise ValidationError('Choose an unencrypted PDF with up to 20 pages.')
        for number, page in enumerate(reader.pages, 1):
            text = page.extract_text()
            if text and text.strip():
                yield f'Page {number}\n{text}'
    except (PdfReadError, ValueError, KeyError, OSError) as exc:
        raise ValidationError('The PDF could not be read. Upload a valid file.') from exc


def _decode_text(data):
    for encoding in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValidationError('The text file could not be decoded.')


def extract(name, data, *, text_limit=TEXT_LIMIT):
    suffix = PurePath(name).suffix.lower()
    readers = {'.docx': word, '.xlsx': excel, '.pdf': pdf, '.pptx': slides}
    if suffix in ('.txt', '.csv'):
        lines = [_decode_text(data)]
    elif suffix in readers:
        lines = readers[suffix](data)
    else:
        raise ValidationError('Choose a text, CSV, Word, Excel, PowerPoint or PDF file.')
    selected, size = [], 0
    for line in lines:
        size += len(line) + 1
        if size > text_limit + 1:
            raise ValidationError('The document exceeds the agent text limit.')
        selected.append(line)
    text = '\n'.join(selected)
    if not text.strip() or '\x00' in text:
        raise ValidationError('The file has no readable text. Scanned PDFs need text recognition first.')
    return text
