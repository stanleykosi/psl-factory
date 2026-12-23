"""Canonical PSL Issue/Incident Excel template: parser, normaliser, and blank .xlsx builder."""
from datetime import date, timedelta
from io import BytesIO
import posixpath
import re
from xml.sax.saxutils import escape
import zipfile

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException
from django.core.exceptions import ValidationError


ISSUE_TYPES = ('Bug', 'Enhancement', 'Feedback')
ISSUE_STATUSES = ('Open', 'In Progress', 'Resolved', 'Closed')

TEMPLATE_COLUMNS = (
    'ISSUE ID',
    'SCREENSHOT',
    'ISSUE/ INCIDENT',
    'DETAILED DESCRIPTION',
    'TYPE',
    'STATUS',
    'Engineer ASSIGNED',
    'DATE OPENED',
    'DATE CLOSED',
    'JIRA TICKET',
)

MAX_XLSX_BYTES = 25 * 1024 * 1024
MAX_EXPANDED_BYTES = 65_000_000
MAX_XML_ENTRY_BYTES = 10 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_COLUMNS = 128
MAX_ROWS = 1000
MAX_IMAGES = 120
MAX_SHEETS = 30

TYPE_ALIASES = {
    'bug': 'Bug',
    'enhancement': 'Enhancement',
    'enhancment': 'Enhancement',
    'feedback': 'Feedback',
}

STATUS_ALIASES = {
    'open': 'Open',
    'in progress': 'In Progress',
    'in_progress': 'In Progress',
    'in-progress': 'In Progress',
    'resolved': 'Resolved',
    'closed': 'Closed',
}

NO_SCREENSHOT_PHRASES = {
    '',
    'n/a',
    'na',
    'none',
    'nil',
    '-',
    'no screenshot',
    'no screenshot available',
    'no screenshot avalilable',
    'no screenshots',
}

HEADER_ALIASES = {
    'issue id': 'reference',
    'issue reference': 'reference',
    'reference': 'reference',
    'ref': 'reference',
    'id': 'reference',
    'project': 'project',
    'project reference': 'project',
    'module': 'module',
    'stream': 'module',
    'area': 'module',
    'screenshot': 'screenshot',
    'screenshots': 'screenshot',
    'issue/ incident': 'title',
    'issue/incident': 'title',
    'issue / incident': 'title',
    'issue': 'title',
    'incident': 'title',
    'title': 'title',
    'summary': 'title',
    'detailed description': 'description',
    'description': 'description',
    'details': 'description',
    'type': 'issue_type',
    'issue type': 'issue_type',
    'kind': 'issue_type',
    'status': 'status',
    'engineer assigned': 'engineer_assigned',
    'assigned engineer': 'engineer_assigned',
    'engineer': 'engineer_assigned',
    'engineers': 'engineer_assigned',
    'assigned to': 'engineer_assigned',
    'date opened': 'date_opened',
    'opened date': 'date_opened',
    'opened': 'date_opened',
    'date closed': 'date_closed',
    'closed date': 'date_closed',
    'closed': 'date_closed',
    'jira ticket': 'jira_issue',
    'jira': 'jira_issue',
    'jira issue': 'jira_issue',
    'jira key': 'jira_issue',
    'engineering ticket': 'jira_issue',
    'ticket': 'jira_issue',
}

IMAGE_SIGNATURES = (
    (b'\x89PNG\r\n\x1a\n', '.png', 'image/png'),
    (b'\xff\xd8\xff', '.jpg', 'image/jpeg'),
    (b'GIF87a', '.gif', 'image/gif'),
    (b'GIF89a', '.gif', 'image/gif'),
)

EXCEL_EPOCH = date(1899, 12, 30)
SHEET_NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL_NS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKG_REL_NS = 'http://schemas.openxmlformats.org/package/2006/relationships'
DRAW_NS = 'http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing'
A_NS = 'http://schemas.openxmlformats.org/drawingml/2006/main'
RICH_NS = 'http://schemas.microsoft.com/office/spreadsheetml/2017/richdata'
RICH_REL_NS = 'http://schemas.microsoft.com/office/spreadsheetml/2022/richvaluerel'


