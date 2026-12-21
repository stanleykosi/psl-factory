from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from adapters import finance_documents, pdf_text
from adapters.upload_text import extract


def document(path, body):
    stream = BytesIO()
    with ZipFile(stream, 'w') as archive:
        archive.writestr(path, body)
    return stream.getvalue()


class UploadTextTests(SimpleTestCase):
    def test_word_text(self):
        data = document('word/document.xml', '''
            <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
              <w:p><w:r><w:t>Approval pending</w:t></w:r></w:p>
            </w:document>''')
        self.assertEqual(extract('example.docx', data), 'Approval pending')

    def test_excel_preserves_formula_and_cached_value(self):
        data = document('xl/worksheets/sheet1.xml', '''
            <worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
              <row><c r="A1"><f>40+2</f><v>42</v></c></row>
            </worksheet>''')
        self.assertIn('A1: =40+2 (stored value: 42)', extract('example.xlsx', data))

    def test_rejects_oversized_text_and_document_entities(self):
        with self.assertRaises(ValidationError):
            extract('example.txt', b'x' * 16001)
        with self.assertRaises(ValidationError):
            extract('example.docx', document('word/document.xml', '<!DOCTYPE a><a/>'))


def make_pdf(pages=1, *, encrypted=False):
    from pypdf import PdfWriter
    output = BytesIO()
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(200, 200)
    if encrypted:
        writer.encrypt('locked')
    writer.write(output)
    return output.getvalue()


def searchable_pdf():
    from reportlab.pdfgen.canvas import Canvas
    output = BytesIO()
    canvas = Canvas(output)
    for line in ('Invoice 123', 'Total 100.00'):
        canvas.drawString(50, 700, line)
        canvas.showPage()
    canvas.save()
    return output.getvalue()


class PdfIsolationTests(SimpleTestCase):
    def test_rejects_oversize_before_launch_or_provider(self):
        data = b'%PDF-' + bytes(pdf_text.MAX_BYTES - 4)
        with patch('adapters.pdf_text.subprocess.run') as run, patch('adapters.openrouter.completion') as provider:
            for read in (lambda: extract('x.pdf', data), lambda: finance_documents.read('test', 'x.pdf', data)):
                with self.assertRaisesMessage(ValidationError, '5 MiB'):
                    read()
            run.assert_not_called()
            provider.assert_not_called()

    def test_page_bound_includes_blank_pages_and_rejects_encryption(self):
        self.assertEqual(pdf_text.read_pages(make_pdf(20)), ([''] * 20, False))
        with patch('adapters.openrouter.completion') as provider:
            for data in (make_pdf(21), make_pdf(0), make_pdf(encrypted=True)):
                with self.assertRaisesMessage(ValidationError, '20 pages'):
                    extract('test.pdf', data)
                with self.assertRaisesMessage(ValidationError, '20 pages'):
                    finance_documents.read('test', 'test.pdf', data)
            provider.assert_not_called()

    def test_searchable_pages_layout_and_cumulative_output_limit(self):
        data = searchable_pdf()
        lines = extract('test.pdf', data).splitlines()
        self.assertEqual([line for line in lines if line], ['Page 1', 'Invoice 123', 'Page 2', 'Total 100.00'])
        self.assertEqual(pdf_text.read_pages(data, layout=True), (['Invoice 123', 'Total 100.00'], False))
        with self.assertRaisesMessage(ValidationError, 'exceeds the agent text limit'):
            pdf_text.read_pages(data, text_limit=15)

    def test_quickbooks_limits_its_preview_without_returning_the_source(self):
        from adapters import quickbooks_file_preview as preview
        with patch.object(preview, 'MAX_TEXT', 8):
            result = preview.inspect(searchable_pdf(), 'pdf')
        self.assertTrue(result['sampled'])
        self.assertEqual(result['themes'], ['invoices'])
        self.assertNotIn('100.00', str(result))

    def test_timeout_and_broken_input_fail_closed_and_reader_recovers(self):
        data = searchable_pdf()
        with patch.object(pdf_text, 'TIMEOUT', 0.001), patch('adapters.openrouter.completion') as provider:
            with self.assertRaisesMessage(ValidationError, 'timed out'):
                finance_documents.read('test', 'test.pdf', data)
            provider.assert_not_called()
        with self.assertRaisesMessage(ValidationError, 'could not be read'):
            extract('test.pdf', b'%PDF-1.7\ninvalid')
        self.assertIn('Invoice 123', extract('test.pdf', data))
