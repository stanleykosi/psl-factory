from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
import json
from uuid import uuid4
from zipfile import ZipFile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from apps.core.services import add_evidence
from apps.finance import hrfinance, payroll
from apps.finance.models import PayrollInput
from apps.policy.payroll_validators import ACCESS
from tests.helpers import rev
from tests.payroll_helpers import approve, combined, fixture, policy

COLUMNS = {'row_ref': 'Ref', 'employee_id': 'Staff ID', 'component': 'Pay code', 'amount': 'Total'}
CSV = b'Ref,Staff ID,Pay code,Total\nB1,E002,BASIC,150\n'


def worksheet(formula=False):
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    package = 'http://schemas.openxmlformats.org/package/2006/relationships'
    cells = ''.join(f'<c r="{col}1" t="inlineStr"><is><t>{header}</t></is></c>'
                    for col, header in zip('ABCD', COLUMNS.values()))
    cells2 = ''.join(f'<c r="{col}2" t="inlineStr"><is><t>{value}</t></is></c>'
                    for col, value in zip('ABC', ['B1', 'E002', 'BASIC']))
    value = '<f>100+50</f><v>150</v>' if formula else '<v>150</v>'
    buf = BytesIO()
    with ZipFile(buf, 'w') as archive:
        archive.writestr('xl/workbook.xml', f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>'
                         '<sheet name="Payroll" sheetId="1" r:id="rId1"/></sheets></workbook>')
        archive.writestr('xl/_rels/workbook.xml.rels', f'<Relationships xmlns="{package}">'
                         f'<Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet2.xml"/></Relationships>')
        archive.writestr('xl/worksheets/sheet2.xml', f'<worksheet xmlns="{ns}"><sheetData>'
                         f'<row r="1">{cells}</row><row r="2">{cells2}<c r="D2">{value}</c></row></sheetData></worksheet>')
    return buf.getvalue()


class PayrollSourceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.f = fixture()

    def test_plain_export_fields_use_native_csv_and_excel_capture_without_approval(self):
        f=self.f;case=f['case'];rules=deepcopy(f['config']['access'])
        rules['providers'][1]['spreadsheet_layouts']=[{'format':'csv','delimiter':',','columns':COLUMNS},
                                                    {'format':'xlsx','sheet':'Payroll','columns':COLUMNS}]
        policy(f,ACCESS,rules);self.client.force_login(f['owner'])
        url=f"/api/v1/projects/{f['case'].pk}/payroll/requests/{f['request'].pk}/inputs"
        options=self.client.get(url).json()['provider_options']
        formats=next(row['formats'] for row in options if row['provider']=='PAY-B')
        self.assertTrue({'csv','xlsx'} <= set(formats))
        for format_,content in [('csv',CSV),('xlsx',worksheet())]:
            data={'revision':rev(case),'provider':'PAY-B',
                  'operation_key':'plain-'+format_,'source_version':'plain-'+format_,
                  'extracted_at':(timezone.now()-timedelta(seconds=1)).isoformat(),
                  'completeness':'complete','control_total':'150',
                  'file':SimpleUploadedFile('source.'+format_,content)}
            self.assertEqual(self.client.post(url,data).status_code,201)
            row=PayrollInput.objects.get(request=f['request'],operation_key='plain-'+format_)
            self.assertEqual(row.source_sha256,sha256(content).hexdigest())
            self.assertEqual(row.payload['rows'][0]['amount'],'150')
            self.assertFalse(row.reviews.exists())
        unknown=b'Ref,Staff ID,Pay code,Total\nB1,E002,BASIC,\n'
        data.update(revision=rev(case),operation_key='plain-unknown',source_version='plain-unknown',control_total='',
                    file=SimpleUploadedFile('unknown.csv',unknown))
        self.assertEqual(self.client.post(url,data).status_code,201)
        row=PayrollInput.objects.get(request=f['request'],operation_key='plain-unknown')
        self.assertIsNone(row.payload['control_total']);self.assertIsNone(row.payload['rows'][0]['amount'])
        self.assertEqual(row.metadata['status'],'held');self.assertFalse(row.reviews.exists())

    def test_plain_export_fields_refuse_conflicting_missing_or_nonspreadsheet_details(self):
        f=self.f;self.client.force_login(f['owner']);url=f"/api/v1/projects/{f['case'].pk}/payroll/requests/{f['request'].pk}/inputs"
        base={'provider':'PAY-B','operation_key':'ambiguous-file',
              'source_version':'plain-v2','extracted_at':(timezone.now()-timedelta(seconds=1)).isoformat(),
              'completeness':'complete','control_total':'150'}
        for changes in [{'extraction':json.dumps({key:base[key] for key in ['source_version','extracted_at','completeness','control_total']})},
                        {'source_version':''},{'extracted_at':'not-a-time'},{'control_total':'9'*101}]:
            data={**base,**changes,'revision':rev(f['case']),'file':SimpleUploadedFile('source.csv',CSV)}
            self.assertEqual(self.client.post(url,data).status_code,422)
        data={**base,'revision':rev(f['case']),'file':SimpleUploadedFile('source.json',b'{}')}
        self.assertEqual(self.client.post(url,data).status_code,422)
        self.assertEqual(PayrollInput.objects.filter(request=f['request']).count(),2)

    def test_spreadsheet_upload_requires_configured_layout_and_preserves_bytes(self):
        f = self.f
        case = f['case']
        self.client.force_login(f['owner'])
        url = f"/api/v1/projects/{f['case'].pk}/payroll/requests/{f['request'].pk}/inputs"
        details = {'source_version': 'v2', 'extracted_at': (timezone.now()-timedelta(seconds=1)).isoformat(),
                   'completeness': 'complete', 'control_total': '150'}

        def post(format_, content, key, **changes):
            return self.client.post(url, {'revision': rev(case), 'provider': 'PAY-B', 'operation_key': key,
                                          **details, **changes, 'file': SimpleUploadedFile(f'payroll.{format_}', content)})

        self.assertEqual(post('csv', CSV, 'no-layout').status_code, 422)
        rules = deepcopy(f['config']['access'])
        rules['providers'][1]['spreadsheet_layouts'] = [
            {'format': 'csv', 'delimiter': ',', 'columns': COLUMNS},
            {'format': 'xlsx', 'sheet': 'Payroll', 'columns': COLUMNS},
        ]
        policy(f, ACCESS, rules)
        for format_, content in [('csv', CSV), ('xlsx', worksheet())]:
            name = f'exact-{format_}'
            first = post(format_, content, name)
            self.assertEqual(first.status_code, 201, first.content)
            self.assertEqual(post(format_, content, name).json()['input']['id'], first.json()['input']['id'])
            row = PayrollInput.objects.get(request=f['request'], operation_key=name)
            self.assertEqual(row.source_sha256, sha256(content).hexdigest())
            self.assertEqual(row.payload['rows'][0]['employee_id'], 'E002')
            self.assertEqual(row.metadata['status'], 'complete')
            self.assertEqual(post(format_, content, name, control_total='151').status_code, 422)
        extra = b'Ref,Staff ID,Pay code,Total,private\nB1,E002,BASIC,150,PRIVATE-SENTINEL\n'
        for format_, content, key, code in [
            ('xlsx', worksheet(formula=True), 'formula', 'spreadsheet_format'),
            ('csv', extra, 'extra', 'spreadsheet_columns'),
        ]:
            held = post(format_, content, key)
            self.assertNotContains(held, 'PRIVATE-SENTINEL', status_code=201)
            self.assertNotContains(held, '100+50', status_code=201)
            refused = held.json()['input']
            self.assertFalse(refused['accepted'])
            self.assertEqual((refused['status'], refused['codes']), ('held', [code]))
            row = PayrollInput.objects.get(pk=refused['id'], operation_key=key)
            self.assertEqual(row.payload, {})
            self.assertEqual(row.source_sha256, sha256(content).hexdigest())

    def test_exact_hr_decision_is_private_and_approval_requires_successor_receipt(self):
        f = self.f
        case = f['case']
        run = combined(f)
        approve(f, run)
        matching = payroll.match(f['preparer'], case.pk, run.pk, f['hr'].pk, 'match-for-hr-desk', rev(case))
        links = [payroll.hr_correction(f['preparer'], case.pk, matching.pk, key, f['e']['hr_correction_request'].pk, rev(case))
                 for key in ['to-return', 'to-approve']]
        evidence = add_evidence(f['owner'], case.pk, 'hr_correction_response', 'Synthetic decision evidence', 'synthetic:payroll')
        url = f'/api/v1/projects/{case.pk}/hr-disclosures'
        self.client.force_login(f['preparer'])
        values = {'action': 'decide_correction', 'verdict': 'return', 'revision': rev(case), 'evidence_id': evidence.pk,
                  'request_id': links[0].record_id, 'successor_id': None, 'operation_key': str(uuid4())}
        self.assertEqual(self.client.post(url, values, content_type='application/json').status_code, 403)
        self.client.force_login(f['owner'])
        self.assertNotContains(self.client.get(url), 'E002')
        result = self.client.post(url, values, content_type='application/json')
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(hrfinance.correction_disposition(links[0].record).get().kind, 'correction_return')

        replacement = deepcopy(f['hr_config']['export'])
        replacement['extracted_at'] = timezone.now().isoformat()
        successor = hrfinance.capture(f['owner'], case.pk, f['hr_contract'].pk, 'corrected-hr', json.dumps(replacement), rev(case))
        values.update(verdict='approve', successor_id=successor.pk, request_id=links[1].record_id,
                      revision=rev(case), operation_key=str(uuid4()))
        result = self.client.post(url, values, content_type='application/json')
        self.assertEqual(result.status_code, 200, result.content)
        self.assertTrue(hrfinance.correction_disposition(links[1].record).get().payload['new_finance_receipt_required'])
        held = payroll.match(f['preparer'], case.pk, run.pk, successor.pk, 'held-without-receipt', rev(case))
        self.assertIn('hr_receipt_missing', held.metadata['codes'])
        for user in [f['preparer'], f['reviewer']]:
            hrfinance.receive(user, case.pk, successor.pk, f'finance-receipt-{user.pk}', f['e']['hr_disclosure_decision'].pk, rev(case))
        rerun = payroll.match(f['preparer'], case.pk, run.pk, successor.pk, 'approved-with-receipt', rev(case))
        self.assertEqual(rerun.metadata['status'], 'complete')