def detect_image(data):
    """Validate supported image bytes by magic header. Returns (ext, content_type) or None."""
    if not isinstance(data, (bytes, bytearray)) or not 0 < len(data) <= MAX_IMAGE_BYTES:
        return None
    raw = bytes(data)
    for signature, ext, content_type in IMAGE_SIGNATURES:
        if raw.startswith(signature):
            return ext, content_type
    if len(raw) >= 12 and raw[:4] == b'RIFF' and raw[8:12] == b'WEBP':
        return '.webp', 'image/webp'
    return None


def _clean_space(value):
    return re.sub(r'\s+', ' ', value).strip()


def normalize_header(value):
    if not isinstance(value, str):
        return ''
    return _clean_space(value).lower()


def normalize_type(value):
    if value is None:
        return ''
    cleaned = _clean_space(str(value))
    if not cleaned:
        return ''
    return TYPE_ALIASES.get(cleaned.lower(), cleaned[:100])


def normalize_status(value):
    if value is None:
        return ''
    cleaned = _clean_space(str(value))
    if not cleaned:
        return ''
    return STATUS_ALIASES.get(cleaned.lower(), cleaned[:120])


def parse_engineers(value):
    """Return (display_text, list_of_names) for single or '/'-separated engineers."""
    if value is None:
        return '', []
    raw = _clean_space(str(value))
    if not raw or raw.lower() in {'none', 'n/a', 'na', '-'}:
        return '', []
    parts = [part.strip() for part in re.split(r'\s*[/,;]\s*', raw) if part.strip()]
    display = ' / '.join(parts)[:240]
    return display, parts[:20]


def is_no_screenshot_text(value):
    if value is None:
        return True
    return _clean_space(str(value)).lower() in NO_SCREENSHOT_PHRASES


def parse_date_cell(value):
    """Parse ISO, DD/MM/YYYY, YYYY/MM/DD, or Excel serial date. Never fabricates missing years."""
    if value is None or isinstance(value, bool):
        return None, ''
    if isinstance(value, (int, float)):
        serial = int(value)
        if 1 <= serial <= 100000:
            return (EXCEL_EPOCH + timedelta(days=serial)).isoformat(), ''
        return None, str(value)[:80]
    raw = _clean_space(str(value))
    if not raw or raw.lower() in {'n/a', 'na', 'none', '-'}:
        return None, ''
    # Numeric string (Excel serial stored in XML <v>)
    if re.fullmatch(r'[0-9]{4,5}(?:\.[0-9]+)?', raw):
        serial = int(float(raw))
        if 1 <= serial <= 100000:
            return (EXCEL_EPOCH + timedelta(days=serial)).isoformat(), ''
    # ISO YYYY-MM-DD (optionally with timestamp)
    iso_match = re.match(r'^([12][0-9]{3})-([01][0-9])-([0-3][0-9])(?:$|[T ])', raw)
    if iso_match:
        try:
            parsed = date(int(iso_match[1]), int(iso_match[2]), int(iso_match[3]))
            return parsed.isoformat(), ''
        except ValueError:
            return None, raw[:80]
    # YYYY/MM/DD
    ymd_match = re.fullmatch(r'([12][0-9]{3})/([0-9]{1,2})/([0-9]{1,2})', raw)
    if ymd_match:
        try:
            parsed = date(int(ymd_match[1]), int(ymd_match[2]), int(ymd_match[3]))
            return parsed.isoformat(), ''
        except ValueError:
            return None, raw[:80]
    # DD/MM/YYYY or DD-MM-YYYY
    dmy_match = re.fullmatch(r'([0-9]{1,2})[/-]([0-9]{1,2})[/-]([12][0-9]{3})', raw)
    if dmy_match:
        day, month, year = int(dmy_match[1]), int(dmy_match[2]), int(dmy_match[3])
        try:
            parsed = date(year, month, day)
            return parsed.isoformat(), ''
        except ValueError:
            return None, raw[:80]
    # Partial or free-text date (e.g. '19th Feb'): keep raw text honest, do not guess year.
    return None, raw[:80]


