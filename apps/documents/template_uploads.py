"""Private file provenance for native controlled template versions."""
import hashlib
import posixpath
from xml.etree.ElementTree import ParseError
from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException
from adapters.pdf_text import read_pages
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile

from django.core.exceptions import ValidationError
from django.db import transaction

from adapters.case_uploads import LIMIT
from apps.agents.upload_views import upload_file
from apps.core.evidence_access import public_evidence
from apps.core.read_budget import ReadBudget
from apps.core.services import lock_case
from apps.identity.services import require

from .controlled import register_template
from .contracts import PMO_DOCUMENT_TYPES, validate_template
from .models import Template, TemplateFile
from .template_access import visible_templates


MAX_MEMBERS = 750
MAX_MEMBER_BYTES = 12_000_000
MAX_EXPANDED_BYTES = 65_000_000


PACKAGE = 'http://schemas.openxmlformats.org/package/2006/'
OFFICE = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
WORD = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
EXCEL = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
MIME = 'application/vnd.openxmlformats-officedocument.'
PASSIVE_RELATIONS = {
    OFFICE + '/' + kind for kind in (
        'officeDocument', 'styles', 'settings', 'webSettings', 'fontTable', 'theme', 'header',
        'footer', 'image', 'numbering', 'comments', 'footnotes', 'endnotes', 'worksheet',
        'sharedStrings', 'drawing', 'table', 'extended-properties', 'custom-properties')
} | {PACKAGE + 'relationships/metadata/core-properties', PACKAGE + 'relationships/metadata/thumbnail'}


def passive_office(archive, member):
    names = {p.filename for p in archive.infolist() if not p.is_dir()}
    if len({n.casefold() for n in names}) != len(names):
        raise ValueError
    types, defaults, roots, links = {}, {}, {}, {}
    ct = '{' + PACKAGE + 'content-types}'
    manifest = fromstring(archive.read('[Content_Types].xml'), forbid_dtd=True)
    if manifest.tag != ct+'Types':
        raise ValueError
    for item in manifest:
        if item.tag == ct+'Default':
            mapping, key = defaults, item.attrib['Extension'].lower()
        elif item.tag == ct+'Override':
            mapping, key = types, item.attrib['PartName'].removeprefix('/')
            if key not in names:
                raise ValueError
        else:
            raise ValueError
        mime = item.attrib['ContentType']
        if key in mapping or any(t in mime.lower() for t in ('macro', 'vba', 'activex', 'oleobject', 'external')):
            raise ValueError
        mapping[key] = mime
    word = member.startswith('word/')
    expected = 'wordprocessingml.document' if word else 'spreadsheetml.sheet'
    if types.get(member) != MIME + expected + '.main+xml':
        raise ValueError
    for name in names - {'[Content_Types].xml'}:
        if (posixpath.normpath(name) != name or name.startswith(('/', '../')) or
                any(ch in name for ch in ('\\', ':', '%', '#', '?'))):
            raise ValueError
        ext = name.rsplit('.', 1)[-1].lower()
        mime = types.get(name, defaults.get(ext, ''))
        raw = archive.read(name)
        if ext in ('png', 'jpg', 'jpeg') and mime == ('image/png' if ext == 'png' else 'image/jpeg'):
            if not raw.startswith(b'\x89PNG\r\n\x1a\n' if ext == 'png' else b'\xff\xd8\xff'):
                raise ValueError
            continue
        if ext not in ('xml', 'rels') or not (mime.endswith('+xml') or mime == 'application/xml'):
            raise ValueError
        root = fromstring(raw, forbid_dtd=True)
        if ext == 'xml':
            for node in root.iter():
                if node.tag.rsplit('}',1)[-1] in {'object','oleObject','control','altChunk','externalReference',
                        'attachedTemplate','fldSimple','instrText','f','connection','queryTable'}:
                    raise ValueError
            roots[name] = root
            continue
        folder, leaf = posixpath.split(name)
        base, rels = posixpath.split(folder)
        source = posixpath.join(base, leaf[:-5])
        ns = '{' + PACKAGE + 'relationships}'
        if (rels != '_rels' or source and source not in names or root.tag != ns+'Relationships'
                or source in links):
            raise ValueError
        links[source] = {}
        for rel in root:
            rid, kind, target = (rel.attrib[k] for k in ('Id','Type','Target'))
            path = posixpath.normpath(posixpath.join(base, target)).removeprefix('/')
            if (rel.tag != ns+'Relationship' or kind not in PASSIVE_RELATIONS or not rid
                    or rid in links[source] or path not in names or rel.get('TargetMode','Internal') != 'Internal'):
                raise ValueError
            links[source][rid] = (kind, path)
    # Every relationship part must belong to a parsed document part, and
    # relationship IDs must reference the right kind of embedded resource.
    for source, refs in links.items():
        if source and source not in roots:
            raise ValueError
        for kind, path in refs.values():
            if kind == OFFICE+'/image' and path in roots:
                raise ValueError
            if kind == OFFICE+'/officeDocument' and source:
                raise ValueError
    if [path for kind,path in links[''].values() if kind == OFFICE+'/officeDocument'] != [member]:
        raise ValueError
    for part, root in roots.items():
        for node in root.iter():
            for key, rid in node.attrib.items():
                if key.startswith('{'+OFFICE+'}') and rid not in links.get(part, {}):
                    raise ValueError
    main = roots[member]
    if word:
        if main.tag != WORD+'document' or main.find(WORD+'body') is None:
            raise ValueError
    else:
        sheets = main.findall(EXCEL+'sheets/'+EXCEL+'sheet')
        if main.tag != EXCEL+'workbook' or not sheets:
            raise ValueError
        tables = [path for kind, path in links[member].values() if kind == OFFICE+'/sharedStrings']
        if len(tables) > 1:
            raise ValueError
        count = 0
        if tables:
            table = roots[tables[0]]
            if table.tag != EXCEL+'sst' or types.get(tables[0]) != MIME+'spreadsheetml.sharedStrings+xml':
                raise ValueError
            count = len(table.findall(EXCEL+'si'))
        seen = set()
        for sheet in sheets:
            kind, path = links[member][sheet.attrib['{'+OFFICE+'}id']]
            if (kind != OFFICE+'/worksheet' or path in seen or not sheet.get('name')
                    or types.get(path) != MIME+'spreadsheetml.worksheet+xml'
                    or roots[path].tag != EXCEL+'worksheet' or roots[path].find(EXCEL+'sheetData') is None):
                raise ValueError
            for cell in roots[path].iter(EXCEL+'c'):
                if cell.get('t') == 's':
                    index = cell.findtext(EXCEL+'v', '').strip()
                    if not index.isascii() or not index.isdecimal() or int(index) >= count:
                        raise ValueError
            seen.add(path)


