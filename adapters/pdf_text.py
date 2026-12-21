"""Run untrusted PDF operations outside Django, including page enumeration."""
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from threading import BoundedSemaphore

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 20
MAX_TEXT = 180_000
MEMORY_BYTES = 384 * 1024 * 1024
CPU_SECONDS = 6
TIMEOUT = 9
_SLOTS = BoundedSemaphore(2)
# JSON can use two six-byte surrogate escapes per character.
_MAX_REPLY = MAX_TEXT * 12 + 1024


def read_pages(data, *, layout=False, text_limit=MAX_TEXT):
    from django.core.exceptions import ValidationError

    if not 0 < len(data) <= MAX_BYTES:
        raise ValidationError('Choose a PDF up to 5 MiB.')
    if not data.startswith(b'%PDF-'):
        raise ValidationError('The PDF could not be read. Upload a valid file.')
    if not _SLOTS.acquire(timeout=TIMEOUT):
        raise ValidationError('PDF readers are busy. Please try again shortly.')
    try:
        result = subprocess.run(
            [sys.executable, '-I', '-B', str(Path(__file__).resolve()),
             'layout' if layout else 'plain', str(min(text_limit, MAX_TEXT))],
            input=data, env={}, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        raise ValidationError('PDF reading timed out. Split the file into smaller parts.') from None
    except OSError:
        raise ValidationError('PDF reading is temporarily unavailable.') from None
    finally:
        _SLOTS.release()
    if result.returncode == 2:
        raise ValidationError('Choose an unencrypted PDF with 1 to 20 pages.')
    if result.returncode == 3:
        raise ValidationError('The document exceeds the agent text limit.')
    if result.returncode or len(result.stdout) > _MAX_REPLY:
        raise ValidationError('The PDF could not be read within safe limits. Upload a simpler copy.')
    try:
        pages, images = json.loads(result.stdout)
        if (type(images) is not bool or not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES
                or not all(isinstance(page, str) for page in pages) or sum(map(len, pages)) > MAX_TEXT):
            raise ValueError
        return pages, images
    except (TypeError, ValueError, RecursionError):
        raise ValidationError('The PDF could not be read. Upload a valid file.') from None


def limit_resources():
    """Apply inside a disposable parser child, before importing pypdf or reading input."""
    if sys.platform != 'win32':
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
        resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
        return

    # A private Windows Job Object enforces process commit and user CPU limits.
    import ctypes as c
    from ctypes import wintypes as w

    class BasicLimits(c.Structure):
        _fields_ = [('process_time', c.c_int64), ('job_time', c.c_int64), ('flags', w.DWORD),
                    ('min_working_set', c.c_size_t), ('max_working_set', c.c_size_t),
                    ('active_processes', w.DWORD), ('affinity', c.c_size_t),
                    ('priority', w.DWORD), ('scheduling', w.DWORD)]

    class ExtendedLimits(c.Structure):
        _fields_ = [('basic', BasicLimits), ('io_counters', c.c_uint64 * 6),
                    ('process_memory', c.c_size_t), ('job_memory', c.c_size_t),
                    ('peak_process', c.c_size_t), ('peak_job', c.c_size_t)]

    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    job = w.HANDLE(kernel.CreateJobObjectW(None, None))
    limits = ExtendedLimits()
    limits.basic.flags = 0x100 | 0x02  # PROCESS_MEMORY | PROCESS_TIME
    limits.basic.process_time = CPU_SECONDS * 10_000_000
    limits.process_memory = MEMORY_BYTES
    # JobObjectExtendedLimitInformation = 9. Keep the handle for this child's lifetime.
    if (not job or not kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits))
            or not kernel.AssignProcessToJobObject(job, w.HANDLE(-1))):
        raise c.WinError(c.get_last_error())


def _extract(data, layout, remaining):
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted or not 1 <= len(reader.pages) <= MAX_PAGES:
        sys.exit(2)
    pages, images = [], False
    for page in reader.pages:
        if layout:
            text = (page.extract_text(extraction_mode='layout') or '').strip() if page.get('/Contents') else ''
            images = images or bool(len(page.images))
        else:
            text = page.extract_text() or ''
        remaining -= len(text)
        if remaining < 0:
            sys.exit(3)
        pages.append(text)
    return pages, images


if __name__ == '__main__':
    try:
        limit_resources()
        blob = sys.stdin.buffer.read(MAX_BYTES + 1)
        if not 0 < len(blob) <= MAX_BYTES or not blob.startswith(b'%PDF-'):
            sys.exit(1)
        response = json.dumps(_extract(blob, sys.argv[1] == 'layout', min(int(sys.argv[2]), MAX_TEXT)))
        if len(response) > _MAX_REPLY:
            sys.exit(3)
        sys.stdout.buffer.write(response.encode('ascii'))
    except Exception:
        sys.exit(1)