def parse_jira_ticket(value):
    """Parse Jira key or Jira Cloud browse URL into {'site', 'key'} (or None)."""
    from adapters.pmo_trackers import workbook_ticket

    if not isinstance(value, str):
        return None
    return workbook_ticket(value)


def map_headers(header_row):
    """Map header row cells to canonical column keys. Returns dict[canonical_key, column_index]."""
    mapping = {}
    for index, cell in enumerate(header_row):
        key = HEADER_ALIASES.get(normalize_header(cell))
        if key and key not in mapping:
            mapping[key] = index
    return mapping


def _safe_text(value, limit):
    if value is None:
        return ''
    return str(value).strip()[:limit]


def parse_sheet_values(sheet_name, values, *, project_reference=None, require_project=False):
    """Parse a 2D cell grid (e.g. Microsoft Graph usedRange values) matching PSL's issue template."""
    if not isinstance(values, list) or not values or not isinstance(values[0], list):
        return []
    columns = map_headers(values[0])
    if 'title' not in columns and 'description' not in columns:
        raise ValidationError(f'Worksheet "{sheet_name}" is missing an ISSUE/ INCIDENT or DESCRIPTION header.')
    if 'status' not in columns:
        raise ValidationError(f'Worksheet "{sheet_name}" is missing a STATUS header.')
    if require_project and 'project' not in columns:
        raise ValidationError(f'Worksheet "{sheet_name}" is missing a PROJECT header.')
    expected = project_reference.strip() if isinstance(project_reference, str) and project_reference.strip() else None
    rows = []
    for offset, raw_row in enumerate(values[1:], start=2):
        if not isinstance(raw_row, list):
            continue
        row_obj = _build_row(sheet_name, offset, raw_row, columns, expected_project=expected)
        if row_obj is not None:
            rows.append(row_obj)
    return rows


def _build_row(sheet_name, row_number, raw_row, columns, *, expected_project=None, image_payload=None):
    def cell(key):
        idx = columns.get(key)
        if idx is None or idx >= len(raw_row):
            return None
        return raw_row[idx]

    if expected_project is not None and 'project' in columns:
        project_val = cell('project')
        if _safe_text(project_val, 160) != expected_project:
            return None

    title = _safe_text(cell('title'), 240)
    description = _safe_text(cell('description'), 4000)
    raw_ref = _safe_text(cell('reference'), 160)
    status = normalize_status(cell('status'))
    issue_type = normalize_type(cell('issue_type'))
    engineer_text, engineers = parse_engineers(cell('engineer_assigned'))
    date_opened, date_opened_text = parse_date_cell(cell('date_opened'))
    date_closed, date_closed_text = parse_date_cell(cell('date_closed'))
    module = _safe_text(cell('module'), 120) or _safe_text(sheet_name, 120)
    jira_raw = _safe_text(cell('jira_issue'), 240)
    jira = parse_jira_ticket(jira_raw) if jira_raw else None
    screenshot_cell = cell('screenshot')
    screenshot_note = ''
    if screenshot_cell is not None and not is_no_screenshot_text(screenshot_cell):
        screenshot_note = _safe_text(screenshot_cell, 240)

    # Skip completely blank trailing rows.
    if not any((raw_ref, title, description, status, issue_type, engineer_text, date_opened, date_opened_text, jira_raw, image_payload)):
        return None

    if not title and not description:
        return None
    if not title:
        title = description.splitlines()[0].strip()[:240]
    if not description:
        description = title

    reference = raw_ref or f'{_safe_text(sheet_name, 80) or "Sheet"}#{row_number}'
    row = {
        'reference': reference[:160],
        'has_explicit_reference': bool(raw_ref),
        'module': module,
        'title': title,
        'description': description,
        'issue_type': issue_type or 'Bug',
        'status': status or 'Open',
        'engineer_assigned': engineer_text,
        'engineers': engineers,
        'date_opened': date_opened,
        'date_opened_text': date_opened_text,
        'date_closed': date_closed,
        'date_closed_text': date_closed_text,
        'has_screenshot': bool(image_payload) or bool(screenshot_note),
        'screenshot_note': screenshot_note,
        'jira_raw': jira_raw,
    }
    if jira:
        row['jira'] = jira
    if image_payload:
        row['screenshot_bytes'], row['screenshot_ext'], row['screenshot_content_type'] = image_payload
    return row