def fingerprint(file):
    file.seek(0)
    if not 0 < file.size <= LIMIT or len(file.name) > 160:
        raise ValidationError('Choose a file up to 5 MiB with a filename up to 160 characters.')
    suffix = PurePath(file.name).suffix.lower()
    try:
        file.seek(0)
        if suffix == '.pdf':
            read_pages(file.read(LIMIT+1))
        elif suffix in {'.docx', '.xlsx'}:
            member = 'word/document.xml' if suffix == '.docx' else 'xl/workbook.xml'
            with ZipFile(file) as archive:
                files = archive.infolist()
                names = set(archive.namelist())
                if (len(files) > MAX_MEMBERS or len(names) != len(files)
                        or sum(part.compress_size for part in files) > LIMIT
                        or sum(part.file_size for part in files) > MAX_EXPANDED_BYTES
                        or any(part.file_size > MAX_MEMBER_BYTES or part.flag_bits & 1 for part in files)):
                    raise ValidationError('The template contains duplicate, encrypted or oversized contents.')
                if '[Content_Types].xml' not in names or member not in names:
                    raise ValidationError('The file does not match its Word or Excel format.')
                passive_office(archive, member)
        else:
            raise ValidationError('Choose a Word, Excel or PDF file.')
    except (BadZipFile, ParseError, DefusedXmlException, KeyError, ValueError, RuntimeError, OSError) as exc:
        raise ValidationError('The file does not match its Word or Excel format.') from exc
    finally:
        file.seek(0)
    raw = file.read(LIMIT + 1)
    file.seek(0)
    if len(raw) != file.size:
        raise ValidationError('The uploaded size does not match the document.')
    return hashlib.sha256(raw).hexdigest()


def proofs(case):
    return public_evidence(case.evidence.filter(kind='policy_decision')).defer('body')


def replay(actor, case, request_key, previous_id, name, definition, proof, sha256, filename):
    old = TemplateFile.objects.filter(case=case, request_key=request_key).select_related('template', 'upload').first()
    if old and (old.template.case_id != case.pk or old.template.created_by_id != actor.pk
                or old.previous_id != previous_id or old.template.evidence_id != proof.pk
                or old.template.name != name or old.template.definition != definition
                or old.upload.sha256 != sha256 or old.filename != filename):
        raise ValidationError('The upload request is already in use. Open a new form.')
    return old


def submit(actor, case, proof, file, request_key, revision, *, previous=None, name=None, definition=None):
    for action in ('case.read', 'document.read', 'document.template', 'evidence.add'):
        require(actor, case, action)
    if previous is not None:
        if not visible_templates(actor, case, candidate_ids=[previous.pk], budget=ReadBudget()).exists():
            raise ValidationError('Choose a template available to you in this workspace.')
        name, definition = previous.name, previous.definition
    else:
        validate_template(definition, case=case)
        if definition['document_type'] not in PMO_DOCUMENT_TYPES or not name or len(name) > 160:
            raise ValidationError('Choose a project template type and enter a name of up to 160 characters.')
    if not proofs(case).filter(pk=proof.pk).exists():
        raise ValidationError('Choose owner evidence from this workspace.')
    sha256 = fingerprint(file)
    previous_id = previous.pk if previous else None
    old = replay(actor, case, request_key, previous_id, name, definition, proof, sha256, file.name)
    if old:
        return old.template
    if revision != case.revision:
        raise ValidationError('The workspace changed. Reload before uploading.')
    upload = upload_file(actor, case, file)
    with transaction.atomic():
        case = lock_case(actor, case.pk, 'document.template')
        require(actor, case, 'case.read')
        require(actor, case, 'evidence.add')
        require(actor, case, 'document.read')
        if previous_id and not visible_templates(actor, case, candidate_ids=[previous_id], budget=ReadBudget()).exists():
            raise ValidationError('The selected template is no longer available.')
        old = replay(actor, case, request_key, previous_id, name, definition, proof, sha256, file.name)
        if old:
            return old.template
        head = Template.objects.filter(case=case, name=name).order_by('-version').values_list('pk', flat=True).first()
        if head != previous_id:
            raise ValidationError('A newer template version exists. Select the latest version before uploading.')
        version = register_template(actor, case.pk, name, definition, proof.pk, revision)
        TemplateFile.objects.create(case=case, template=version, previous=previous, upload=upload,
                                    request_key=request_key, filename=file.name)
    # 5 Dec 2026: a template uploaded on the organisation's home workspace is every project's template.
    from apps.policy.organisation_rules import apply_templates_from
    apply_templates_from(case)
    return version
