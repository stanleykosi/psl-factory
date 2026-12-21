"""Isolate untrusted document expansion from the assistant worker."""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from django.core.exceptions import ValidationError

from adapters import upload_text


TIMEOUT = 12
MEMORY = 384 * 1024 * 1024
MAX_CELLS = 25000
_prepared = ContextVar('prepared_documents', default=None)


@contextmanager
def prepared_documents():
    """Reuse only identical bytes in one confirmed operation, including inside the domain transaction."""
    token = _prepared.set({})
    try:
        yield
    finally:
        _prepared.reset(token)


def extract(name, data, *, text_limit=upload_text.TEXT_LIMIT):
    text, truncated = bounded(name, data, text_limit)
    if truncated:
        raise ValidationError('The document exceeds the agent text limit.')
    return text


def _limits():
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        job = kernel.CreateJobObjectW(None, None)
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, 64-bit Windows.
        if not job or ctypes.sizeof(ctypes.c_void_p) != 8:
            raise OSError('Job limits unavailable')
        info = ctypes.create_string_buffer(144)
        ctypes.c_uint32.from_buffer(info, 16).value = 0x102  # process memory + process CPU time
        ctypes.c_int64.from_buffer(info).value = 8 * 10000000
        ctypes.c_size_t.from_buffer(info, 112).value = MEMORY
        if not (kernel.SetInformationJobObject(wintypes.HANDLE(job), 9, info, len(info))
                and kernel.AssignProcessToJobObject(wintypes.HANDLE(job), wintypes.HANDLE(-1))):
            raise OSError('Job limits unavailable')
    else:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
        resource.setrlimit(resource.RLIMIT_CPU, (8, 8))


def _excel(data):
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    sheets, strings = upload_text.excel_parts(data)
    count = 0
    for title, sheet in sheets:
        yield '\n', title
        for row in sheet.iter(ns + 'row'):
            first = True
            for cell in row.iterfind(ns + 'c'):
                count += 1
                if count > MAX_CELLS:
                    raise ValidationError('The spreadsheet has too many cells.')
                value = upload_text.excel_value(cell, strings)
                formula = cell.findtext(ns + 'f')
                if formula or value:
                    yield ('\n' + title + ' | ' if first else ' | '), cell.get('r', '?') + ': '
                    first = False
                    if formula:
                        yield '', '=' + formula + ' (stored value: '
                        yield '', value or 'unavailable'
                        yield '', ')'
                    else:
                        yield '', value


def _parse(suffix, data, limit):
    if suffix == '.xlsx':
        chunks = _excel(data)
    elif suffix in ('.txt', '.csv'):
        chunks = [('', upload_text._decode_text(data))]
    else:
        reader = {'.docx': upload_text.word, '.pdf': upload_text.pdf, '.pptx': upload_text.slides}[suffix]
        chunks = (('\n', line) for line in reader(data))
    parts, remaining, truncated = [], limit, False
    for separator, value in chunks:
        if parts and separator:
            parts.append(separator[:remaining])
            remaining -= len(separator)
        if remaining >= 0:
            parts.append(value[:remaining])
            remaining -= len(value)
        if remaining < 0:
            truncated = True
            break
    text = ''.join(parts)
    if not text.strip() or '\x00' in text:
        raise ValidationError('The file has no readable text. Scanned PDFs need text recognition first.')
    return text, truncated


def bounded(name, data, limit):
    suffix = Path(name).suffix.lower()
    if suffix not in ('.xlsx', '.docx', '.pdf', '.txt', '.csv', '.pptx') or not 0 < limit <= upload_text.DOCUMENT_LIMIT:
        raise ValidationError('Unsupported document format or text limit.')
    if not 0 < len(data) <= 5 * 1024 * 1024:
        raise ValidationError('Use a file up to 5 MiB.')
    cache = _prepared.get()
    if cache is not None:
        key = (suffix, limit, hashlib.sha256(data).digest())
        if key in cache:
            return cache[key]
    try:
        proc = subprocess.run(
            [sys.executable, '-B', '-m', 'apps.agents.document_parser', suffix, str(limit)],
            cwd=Path(__file__).resolve().parents[2], input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={k: os.environ[k] for k in ('SYSTEMROOT', 'PATH', 'LANG') if k in os.environ},
            timeout=TIMEOUT, check=True)
        result = json.loads(proc.stdout)
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        raise ValidationError('Document could not be read within the processing limits.') from exc
    if 'error' in result:
        raise ValidationError(result['error'])
    parsed = result['text'], result['truncated']
    if cache is not None:
        cache[key] = parsed
    return parsed


if __name__ == '__main__':
    _limits()
    try:
        text, truncated = _parse(sys.argv[1], sys.stdin.buffer.read(), int(sys.argv[2]))
        print(json.dumps(dict(text=text, truncated=truncated)))
    except ValidationError as error:
        print(json.dumps(dict(error=error.messages[0])))