def _xml(data):
    return ET.fromstring(data, forbid_dtd=True, forbid_entities=True)


class _WorkbookArchive(zipfile.ZipFile):
    def __enter__(self):
        files = self.infolist()
        if (len(files) > 750 or len({item.filename.casefold() for item in files}) != len(files)
                or any(item.flag_bits & 1 or '\\' in item.filename or item.filename.startswith('/')
                       or '..' in item.filename.split('/') for item in files)
                or sum(item.file_size for item in files) > MAX_EXPANDED_BYTES):
            self.close()
            raise ValidationError('The workbook exceeds the safe size limit.')
        self.remaining = MAX_EXPANDED_BYTES
        return super().__enter__()


def _read_zip_member(archive, path, limit=MAX_XML_ENTRY_BYTES):
    # Multiple sheets can point at the same part. Charge every expansion.
    limit = min(limit, archive.remaining)
    info = archive.getinfo(path)
    if info.file_size > limit:
        raise ValidationError('The workbook exceeds the safe size limit.')
    with archive.open(info, 'r') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValidationError('The workbook exceeds the safe size limit.')
    archive.remaining -= len(data)
    return data


def _number(value, maximum, minimum=0):
    if not isinstance(value, str) or not re.fullmatch('[0-9]{1,9}', value) or not minimum <= int(value) <= maximum:
        raise ValidationError('Invalid worksheet coordinate or numeric metadata.')
    return int(value)


def _relationships(root, base, kind, names):
    folders = {'worksheet': 'worksheets', 'image': 'media', 'drawing': 'drawings'}
    seen, paths = set(), {}
    if root.tag != f'{{{PKG_REL_NS}}}Relationships':
        raise ValidationError('Invalid workbook relationship list.')
    for rel in root:
        rid, target = rel.get('Id'), rel.get('Target', '')
        if not rid or rid in seen or rel.tag != f'{{{PKG_REL_NS}}}Relationship':
            raise ValidationError('Duplicate or missing workbook relationship.')
        seen.add(rid)
        if rel.get('Type') != REL_NS + '/' + kind:
            if (not rel.get('Type') or rel.get('Type').endswith('/'+kind)
                    or posixpath.basename(posixpath.dirname(target)) == folders[kind]):
                raise ValidationError('Invalid workbook relationship type.')
            continue
        path = posixpath.normpath(posixpath.join(base, target)).lstrip('/')
        if (rel.get('TargetMode', 'Internal') != 'Internal' or not target or '\\' in target
                or posixpath.dirname(path) != 'xl/' + folders[kind] or path not in names
                or kind != 'image' and not path.endswith('.xml')):
            raise ValidationError('Invalid workbook relationship target.')
        paths[rid] = path
    return paths


