"""PSL Issue & Incident Tracker template: blank .xlsx download, direct entry + screenshot, .xlsx import, live M365 sync, and Jira linking."""
from io import BytesIO
import json
from unittest.mock import patch
import zipfile

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from adapters import pmo_issue_workbook as template
from adapters import pmo_trackers
from apps.core.management.commands.sync_pmo_trackers import bindings
from apps.core.models import Evidence
from apps.identity.models import Grant
from apps.pmo.activity_feeds import ProjectActivityFeed
from apps.pmo.issue_models import Issue
from tests.helpers import rev, setup_case
from tests.test_pmo_meeting_trackers import issue as jira_issue_payload


TINY_PNG = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
    b'\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01'
    b'\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
)


def build_sample_tracker_xlsx(*, include_issue_id=False, include_project=False, row2_status='In progress', row2_title='App timeout on transfer'):
    """Build a synthetic multi-tab .xlsx workbook matching PSL's real structure, including Excel 365 Place-in-Cell PNG."""
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    pkg = 'http://schemas.openxmlformats.org/package/2006/relationships'
    rich = 'http://schemas.microsoft.com/office/spreadsheetml/2017/richdata'
    rich_rel = 'http://schemas.microsoft.com/office/spreadsheetml/2022/richvaluerel'

    headers = []
    if include_project:
        headers.append('PROJECT')
    if include_issue_id:
        headers.append('ISSUE ID')
    headers.extend([
        'SCREENSHOT', 'ISSUE/ INCIDENT', 'DETAILED DESCRIPTION', 'TYPE',
        'STATUS', 'Engineer ASSIGNED', 'DATE OPENED', 'DATE CLOSED', 'JIRA TICKET',
    ])

    def col_letter(idx):
        return chr(ord('A') + idx)

    def make_row(rnum, values, *, image_col=None, vm=None):
        cells = []
        for idx, val in enumerate(values):
            ref = f'{col_letter(idx)}{rnum}'
            if image_col is not None and idx == image_col and vm is not None:
                cells.append(f'<c r="{ref}" t="e" vm="{vm}"><v>#VALUE!</v></c>')
            elif val is None or val == '':
                continue
            elif isinstance(val, int):
                cells.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                safe = str(val).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{safe}</t></is></c>')
        return f'<row r="{rnum}">{"".join(cells)}</row>'

    sc_idx = headers.index('SCREENSHOT')
    prefix_a = (['ClientA'] if include_project else []) + (['ISS-101'] if include_issue_id else [])
    prefix_a2 = (['ClientA'] if include_project else []) + (['ISS-102'] if include_issue_id else [])
    prefix_b = (['ClientB'] if include_project else []) + (['ISS-999'] if include_issue_id else [])
    prefix_j1 = (['ClientA'] if include_project else []) + (['ISS-201'] if include_issue_id else [])

    sheet1_rows = [
        make_row(1, headers),
        make_row(2, [*prefix_a, None, row2_title, 'Detailed transfer timeout on mobile.', 'Enhancment', row2_status, 'Engineer A/Engineer B', 46093, '', 'ENG-12'], image_col=sc_idx, vm=1),
        make_row(3, [*prefix_a2, 'No screenshot avalilable', 'Receipt formatting glitch', 'PDF line wraps unevenly.', 'Feedback', 'Closed ', 'Engineer C', '19th Feb', '23rd Feb', '']),
    ]
    if include_project:
        sheet1_rows.append(make_row(4, [*prefix_b, 'No screenshot', 'Other client item', 'Should not import.', 'Bug', 'Open', 'Engineer Z', '2026-03-01', '', 'ENG-99']))

    sheet2_rows = [
        make_row(1, headers),
        make_row(2, [*prefix_j1, 'No screenshot', 'Joint approval validation', 'Second signatory prompt fails.', 'Bug', 'Closed ', 'Engineer D', '18/02/2026', '25/02/2026', 'https://psl-example.atlassian.net/browse/ENG-13']),
    ]

    stream = BytesIO()
    with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('xl/workbook.xml', f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets><sheet name="General" sheetId="1" r:id="rId1"/><sheet name="Joint Account" sheetId="2" r:id="rId2"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="{rel}/worksheet" Target="worksheets/sheet2.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml', f'<worksheet xmlns="{ns}"><sheetData>{"".join(sheet1_rows)}</sheetData></worksheet>')
        z.writestr('xl/worksheets/sheet2.xml', f'<worksheet xmlns="{ns}"><sheetData>{"".join(sheet2_rows)}</sheetData></worksheet>')
        z.writestr('xl/metadata.xml', f'<metadata xmlns="{ns}" xmlns:xlrd="{rich}"><futureMetadata name="XLRICHVALUE" count="1"><bk><extLst><ext uri="x"><xlrd:rvb i="0"/></ext></extLst></bk></futureMetadata><valueMetadata count="1"><bk><rc t="1" v="0"/></bk></valueMetadata></metadata>')
        z.writestr('xl/richData/rdrichvaluestructure.xml', f'<rvStructures xmlns="{rich}" count="1"><s t="_localImage"><k n="_rvRel:LocalImageIdentifier" t="i"/></s></rvStructures>')
        z.writestr('xl/richData/rdrichvalue.xml', f'<rvData xmlns="{rich}" count="1"><rv s="0"><v>0</v></rv></rvData>')
        z.writestr('xl/richData/richValueRel.xml', f'<richValueRels xmlns="{rich_rel}" xmlns:r="{rel}"><rel r:id="rId1"/></richValueRels>')
        z.writestr('xl/richData/_rels/richValueRel.xml.rels', f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/image1.png"/></Relationships>')
        z.writestr('xl/media/image1.png', TINY_PNG)
    return stream.getvalue()


class IssueWorkbookUnitTests(SimpleTestCase):
    def test_invalid_coordinates_metadata_and_wrong_relationship_fail_closed(self):
        with zipfile.ZipFile(BytesIO(build_sample_tracker_xlsx())) as original:
            parts = {n:original.read(n) for n in original.namelist()}
        for before, after in [(b'r="A1"',b'r="ZZZ1"'),(b'r="A1"',b'r="A200"'),
                              (b'vm="1"',b'vm="bad"'),(b'/worksheet"',b'/externalLink"')]:
            data = BytesIO()
            with zipfile.ZipFile(data,'w') as archive:
                for name, raw in parts.items():
                    archive.writestr(name,raw.replace(before,after))
            with self.assertRaises(ValidationError):
                template.parse_xlsx(data.getvalue())

    def test_xml_rejects_dtd_and_entities_and_counts_all_expanded_parts(self):
        original = template.build_blank_template()
        with zipfile.ZipFile(BytesIO(original)) as archive:
            parts = {name: archive.read(name) for name in archive.namelist()}
        for dtd in (b'<!DOCTYPE workbook>', b'<!DOCTYPE workbook [<!ENTITY x "hidden">]>'):
            stream = BytesIO()
            with zipfile.ZipFile(stream, 'w') as archive:
                for name, payload in parts.items():
                    if name == 'xl/workbook.xml':
                        payload = payload.replace(b'<workbook ', dtd + b'<workbook ', 1)
                    archive.writestr(name, payload)
            with self.assertRaisesMessage(ValidationError, 'workbook XML'):
                template.parse_xlsx(stream.getvalue())
        with patch.object(template, 'MAX_EXPANDED_BYTES', sum(map(len, parts.values())) - 1):
            with self.assertRaisesMessage(ValidationError, 'safe size limit'):
                template.parse_xlsx(original)

    def test_blank_template_is_clean_with_fixed_dropdowns_and_zero_rows(self):
        raw = template.build_blank_template()
        parsed = template.parse_xlsx(raw)
        self.assertEqual(parsed['rows'], [])
        self.assertEqual([s['sheet'] for s in parsed['sheets']], ['General', 'Module 2'])
        with zipfile.ZipFile(BytesIO(raw)) as z:
            sheet_xml = z.read('xl/worksheets/sheet1.xml').decode('utf-8')
            self.assertIn('Bug,Enhancement,Feedback', sheet_xml)
            self.assertIn('Open,In Progress,Resolved,Closed', sheet_xml)
            self.assertIn('ISSUE ID', sheet_xml)
            self.assertIn('JIRA TICKET', sheet_xml)

    def test_parser_normalises_typos_dates_engineers_and_extracts_cell_images(self):
        parsed = template.parse_xlsx(build_sample_tracker_xlsx())
        self.assertEqual(len(parsed['rows']), 3)
        first, second, third = parsed['rows']
        self.assertEqual(first['module'], 'General')
        self.assertEqual(first['issue_type'], 'Enhancement')
        self.assertEqual(first['status'], 'In Progress')
        self.assertEqual(first['engineer_assigned'], 'Engineer A / Engineer B')
        self.assertEqual(first['date_opened'], '2026-03-12')
        self.assertEqual(first['jira'], {'site': None, 'key': 'ENG-12'})
        self.assertEqual(first['screenshot_bytes'], TINY_PNG)
        self.assertEqual(first['screenshot_ext'], '.png')

        # Partial free-text date stays raw text with date_opened=None (never fabricates year)
        self.assertEqual(second['status'], 'Closed')
        self.assertIsNone(second['date_opened'])
        self.assertEqual(second['date_opened_text'], '19th Feb')
        self.assertFalse(second['has_screenshot'])

        # DD/MM/YYYY dates parse cleanly to ISO
        self.assertEqual(third['module'], 'Joint Account')
        self.assertEqual(third['date_opened'], '2026-02-18')
        self.assertEqual(third['date_closed'], '2026-02-25')
        self.assertEqual(third['jira'], {'site': 'psl-example', 'key': 'ENG-13'})

    def test_live_workbook_adapter_supports_project_workbook_and_extended_table(self):
        # Mode 2: dedicated multi-tab workbook (no Project column, no Excel Table)
        config = {'mode': 'project_workbook', 'drive': 'drv', 'item': 'itm', 'auth_env': 'PSL_PMO_FEED_AUTH_EXAMPLE'}
        sheets_list = {'value': [{'name': 'General'}, {'name': 'Joint Account'}]}
        grid_general = {'values': [
            ['SCREENSHOT', 'ISSUE/ INCIDENT', 'DETAILED DESCRIPTION', 'TYPE', 'STATUS', 'Engineer ASSIGNED', 'DATE OPENED', 'DATE CLOSED', 'JIRA TICKET'],
            ['No screenshot', 'Timeout', 'Transfer times out', 'Enhancment', 'In progress', 'Eng A/Eng B', 46093, '', 'ENG-12'],
        ]}
        grid_joint = {'values': [
            ['SCREENSHOT', 'ISSUE/ INCIDENT', 'DETAILED DESCRIPTION', 'TYPE', 'STATUS', 'Engineer ASSIGNED', 'DATE OPENED', 'DATE CLOSED'],
            ['No screenshot', 'Signatory bug', 'Fails on 2nd approver', 'Bug', 'Closed ', 'Eng C', '18/02/2026', '25/02/2026'],
        ]}

        def fake_get(url, auth):
            if url.endswith('/workbook/worksheets'):
                return sheets_list
            if 'General' in url:
                return grid_general
            return grid_joint

        rows = pmo_trackers.workbook(config, fake_get)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['reference'], 'General#2')
        self.assertEqual(rows[0]['issue_type'], 'Enhancement')
        self.assertEqual(rows[0]['status'], 'In Progress')
        self.assertEqual(rows[0]['engineer_assigned'], 'Eng A / Eng B')
        self.assertEqual(rows[0]['date_opened'], '2026-03-12')
        self.assertEqual(rows[0]['jira'], {'site': None, 'key': 'ENG-12'})
        self.assertEqual(rows[1]['reference'], 'Joint Account#2')
        self.assertEqual(rows[1]['status'], 'Closed')

        # Mode 1: shared multi-project Excel table with extended PSL columns
        shared_cfg = {
            'drive': 'drv', 'item': 'shared', 'table': 'Issues', 'project_reference': 'ProjA',
            'auth_env': 'PSL_PMO_FEED_AUTH_EXAMPLE',
            'columns': {
                'project': 'Project', 'reference': 'ISSUE ID', 'title': 'ISSUE/ INCIDENT',
                'description': 'DETAILED DESCRIPTION', 'issue_type': 'TYPE', 'status': 'STATUS',
                'engineer_assigned': 'Engineer ASSIGNED', 'date_opened': 'DATE OPENED',
                'date_closed': 'DATE CLOSED', 'jira_issue': 'JIRA TICKET',
            },
        }
        table_values = [
            ['Project', 'ISSUE ID', 'ISSUE/ INCIDENT', 'DETAILED DESCRIPTION', 'TYPE', 'STATUS', 'Engineer ASSIGNED', 'DATE OPENED', 'DATE CLOSED', 'JIRA TICKET'],
            ['ProjA', 'ISS-1', 'Broken login', 'Cannot sign in', 'Enhancment', 'Closed ', 'Eng A', '18/02/2026', '20/02/2026', 'ENG-12'],
            ['ProjB', 'ISS-2', 'Other client', 'Hidden', 'Bug', 'Open', 'Eng B', '18/02/2026', '', 'ENG-99'],
        ]
        shared_rows = pmo_trackers.workbook(shared_cfg, lambda u, a: {'values': table_values})
        self.assertEqual(len(shared_rows), 1)
        self.assertEqual(shared_rows[0]['reference'], 'ISS-1')
        self.assertEqual(shared_rows[0]['issue_type'], 'Enhancement')
        self.assertEqual(shared_rows[0]['status'], 'Closed')
        self.assertEqual(shared_rows[0]['date_opened'], '2026-02-18')


class IssueWorkbookApiTests(TestCase):
    def setUp(self):
        self.actor, self.case = setup_case()
        self.client.force_login(self.actor)
        self.stored = {}
        self.enterContext(patch('adapters.case_uploads.put', side_effect=self.stored.__setitem__))
        self.enterContext(patch('adapters.case_uploads.read', side_effect=lambda u: self.stored[u.key]))
        self.evidence = Evidence.objects.create(
            case=self.case, kind='uat_report', version=1, body='UAT log', source='test', sha256='0' * 64, created_by=self.actor,
        )

    def test_download_blank_template_and_direct_record_with_screenshot_and_jira_link(self):
        dl = self.client.get(f'/api/v1/projects/{self.case.pk}/issues/template')
        self.assertEqual(dl.status_code, 200)
        self.assertIn('spreadsheetml.sheet', dl['Content-Type'])
        self.assertEqual(template.parse_xlsx(b''.join(dl.streaming_content))['rows'], [])

        # Reject non-image upload
        bad = self.client.post(
            f'/api/v1/projects/{self.case.pk}/issues/screenshots',
            {'case_revision': rev(self.case), 'file': SimpleUploadedFile('fake.png', b'not-an-image')},
        )
        self.assertEqual(bad.status_code, 422)

        # Upload real PNG screenshot
        shot = self.client.post(
            f'/api/v1/projects/{self.case.pk}/issues/screenshots',
            {'case_revision': rev(self.case), 'file': SimpleUploadedFile('bug.png', TINY_PNG, content_type='image/png')},
        )
        self.assertEqual(shot.status_code, 201, shot.content)
        shot_id = shot.json()['id']

        # Record native issue with all PSL template fields
        created = self.client.post(
            f'/api/v1/projects/{self.case.pk}/issues',
            {
                'case_revision': rev(self.case),
                'title': 'Transfer screen freezes',
                'kind': 'Enhancment',
                'module': 'General',
                'description': 'Clicking submit twice freezes the transfer form.',
                'assigned_engineer': 'Eng A/Eng B',
                'date_opened': '2026-03-12',
                'jira_ticket': 'ENG-12',
                'screenshot_id': shot_id,
                'owner_id': self.actor.pk,
                'next_action': 'Investigate button debounce',
                'evidence_id': self.evidence.pk,
                'note': 'Captured directly in Factory',
                'severity': None,
                'external_links': [],
            },
            content_type='application/json',
        )
        self.assertEqual(created.status_code, 201, created.content)
        issue_id = created.json()['issue_id']

        # Before Jira is connected: jira key shown with url=None
        detail = self.client.get(f'/api/v1/projects/{self.case.pk}/issues/{issue_id}').json()['issue']
        self.assertEqual(detail['kind'], 'Enhancement')
        self.assertEqual(detail['module'], 'General')
        self.assertEqual(detail['assigned_engineer'], 'Eng A / Eng B')
        self.assertEqual(detail['date_opened'], '2026-03-12')
        self.assertEqual(detail['jira'], {'key': 'ENG-12', 'url': None})
        self.assertEqual(detail['screenshot_url'], f'/api/v1/projects/{self.case.pk}/issues/{issue_id}/screenshot')

        # Download attached screenshot
        img_resp = self.client.get(detail['screenshot_url'])
        self.assertEqual(img_resp.status_code, 200)
        self.assertEqual(img_resp['Content-Type'], 'application/octet-stream')
        self.assertEqual(b''.join(img_resp.streaming_content), TINY_PNG)

        # Cross-project user cannot access screenshot
        outsider, _ = setup_case(username='outsider-user')
        self.client.force_login(outsider)
        self.assertIn(self.client.get(detail['screenshot_url']).status_code, (403, 404))
        self.client.force_login(self.actor)

        # Once Jira is connected and ENG-12 is synced & public, native issue automatically gets verified clickable Jira URL!
        auth = 'PSL_PMO_FEED_AUTH_EXAMPLE'
        site = 'psl-example'
        self.enterContext(patch.dict('os.environ', {
            'PSL_JIRA_CONNECTIONS': json.dumps({self.case.tenant: {'site': site, 'auth_env': auth, 'synthetic': self.case.synthetic}}),
        }))
        ProjectActivityFeed.objects.create(
            case=self.case, kind='jira', source_key='eng-proj',
            project={'site': site, 'project_id': '101', 'key': 'ENG', 'name': 'Engineering'},
        )
        with patch('adapters.pmo_trackers.read_json', return_value={'issues': [jira_issue_payload('ENG-12')], 'isLast': True}):
            call_command('sync_pmo_trackers', '--force')

        linked = self.client.get(f'/api/v1/projects/{self.case.pk}/issues/{issue_id}').json()['issue']
        self.assertEqual(linked['jira'], {'key': 'ENG-12', 'url': 'https://psl-example.atlassian.net/browse/ENG-12'})

        # Reader without delivery.progress.read sees key only, url=None
        reader = get_user_model().objects.create_user('issue-only-reader')
        Grant.objects.bulk_create([Grant(user=reader, case=self.case, action=a) for a in ('case.read', 'issue.read')])
        self.client.force_login(reader)
        restricted = self.client.get(f'/api/v1/projects/{self.case.pk}/issues/{issue_id}').json()['issue']
        self.assertEqual(restricted['jira'], {'key': 'ENG-12', 'url': None})

    def test_manual_xlsx_import_extracts_screenshots_is_idempotent_and_isolates_projects(self):
        xlsx = build_sample_tracker_xlsx()
        resp = self.client.post(
            f'/api/v1/projects/{self.case.pk}/issues/import',
            {
                'case_revision': rev(self.case),
                'owner_id': self.actor.pk,
                'file': SimpleUploadedFile('tracker.xlsx', xlsx),
            },
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        body = resp.json()
        self.assertEqual((body['created'], body['updated'], body['skipped'], body['screenshots_imported']), (3, 0, 0, 1))
        self.assertEqual(Issue.objects.filter(case=self.case).count(), 3)

        # Re-importing exact same workbook is idempotent (all skipped)
        again = self.client.post(
            f'/api/v1/projects/{self.case.pk}/issues/import',
            {
                'case_revision': rev(self.case),
                'owner_id': self.actor.pk,
                'file': SimpleUploadedFile('tracker.xlsx', xlsx),
            },
        )
        self.assertEqual(again.status_code, 201, again.content)
        self.assertEqual((again.json()['created'], again.json()['updated'], again.json()['skipped']), (0, 0, 3))

        # Updating an open row appends a new IssueState while closed rows stay immutable
        updated_xlsx = build_sample_tracker_xlsx(row2_title='App timeout on transfer (updated)')
        upd = self.client.post(
            f'/api/v1/projects/{self.case.pk}/issues/import',
            {
                'case_revision': rev(self.case),
                'owner_id': self.actor.pk,
                'file': SimpleUploadedFile('tracker-v2.xlsx', updated_xlsx),
            },
        )
        self.assertEqual(upd.status_code, 201, upd.content)
        self.assertEqual((upd.json()['created'], upd.json()['updated'], upd.json()['skipped']), (0, 1, 2))

        # A second project in the same tenant can import a workbook without ISSUE ID without colliding
        actor2, case2 = setup_case(username='pm-two')
        self.client.force_login(actor2)
        resp2 = self.client.post(
            f'/api/v1/projects/{case2.pk}/issues/import',
            {
                'case_revision': rev(case2),
                'owner_id': actor2.pk,
                'file': SimpleUploadedFile('tracker-p2.xlsx', xlsx),
            },
        )
        self.assertEqual(resp2.status_code, 201, resp2.content)
        self.assertEqual(resp2.json()['created'], 3)

        # Shared multi-project workbook filters cleanly by project_reference
        self.client.force_login(self.actor)
        shared_xlsx = build_sample_tracker_xlsx(include_issue_id=True, include_project=True)
        filtered = self.client.post(
            f'/api/v1/projects/{self.case.pk}/issues/import',
            {
                'case_revision': rev(self.case),
                'owner_id': self.actor.pk,
                'project_reference': 'ClientA',
                'file': SimpleUploadedFile('shared.xlsx', shared_xlsx),
            },
        )
        self.assertEqual(filtered.status_code, 201, filtered.content)
        self.assertEqual(filtered.json()['created'], 3)
        self.assertFalse(Issue.objects.filter(case=self.case, reference='ISS-999').exists())

    def test_sync_bindings_enforce_single_project_ownership_for_project_workbook(self):
        _, case2 = setup_case(username='pm-dup')
        dup_cfg = [
            {'kind': 'workbook', 'mode': 'project_workbook', 'case': str(self.case.pk), 'auth_env': 'PSL_PMO_FEED_AUTH_A', 'drive': 'd1', 'item': 'i1'},
            {'kind': 'workbook', 'mode': 'project_workbook', 'case': str(case2.pk), 'auth_env': 'PSL_PMO_FEED_AUTH_A', 'drive': 'd1', 'item': 'i1'},
        ]
        with self.assertRaises(ValueError):
            bindings(json.dumps(dup_cfg))
