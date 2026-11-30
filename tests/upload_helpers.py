"""A private upload row and its stored bytes, without the object store."""
import hashlib
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from adapters import case_uploads
from apps.agents.models import CaseUpload


def pdf_data():
    from pypdf import PdfWriter

    out = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(72, 72)
    writer.write(out)
    return out.getvalue()


def stored_upload(test, case, actor, name, data):
    """Create the upload row and make `case_uploads.read` return its bytes for this test."""
    row = CaseUpload.objects.create(case=case, actor=actor, name=name, key='test/' + uuid4().hex,
                                    sha256=hashlib.sha256(data).hexdigest(), size=len(data))
    reader = patch.object(case_uploads, 'read', side_effect=lambda upload: data if upload.pk == row.pk else b'')
    reader.start()
    test.addCleanup(reader.stop)
    return row