def _load_rich_cell_images(archive, names):
    """Map Excel 365 1-based cell `vm` attribute -> xl/media/... path."""
    needed = {
        'xl/metadata.xml',
        'xl/richData/rdrichvalue.xml',
        'xl/richData/richValueRel.xml',
        'xl/richData/_rels/richValueRel.xml.rels',
    }
    if not needed.issubset(names):
        return {}
    meta_root = _xml(_read_zip_member(archive, 'xl/metadata.xml'))
    # Map futureMetadata XLRICHVALUE block index -> rvb i index
    rvb_indices = []
    for fm in meta_root.findall(f'.//{{{SHEET_NS}}}futureMetadata'):
        if fm.attrib.get('name') == 'XLRICHVALUE':
            for bk in fm.findall(f'{{{SHEET_NS}}}bk'):
                rvb = bk.find(f'.//{{{RICH_NS}}}rvb')
                rvb_indices.append(_number(rvb.attrib['i'], 100000) if rvb is not None and 'i' in rvb.attrib else None)
            break
    # Map valueMetadata 1-based vm -> futureMetadata index (fall back to direct index if valueMetadata missing)
    vm_to_rv = {}
    vm_block = meta_root.find(f'{{{SHEET_NS}}}valueMetadata')
    if vm_block is not None:
        for vm_idx, bk in enumerate(vm_block.findall(f'{{{SHEET_NS}}}bk'), start=1):
            rc = bk.find(f'{{{SHEET_NS}}}rc')
            if rc is not None and 'v' in rc.attrib:
                fm_idx = _number(rc.attrib['v'], 100000)
                if 0 <= fm_idx < len(rvb_indices) and rvb_indices[fm_idx] is not None:
                    vm_to_rv[vm_idx] = rvb_indices[fm_idx]
    else:
        for vm_idx, rv_idx in enumerate(rvb_indices, start=1):
            if rv_idx is not None:
                vm_to_rv[vm_idx] = rv_idx

    # Determine which <v> slot holds _rvRel:LocalImageIdentifier (default 0)
    image_key_slot = 0
    if 'xl/richData/rdrichvaluestructure.xml' in names:
        struct_root = _xml(_read_zip_member(archive, 'xl/richData/rdrichvaluestructure.xml'))
        first_struct = struct_root.find(f'{{{RICH_NS}}}s')
        if first_struct is not None:
            for slot, k in enumerate(first_struct.findall(f'{{{RICH_NS}}}k')):
                if k.attrib.get('n') == '_rvRel:LocalImageIdentifier':
                    image_key_slot = slot
                    break

    rv_root = _xml(_read_zip_member(archive, 'xl/richData/rdrichvalue.xml'))
    rv_to_rel_idx = []
    for rv in rv_root.findall(f'{{{RICH_NS}}}rv'):
        vals = rv.findall(f'{{{RICH_NS}}}v')
        if image_key_slot < len(vals) and vals[image_key_slot].text is not None:
            rv_to_rel_idx.append(_number(vals[image_key_slot].text, 100000))
        else:
            rv_to_rel_idx.append(None)

    rel_list_root = _xml(_read_zip_member(archive, 'xl/richData/richValueRel.xml'))
    rel_ids = [
        rel.attrib.get(f'{{{REL_NS}}}id')
        for rel in rel_list_root.findall(f'{{{RICH_REL_NS}}}rel')
    ]
    rels_root = _xml(_read_zip_member(archive, 'xl/richData/_rels/richValueRel.xml.rels'))
    rid_to_path = _relationships(rels_root, 'xl/richData', 'image', names)
    if any(rid not in rid_to_path for rid in rel_ids):
        raise ValidationError('Invalid rich image relationship.')

    vm_to_media = {}
    for vm_idx, rv_idx in vm_to_rv.items():
        if 0 <= rv_idx < len(rv_to_rel_idx):
            rel_idx = rv_to_rel_idx[rv_idx]
            if rel_idx is not None and 0 <= rel_idx < len(rel_ids):
                media_path = rid_to_path.get(rel_ids[rel_idx])
                if media_path and media_path in names:
                    vm_to_media[vm_idx] = media_path
    return vm_to_media


