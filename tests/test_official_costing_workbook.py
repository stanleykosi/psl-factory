"""Official workbook uploads through the hosted Setup and native costing paths."""

from io import BytesIO
from unittest.mock import patch
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

from django.core.files.uploadedfile import SimpleUploadedFile

from apps.agents.models import CaseUpload
from apps.core.models import Audit, Evidence
from apps.pmo import costing
from apps.pmo.costing_models import CostingReview, CostingRule
from apps.policy.services import resolve
from tests.helpers import rev
from tests.test_costing_setup import BASE, DAILY, CostingSetupTests, CostingSetupThroughTeamRolesTests, price, with_rate
from apps.identity import intake


def workbook(developer=2000000, selected='June 2026', *, developer_name='Developer'):
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'

    def sheet(values):
        root = Element('worksheet', xmlns=ns)
        data = SubElement(root, 'sheetData')
        for number, row in values.items():
            line = SubElement(data, 'row', r=str(number))
            for col, value in row.items():
                cell = SubElement(line, 'c', r=f'{col}{number}', t='inlineStr' if isinstance(value, str) else 'n')
                if isinstance(value, str):
                    SubElement(SubElement(cell, 'is'), 't').text = value
                else:
                    SubElement(cell, 'v').text = str(value)
        return tostring(root, encoding='utf-8')

    root = Element('workbook', xmlns=ns)
    sheets = SubElement(root, 'sheets')
    relations = Element('Relationships')
    for i, name in enumerate(('Rate Card', 'Project Cost Calculator'), 1):
        SubElement(sheets, 'sheet', {'name': name, f'{{{rel}}}id': f'rId{i}'})
        SubElement(relations, 'Relationship', Id=f'rId{i}', Target=f'worksheets/sheet{i}.xml')
    stream = BytesIO()
    with ZipFile(stream, 'w') as archive:
        archive.writestr('xl/workbook.xml', tostring(root))
        archive.writestr('xl/_rels/workbook.xml.rels', tostring(relations))
        archive.writestr('xl/worksheets/sheet1.xml', sheet({
            6: {'B': .2}, 7: {'B': .15}, 8: {'B': .1}, 9: {'B': 20},
            12: {'A': 'Role', 'B': 'Jan 2026 Monthly Rate (₦)', 'C': 'Jun 2026 Monthly Rate (₦)'},
            13: {'A': developer_name, 'B': 1200000, 'C': developer},
            14: {'A': 'QA Tester', 'B': 850000, 'C': 1000000},
        }))
        archive.writestr('xl/worksheets/sheet2.xml', sheet({8: {'A': 'Rate Period', 'B': selected}}))
    return stream.getvalue()


class WorkbookSetup:
    def setUp(self):
        super().setUp()
        stored = {}
        self.enterContext(patch('adapters.case_uploads.put', side_effect=stored.__setitem__))
        self.enterContext(patch('adapters.case_uploads.read', side_effect=lambda upload: stored[upload.key]))

    def upload(self, actor, contents, *, status=201):
        self.client.force_login(actor)
        url = f'{BASE}/setup/{self.home.pk}/costing-workbook'
        upload = SimpleUploadedFile('Costing rates.xlsx', contents)
        response = self.client.post(url, {'revision': rev(self.home), 'file': upload})
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def check(self, actor, contents, *, name='Costing rates.xlsx', status=200):
        self.client.force_login(actor)
        response = self.client.post(f'{BASE}/setup/{self.home.pk}/costing-workbook/check',
                                    {'file': SimpleUploadedFile(name, contents)})
        self.assertEqual(response.status_code, status, response.content)
        return response.json()


