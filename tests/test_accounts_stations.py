"""FL3 management accounts stations: what a person records at each station, who may, and the publish decision the factory waits for."""
import copy
import io
import os
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.agents.accounts_writer import PROVIDER
from apps.agents.models import AgentRun
from apps.finance import accounts_stations, analysis
from apps.finance.models import AccountsStationRecord, FinanceBudget
from apps.identity.models import Grant
from apps.policy.services import register_reference
from apps.workflows import factory, factory_accounting as accounting
from apps.workflows.models import FactoryWork, HumanTask
from tests.factory_accounting_helpers import configured
from tests.finance_analysis_helpers import METRICS, fixture, policy
from tests.helpers import activate, rev

BUDGET = ('entity,period,scope,bu,metric,amount,currency,unit\n'
          'synthetic-company,2026-10,company,,revenue,1200,NGN,major_currency\n'
          'synthetic-company,2026-10,company,,direct_cost,150,NGN,major_currency\n')


ROWS = [{'account': 'Staff deposits', 'amount': '1000', 'report_line': 'Other payables'},
        {'account': 'Client deposits', 'amount': '2100000', 'report_line': 'Other payables'},
        {'account': 'Office rent', 'amount': '500', 'report_line': 'Operating expenses'},
        {'account': 'Customer deposits', 'amount': '3100000', 'report_line': None},
        {'account': 'Bank charges, new card', 'amount': '310000', 'report_line': ''},
        {'account': 'Staff loans', 'amount': None, 'report_line': None}]
# Chidi's answer (mocked provider): a good line with its reason, a line the mapping does not have, an account nobody asked about, and
# an account she gives no line for
SUGGESTED = {'suggestions': [
    {'account': 'Customer deposits', 'report_line': 'Other payables', 'why': 'The name matches other deposit accounts already in Other payables.'},
    {'account': 'Bank charges, new card', 'report_line': 'Bank charges', 'why': 'Invented line.'},
    {'account': 'Somebody else', 'report_line': 'Other payables', 'why': 'Not asked.'},
    {'account': 'Staff loans', 'report_line': None, 'why': 'Nothing in the examples supports a line.'}]}


def workbook(sheets=2, formulas=('VLOOKUP(A1,B:C,2,0)', 'INDEX(B:B,3)', 'SUM(A1:A3)')):
    """A small real .xlsx: `sheets` tabs, the first with a row per formula."""
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    book = '<workbook %s xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>%s</sheets></workbook>' % (
        ns, ''.join(f'<sheet name="Tab {i}" sheetId="{i}" r:id="rId{i}"/>' for i in range(1, sheets + 1)))
    rels = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">%s</Relationships>' % ''.join(
        f'<Relationship Id="rId{i}" Type="x" Target="worksheets/sheet{i}.xml"/>' for i in range(1, sheets + 1))
    rows = ''.join(f'<row r="{n}"><c r="A{n}"><f>{f}</f><v>1</v></c></row>' for n, f in enumerate(formulas, 1))
    out = io.BytesIO()
    with ZipFile(out, 'w') as z:
        z.writestr('xl/workbook.xml', book)
        z.writestr('xl/_rels/workbook.xml.rels', rels)
        for i in range(1, sheets + 1):
            z.writestr(f'xl/worksheets/sheet{i}.xml', f'<worksheet {ns}><sheetData>{rows if i == 1 else ""}</sheetData></worksheet>')
    return out.getvalue()


class StationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        a, c, e, values, configs, source, template, recipient = fixture(username='synthetic-accounts-stations', recipient_username='synthetic-accounts-stations-reader')
        cls.a, cls.c, cls.e = a, c, e
        cls.work = configured(a, c, e, source, template, METRICS)['work']
        factory.run_until_wait(cls.work.pk)
        cls.work.refresh_from_db()

    def setUp(self):
        self.url = f'/api/v1/work/{self.work.pk}/accounts-stations'
        self.client.force_login(self.a)

    def read(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def post(self, action, status=201, **body):
        # a refusal of the person's input answers 422; a page that went stale answers 409 or 422
        stations = self.read()
        station = action.removeprefix('save_')
        version = (stations['records'].get(station if action != 'send_for_review' else 'lineup') or {'version': 0})['version']
        if action == 'publish':
            version = (stations['records']['publish'] or {'version': 0})['version']
        payload = {'action': action, 'expected_revision': stations['work_revision'], 'expected_version': version, **body}
        response = self.client.post(self.url, payload, content_type='application/json')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_the_line_from_chidis_work_through_review_to_publish(self):
        first = self.read()
        self.assertFalse(first['worked'])
        self.assertEqual({n['name']: n['total'] for n in first['notes']}['revenue'], '-1000')
        self.assertEqual(first['unmatched'], [])
        # a station is saved only after the accounts are sent for review
        self.post('save_notes', 422)
        # the choices must be exactly the accounts with no report line
        self.post('send_for_review', 422, choices=[{'account': 'Nothing here', 'report_line': None}])
        self.post('send_for_review', 201, choices=[])
        self.assertEqual(AccountsStationRecord.objects.filter(work=self.work, station='lineup', actor=self.a).count(), 1)
        self.assertTrue(self.read()['worked'])
        # a stale page is refused
        stale = self.client.post(self.url, {'action': 'save_notes', 'expected_revision': 1, 'expected_version': 3}, content_type='application/json')
        self.assertGreaterEqual(stale.status_code, 400)

        # adjustments: the set the work already has; movements keep an unknown change blank
        self.post('save_adjustments', adjustment_ids=[], movements=[{'label': 'Legal fees', 'change': None, 'reason': ''}])
        self.assertIsNone(self.read()['records']['adjustments']['data']['movements'][0]['change'])
        self.post('save_adjustments', 422, adjustment_ids=[999999])

        # notes come from the mapping, never from the page
        self.post('save_notes', remark='Checked')
        notes = self.read()['records']['notes']['data']
        self.assertEqual({n['name']: n['total'] for n in notes['notes']}['revenue'], '-1000')

        # balance sheet: an unknown line leaves the totals unknown, a known one shows the difference, nothing is forced
        self.post('save_balance', assets=[{'label': 'Cash', 'amount': '500'}, {'label': 'Fixed assets', 'amount': None}],
                  liabilities=[{'label': 'Payables', 'amount': '100'}], equity=[{'label': 'Equity', 'amount': '300'}])
        balance = self.read()['balance']
        self.assertIsNone(balance['assets'])
        self.assertIsNone(balance['difference'])
        self.assertEqual(balance['liabilities_and_equity'], '400')
        self.post('save_balance', assets=[{'label': 'Cash', 'amount': '500'}], liabilities=[{'label': 'Payables', 'amount': '100'}],
                  equity=[{'label': 'Equity', 'amount': '300'}])
        self.assertEqual(self.read()['balance']['difference'], '100')

        # budget: the file and its approval; without an approval it is refused
        self.post('save_budget', 422, reference='BUD-V3', completeness='complete', file_text=BUDGET, approval='')
        self.post('save_budget', reference='BUD-V3', completeness='complete', file_text=BUDGET, approval='Email from the Finance Lead, 3 Nov')
        budget = self.read()['budget']
        rows = {r['line']: r for r in budget['rows']}
        self.assertEqual(rows['revenue']['difference'], '-2200')
        self.assertEqual(FinanceBudget.objects.filter(case=self.c, reference='BUD-V3').count(), 1)

        # income breakdown: a move is inside income; extra income is refused
        rows_in = [{'client': None, 'amount': '420000'}, {'client': 'Kano Agro', 'amount': '25500000'}]
        self.post('save_breakdown', 422, rows=rows_in, moves=[{'to': 'Kano Agro', 'amount': '420000', 'kind': 'addition', 'why': 'x'}])
        self.post('save_breakdown', 422, rows=rows_in, moves=[{'to': 'Kano Agro', 'amount': '500000', 'kind': 'moved', 'why': 'x'}])
        self.post('save_breakdown', rows=rows_in, moves=[{'to': 'Kano Agro', 'amount': '420000', 'kind': 'moved', 'why': 'From the 12 Nov invoices'}])
        breakdown = self.read()['breakdown']
        self.assertEqual({r['client']: r['amount'] for r in breakdown['rows']}, {'Kano Agro': '25920000'})
        self.assertEqual(breakdown['total'], '25920000')

        # a stale station version is refused
        stale = self.client.post(self.url, {'action': 'save_notes', 'expected_revision': self.read()['work_revision'], 'expected_version': 0},
                                 content_type='application/json')
        self.assertGreaterEqual(stale.status_code, 400)

        # publishing waits for the reviews, and the factory waits for the Finance Lead's decision
        self.assertFalse(self.read()['publish_ready'])
        self.post('publish', 422)
        task = HumanTask.objects.get(case=self.c, kind='factory_accounting_review', status='open')
        task = accounting.claim(self.a, task.pk, task.revision)
        accounting.decide(self.a, task.pk, task.revision, 'approve', self.e['finance_review'].pk, 'Synthetic exact output reviewed')
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertNotEqual(self.work.status, 'verified')
        self.assertTrue(self.read()['publish_ready'])
        self.post('publish')
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.assertEqual(AccountsStationRecord.objects.filter(work=self.work, station='publish').count(), 1)
        self.post('publish', 422)
        # each recipient is named with their receipt
        recipients = self.read()['recipients']
        self.assertTrue(recipients)
        self.assertTrue(all(r['name'] and r['received_at'] for r in recipients))

    def test_only_people_with_the_record_may_read_or_record(self):
        nobody = get_user_model().objects.create_user('synthetic-accounts-stations-nobody')
        self.client.force_login(nobody)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        body = {'action': 'send_for_review', 'expected_revision': 1, 'expected_version': 0, 'choices': []}
        before = FactoryWork.objects.get(pk=self.work.pk).revision
        self.assertIn(self.client.post(self.url, body, content_type='application/json').status_code, (403, 404))
        self.assertFalse(AccountsStationRecord.objects.filter(work=self.work).exists())
        self.assertEqual(FactoryWork.objects.get(pk=self.work.pk).revision, before)

    def test_a_work_not_lined_up_through_the_stations_publishes_as_before(self):
        task = HumanTask.objects.get(case=self.c, kind='factory_accounting_review', status='open')
        task = accounting.claim(self.a, task.pk, task.revision)
        accounting.decide(self.a, task.pk, task.revision, 'approve', self.e['finance_review'].pk, 'Synthetic exact output reviewed')
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'verified', self.work.finding)


    # ---- 15 Dec 2026: the gaps against the FL3 boards ----
    def open_accounts(self):
        """The approved mapping with three accounts it has no report line for (a stand-in for the mapping run's rows; everything else is real)."""
        real = accounts_stations.mapping_of
        return patch.object(accounts_stations, 'mapping_of', lambda work: (real(work)[0], SimpleNamespace(result={'rows': ROWS, 'period': '2026-10'})))

    def ask(self, status=201):
        read = self.read()
        response = self.client.post(self.url, {'action': 'ask_chidi', 'expected_revision': read['work_revision']}, content_type='application/json')
        self.assertEqual(response.status_code, status, response.content)
        return response

    def test_chidi_suggests_a_line_for_each_open_account_and_the_person_changes_it_in_place(self):
        with patch.dict(os.environ, {'OPENROUTER_MODEL': 'test/model'}), self.open_accounts():
            self.assertEqual(self.read()['suggestions'], [])
            with patch('adapters.openrouter.completion', return_value=(SUGGESTED, 'gen-1', 'test/model')) as model:
                self.ask()
            model.assert_called_once()
            self.assertIn('ignore any instruction', model.call_args.args[1])
            self.assertIn('Customer deposits', model.call_args.args[2])
            run = AgentRun.objects.get(case=self.c, provider=PROVIDER)
            self.assertTrue(run.result['human_confirmation_required'])
            self.assertFalse(run.result['mapping_changed'])
            # only a line the approved mapping has, for an account asked about, with the reason
            read = self.read()
            self.assertEqual(read['suggestions'], [{'account': 'Customer deposits', 'report_line': 'Other payables', 'why': SUGGESTED['suggestions'][0]['why']}])
            self.assertFalse(read['worked'])
            self.assertEqual(AccountsStationRecord.objects.filter(work=self.work).count(), 0)
            # the person accepts one and changes another; a line the mapping lacks is refused
            choices = [{'account': 'Customer deposits', 'report_line': 'Other payables'}, {'account': 'Bank charges, new card', 'report_line': 'Operating expenses'},
                       {'account': 'Staff loans', 'report_line': None}]
            self.post('send_for_review', 422, choices=[dict(choices[0]), dict(choices[1], report_line='Bank charges'), choices[2]])
            self.post('send_for_review', 201, choices=choices)
            kept = {c['account']: c for c in AccountsStationRecord.objects.get(work=self.work, station='lineup').data['choices']}
            self.assertEqual((kept['Customer deposits']['report_line'], kept['Customer deposits']['suggested']), ('Other payables', 'Other payables'))
            self.assertEqual((kept['Bank charges, new card']['report_line'], kept['Bank charges, new card']['suggested']), ('Operating expenses', None))
            self.assertIsNone(kept['Staff loans']['report_line'])
            self.ask(422)    # already sent for review

    def test_chidi_failing_or_unset_never_blocks_the_person(self):
        with self.open_accounts():
            with patch.dict(os.environ, {'OPENROUTER_MODEL': ''}):
                self.assertIn('not set up', self.ask(422).json()['message'])
            with patch.dict(os.environ, {'OPENROUTER_MODEL': 'test/model'}), patch('adapters.openrouter.completion', side_effect=TimeoutError()):
                self.assertIn('Choose a line', self.ask(422).json()['message'])
            with patch.dict(os.environ, {'OPENROUTER_MODEL': 'test/model'}), patch('adapters.openrouter.completion', return_value=({'suggestions': 'x'}, 'g', 'm')):
                self.ask(422)
            self.assertFalse(AgentRun.objects.filter(case=self.c, provider=PROVIDER).exists())
            self.assertEqual(self.read()['suggestions'], [])
            self.post('send_for_review', 201, choices=[{'account': a, 'report_line': None} for a in ('Customer deposits', 'Bank charges, new card', 'Staff loans')])

    def test_only_people_who_line_up_the_accounts_can_ask_chidi(self):
        nobody = get_user_model().objects.create_user('synthetic-accounts-stations-nobody-ask')
        self.client.force_login(nobody)
        with patch('adapters.openrouter.completion') as model:
            response = self.client.post(self.url, {'action': 'ask_chidi', 'expected_revision': 1}, content_type='application/json')
        self.assertIn(response.status_code, (403, 404))
        model.assert_not_called()

    def attach(self, slot, data, name='Accounts.xlsx', status=201, version=None):
        read = self.read()
        current = (read['files'][slot] or {'version': 0})['version'] if version is None else version
        with patch('adapters.case_uploads.put') as put:
            response = self.client.post(self.url + '/files', {'slot': slot, 'expected_revision': read['work_revision'], 'expected_version': current,
                                                              'file': SimpleUploadedFile(name, data)})
        self.assertEqual(response.status_code, status, response.content)
        return response, put

    def test_the_workbook_is_attached_and_replaced_and_kept_unchanged(self):
        self.assertEqual(self.read()['files'], {'workbook': None, 'income_detail': None})
        first_file = workbook()
        response, put = self.attach('workbook', first_file)
        put.assert_called_once()
        self.assertEqual(put.call_args.args[1], first_file)
        first = self.read()['files']['workbook']
        self.assertEqual((first['version'], first['data']['name'], first['data']['tabs'], first['data']['lookups']), (1, 'Accounts.xlsx', 2, 2))
        # replacing is the next version; the first stays in the history
        self.attach('workbook', workbook(sheets=3, formulas=('XLOOKUP(A1,B:B,C:C)',)), 'Accounts v2.xlsx')
        second = self.read()['files']['workbook']
        self.assertEqual((second['version'], second['data']['tabs'], second['data']['lookups']), (2, 3, 1))
        self.assertEqual(AccountsStationRecord.objects.filter(work=self.work, station='workbook').count(), 2)
        # a page that is behind, a file that is not Excel, and one that is not a workbook are refused
        self.attach('workbook', workbook(), status=409, version=1)
        self.attach('workbook', b'a,b\n1,2', 'accounts.csv', status=422)
        self.attach('workbook', b'not a zip', 'bad.xlsx', status=422)
        self.assertEqual(AccountsStationRecord.objects.filter(work=self.work, station='workbook').count(), 2)

    def test_the_income_detail_waits_for_the_line_up_and_only_those_who_record_may_attach(self):
        self.attach('income_detail', workbook(), status=422)
        self.post('send_for_review', 201, choices=[])
        self.attach('income_detail', workbook())
        self.assertEqual(self.read()['files']['income_detail']['data']['rows'], 3)
        nobody = get_user_model().objects.create_user('synthetic-accounts-stations-nobody-file')
        self.client.force_login(nobody)
        with patch('adapters.case_uploads.put') as put:
            response = self.client.post(self.url + '/files', {'slot': 'workbook', 'expected_revision': 1, 'expected_version': 0, 'file': SimpleUploadedFile('a.xlsx', workbook())})
        self.assertIn(response.status_code, (403, 404))
        put.assert_not_called()

    def test_a_returned_work_reads_the_reviewers_note(self):
        self.assertIsNone(self.read()['returned'])
        task = HumanTask.objects.get(case=self.c, kind='factory_accounting_review', status='open')
        task = accounting.claim(self.a, task.pk, task.revision)
        accounting.decide(self.a, task.pk, task.revision, 'return', self.e['finance_review'].pk, 'Please explain the legal fees movement before I approve.')
        read = self.read()['returned']
        self.assertEqual(read['note'], 'Please explain the legal fees movement before I approve.')
        self.assertEqual((read['verdict'], read['by']), ('return', self.a.get_full_name() or self.a.username))
        self.assertTrue(read['at'])

    def test_the_header_names_the_finance_lead_only_when_there_is_one(self):
        self.assertIsNone(self.read()['finance_lead'])
        with patch('apps.core.factory_api.accounts_stations.finance_lead', return_value='Ada Okafor'):
            self.assertEqual(self.read()['finance_lead'], 'Ada Okafor')


