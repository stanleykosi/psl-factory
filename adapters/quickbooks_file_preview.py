"""Bounded QuickBooks file inspector. Only topics, year references and coverage leave the parser.

Used as an isolated subprocess with no app configuration, no URLs and no credentials. No
macros or spreadsheet formulas are evaluated. The caller also limits input and elapsed time.
"""
from collections import Counter
from io import BytesIO
import json
import re
import sys
from zipfile import ZipFile

from defusedxml import ElementTree as guarded

MAX_FILE = 16 * 1024 * 1024
MAX_XML = 2 * 1024 * 1024
MAX_TEXT = 80_000
TOPICS = {
    'invoices': r'invoices?|invoiced|billing',
    'expenses': r'expenses?|purchases?|expenditure|costs?',
    'receivables': r'receivables?|debtors?|outstanding (?:amount|balance)',
    'payables': r'payables?|creditors?',
    'banking': r'bank|cheque|deposit|withdrawal|statement of account',
    'payments': r'paid|payments?|receipt|remittance|transfer',
    'income': r'sales|income|revenue|earnings',
    'tax': r'tax(?:es)?|wht|vat|withholding',
    'budgets': r'forecast|budget|projection',
    'financial statements': r'balance sheet|financial statements?|cash flow|profit and loss',
    'ledger entries': r'journal|ledger|debit|credit|trial balance',
    'purchasing': r'purchase order|supplier|procurement|quotation|vendor',
    'contracts': r'contract|agreement|statement of work|engagement|terms of payment',
    'payroll': r'payroll|salar(?:y|ies)|wages|pension',
}


def office(archive, ext):
    """Read only the expected XML parts, including shared labels in large Excel workbooks."""
    members = archive.infolist()
    if (len(members) > 256 or len({m.filename for m in members}) != len(members)
            or any(m.flag_bits & 1 or m.filename.lower().endswith('vbaproject.bin') for m in members)):
        raise ValueError('Unsupported document')

    def part(name):
        if archive.getinfo(name).file_size > MAX_XML:
            raise ValueError('Oversized XML')
        with archive.open(name) as stream:
            return guarded.parse(stream, forbid_dtd=True).getroot()

    if ext == 'docx':
        root = part('word/document.xml')
        paragraphs = root.findall('.//{*}p')
        sample = [''.join(t.text or '' for t in p.findall('.//{*}t')) for p in paragraphs]
        return f'Word · {len(paragraphs):,} paragraphs', sample, False
    sheets = [s for s in part('xl/workbook.xml').findall('.//{*}sheet') if s.get('state', 'visible') == 'visible']
    if not sheets:
        raise ValueError('No visible sheets')
    relations = {r.get('Id'): r.get('Target', '') for r in part('xl/_rels/workbook.xml.rels')
                 if r.get('TargetMode', 'Internal') == 'Internal'}
    strings = []
    if 'xl/sharedStrings.xml' in archive.namelist():
        strings = [''.join(t.text or '' for t in el.findall('.//{*}t')) for el in part('xl/sharedStrings.xml')]
    sample, rows = [], 0
    partial = len(sheets) > 8
    for sheet in sheets[:8]:
        rel = sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
        target = relations.get(rel, '').lstrip('/')
        if not re.fullmatch(r'(?:xl/)?worksheets/sheet[0-9]+\.xml', target):
            partial = True
            continue
        name = target if target.startswith('xl/') else 'xl/' + target
        sample.append(sheet.get('name', ''))
        with archive.open(name) as stream:
            found = 0
            # Do not inflate an entire multi-million-cell ledger just to read its headings.
            for _, row in guarded.iterparse(stream, events=('end',), forbid_dtd=True):
                if stream.tell() > MAX_XML or found >= 150:
                    partial = True
                    break
                if row.tag.rsplit('}', 1)[-1] != 'row':
                    continue
                found += 1
                if row.get('hidden', '0') in ('0', 'false'):
                    rows += 1
                    for cell in row.findall('{*}c')[:64]:
                        if cell.find('{*}f') is not None:
                            continue
                        if cell.get('t') == 's':
                            pos = int(cell.findtext('{*}v', '-1'))
                            if 0 <= pos < len(strings):
                                sample.append(strings[pos][:240])
                        elif cell.get('t') in ('inlineStr', 'str'):
                            sample.append(''.join(cell.itertext())[:240])
                row.clear()
    return f'Excel · {len(sheets)} visible sheets · {rows:,} rows inspected', sample, partial


def inspect(blob, ext):
    if len(blob) > MAX_FILE or not blob:
        raise ValueError('File size')
    if ext == 'pdf' and blob.startswith(b'%PDF-'):
        from pypdf import PdfReader
        reader = PdfReader(BytesIO(blob), strict=True)
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 250:
            raise ValueError('Protected or large PDF')
        count = len(reader.pages)
        description = f'PDF · {count} ' + ('page' if count == 1 else 'pages')
        sample, remaining = [], MAX_TEXT
        limited = count > 5
        for i in range(min(count, 5)):
            if i:
                remaining -= 1  # newline between samples
            if remaining <= 0:
                limited = True
                break
            page = reader.pages[i].extract_text() or ''
            sample.append(page[:remaining])
            if len(page) > remaining:
                limited = True
                break
            remaining -= len(page)
    elif ext in ('docx', 'xlsx') and blob.startswith(b'PK'):
        with ZipFile(BytesIO(blob)) as archive:
            description, sample, limited = office(archive, ext)
    elif ext in ('csv', 'txt') and b'\x00' not in blob[:MAX_TEXT]:
        description = 'CSV' if ext == 'csv' else 'Text'
        sample, limited = [blob[:MAX_TEXT].decode('utf-8-sig', errors='replace')], len(blob) > MAX_TEXT
    else:
        raise ValueError('File format')
    combined = '\n'.join(sample)
    text = combined[:MAX_TEXT].casefold()
    counts = Counter({label: len(re.findall(r'\b(?:' + pattern + r')\b', text))
                      for label, pattern in TOPICS.items()})
    # References, not accounting periods. Do not return free text, names, account codes or amounts.
    years = sorted(set(re.findall(r'(?<![\d.,])\b20[0-4]\d\b(?![.,]\d)', text)))[:6]
    return dict(coverage=description, sampled=limited or len(combined) > MAX_TEXT, readable=bool(text.strip()),
                themes=[label for label, n in counts.most_common(5) if n], years=years)


if __name__ == '__main__':
    try:
        # -I omits the script directory. Load only the adjacent, trusted helper.
        from pathlib import Path
        from runpy import run_path
        limits = run_path(str(Path(__file__).with_name('pdf_text.py')))
        limits['limit_resources']()
        output = inspect(sys.stdin.buffer.read(MAX_FILE + 1), sys.argv[1])
        print(json.dumps(output, ensure_ascii=True))
    except Exception:
        sys.exit(1)
