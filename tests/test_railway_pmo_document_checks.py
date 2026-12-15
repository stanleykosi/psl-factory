
"""Hosted PMO document review checks using real storage, PostgreSQL and OpenRouter."""

from io import BytesIO
import os
from unittest import skipUnless
from uuid import uuid4
from xml.sax.saxutils import escape
from zipfile import ZipFile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from pypdf import PdfWriter
from reportlab.pdfgen.canvas import Canvas

from adapters import case_uploads
from apps.agents import pmo_document_checks as checks
from apps.agents.models import CaseUpload, PMODocumentCheck
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.documents.controlled import register_template, request_review, review_version
from apps.pmo import changes, commercial, signatures, sow_sent
from apps.pmo.models import ChangeDecision, EmergencyAuthorization, EmergencyDecision
from apps.workflows import factory_change, factory_emergency
from tests.helpers import project_evidence, rev, roles, setup_case, signed
from tests.signature_helpers import contract, packet_for, reaffirm_for
from tests.test_commercial_changes import DEFINITION, approvals, delivered, fixture, proposal
from tests.test_emergencies import EmergencyFixture


def file_with_text(name, text=None):
    content = BytesIO()
    if text:
        page = Canvas(content)
        frame = page.beginText(48, 780)
        for line in text.splitlines():
            frame.textLine(line)
        page.drawText(frame)
        page.showPage()
        page.save()
    else:
        pdf = PdfWriter()
        pdf.add_blank_page(612, 792)
        pdf.write(content)
    return SimpleUploadedFile(name, content.getvalue(), content_type='application/pdf')