class OfficialWorkbookTests(WorkbookSetup, CostingSetupTests):
    def footprint(self):
        return (CaseUpload.objects.count(), CostingRule.objects.count(), Evidence.objects.count(), Audit.objects.count(),
                self.read(self.ada)['in_use'], self.read(self.ada)['revision'])

    def test_the_check_lays_the_workbook_beside_the_rule_in_use_and_stores_and_activates_nothing(self):
        in_use = self.version()
        before = self.footprint()
        seen = self.check(self.ada, workbook(developer=2200000))
        self.assertEqual(self.footprint(), before)
        self.assertEqual((seen['filename'], seen['period'], seen['working_days']), ('Costing rates.xlsx', 'June 2026', 20))
        developer = next(row for row in seen['roles'] if row['key'] == 'developer')
        self.assertEqual((developer['now_rate'], developer['daily_rate'], developer['monthly_rate'], developer['changed']),
                         ('100000', '110000', '2200000', True))
        qa = next(row for row in seen['roles'] if row['key'] == 'qa_tester')
        self.assertEqual((qa['now_rate'], qa['daily_rate'], qa['changed']), (None, '50000', True))   # a name the rule has differently
        self.assertEqual({row['key'] for row in seen['roles'] if row['daily_rate'] is None},
                         {key for key, _, _ in DAILY} - {'developer'})                               # roles the workbook leaves out
        self.assertEqual([(row['key'], row['now'], row['workbook']) for row in seen['margins']],
                         [('standard', '0.2', '0.2'), ('baseline', '0.15', '0.15'), ('floor', '0.1', '0.1'),
                          ('contingency', '0.1', '0.1')])
        self.assertEqual(self.read(self.ada)['in_use']['id'], in_use)
        self.assertIsNone(self.read(self.ada)['workbook'])
        # an unreadable file is refused the way an upload refuses it, again with nothing stored
        self.check(self.ada, workbook(selected='July 2035'), status=422)
        self.check(self.ada, workbook(), name='rates.csv', status=422)
        self.assertEqual(self.footprint(), before)

    def test_the_check_is_for_the_people_who_may_upload(self):
        member = self.person('reader@acme.example', 'case.read', 'costing.read', 'costing.source.read', 'evidence.add')
        before = self.footprint()
        self.check(member, workbook(), status=403)
        self.client.logout()
        response = self.client.post(f'{BASE}/setup/{self.home.pk}/costing-workbook/check',
                                    {'file': SimpleUploadedFile('Costing rates.xlsx', workbook())})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.check(self.ada, workbook())['period'], 'June 2026')
        self.assertEqual(self.footprint(), before)

    def test_after_an_upload_the_page_knows_which_rates_that_upload_changed(self):
        self.upload(self.ada, workbook())
        self.assertIsNone(self.read(self.ada)['workbook']['changes'])           # nothing was in use before: no previous rates
        self.upload(self.ada, workbook(developer=2200000))
        changes = self.read(self.ada)['workbook']['changes']
        self.assertEqual(changes, {'rates': [{'key': 'developer', 'previous_rate': '100000'}], 'assumptions_same': True})
        self.assertEqual(self.check(self.ada, workbook(developer=2200000))['rates_changed'], 0)
        self.assertEqual(self.read(self.ada)['workbook']['working_days'], 20)

    def test_a_hand_edit_after_a_workbook_still_needs_finance_before_it_replaces_the_workbook(self):
        saved = self.upload(self.ada, workbook())
        read = self.read(self.ada)
        self.assertTrue(read['can']['edit'])
        edited = with_rate(read['card'], 'developer', '105000')
        self.save(edited, 99999, status=409)                                    # not the version the page shows
        draft = self.save(edited, saved['id'])['id']
        read = self.read(self.ada)
        self.assertEqual((read['rule']['id'], read['rule']['state']), (draft, 'draft'))
        self.assertEqual(read['in_use']['id'], saved['id'])                     # the workbook stays in use meanwhile
        self.assertIsNotNone(read['workbook'])
        self.assertEqual({row['status'] for row in read['confirmations']}, {'waiting'})
        self.use(self.ada, draft, status=403)                                   # Administration cannot approve it
        self.use(self.pat, draft, status=403)                                   # nor the PMO Lead
        self.assertEqual(self.read(self.ada)['in_use']['id'], saved['id'])
        self.use(self.fin, draft)                                               # Finance approves and uses it in one press
        self.assertEqual(self.read(self.ada)['in_use']['id'], draft)
        self.assertIsNone(self.read(self.ada)['workbook'])                      # a hand-made rule is in use now

    def test_a_workbook_uploaded_after_a_draft_shows_over_it_and_the_old_draft_cannot_replace_it(self):
        draft = self.save()['id']
        self.confirm(self.fin, draft, 'finance')
        saved = self.upload(self.ada, workbook())
        self.assertEqual(self.read(self.ada)['rule']['id'], saved['id'])
        self.use(self.ada, draft, status=422)
        self.assertEqual(self.read(self.ada)['in_use']['id'], saved['id'])

    def test_official_upload_prices_immediately_and_keeps_prior_project_costing(self):
        old_project = intake.create_case(self.ada, 'acme', 'ACME-OLD', 'Already costed pilot', 'project')
        unused_project = intake.create_case(self.ada, 'acme', 'ACME-NEW', 'New costing pilot', 'project')
        original = workbook()
        saved = self.upload(self.ada, original)
        read = self.read(self.ada)
        self.assertEqual(saved['projects_waiting'], 0, saved)
        self.assertEqual(read['in_use']['id'], saved['id'])
        self.assertEqual(read['confirmations'], [])
        self.assertEqual(read['workbook']['period'], 'June 2026')
        self.assertEqual(read['card']['roles'][0]['daily_rate'], '100000')
        self.assertEqual(read['sample']['contingency'], '125000.00')
        self.assertFalse(CostingReview.objects.filter(rule_id=saved['id']).exists())
        file = self.client.get(read['workbook']['download_url'])
        self.assertEqual((file.status_code, b''.join(file.streaming_content)), (200, original))
        self.assertEqual(self.upload(self.ada, original)['id'], saved['id'])

        priced = price(self, old_project, card=read['card'], days={'developer': 10, 'qa_tester': 5})
        self.assertEqual(priced.rule_id, saved['id'])
        self.assertEqual(priced.result['status'], 'known')

        newer = self.upload(self.ada, workbook(developer=2200000))
        self.assertNotEqual(saved['id'], newer['id'])
        self.assertEqual(self.read(self.ada)['card']['roles'][0]['daily_rate'], '110000')
        self.assertEqual(resolve(costing.COMPONENT, unused_project).status, 'ACTIVE')
        self.assertEqual(costing.configured(unused_project, self.ada)[1].pk, newer['id'])
        self.assertEqual(costing.current_run(priced)[0].pk, saved['id'])
        self.assertEqual(self.read(self.ada)['in_use']['id'], newer['id'])

    def test_bad_workbook_and_unauthorised_upload_leave_current_rates_alone(self):
        saved = self.upload(self.ada, workbook())
        self.upload(self.ada, workbook(selected='July 2035'), status=422)
        missing_role = self.upload(self.ada, workbook(developer_name=''), status=422)
        self.assertIn('Fill in cell A13', missing_role['message'])
        member = self.person('reader@acme.example', 'case.read', 'costing.read', 'costing.source.read', 'evidence.add')
        self.upload(member, workbook(developer=2500000), status=403)
        self.assertEqual(self.read(self.ada)['in_use']['id'], saved['id'])


