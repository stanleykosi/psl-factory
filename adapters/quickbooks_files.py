"""Read a small, explicit selection from a verified Intuit attachment inventory.

Signed links stay inside the transport. They never receive the QBO Bearer token,
are never cached and cannot point at a new authority or follow a redirect.
"""
import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler, Request

from . import quickbooks_reports as qb
from .quickbooks_online import NoRedirect

MAX_FILE = 16 * 1024 * 1024
MAX_SELECTION = 5
MAX_BYTES = 24 * 1024 * 1024
TYPES = {
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'pdf': 'application/pdf', 'csv': 'text/csv', 'txt': 'text/plain',
}
INVALID = 'I couldn’t confirm this file’s format or contents.'
HOST = 'financialdocument.platform.intuit.com'


def fingerprint(items):
    fields = ('id', 'name', 'type', 'size', 'updated', 'linked')
    data = [[item.get(k) for k in fields] for item in items]
    return hashlib.sha256(json.dumps(data, separators=(',', ':')).encode()).hexdigest()


def _download(uri, mime, size):
    if not isinstance(uri, str) or not re.fullmatch(r'https://[!-~]{1,16384}', uri) or '\\' in uri:
        raise qb.Unavailable('file_access')
    parsed = urlsplit(uri)
    if parsed.netloc != HOST or parsed.fragment or not parsed.path.startswith('/'):
        raise qb.Unavailable('file_access')
    try:
        request = Request(uri, headers={'Accept': mime}, method='GET')
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=9) as response:
            if response.status != 200 or response.headers.get_content_type() != mime:
                raise qb.Unavailable('file_access')
            payload, deadline = bytearray(), monotonic() + 15
            while len(payload) <= size:
                chunk = response.read1(min(65536, size - len(payload) + 1))
                if monotonic() >= deadline:
                    raise qb.Unavailable('timeout')
                if not chunk:
                    break
                payload.extend(chunk)
            if len(payload) != size:
                raise qb.Unavailable('file_changed')
            return payload
    except HTTPError as error:
        error.close()
        raise qb.Unavailable('file_access') from None
    except (OSError, HTTPException, ValueError):
        raise qb.Unavailable('file_access') from None


def _inspect(row, file, budget):
    size, mime = file.get('size'), file['type']
    ext = file['name'].rsplit('.', 1)[-1].lower()
    if ext not in TYPES or mime != TYPES[ext] or not file['id'] or type(size) is not int or size < 1:
        return INVALID, 0
    if size > min(MAX_FILE, budget):
        return 'This file exceeds the reading limit for this request.', 0
    try:
        payload = _download(row.get('TempDownloadUri'), mime, size)
        script = Path(__file__).with_name('quickbooks_file_preview.py')
        read = subprocess.run([sys.executable, '-I', '-B', str(script), ext], input=payload, env={},
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=9, check=True)
        doc = json.loads(read.stdout)
        file.update(sha256=hashlib.sha256(payload).hexdigest(), coverage=doc['coverage'],
                    themes=doc['themes'], years=doc['years'], sampled=doc['sampled'])
        return ('' if doc['readable'] else 'No readable text. A scan may need text recognition.'), size
    except (qb.Unavailable, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return INVALID, size


def inspect_page(company, access, offset, first, count, expected):
    if (type(first) is not int or type(count) is not int or not 1 <= count <= MAX_SELECTION
            or not 0 <= first < qb.PAGE_SIZE):
        raise ValueError('Choose up to five attachments.')
    raw = qb._query(company, access, 'Attachable', count=False, offset=offset)
    try:
        files = [qb._project('Attachable', row) for row in raw]
    except (TypeError, ValueError, AttributeError, KeyError):
        raise qb.Unavailable('unexpected_reply') from None
    pin = fingerprint(files)
    if expected and expected != pin:
        raise qb.Unavailable('file_changed')
    budget, selected = MAX_BYTES, []
    for i in range(first, min(first + count, len(files))):
        file = files[i]
        failure, spent = _inspect(raw[i], file, budget)
        budget -= spent
        selected.append(dict(file, position=offset+i, issue=failure))
    return dict(items=selected, page_size=len(files), fingerprint=pin)
