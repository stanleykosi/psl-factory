"""6 Dec 2026: replace the bid document. The received bids Anchoria and Bvndle App were logged with the wrong file; the
PMO Lead or the bid's PM records the right one as a new version, and the PM assignment, the costing work and the
assigner's Waiting on others carry on. Real services and PostgreSQL; only the private file store is mocked."""
from datetime import timedelta
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from apps.agents.models import CaseUpload
from apps.core.models import Audit
from apps.identity import intake as identity
from apps.identity.models import Grant
from apps.pmo import bid_sharing, rfp_intake_upload, rfp_replace_document as replacing, sow_document
from apps.pmo.models import RFPAssignment, RFPCase, RFPIntake
from apps.workflows.models import FactoryWork
from tests import test_presale_decisions as presale
from tests.helpers import rev
from tests import test_bid_assignment_work as assignment_work, test_bid_pm_assignment as pm_assignment
from tests.test_rfp_intake_upload import word_file

OLD_TEXT = 'SAMPLE the wrong file'
NEW_TEXT = 'SAMPLE the right bid document'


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


class ReplaceBidDocumentTests(TestCase):
    # Borrowed set-up (methods, not a subclass, so those tests do not run again here).
    setUp_organisation = presale.PresaleDecisionsTests.setUp
    url = presale.PresaleDecisionsTests.url
    read = presale.PresaleDecisionsTests.read
    send = presale.PresaleDecisionsTests.send
    draft = presale.PresaleDecisionsTests.draft
    review = presale.PresaleDecisionsTests.review
    in_force_rules = presale.PresaleDecisionsTests.in_force
    setUp_assignment = pm_assignment.BidPmAssignmentTests.setUp
    fresh = pm_assignment.BidPmAssignmentTests.fresh
    post = assignment_work.BidAssignmentWorkTests.post
    listed = assignment_work.BidAssignmentWorkTests.listed

    def setUp(self):
        self.setUp_assignment()
        # The bid as the live one was logged: with a private file (the wrong one), by the PMO Lead.
        self.project = identity.create_case(self.ada, 'acme', 'ACME-ANCHORIA', 'Anchoria', 'project')
        # The private-upload guard in the database wants the recorder's stored grants (the live recorder holds them).
        Grant.objects.bulk_create([Grant(case=self.project, user=self.pat, action=a) for a in
                                   ('case.read', 'rfp.read', 'document.read', 'rfp.intake', 'evidence.add')])
        with patch('adapters.case_uploads.put'):
            self.bid = rfp_intake_upload.record(self.pat, self.project.pk, 'REF-ANCH-1', timezone.now() - timedelta(days=2),
                'unknown', None, None, 'Received by email.', rev(self.project), docx(OLD_TEXT, 'wrong.docx'))
        self.post(self.camala)
        self.work = FactoryWork.objects.get(case=self.project)
        self.doc_url = f'{presale.BASE}/received-bids/{self.project.pk}/document'

    def replace(self, user, *, file=None, reason='It was the wrong file.', intake=None, deadline=None, status=201):
        self.client.force_login(user)
        data = {'intake': str(intake or RFPCase.objects.get(case=self.project).current_intake_id), 'reason': reason,
                'document': file or docx(NEW_TEXT, 'right.docx')}
        if deadline:
            data['deadline_at'] = deadline
        with patch('adapters.case_uploads.put') as put:
            response = self.client.post(self.doc_url, data)
        self.assertEqual(response.status_code, status, response.content)
        return response.json(), put

    def current(self):
        return RFPCase.objects.get(case=self.project).current_intake

    def test_the_pmo_lead_and_the_bids_pm_can_replace_the_document(self):
        body, put = self.replace(self.pat)
        self.assertEqual(put.call_count, 1)
        self.assertEqual(self.current().pk, body['receipt_id'])
        body, _ = self.replace(self.fresh(self.camala), reason='Camala found the signed copy.')
        self.assertEqual(self.current().number, 3)

    def test_another_pm_and_finance_are_refused_and_nothing_changes(self):
        self.replace(self.fin, status=403)       # staff outside the PMO: forbidden
        self.replace(self.ada, status=404)       # not on this bid at all: the bid is not theirs to see
        self.assertEqual(self.current().pk, self.bid.pk)
        self.assertFalse(Audit.objects.filter(case=self.project, action=replacing.ACTION).exists())

    def test_a_reason_is_required_and_a_bad_file_type_is_refused(self):
        self.replace(self.pat, reason='   ', status=422)
        self.replace(self.pat, file=SimpleUploadedFile('bid.txt', b'plain text'), status=422)
        self.replace(self.pat, file=SimpleUploadedFile('bid.docx', b'not a zip'), status=422)
        self.assertEqual(self.current().pk, self.bid.pk)

    def test_the_old_intake_and_file_are_kept_and_the_new_one_is_current(self):
        self.replace(self.pat)
        new = self.current()
        self.assertNotEqual(new.pk, self.bid.pk)
        old = RFPIntake.objects.get(pk=self.bid.pk)
        self.assertEqual((old.number, new.number), (1, 2))
        self.assertEqual(new.received_at, old.received_at)
        names = {u.name for u in CaseUpload.objects.filter(case=self.project)}
        self.assertEqual(names, {'wrong.docx', 'right.docx'})
        self.assertEqual(rfp_intake_upload.attachment_for(self.pat, self.project, old).name, 'wrong.docx')
        self.assertEqual(rfp_intake_upload.attachment_for(self.pat, self.project, new).name, 'right.docx')
        event = Audit.objects.get(case=self.project, action=replacing.ACTION)
        self.assertEqual((event.actor_id, event.data['old_intake'], event.data['new_intake'], event.data['reason']),
                         (self.pat.pk, old.pk, new.pk, 'It was the wrong file.'))

    def test_the_pm_assignment_is_carried_forward_not_decided_again(self):
        before = RFPAssignment.objects.get(intake=self.bid)
        self.replace(self.pat, reason='Camala sent the right one.')
        carried = RFPAssignment.objects.get(intake=self.current())
        self.assertEqual((carried.pm_id, carried.role, carried.actor_id, carried.authority, carried.evidence_id),
                         (before.pm_id, before.role, before.actor_id, before.authority, before.evidence_id))
        self.assertIn('Carried forward', carried.note)
        self.assertIn('Camala sent the right one.', carried.note)
        self.assertEqual(Audit.objects.get(case=self.project, action=replacing.ACTION).data['carried_assignment'], carried.pk)
        self.assertEqual(RFPAssignment.objects.filter(intake=self.bid).count(), 1)

    def test_the_bid_stays_out_of_unassigned_and_the_costing_work_carries_on(self):
        self.replace(self.pat)
        self.client.force_login(self.pat)
        pending = self.client.get(f'{presale.BASE}/received-bids/assignments').json()['items']
        self.assertNotIn(str(self.project.pk), [item['case_id'] for item in pending])
        self.assertEqual(list(FactoryWork.objects.filter(case=self.project).values_list('pk', flat=True)), [self.work.pk])
        self.assertIn(self.work.pk, self.listed(self.camala, 'needs_me'))
        self.assertNotIn(self.work.pk, self.listed(self.pat, 'needs_me'))
        self.assertIn(self.work.pk, self.listed(self.pat, 'waiting'))

    def test_the_deadline_is_kept_or_changed(self):
        self.replace(self.pat)
        self.assertEqual((self.current().deadline_status, self.current().deadline_at), ('unknown', None))
        stated = (timezone.now() + timedelta(days=9)).replace(microsecond=0)
        self.replace(self.pat, deadline=stated.isoformat())
        self.assertEqual((self.current().deadline_status, self.current().deadline_at), ('stated', stated))
        self.assertIsNotNone(self.current().deadline_evidence_id)
        self.replace(self.camala if False else self.fresh(self.camala))
        self.assertEqual(self.current().deadline_at, stated)

    def test_the_pm_reads_the_new_document_afterwards(self):
        camala = self.fresh(self.camala)
        with patch('adapters.case_uploads.read', return_value=docx(OLD_TEXT).read()):
            self.assertIn(OLD_TEXT, [r for r in sow_document.carried_forward(camala, self.project, None)
                                     if r['key'] == 'bid_document'][0]['text'])
        self.replace(self.pat)
        camala = self.fresh(self.camala)
        with patch('adapters.case_uploads.read', return_value=docx(NEW_TEXT).read()):
            rows = {r['key']: r['text'] for r in sow_document.carried_forward(camala, self.project, None)}
            self.assertIn(NEW_TEXT, rows['bid_document'])
            bid = bid_sharing.available(camala, self.project).get(case=self.project)
            self.assertEqual(bid.current_intake_id, self.current().pk)
            self.assertIn(NEW_TEXT, bid_sharing.original_document_text(camala, bid))

    def test_the_pm_can_download_the_replacement_they_added(self):
        self.replace(self.fresh(self.camala))
        self.assertEqual(rfp_intake_upload.attachment_for(self.fresh(self.camala), self.project, self.current()).name, 'right.docx')

    def test_it_is_refused_once_the_bid_response_has_started(self):
        from apps.pmo.models import RFPResponse
        with patch.object(replacing, 'started', return_value=True):
            body, _ = self.replace(self.pat, status=422)
        self.assertIn('already been started', body['error']['message'] if 'error' in body else str(body))
        self.assertEqual(self.current().pk, self.bid.pk)
        self.assertFalse(RFPResponse.objects.filter(rfp__case=self.project).exists())

    def test_a_stale_version_is_refused(self):
        self.replace(self.pat)
        self.replace(self.pat, intake=self.bid.pk, status=409)

    def test_the_receipt_and_the_work_page_say_who_replaced_it_and_why(self):
        self.replace(self.pat, reason='Wrong tender attached.')
        self.client.force_login(self.fresh(self.camala))
        receipt = self.client.get(f'{presale.BASE}/received-bids/{self.project.pk}/receipts/{self.current().pk}').json()
        row = receipt['replacements'][0]
        self.assertEqual((row['reason'], row['intake_id']), ('Wrong tender attached.', self.current().pk))
        read = self.client.get(f'{presale.BASE}/work/{self.work.pk}/sow').json()
        self.assertTrue(read['bid_document']['allowed'])
        self.assertEqual(read['bid_document']['replacements'][0]['reason'], 'Wrong tender attached.')
        self.client.force_login(self.fin)
        self.assertEqual(self.client.get(self.doc_url).status_code, 403)