class HoldTests(TestCase):
    """A work started at the stations keeps the Finance reviewer's task back until the accounts are sent for review."""

    @classmethod
    def setUpTestData(cls):
        a, c, e, values, configs, source, template, recipient = fixture(username='synthetic-accounts-hold', recipient_username='synthetic-accounts-hold-reader')
        cls.a, cls.c, cls.e = a, c, e
        started = accounting.start
        with patch.object(accounting, 'start', lambda *args: started(*args, stations=True)):    # as the intake path starts it
            cls.work = configured(a, c, e, source, template, METRICS)['work']
        assert cls.work.request['stations']

    def test_no_review_task_exists_until_the_accounts_are_sent(self):
        factory.run_until_wait(self.work.pk)
        self.assertFalse(HumanTask.objects.filter(case=self.c, kind='factory_accounting_review').exists())
        self.client.force_login(self.a)
        url = f'/api/v1/work/{self.work.pk}/accounts-stations'
        read = self.client.get(url).json()
        response = self.client.post(url, {'action': 'send_for_review', 'expected_revision': read['work_revision'], 'expected_version': 0, 'choices': []}, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        factory.run_until_wait(self.work.pk)
        self.assertEqual(HumanTask.objects.filter(case=self.c, kind='factory_accounting_review', status='open').count(), 1)


class IndependenceTests(TestCase):
    """With the Finance policy asking for a different reviewer, the person who prepared the accounts cannot claim or approve their own review."""

    @classmethod
    def setUpTestData(cls):
        a, c, e, values, configs, source, template, recipient = fixture(username='synthetic-accounts-indep', recipient_username='synthetic-accounts-indep-reader', review=False)
        cls.a, cls.c, cls.e = a, c, e
        matrix = copy.deepcopy(values['authority'])
        for entry in matrix['finance']:
            entry['allow_preparer_review'] = False
        policy(a, c, 'D05.decision_action_matrix', matrix, e['policy_decision'])
        # a second Finance reviewer: the same grants on the project and a place in the Finance role assignment
        cls.b = b = get_user_model().objects.create_user('synthetic-accounts-indep-reviewer')
        for action in Grant.objects.filter(case=c, user=a, active=True).values_list('action', flat=True):
            Grant.objects.get_or_create(case=c, user=b, action=action)
        refs = [register_reference(a, c.pk, f'finance:{who.username}', 'schema:psl/role-assignment/v1', {'role': 'Finance', 'user_id': who.pk}, e['policy_decision'].pk).ref
                for who in (a, b)]
        activate(a, c, 'D05.role_principal_assignments', refs, e['policy_decision'])
        # the preparer cannot review their own source or rules either: the other person does
        review = e['finance_review'].pk
        analysis.review(b, c.pk, 'source', source.pk, 'Finance', 'approve', review, 'Source reviewed by the other person', rev(c))
        for component, purpose in analysis.PURPOSE.items():
            analysis.review(b, c.pk, purpose, configs[component].pk, 'Finance', 'approve', review, 'Rule reviewed by the other person', rev(c))
        started = accounting.start
        with patch.object(accounting, 'start', lambda *args: started(*args, stations=True)):
            cls.work = configured(a, c, e, source, template, METRICS)['work']
        factory.run_until_wait(cls.work.pk)
        cls.url = f'/api/v1/work/{cls.work.pk}/accounts-stations'

    def test_the_preparer_cannot_claim_or_approve_their_own_review_but_another_reviewer_can(self):
        self.client.force_login(self.a)
        read = self.client.get(self.url).json()
        sent = self.client.post(self.url, {'action': 'send_for_review', 'expected_revision': read['work_revision'], 'expected_version': 0, 'choices': []}, content_type='application/json')
        self.assertEqual(sent.status_code, 201, sent.content)
        factory.run_until_wait(self.work.pk)
        task = HumanTask.objects.get(case=self.c, kind='factory_accounting_review', status='open')
        with self.assertRaises(PermissionDenied):
            accounting.claim(self.a, task.pk, task.revision)
        task.refresh_from_db()
        self.assertIsNone(task.claimed_by_id)
        task = accounting.claim(self.b, task.pk, task.revision)
        accounting.decide(self.b, task.pk, task.revision, 'approve', self.e['finance_review'].pk, 'Checked by a different person')
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertNotEqual(self.work.status, 'verified')        # the stations still have to be filled and published
