"""10 Dec 2026 (finding 31): Tola reads the uploaded bid document and proposes what the PMO Lead would otherwise type.

A value is kept only with a quote that is really in the document; with no model configured the form falls back to typing. Real
document text extraction and the real endpoint; only the identity checks and the model call are replaced."""
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase

from apps.agents import bid_reader

TEXT = ('Request for Proposal IBD-RFP-2026-12. Ibadan Dairies Ltd needs a supplier ordering app. '
        'Email your bid to bids@ibadandairies.example by 18 December 2026. Contact Funmi Adeyemi, 0800 000 0000.')


def docx(text, name='bid.docx'):
    content = BytesIO()
    with ZipFile(content, 'w') as archive:
        archive.writestr('[Content_Types].xml',
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr('word/document.xml',
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f'<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
    return SimpleUploadedFile(name, content.getvalue())


MODEL_READING = {
    'project_name': {'value': 'Supplier ordering app', 'quote': 'needs a supplier ordering app'},
    'reference': {'value': 'IBD-RFP-2026-12', 'quote': 'IBD-RFP-2026-12'},
    'prospect_name': {'value': 'Ibadan Dairies', 'quote': 'Ibadan Dairies Ltd'},
    'deadline': {'value': '2026-12-18', 'quote': 'by 18 December 2026'},
    'submission_method': {'value': 'email', 'quote': 'Email your bid'},
    'submission_target': {'value': 'bids@ibadandairies.example', 'quote': 'bids@ibadandairies.example'},
    'contacts': {'value': 'Funmi Adeyemi, 0800 000 0000', 'quote': 'Contact Funmi Adeyemi, 0800 000 0000'},
    'requirements': {'value': 'A supplier ordering app', 'quote': 'a quote that is not in the document'},
}


class ShapedTests(SimpleTestCase):
    def test_a_value_needs_a_quote_that_is_in_the_document(self):
        out = bid_reader.shaped(MODEL_READING, TEXT)
        self.assertEqual(out['prospect_name']['value'], 'Ibadan Dairies')
        self.assertEqual(out['deadline'], {'value': '2026-12-18T00:00', 'time_stated': False, 'quote': 'by 18 December 2026'})
        self.assertNotIn('requirements', out)   # its quote is not in the document: dropped, never guessed

    def test_a_destination_needs_a_way_to_submit_and_a_bad_method_is_dropped(self):
        reading = dict(MODEL_READING, submission_method={'value': 'carrier pigeon', 'quote': 'Email your bid'})
        out = bid_reader.shaped(reading, TEXT)
        self.assertNotIn('submission_method', out)
        self.assertNotIn('submission_target', out)


class ReadTests(SimpleTestCase):
    def test_no_model_configured_means_typing_as_before(self):
        with patch.dict('os.environ', {'OPENROUTER_MODEL': '', 'OPENROUTER_API_KEY': ''}):
            status, fields = bid_reader.read('bid.docx', docx(TEXT).read())
        self.assertEqual((status, fields), ('unavailable', {}))

    def test_a_model_that_cannot_answer_means_typing_as_before(self):
        with patch.dict('os.environ', {'OPENROUTER_MODEL': 'm', 'OPENROUTER_API_KEY': 'k'}), \
                patch('adapters.openrouter.completion', side_effect=TimeoutError):
            self.assertEqual(bid_reader.read('bid.docx', docx(TEXT).read()), ('unavailable', {}))


class ReadEndpointTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('pmo-lead', password='x')
        self.client.force_login(self.user)

    def post(self, file):
        with patch('apps.identity.factory_access.require_line'), \
                patch('apps.pmo.rfp_fresh_intake.available') as available:
            available.return_value.exists.return_value = True
            return self.client.post('/api/v1/received-bids/read', {'document': file})

    def test_the_document_is_read_and_each_value_carries_its_quote_and_nothing_is_saved(self):
        from apps.pmo.models import RFPIntake
        with patch.dict('os.environ', {'OPENROUTER_MODEL': 'm', 'OPENROUTER_API_KEY': 'k'}), \
                patch('adapters.openrouter.completion', return_value=(MODEL_READING, 'gen-1', 'm')):
            response = self.post(docx(TEXT))
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body['status'], 'read')
        self.assertEqual(body['prospect_name'], {'value': 'Ibadan Dairies', 'quote': 'Ibadan Dairies Ltd'})
        self.assertEqual(body['submission_method']['value'], 'email')
        self.assertIsNone(body['requirements'])
        self.assertFalse(RFPIntake.objects.exists())

    def test_without_a_model_the_answer_says_unavailable(self):
        with patch.dict('os.environ', {'OPENROUTER_MODEL': '', 'OPENROUTER_API_KEY': ''}):
            response = self.post(docx(TEXT))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['status'], 'unavailable')
        self.assertIsNone(response.json()['prospect_name'])

    def test_a_file_that_is_not_word_or_pdf_is_refused(self):
        response = self.post(SimpleUploadedFile('bid.txt', b'hello'))
        self.assertEqual(response.status_code, 422, response.content)

    def test_someone_who_may_not_log_bids_is_refused(self):
        with patch('apps.identity.factory_access.require_line'), patch('apps.pmo.rfp_fresh_intake.available') as available:
            available.return_value.exists.return_value = False
            response = self.client.post('/api/v1/received-bids/read', {'document': docx(TEXT)})
        self.assertEqual(response.status_code, 403, response.content)