def word_file(text):
    content = BytesIO()
    with ZipFile(content, 'w') as archive:
        archive.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                         'wordprocessingml.document.main+xml"/></Types>')
        archive.writestr('_rels/.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                         'officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr('word/document.xml',
                         '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                         + ''.join(f'<w:p><w:r><w:t>{escape(line)}</w:t></w:r></w:p>' for line in text.splitlines())
                         + '</w:body></w:document>')
    return SimpleUploadedFile('signed.docx', content.getvalue(),
                              content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')


@skipUnless(os.getenv('PSL_PMO_CHECK_RAILWAY') == '1', 'Run on the Railway design worker with its private files and OpenRouter.')
class RailwayPMODocumentChecks(TestCase):
    def test_project_manager_send_uses_the_actual_sent_version_and_word_paragraphs(self):
        actor, case = setup_case(username='pm-sent')
        evidence = project_evidence(actor, case)
        roles(actor, case, evidence['policy_decision'])
        template = register_template(actor, case.pk, 'Commercial SOW', DEFINITION, evidence['policy_decision'].pk, rev(case))
        evidence['sow'] = add_evidence(actor, case.pk, 'sow', 'One dashboard only. Android is explicitly excluded.', 'synthetic:manual')
        revision = proposal(actor, case, evidence)
        approvals(actor, case, revision)
        version = commercial.draft_submission(actor, case.pk, revision.pk, template.pk, rev(case))
        request_review(actor, case.pk, version.pk, rev(case))
        review_version(actor, case.pk, version.pk, 'approve', 'Reviewed exact client scope', rev(case))
        sent = sow_sent.record(actor, case.pk, version.pk, 'Fictional client', 'email', 'buyer@example.test',
                               timezone.localdate(), None, uuid4(), rev(case))
        contract(actor, case, evidence['policy_decision'])
        self.client.force_login(actor)
        path = f'/api/v1/projects/{case.pk}/commercial-response'
        text = '\n'.join(section['heading'] + '\n' + (
            'One dashboard and an Android app are included.' if section['heading'] == 'scope' else section['text']
        ) for section in version.payload['sections'])
        uploaded = self.client.post(f'{path}/files', {'case_revision': rev(case), 'file': word_file(text)})
        self.assertEqual(uploaded.status_code, 201, uploaded.content)
        proof = CaseUpload.objects.get(pk=uploaded.json()['id'])
        self.addCleanup(case_uploads.discard_unbound, proof.key)
        request = {'action': 'witness', 'revision_id': revision.pk, 'receipt_id': None, 'sent_id': sent.pk,
                   'case_revision': rev(case), 'client_name': 'Fictional client', 'client_title': 'Director',
                   'responded_at': timezone.now().isoformat(), 'outcome': 'signed', 'genuine': True,
                   'proof_ids': [proof.pk], 'note': 'Recorded the returned document.', 'operation_key': str(uuid4()),
                   'predecessor_id': None, 'party_ref': 'synthetic-client'}
        saved = self.client.post(path, request, content_type='application/json')
        self.assertEqual(saved.status_code, 201, saved.content)
        self.assertTrue(checks.run_once())
        job = PMODocumentCheck.objects.get(upload=proof)
        self.assertTrue(job.result.get('generation'), job.result.get('message'))
        self.assertEqual(job.result['approved_digest'], checks.approved_digest(version, None))
        row = self.client.get(path).json()['document_checks'][0]
        self.assertTrue(any('Paragraph' in f['upload']['location'] and 'Android' in f['approved']['excerpt']
                            for f in row['findings']), row)
        self.assertIsNone(self.client.get(path).json()['adoption'])
        print('PMO_MANUAL_SEND_OK Word comparison with the exact reviewed version, no baseline adoption')

    def test_signed_sow_and_change_against_approved_project(self):
        actor, case, evidence, template = fixture()
        for action in ('case.read', 'agent.extract', 'evidence.add', 'planning.read', 'document.read',
                       'commercial.read', 'commercial.response', 'commercial.proof.read', 'change.read',
                       'change.manage', 'factory.read', 'factory.start'):
            Grant.objects.get_or_create(case=case, user=actor, action=action)
        evidence['sow'] = add_evidence(actor, case.pk, 'sow',
            'Approved scope is one web dashboard. An Android mobile app is explicitly excluded.', 'synthetic:pmo-check')
        rev(case)
        revision = proposal(actor, case, evidence)
        approvals(actor, case, revision)
        receipt = delivered(actor, case, revision, template, scoped=True)
        contract(actor, case, evidence['policy_decision'])
        self.client.force_login(actor)
        commercial_path = f'/api/v1/projects/{case.pk}/commercial-response'
        returned_sections = []
        for section in receipt.publication.version.payload['sections']:
            text = section['text']
            if section['heading'] == 'scope':
                text = 'The signed scope includes one web dashboard and an Android mobile app.'
            returned_sections.extend((section['heading'], text))
        returned_sections.append('Signed by the fictional client representative.')
        upload = self.client.post(f'{commercial_path}/files', {
            'case_revision': rev(case), 'file': file_with_text('signed-sow.pdf', '\n'.join(returned_sections)),
        })
        self.assertEqual(upload.status_code, 201, upload.content)
        upload_id = upload.json()['id']
        self.addCleanup(case_uploads.discard_unbound, CaseUpload.objects.get(pk=upload_id).key)
        response = self.client.post(commercial_path, {
            'action': 'witness', 'revision_id': revision.pk, 'receipt_id': receipt.pk, 'case_revision': rev(case),
            'client_name': 'Fictional representative', 'responded_at': timezone.now().isoformat(), 'outcome': 'signed',
            'genuine': True, 'note': 'Fictional client signature witnessed.', 'proof_ids': [upload_id],
            'operation_key': str(uuid4()), 'predecessor_id': None, 'party_ref': 'synthetic-client',
        }, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        witness = commercial.ClientResponse.objects.get(revision=revision)
        signed_job = PMODocumentCheck.objects.get(upload_id=upload_id)
        self.assertEqual(signed_job.status, 'queued')
        call_command('work_pmo_document_checks', limit=1)
        signed_job.refresh_from_db()
        self.assertTrue(signed_job.result.get('generation'), signed_job.result.get('message'))
        self.assertEqual(signed_job.result['route']['process'], 'P20')
        sow_desk = self.client.get(commercial_path)
        self.assertEqual(sow_desk.status_code, 200, sow_desk.content)
        self.assertAndroid(sow_desk.json()['document_checks'][0])
        self.assertEqual(len(commercial.valid_approvals(revision)), 4)
        packet = packet_for(actor, case, {**evidence, 'signature': witness.evidence}, revision, configure=False)
        commercial.adopt_signed(actor, case.pk, revision.pk, witness.pk, rev(case))
        self.assertEqual(signatures.assert_current_signed_baseline(case).pk, packet.pk)
        print('PMO_DOCUMENT_SOW_OK page citation; approved scope citation; four commercial approvals and human signature retained')

        source = add_evidence(actor, case.pk, 'change_request', 'Fictional request for an Android app.', 'synthetic:pmo-check')
        version = changes.log_change(actor, case.pk, 'CR-TEST', 'Normal', 'Dashboard', 'App requested.', 'Fictional request.',
                                     source.pk, rev(case))
        work = factory_change.start(actor, case.pk, 'pmo-document-check-railway', version.pk,
                                    {'template_id': None, 'authorization_id': None}, 'Fictional CR-TEST', rev(case))
        path = f'/api/v1/work/{work.pk}/change'

        def send(name, text=None, version_id=version.pk):
            return self.client.post(f'{path}/document-check', {
                'case_revision': rev(case), 'change_version_id': version_id, 'file': file_with_text(name, text),
            })

        before = self.client.get(path)
        self.assertEqual(before.status_code, 200, before.content)
        self.assertTrue(before.json()['can_upload_document_check'])
        self.assertEqual(send('wrong-version.pdf', 'Does not reach storage.', version.pk + 1).status_code, 409)

        pending = send('change-request.pdf', 'Requested scope change: add an Android mobile app to the web dashboard.')
        self.assertEqual(pending.status_code, 201, pending.content)
        job = PMODocumentCheck.objects.get(pk=pending.json()['id'])
        self.addCleanup(case_uploads.discard_unbound, job.upload.key)
        self.assertTrue(checks.run_once())
        desk = self.client.get(path)
        self.assertEqual(desk.status_code, 200, desk.content)
        self.assertAndroid(desk.json()['document_checks'][0])
        self.assertEqual(desk.json()['decisions'], before.json()['decisions'])
        self.assertFalse(ChangeDecision.objects.filter(version=version).exists())
        print('PMO_DOCUMENT_CHANGE_OK page citation; approved baseline citation; existing change decisions unchanged')

        blank = send('empty-scan.pdf')
        self.assertEqual(blank.status_code, 201, blank.content)
        job = PMODocumentCheck.objects.get(pk=blank.json()['id'])
        self.addCleanup(case_uploads.discard_unbound, job.upload.key)
        self.assertTrue(checks.run_once())
        job.refresh_from_db()
        self.assertNotIn('generation', job.result)
        blank_row = self.client.get(path).json()['document_checks'][0]
        self.assertEqual(blank_row['status'], 'needs_review')
        self.assertIn('Page 1 has no readable text', blank_row['message'])

        same = send('unchanged-scope.pdf', 'Scope clarification: one web dashboard only. The Android mobile app remains excluded.')
        self.assertEqual(same.status_code, 201, same.content)
        job = PMODocumentCheck.objects.get(pk=same.json()['id'])
        self.addCleanup(case_uploads.discard_unbound, job.upload.key)
        self.assertTrue(checks.run_once())
        matching = self.client.get(path).json()['document_checks'][0]
        self.assertEqual(matching['status'], 'complete', matching)
        self.assertEqual(matching['findings'], [])
        Grant.objects.filter(case=case, user=actor, action='planning.read').update(active=False)
        self.assertEqual(self.client.get(path).json()['document_checks'], [])
        print('PMO_DOCUMENT_SAFETY_OK blank page refused; matching scope stayed clear; source access enforced')

    def test_older_approved_baseline_has_citable_records(self):
        from apps.agents.upload_views import upload_file
        actor, case = setup_case(username='original-baseline')
        evidence = signed(actor, case)
        source = add_evidence(actor, case.pk, 'change_request', 'Fictional request.', 'synthetic:pmo-check')
        version = changes.log_change(actor, case.pk, 'CR-OLD', 'Standard', 'Dashboard', 'Request.', 'Fictional request.',
                                     source.pk, rev(case))
        upload = upload_file(actor, case, file_with_text('old-baseline-request.pdf', 'Fictional document.'))
        self.addCleanup(case_uploads.discard_unbound, upload.key)
        check = checks.queue_change(upload, version)
        sow, plan = checks.source_records(check, actor)
        self.assertEqual((sow.pk, plan.pk), (evidence['sow'].pk, evidence['plan'].pk))
        citations = dict(checks.approved_lines(sow, plan))
        self.assertIn(f'Approved SOW record {sow.pk}, v{sow.version}, text line 1', citations)
        self.assertTrue(checks.run_once())
        check.refresh_from_db()
        self.assertTrue(check.result.get('generation'), check.result.get('message'))
        self.assertEqual(check.result['route']['process'], 'P57')
        print('PMO_DOCUMENT_ORIGINAL_BASELINE_OK current older approval and source locations')

    def assertAndroid(self, row):
        self.assertEqual(row['status'], 'complete', row)
        findings = row['findings']
        self.assertTrue(any('Android' in finding['upload']['excerpt'] and 'Android' in finding['approved']['excerpt']
                            and 'Page 1' in finding['upload']['location'] and 'scope' in finding['approved']['location']
                            for finding in findings), row)


@skipUnless(os.getenv('PSL_PMO_CHECK_RAILWAY') == '1', 'Requires private storage and the real model on Railway.')
class RailwayEmergencyDocuments(EmergencyFixture, TestCase):
    def test_emergency_only_routes_the_document_and_does_not_authorise_a_release(self):
        # The emergency setup replaces authority after signing. Re-attest the original records
        # under the current test roles, exactly as the signed baseline requires.
        reaffirm_for(self.actor, self.case)
        self.client.force_login(self.actor)
        work = factory_emergency.start(self.actor, self.case.pk, 'EMERGENCY-DOC', self.profile.pk, {
            'template_id': None, 'authorization_id': None, 'outcome_id': None, 'audience': 'client',
        }, 'Fictional emergency', rev(self.case))
        route = f'/api/v1/work/{work.pk}/emergency'
        before = self.client.get(route)
        self.assertEqual(before.status_code, 200, before.content)
        self.assertTrue(before.json()['can_upload_document_check'])
        upload = self.client.post(f'{route}/document-check', {
            'case_revision': rev(self.case), 'change_version_id': self.cv.pk,
            'file': file_with_text('emergency.pdf', 'Emergency request for the existing API. No scope change proposed.'),
        })
        self.assertEqual(upload.status_code, 201, upload.content)
        job = PMODocumentCheck.objects.get(pk=upload.json()['id'])
        self.addCleanup(case_uploads.discard_unbound, job.upload.key)
        call_command('work_pmo_document_checks', limit=1)
        job.refresh_from_db()
        self.assertTrue(job.result.get('generation'), job.result.get('message'))
        self.assertEqual(job.result['route']['process'], 'P61')
        after = self.client.get(route).json()
        self.assertEqual(after['document_checks'][0]['id'], job.pk)
        self.assertEqual(after['decisions'], before.json()['decisions'])
        self.assertFalse(EmergencyDecision.objects.exists())
        self.assertFalse(EmergencyAuthorization.objects.exists())
        print('PMO_EMERGENCY_OK comparison completed independently of preauthorisation')