def _load_drawing_images(archive, names, sheet_path):
    """Map (row_number_1based, col_index_0based) -> xl/media/... path for classic anchored Excel images."""
    sheet_dir, sheet_file = posixpath.split(sheet_path)
    rels_path = posixpath.join(sheet_dir, '_rels', f'{sheet_file}.rels')
    if rels_path not in names:
        return {}
    rels_root = _xml(_read_zip_member(archive, rels_path))
    drawing_targets = _relationships(rels_root, sheet_dir, 'drawing', names).values()
    result = {}
    for drawing_path in drawing_targets:
        if drawing_path not in names:
            continue
        draw_dir, draw_file = posixpath.split(drawing_path)
        draw_rels_path = posixpath.join(draw_dir, '_rels', f'{draw_file}.rels')
        if draw_rels_path not in names:
            continue
        draw_rels_root = _xml(_read_zip_member(archive, draw_rels_path))
        rid_to_media = _relationships(draw_rels_root, draw_dir, 'image', names)
        draw_root = _xml(_read_zip_member(archive, drawing_path))
        for tag in ('twoCellAnchor', 'oneCellAnchor'):
            for anchor in draw_root.findall(f'{{{DRAW_NS}}}{tag}'):
                frm = anchor.find(f'{{{DRAW_NS}}}from')
                blip = anchor.find(f'.//{{{A_NS}}}blip')
                if frm is None or blip is None:
                    continue
                row_el = frm.find(f'{{{DRAW_NS}}}row')
                col_el = frm.find(f'{{{DRAW_NS}}}col')
                rid = blip.attrib.get(f'{{{REL_NS}}}embed')
                if row_el is None or col_el is None or not rid:
                    continue
                media_path = rid_to_media.get(rid)
                if not media_path:
                    raise ValidationError('Invalid drawing image relationship.')
                if media_path in names:
                    # Drawing anchors are 0-based; rows in sheetData are 1-based.
                    result[(_number(row_el.text, 1048575) + 1, _number(col_el.text, MAX_COLUMNS-1))] = media_path
    return result


