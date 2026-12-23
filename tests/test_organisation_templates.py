"""5 Dec 2026: templates and PSL's office address are the organisation's, not each project's.

Real services and PostgreSQL. The home workspace holds the organisation's templates once; loading or replacing one there gives every
project of the organisation the same current version, including projects created later. The Admin and the PMO Lead open the
organisation's templates; a member cannot change them. PSL's office address is permanent: recorded when its organisation is started, or by
`record_organisation_address` for one that exists.
"""
import re
from io import BytesIO, StringIO
from zipfile import ZIP_DEFLATED, ZipFile
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase

from apps.core.models import Case
from apps.core.services import add_evidence
from apps.documents.models import Template, TemplateFile
from apps.identity import intake, staff, teams
from apps.pmo import sow_document as sow
from apps.pmo.sow_models import OrganisationDetails
from apps.policy import organisation_rules

ADDRESS = '10B Admiralty Way, Lagos'
def template_pdf(title='The organisation template'):
    from reportlab.pdfgen.canvas import Canvas
    out = BytesIO()
    page = Canvas(out)
    page.drawString(72, 720, title)
    page.save()
    return out.getvalue()


def office_template(extension):
    from apps.finance.report_layout import Layout
    if extension == 'xlsx':
        layout = Layout()
        layout.set('Report','A1','Title')
        return layout.render()
    stream = BytesIO()
    with ZipFile(stream, 'w', ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml',
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/></Types>')
        archive.writestr('_rels/.rels',
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr('word/document.xml',
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body><w:p><w:r><w:t>Sample</w:t></w:r></w:p></w:body></w:document>')
    return stream.getvalue()


PDF = template_pdf()


def run(command, *args):
    out = StringIO()
    call_command(command, *args, stdout=out)
    return out.getvalue()


class TemplateArchiveTests(SimpleTestCase):
    def test_shared_cells_require_a_real_table_entry(self):
        from xml.etree import ElementTree as ET
        from apps.documents.template_uploads import EXCEL, MIME, OFFICE, PACKAGE, fingerprint
        for index, table in [('0', False), ('1', True), ('-1', True), ('0', True)]:
            out = BytesIO()
            with ZipFile(BytesIO(office_template('xlsx'))) as source, ZipFile(out, 'w') as target:
                for name in source.namelist():
                    root = ET.fromstring(source.read(name))
                    if name == 'xl/worksheets/sheet1.xml':
                        cell = next(root.iter(EXCEL+'c'))
                        cell.clear()
                        cell.set('t', 's')
                        ET.SubElement(cell, EXCEL+'v').text = index
                    if table and name == '[Content_Types].xml':
                        ET.SubElement(root, '{'+PACKAGE+'content-types}Override', PartName='/xl/sharedStrings.xml',
                                      ContentType=MIME+'spreadsheetml.sharedStrings+xml')
                    if table and name == 'xl/_rels/workbook.xml.rels':
                        ET.SubElement(root, '{'+PACKAGE+'relationships}Relationship', Id='strings',
                                      Type=OFFICE+'/sharedStrings', Target='sharedStrings.xml')
                    target.writestr(name, ET.tostring(root))
                if table:
                    strings = ET.Element(EXCEL+'sst')
                    ET.SubElement(ET.SubElement(strings, EXCEL+'si'), EXCEL+'t').text = 'Title'
                    target.writestr('xl/sharedStrings.xml', ET.tostring(strings))
            upload = SimpleUploadedFile('template.xlsx', out.getvalue())
            if table and index == '0':
                self.assertEqual(len(fingerprint(upload)), 64)
            else:
                with self.assertRaises(ValidationError):
                    fingerprint(upload)
            self.assertEqual(upload.tell(), 0)

    def test_readable_pdf_and_passive_workbook_only(self):
        from apps.documents.template_uploads import fingerprint
        data = office_template('xlsx')
        for name,raw in [('template.pdf',PDF),('template.xlsx',data),('template.docx',office_template('docx'))]:
            self.assertEqual(len(fingerprint(SimpleUploadedFile(name,raw))),64)
        with self.assertRaises(ValidationError):
            fingerprint(SimpleUploadedFile('broken.pdf',b'%PDF-'))
        stream = BytesIO(data)
        with ZipFile(stream, 'a') as archive:
            archive.writestr('xl/vbaProject.bin',b'unsupported')
        with self.assertRaises(ValidationError):
            fingerprint(SimpleUploadedFile('active.xlsx',stream.getvalue()))

    def test_office_templates_enforce_member_and_size_budgets_and_rewind(self):
        from apps.documents import template_uploads

        for suffix, main in [('docx', 'word/document.xml'), ('xlsx', 'xl/workbook.xml')]:
            stream = BytesIO()
            with ZipFile(stream, 'w', ZIP_DEFLATED) as archive:
                archive.writestr('[Content_Types].xml', b'a' * 1000)
                archive.writestr(main, b'b' * 1000)
            upload = SimpleUploadedFile('template.' + suffix, stream.getvalue())
            with self.assertRaises(ValidationError):
                template_uploads.fingerprint(upload)
            for key, cap in [('MAX_MEMBERS', 1), ('MAX_MEMBER_BYTES', 999), ('MAX_EXPANDED_BYTES', 1999)]:
                with patch.object(template_uploads, key, cap), self.assertRaises(ValidationError):
                    template_uploads.fingerprint(upload)
                self.assertEqual(upload.tell(), 0)
            with ZipFile(stream, 'a') as archive, self.assertWarns(UserWarning):
                archive.writestr(main, b'other')
            with self.assertRaises(ValidationError):
                template_uploads.fingerprint(SimpleUploadedFile(upload.name, stream.getvalue()))


class OrganisationTemplatesTests(TestCase):
    tenant = 'acme'

    def start(self, tenant=None):
        tenant = tenant or self.tenant
        out = run('start_organisation', '--tenant', tenant, '--admin-username', 'ada@x.example', '--admin-name', 'Ada Admin',
                  '--admin-email', 'ada@x.example')
        staff.accept(re.search(r'/staff/join#(\S+)', out).group(1), 'a-throwaway-test-passphrase-91')
        run('start_organisation', '--tenant', tenant, '--confirm-admin', 'ada@x.example')
        users = get_user_model().objects
        self.ada, self.setup = users.get(username='ada@x.example'), users.get(username=f'{tenant}-setup')
        self.home = Case.objects.get(tenant=tenant)

    def join(self, role, mode, username, inviter=None, team=None):
        """The administrator invites a team's lead; that lead invites its members."""
        inviter = inviter or self.ada
        team = team or teams.create_team(self.ada, self.home.pk, role, f'Team {username}')
        self.home.refresh_from_db(fields=['revision'])
        _, token = staff.invite_person(inviter, self.home.pk, username, username, f'{username}@x.example', self.home.revision,
                                       role=role, mode=mode, team_id=team.pk)
        self.team = team
        staff.accept(token, 'another-throwaway-test-passphrase-27')
        return get_user_model().objects.get(username=username)

    def replace(self, case, previous, body=PDF, name='report.pdf'):
        """The set-up account (it holds the template actions by grant) uploads a new version through the API."""
        self.client.force_login(self.setup)
        proof = add_evidence(self.setup, case.pk, 'policy_decision', 'The organisation’s new template.', 'synthetic:template')
        case.refresh_from_db(fields=['revision'])
        with patch('adapters.case_uploads.put'):
            return self.client.post(f'/api/v1/projects/{case.pk}/templates/replacements', {
                'previous': previous.pk, 'proof': proof.pk, 'request_key': uuid4(), 'revision': case.revision,
                'file': SimpleUploadedFile(name, body)})

    def test_admin_and_pmo_lead_open_the_organisations_templates_once_and_a_member_cannot_change_them(self):
        self.start()
        kemi = self.join('pmo-lead', 'lead', 'kemi')
        member = self.join('pmo-lead', 'member', 'bola', inviter=kemi, team=self.team)
        project = intake.create_case(self.ada, self.tenant, 'ACME-P1', 'Kora · tracker', 'project')
        for person in (self.ada, kemi):
            self.client.force_login(person)
            response = self.client.get(f'/api/v1/projects/{self.home.pk}/templates')
            self.assertEqual(response.status_code, 200, (person.username, response.content[:200]))
            self.assertEqual([row['name'] for row in response.json()['items']], [sow.TEMPLATE_NAME])
            homes = self.client.get('/api/v1/setup/scopes').json()['organisation_homes']
            self.assertEqual(homes, [{'organisation': self.tenant, 'case_id': str(self.home.pk)}])
            self.assertEqual(self.client.get(f'/api/v1/setup/{self.home.pk}/organisation').status_code, 200)
        # Opening is not changing for the PMO Lead or a member; the Admin may replace (6 Dec 2026, below).
        previous = Template.objects.get(case=self.home)
        proof = add_evidence(self.setup, self.home.pk, 'policy_decision', 'Proof.', 'synthetic:template')
        for person in (kemi, member):
            self.client.force_login(person)
            with patch('adapters.case_uploads.put'):
                response = self.client.post(f'/api/v1/projects/{self.home.pk}/templates/replacements', {
                    'previous': previous.pk, 'proof': proof.pk, 'request_key': uuid4(), 'revision': self.home.revision,
                    'file': SimpleUploadedFile('r.pdf', PDF)})
            self.assertIn(response.status_code, (403, 404), person.username)
            self.assertIn(self.client.post(f'/api/v1/setup/{self.home.pk}/organisation', {'action': 'load_template'},
                                           content_type='application/json').status_code, (403, 404, 409))
        self.assertEqual(Template.objects.filter(case=self.home).count(), 1)
        self.assertEqual(Template.objects.filter(case=project).count(), 1)

    def test_members_with_document_access_can_download_the_home_template(self):
        from django.test import override_settings
        from apps.identity.services import visible_cases

        self.start()
        lead = self.join('pmo-lead', 'lead', 'kemi')
        stranger = get_user_model().objects.create_user('outside-organisation')
        with override_settings(ROOT_URLCONF='config.urls'):
            previous = Template.objects.get(case=self.home)
            response = self.replace(self.home, previous)
            self.assertEqual(response.status_code, 200, response.content)
            for actor in (self.ada, lead):
                self.assertFalse(visible_cases(actor).filter(pk=self.home.pk).exists())
                self.client.force_login(actor)
                catalogue = self.client.get(f'/api/v1/projects/{self.home.pk}/templates')
                self.assertEqual(catalogue.status_code, 200)
                download = next(row['download_url'] for row in catalogue.json()['items'] if row['download_url'])
                with patch('apps.documents.template_catalog.read', return_value=PDF):
                    result = self.client.get(download)
                    self.assertEqual(result.status_code, 200)
                    self.assertEqual(b''.join(result.streaming_content), PDF)
                with patch('apps.documents.template_catalog.read', side_effect=OSError('private object')):
                    unavailable = self.client.get(download)
                    self.assertEqual(unavailable.status_code, 503)
                    self.assertEqual(unavailable.json()['code'], 'file_unavailable')
                    self.assertNotIn(b'private object', unavailable.content)
            self.client.force_login(stranger)
            self.assertEqual(self.client.get(download).status_code, 404)
            self.client.logout()
            self.assertEqual(self.client.get(download).status_code, 401)

    def test_a_replacement_on_the_home_reaches_every_project_including_one_created_later(self):
        self.start()
        first = intake.create_case(self.ada, self.tenant, 'ACME-P1', 'Kora · tracker', 'project')
        before = Template.objects.get(case=first)   # the SOW layout, copied from the home when the project was created
        self.assertEqual((before.name, before.definition), (sow.TEMPLATE_NAME, sow.DEFINITION))
        previous = Template.objects.get(case=self.home)
        with patch('adapters.case_uploads.read', return_value=PDF):
            response = self.replace(self.home, previous)
        self.assertEqual(response.status_code, 200, response.content)
        with patch('adapters.case_uploads.put'), patch('adapters.case_uploads.read', return_value=PDF):
            later = intake.create_case(self.ada, self.tenant, 'ACME-P2', 'Delta · ordering', 'project')
        self.assertEqual(Template.objects.filter(case=self.home).count(), 2)
        for project in (first, later):
            head = Template.objects.filter(case=project, name=sow.TEMPLATE_NAME).order_by('-version').first()
            self.assertEqual(head.definition, sow.DEFINITION, project.title)
            self.assertEqual(TemplateFile.objects.get(template=head).filename, 'report.pdf', project.title)
            self.assertEqual(TemplateFile.objects.get(template=head).upload.case_id, project.pk)
        self.assertEqual(Template.objects.filter(case=first).count(), 2)   # history kept: the earlier version is still there
        # Running it again changes nothing.
        self.assertEqual(organisation_rules.apply_templates(self.tenant, False), [])
        self.assertEqual(Template.objects.filter(case=first).count(), 2)

    def test_the_admin_replaces_the_organisations_template_and_it_reaches_every_project(self):
        """6 Dec 2026 (design engineer): the Admin may replace the organisation's templates."""
        self.start()
        project = intake.create_case(self.ada, self.tenant, 'ACME-P1', 'Kora · tracker', 'project')
        previous = Template.objects.get(case=self.home)
        self.client.force_login(self.ada)
        proof = add_evidence(self.ada, self.home.pk, 'policy_decision', 'PSL’s updated SOW.', 'synthetic:template')
        self.home.refresh_from_db(fields=['revision'])
        with patch('adapters.case_uploads.put'), patch('adapters.case_uploads.read', return_value=PDF):
            response = self.client.post(f'/api/v1/projects/{self.home.pk}/templates/replacements', {
                'previous': previous.pk, 'proof': proof.pk, 'request_key': uuid4(), 'revision': self.home.revision,
                'file': SimpleUploadedFile('sow.pdf', PDF)})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Template.objects.filter(case=self.home).count(), 2)
        head = Template.objects.filter(case=project, name=sow.TEMPLATE_NAME).order_by('-version').first()
        self.assertEqual(TemplateFile.objects.get(template=head).filename, 'sow.pdf')

    def test_a_project_the_copy_cannot_reach_is_recorded_and_the_next_run_catches_it_up(self):
        from apps.core.models import Audit

        self.start()
        project = intake.create_case(self.ada, self.tenant, 'ACME-P1', 'Kora · tracker', 'project')
        with patch('adapters.case_uploads.read', side_effect=OSError('storage down')):
            self.assertEqual(self.replace(self.home, Template.objects.get(case=self.home)).status_code, 200)
        self.assertEqual(Template.objects.filter(case=project).count(), 1)   # still the earlier version; nothing half-copied
        self.assertEqual(Audit.objects.filter(case=self.home, action='organisation.templates_not_applied').count(), 1)
        with patch('adapters.case_uploads.put'), patch('adapters.case_uploads.read', return_value=PDF):
            self.assertIn('copied 1 template(s)', run('load_psl_sow_template', '--tenant', self.tenant, '--apply'))
        self.assertEqual(Template.objects.filter(case=project).count(), 2)

    def test_load_psl_sow_template_command_lists_then_copies_to_existing_projects(self):
        self.start()
        with patch('apps.policy.organisation_rules.copy_templates_safely', return_value=[]):
            project = intake.create_case(self.ada, self.tenant, 'ACME-P1', 'Kora · tracker', 'project')
        self.assertEqual(Template.objects.filter(case=project).count(), 0)
        self.assertIn('would copy', run('load_psl_sow_template', '--tenant', self.tenant))
        self.assertEqual(Template.objects.filter(case=project).count(), 0)
        self.assertIn('copied 1 template(s)', run('load_psl_sow_template', '--tenant', self.tenant, '--apply'))
        self.assertEqual(Template.objects.get(case=project).definition, sow.DEFINITION)
        self.assertNotIn('copied', run('load_psl_sow_template', '--tenant', self.tenant, '--apply'))
        self.assertEqual(Template.objects.filter(case=project).count(), 1)

    def test_psl_organisation_records_its_permanent_address_at_start(self):
        self.start('psl')
        self.assertEqual(sow.office_address(self.home), ADDRESS)
        self.assertEqual(OrganisationDetails.objects.filter(tenant='psl').count(), 1)
        project = intake.create_case(self.ada, 'psl', 'PSL-P1', 'Kora · tracker', 'project')
        self.assertEqual(sow.office_address(project), ADDRESS)   # the SOW reads it for every project of the organisation
        self.assertIn('already', run('record_organisation_address', '--tenant', 'psl', '--apply'))
        self.assertEqual(OrganisationDetails.objects.filter(tenant='psl').count(), 1)

    def test_address_command_lists_then_records_once(self):
        with patch.dict(sow.OFFICE_ADDRESSES, {}, clear=True):
            self.start('psl')   # an organisation started before the address was recorded
        self.assertIsNone(sow.office_address(self.home))
        with self.assertRaises(CommandError):
            run('record_organisation_address', '--tenant', 'acme')
        self.assertIn(f'would record the office address "{ADDRESS}"', run('record_organisation_address', '--tenant', 'psl'))
        self.assertIsNone(sow.office_address(self.home))   # listing changes nothing
        self.assertIn('recorded the office address', run('record_organisation_address', '--tenant', 'psl', '--apply'))
        self.assertEqual(sow.office_address(self.home), ADDRESS)
        self.assertIn('nothing was changed', run('record_organisation_address', '--tenant', 'psl', '--apply'))
        self.assertEqual(OrganisationDetails.objects.filter(tenant='psl').count(), 1)

    def test_the_organisation_read_has_no_address_to_type(self):
        self.start('psl')
        self.client.force_login(self.ada)
        read = self.client.get(f'/api/v1/setup/{self.home.pk}/organisation').json()
        self.assertEqual(read['office_address'], ADDRESS)
        self.assertNotIn('can_change', read)
        response = self.client.post(f'/api/v1/setup/{self.home.pk}/organisation',
                                    {'action': 'office_address', 'office_address': 'Elsewhere'}, content_type='application/json')
        self.assertEqual(response.status_code, 422)
        self.assertEqual(sow.office_address(self.home), ADDRESS)