class OfficialWorkbookThroughRolesTests(WorkbookSetup, CostingSetupThroughTeamRolesTests):
    def test_the_pmo_and_finance_leads_may_check_a_workbook_as_themselves_and_it_stores_nothing(self):
        before = (CaseUpload.objects.count(), CostingRule.objects.count(), Evidence.objects.count(), Audit.objects.count())
        for lead in (self.pat, self.fin):
            self.assertEqual(self.check(lead, workbook())['period'], 'June 2026')
        self.assertEqual((CaseUpload.objects.count(), CostingRule.objects.count(), Evidence.objects.count(), Audit.objects.count()), before)

    def test_pmo_and_finance_leads_can_replace_workbook_as_themselves(self):
        from types import SimpleNamespace
        from apps.agents.assistant import official_rate_source

        pmo = self.upload(self.pat, workbook())
        finance = self.upload(self.fin, workbook(developer=2400000))
        self.assertNotEqual(pmo['id'], finance['id'])
        read = self.read(self.pat)
        self.assertEqual(read['in_use']['id'], finance['id'])
        self.assertEqual(read['workbook']['uploaded_by'], 'Fin')
        self.assertFalse(CostingReview.objects.filter(rule_id__in=[pmo['id'], finance['id']]).exists())
        context = official_rate_source(SimpleNamespace(persona='tola', actor=self.pat, case=self.home, scope='project'))
        self.assertIn('Developer NGN 120000 per day', context[0]['fact'])