def parse_xlsx(data, *, project_reference=None):
    """Parse an uploaded PSL issue/incident .xlsx workbook, including embedded screenshots."""
    if not isinstance(data, (bytes, bytearray)) or not 0 < len(data) <= MAX_XLSX_BYTES:
        raise ValidationError('Upload a valid .xlsx workbook up to 25 MiB.')
    try:
        archive_stream = BytesIO(data)
        with _WorkbookArchive(archive_stream, 'r') as archive:
            names = set(archive.namelist())
            if 'xl/workbook.xml' not in names or 'xl/_rels/workbook.xml.rels' not in names:
                raise ValidationError('Upload a valid Excel (.xlsx) issue tracker workbook.')

            shared_strings = []
            if 'xl/sharedStrings.xml' in names:
                ss_root = _xml(_read_zip_member(archive, 'xl/sharedStrings.xml'))
                if len(ss_root) > (MAX_ROWS + 20*MAX_SHEETS)*MAX_COLUMNS:
                    raise ValidationError('Too many workbook strings.')
                for si in ss_root.findall(f'{{{SHEET_NS}}}si'):
                    shared_strings.append(''.join(t.text or '' for t in si.findall(f'.//{{{SHEET_NS}}}t')))

            vm_to_media = _load_rich_cell_images(archive, names)

            wb_rels_root = _xml(_read_zip_member(archive, 'xl/_rels/workbook.xml.rels'))
            rid_to_sheet = _relationships(wb_rels_root, 'xl', 'worksheet', names)
            seen_sheets = set()
            row_budget = MAX_ROWS + MAX_SHEETS * 20
            wb_root = _xml(_read_zip_member(archive, 'xl/workbook.xml'))
            sheets = wb_root.findall(f'.//{{{SHEET_NS}}}sheet')
            if not sheets:
                raise ValidationError('The workbook has no worksheets.')
            if len(sheets) > MAX_SHEETS:
                raise ValidationError('The workbook has too many worksheets.')

            expected = project_reference.strip() if isinstance(project_reference, str) and project_reference.strip() else None
            media_cache = {}
            parsed_rows = []
            sheet_summaries = []
            seen_references = set()

            def load_image(media_path):
                if media_path in media_cache:
                    return media_cache[media_path]
                if len(media_cache) >= MAX_IMAGES:
                    return None
                raw_img = _read_zip_member(archive, media_path, limit=MAX_IMAGE_BYTES)
                detected = detect_image(raw_img)
                if detected is None:
                    media_cache[media_path] = None
                    return None
                ext, content_type = detected
                media_cache[media_path] = (raw_img, ext, content_type)
                return media_cache[media_path]

            for sheet_el in sheets:
                sheet_name = sheet_el.attrib.get('name', '').strip() or 'Sheet'
                rid = sheet_el.attrib.get(f'{{{REL_NS}}}id')
                sheet_path = rid_to_sheet.get(rid)
                if not sheet_path or sheet_path in seen_sheets:
                    raise ValidationError('Missing or duplicate worksheet relationship.')
                seen_sheets.add(sheet_path)
                drawing_images = _load_drawing_images(archive, names, sheet_path)
                ws_root = _xml(_read_zip_member(archive, sheet_path))
                grid = ws_root.find(f'{{{SHEET_NS}}}sheetData')
                if ws_root.tag != f'{{{SHEET_NS}}}worksheet' or grid is None:
                    raise ValidationError('Invalid worksheet structure.')
                row_budget -= len(grid)
                if row_budget < 0:
                    raise ValidationError('Too many worksheet rows.')
                last_row = 0
                xml_rows = grid.iterfind(f'{{{SHEET_NS}}}row')
                header_row_idx = None
                columns = {}
                sheet_row_count = 0

                for row_el in xml_rows:
                    row_num = _number(row_el.get('r'), 1048576, last_row+1)
                    last_row = row_num
                    if len(row_el) > MAX_COLUMNS or (header_row_idx and len(parsed_rows) >= MAX_ROWS):
                        raise ValidationError('Too many issue rows or columns.')
                    cells = {}
                    cell_vm = {}
                    max_col = -1
                    for c_el in row_el.findall(f'{{{SHEET_NS}}}c'):
                        ref = c_el.attrib.get('r', '')
                        match = re.fullmatch(r'([A-Z]{1,3})([1-9][0-9]{0,6})', ref)
                        if not match or int(match[2]) != row_num:
                            raise ValidationError('Invalid worksheet cell address.')
                        col_idx = 0
                        for ch in match[1]:
                            col_idx = col_idx * 26 + ord(ch) - 64
                        col_idx -= 1
                        if col_idx >= MAX_COLUMNS or col_idx in cells:
                            raise ValidationError('Duplicate or oversized issue column.')
                        max_col = max(max_col, col_idx)
                        c_type = c_el.attrib.get('t')
                        vm = c_el.attrib.get('vm')
                        if vm is not None:
                            cell_vm[col_idx] = _number(vm, 100000, 1)
                        value = None
                        if c_type == 'inlineStr':
                            value = ''.join(t.text or '' for t in c_el.findall(f'.//{{{SHEET_NS}}}t'))
                        else:
                            v_el = c_el.find(f'{{{SHEET_NS}}}v')
                            raw_v = v_el.text if v_el is not None else None
                            if c_type == 's':
                                value = shared_strings[_number(raw_v, len(shared_strings)-1)]
                            elif c_type == 'e' and raw_v == '#VALUE!' and col_idx in cell_vm:
                                value = None
                            elif c_type == 'b':
                                value = raw_v == '1'
                            else:
                                value = raw_v
                        cells[col_idx] = value

                    if max_col < 0:
                        continue
                    row_list = [cells.get(i) for i in range(max_col + 1)]

                    if header_row_idx is None:
                        candidate = map_headers(row_list)
                        if ('title' in candidate or 'description' in candidate) and 'status' in candidate:
                            header_row_idx = row_num or 1
                            columns = candidate
                        continue

                    # Locate any embedded screenshot on this row (Place-in-Cell or anchored drawing)
                    image_payload = None
                    sc_col = columns.get('screenshot')
                    if sc_col is not None:
                        vm_id = cell_vm.get(sc_col)
                        media_path = vm_to_media.get(vm_id) if vm_id else None
                        if not media_path:
                            media_path = drawing_images.get((row_num, sc_col))
                        if media_path:
                            image_payload = load_image(media_path)

                    built = _build_row(
                        sheet_name,
                        row_num or (sheet_row_count + 2),
                        row_list,
                        columns,
                        expected_project=expected,
                        image_payload=image_payload,
                    )
                    if built is None:
                        continue
                    if len(parsed_rows) >= MAX_ROWS:
                        raise ValidationError(f'The workbook exceeds the {MAX_ROWS}-issue import limit.')
                    if built['reference'] in seen_references:
                        raise ValidationError(f'Duplicate Issue ID "{built["reference"]}" found in the workbook.')
                    seen_references.add(built['reference'])
                    parsed_rows.append(built)
                    sheet_row_count += 1

                if header_row_idx is not None:
                    sheet_summaries.append({'sheet': sheet_name, 'rows': sheet_row_count})

            if not sheet_summaries:
                raise ValidationError(
                    'No worksheet matched the PSL issue tracker columns (ISSUE/ INCIDENT, DETAILED DESCRIPTION, TYPE, STATUS).'
                )
            return {'sheets': sheet_summaries, 'rows': parsed_rows}
    except (ET.ParseError, DefusedXmlException) as exc:
        raise ValidationError('The uploaded workbook XML could not be read.') from exc
    except (zipfile.BadZipFile, ValueError, OverflowError, TypeError, KeyError, RuntimeError, OSError) as exc:
        raise ValidationError('Upload a valid Excel (.xlsx) workbook.') from exc


def _col_letter(index_0based):
    result = ''
    n = index_0based + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        result = chr(ord('A') + rem) + result
    return result


def _blank_sheet_xml():
    widths = (16, 18, 34, 48, 16, 16, 26, 15, 15, 22)
    cols_xml = ''.join(
        f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
        for i, w in enumerate(widths, start=1)
    )
    header_cells = ''.join(
        f'<c r="{_col_letter(i)}1" t="inlineStr" s="1"><is><t>{escape(name)}</t></is></c>'
        for i, name in enumerate(TEMPLATE_COLUMNS)
    )
    type_list = ','.join(ISSUE_TYPES)
    status_list = ','.join(ISSUE_STATUSES)
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<worksheet xmlns="{SHEET_NS}">'
        '<sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        '</sheetView></sheetViews>'
        '<sheetFormatPr defaultRowHeight="20"/>'
        f'<cols>{cols_xml}</cols>'
        f'<sheetData><row r="1" ht="24" customHeight="1">{header_cells}</row></sheetData>'
        '<dataValidations count="2">'
        f'<dataValidation type="list" allowBlank="1" showInputMessage="1" showErrorMessage="1" sqref="E2:E500">'
        f'<formula1>&quot;{escape(type_list)}&quot;</formula1></dataValidation>'
        f'<dataValidation type="list" allowBlank="1" showInputMessage="1" showErrorMessage="1" sqref="F2:F500">'
        f'<formula1>&quot;{escape(status_list)}&quot;</formula1></dataValidation>'
        '</dataValidations>'
        '</worksheet>'
    ).encode('utf-8')


def build_blank_template():
    """Build a clean blank PSL Issue & Incident Tracker .xlsx template with fixed dropdowns and zero sample rows."""
    sheets = ('General', 'Module 2')
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + ''.join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        + '</Types>'
    ).encode('utf-8')

    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL_NS}">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    ).encode('utf-8')

    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{SHEET_NS}" xmlns:r="{REL_NS}"><sheets>'
        + ''.join(
            f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>'
            for i, name in enumerate(sheets, start=1)
        )
        + '</sheets></workbook>'
    ).encode('utf-8')

    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL_NS}">'
        + ''.join(
            f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        + '</Relationships>'
    ).encode('utf-8')

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<styleSheet xmlns="{SHEET_NS}">'
        '<fonts count="2">'
        '<font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
        '</fonts>'
        '<fills count="3">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF1F2937"/><bgColor indexed="64"/></patternFill></fill>'
        '</fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
        '</cellXfs>'
        '</styleSheet>'
    ).encode('utf-8')

    sheet_xml = _blank_sheet_xml()
    stream = BytesIO()
    with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', content_types)
        archive.writestr('_rels/.rels', root_rels)
        archive.writestr('xl/workbook.xml', wb_xml)
        archive.writestr('xl/_rels/workbook.xml.rels', wb_rels)
        archive.writestr('xl/styles.xml', styles_xml)
        for i in range(1, len(sheets) + 1):
            archive.writestr(f'xl/worksheets/sheet{i}.xml', sheet_xml)
    return stream.getvalue()
