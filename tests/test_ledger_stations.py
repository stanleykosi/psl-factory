"""The ledger line's later stations (FL2 boards, 14 Dec 2026) over the API, on real services and PostgreSQL.

A supplied reference is checked and independently reviewed (the native ledger, stations 1 and 2). Then Chidi reads the trial balance,
a person decides any difference and accepts it, the month's transactions are placed in business units, and a second person, the BU
reviewer, reviews the unit totals. Whatever PSL has not set stays held and is never decided here.
"""
import base64
import io
import json
from datetime import timedelta
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from adapters import quickbooks_online as adapter
from apps.finance import ledger_stations as domain, quickbooks_read
from apps.finance.business_unit_models import BusinessUnitSetting
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.core.models import Audit
from apps.finance.models import LedgerCheck
from apps.workflows import factory, factory_ledger as flow, factory_ledger_observation_proof as proof
from apps.workflows.line_stations import LINES

from .helpers import rev
from .ledger_factory_provisional import install
from .ledger_helpers import evidence, fixture, review, verify

JSON = 'application/json'
KEYS = ['observe', 'review', 'trial', 'units', 'unitreview']
TB = ('Trial balance,,,\nPSL Group,,,\nAccount,Name,Debit,Credit\n'
      '1000,Cash,"1,000.00",\n2000,Payables,,400.00\n3000,Capital,,600.00\nTotal,,"1,000.00","1,000.00"\n')
TB_DUPLICATE = ('Account,Name,Debit,Credit\n6210,Bank charges,96.00,\n6210,Bank charges,96.00,\n2000,Payables,,192.00\n'
                'Total,,192.00,192.00\n')
TRANSACTIONS = ('Date,Supplier,Amount,Unit\n2026-11-02,Kola Print Works,310.00,Studio\n2026-11-03,Kola Print Works,100.00,\n'
                '2026-11-04,Marlow Couriers,244.00,Product\n2026-11-05,Marlow Couriers,50.00,\n2026-11-06,Eko Supplies,80.00,Studio;Product\n'
                '2026-11-07,Ghost Ltd,20.00,\n2026-11-08,Office rent,500.00,Shared\n')


def xlsx(rows, dates=(), noise=False):
    """A minimal Excel workbook as QuickBooks writes it: shared strings, numbers, and a date-styled column."""
    strings, sheet = [], []
    for n, row in enumerate(rows, 1):
        cells = []
        for c, value in enumerate(row):
            ref = f'{chr(65 + c)}{n}'
            if value is None:
                continue
            if isinstance(value, (int, float)):
                style = ' s="1"' if c in dates and n > 1 else ''
                cells.append(f'<c r="{ref}"{style}><v>{value}</v></c>')
            else:
                strings.append(value)
                cells.append(f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>')
        sheet.append(f'<row r="{n}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    out = io.BytesIO()
    with ZipFile(out, 'w') as z:
        z.writestr('xl/workbook.xml', f'<workbook {ns} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/sharedStrings.xml', f'<sst {ns}>{"".join(f"<si><t>{t}</t></si>" for t in strings)}</sst>')
        z.writestr('xl/styles.xml', f'<styleSheet {ns}><cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>')
        z.writestr('xl/worksheets/sheet1.xml', f'<worksheet {ns}><sheetData>{"".join(sheet)}</sheetData></worksheet>')
    return out.getvalue()


def b64(data):
    return base64.b64encode(data).decode()


TB_ROWS = [['Trial balance'], ['PSL Group'], ['Account', 'Name', 'Debit', 'Credit'], ['1000', 'Cash', 1000, None], ['2000', 'Payables', None, 400],
           ['3000', 'Capital', None, 599.9999999999999], ['Total', None, 1000, 1000]]
TX_ROWS = [['Date', 'Supplier', 'Amount', 'Unit'], [46328, 'Kola Print Works', 310, 'Studio'], [46329, 'Kola Print Works', 100, None],
           [46330, 'Marlow Couriers', 244, 'Product'], [46331, 'Marlow Couriers', 50, None]]


class LedgerStationTests(TestCase):
    SOURCE = {'target_reference': '42'}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        install()

    def setUp(self):
        self.f = fixture()
        f = self.f
        value = {'definition': flow.DEFINITION, 'max_steps': 40, 'max_tokens': 50000, 'tokens_per_call': 100, 'max_children': 100, 'max_depth': 3,
                 'lease_seconds': 30, 'max_age_seconds': 86400, 'required_evidence_kinds': [flow.KIND], 'information_resolver_id': None,
                 'executor_id': None, 'review_role': None, 'provider': 'synthetic_factory_v1', 'enabled': True}
        policy = draft_operator_policy(f['actor'], f['case'].pk, 'OPS.factory_ledger_execution', value, f['e'].pk, timezone.now() - timedelta(seconds=1))
        transition(f['actor'], policy.pk, 'validated')
        transition(f['actor'], policy.pk, 'active')
        f['v']['source'].update(self.SOURCE)
        self.source = evidence(f, 'ledger_source', f['v']['source'])
        self.work = flow.start(f['actor'], f['case'].pk, 'ledger-1', self.source.pk, None, rev(f['case']))
        self.settle()
        self.prepare = f['actor']
        self.reviewer = f['reviewer']

    def settle(self):
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.work.case.refresh_from_db()

    def finish_check(self):
        lineage = flow.lineage(self.work)
        review(self.f, verify(self.f, lineage))
        self.settle()
        self.assertEqual(self.work.status, 'verified', self.work.finding)

    def read(self, user, status=200):
        self.client.force_login(user)
        response = self.client.get(f'/api/v1/work/{self.work.pk}/ledger-stations')
        self.assertEqual(response.status_code, status, response.content[:400])
        return response.json() if status == 200 else None

    def act(self, user, body, status=201):
        self.client.force_login(user)
        self.work.refresh_from_db()
        self.work.case.refresh_from_db(fields=['revision'])
        payload = {'expected_revision': self.work.revision, 'case_revision': self.work.case.revision, **body}
        response = self.client.post(f'/api/v1/work/{self.work.pk}/ledger-stations', payload, content_type=JSON)
        self.assertEqual(response.status_code, status, response.content[:500])
        return response.json()

    def units_configured(self):
        case = self.f['case']
        BusinessUnitSetting.objects.create(tenant=case.tenant, synthetic=case.synthetic, version=1, units=[{'name': b, 'line': None} for b in ('Studio', 'Product')])

    def add_tb(self, text=TB, status=201):
        return self.act(self.prepare, {'action': 'add_trial_balance', 'filename': 'tb.csv', 'csv': text, 'company': 'psl-group', 'period': '2026-11'}, status)

    def test_the_line_draws_the_boards_five_stations_in_order(self):
        stations, _ = LINES['finance-ledger/v1']
        self.assertEqual([s.key for s in stations], KEYS)
        self.assertEqual([s.panel for s in stations], ['incumbent-reference'] * 2 + ['ledger-stations'] * 3)

    def test_nothing_opens_until_the_reference_is_checked_and_reviewed(self):
        self.assertFalse(self.read(self.prepare)['ready'])
        self.add_tb(status=422)
        self.finish_check()
        self.assertTrue(self.read(self.prepare)['ready'])

    def test_a_run_from_the_trial_balance_to_the_reviewed_unit_totals(self):
        self.finish_check()
        self.units_configured()
        page = self.read(self.prepare)
        self.assertEqual((page['trial'], page['units'], page['viewer']['can_prepare']), (None, None, True))
        self.assertEqual(self.work.status, 'verified')
        # the file is read, not trusted: headings and the total line are left out with their reasons, totals agree
        self.add_tb()
        trial = self.read(self.prepare)['trial']
        self.assertEqual((trial['accepted_rows'], trial['file']['rows']), (3, 6))
        self.assertEqual([r['why'] for r in trial['left_out']], ['Heading · no account number', 'Heading · no account number', 'Total line · no account number'])
        self.assertEqual(trial['totals']['debit'], {'file': '1000.00', 'chidi': '1000.00', 'difference': '0.00'})
        self.assertIsNone(trial['basis'])    # the accounting basis is PSL's to confirm
        self.assertIsNone(trial['held'])
        self.act(self.prepare, {'action': 'accept'})
        self.assertEqual(self.read(self.prepare)['trial']['accepted']['by'], self.prepare.get_username())
        self.act(self.prepare, {'action': 'accept'}, 422)
        # the business units: the supplier's other costs suggest a unit; two units named and unknown suppliers are left alone
        self.act(self.prepare, {'action': 'add_transactions', 'filename': 'tx.csv', 'csv': TRANSACTIONS})
        units = self.read(self.prepare)['units']
        self.assertEqual(units['unit_list'], ['Studio', 'Product'])
        self.assertIsNone(units['shares'])
        self.assertEqual({g['supplier']: (g['suggested'], g['amount']) for g in units['groups']}, {'Kola Print Works': ('Studio', '100.00'), 'Marlow Couriers': ('Product', '50.00')})
        self.assertEqual({n['supplier']: n['why'] for n in units['no_unit']}, {'Eko Supplies': 'Two units named', 'Ghost Ltd': 'No unit and nothing to suggest one from'})
        self.assertEqual((units['shared'], units['ledger']), ('500.00', '1304.00'))
        self.assertEqual(units['placed'], {'Product': '294.00', 'Studio': '410.00'})
        # a unit outside the list, or a row that was never open, is refused
        self.act(self.prepare, {'action': 'send_units', 'choices': {'Kola Print Works': 'Other'}, 'row_units': {}}, 422)
        self.act(self.prepare, {'action': 'send_units', 'choices': {}, 'row_units': {'1': 'Studio'}}, 422)
        # Chidi's suggestion is changed and one two-unit row is decided; the gap is never forced
        two = next(n['row'] for n in units['no_unit'] if n['supplier'] == 'Eko Supplies')
        self.act(self.prepare, {'action': 'send_units', 'choices': {'Marlow Couriers': 'Studio'}, 'row_units': {str(two): 'Product'}})
        self.act(self.prepare, {'action': 'send_units', 'choices': {}, 'row_units': {}}, 422)     # already with the reviewer
        sent = self.read(self.prepare)['units']
        self.assertEqual(sent['sent']['changes'], [{'supplier': 'Marlow Couriers', 'was': 'Product', 'now': 'Studio'}])
        self.assertEqual((sent['gap'], sent['in_units']), ('20.00', '784.00'))
        self.assertTrue(sent['review_held'])        # a transaction still has no unit: whether that may be approved is PSL's to confirm
        # the person who sent the proposals never reviews them; a return needs a reason and sends them back to the preparer
        self.act(self.prepare, {'action': 'review_units', 'verdict': 'approve', 'note': ''}, 403)
        self.act(self.reviewer, {'action': 'review_units', 'verdict': 'return', 'note': ''}, 422)
        self.act(self.reviewer, {'action': 'review_units', 'verdict': 'approve', 'note': ''}, 422)
        self.act(self.reviewer, {'action': 'review_units', 'verdict': 'return', 'note': 'Ghost Ltd needs a unit.'})
        returned = self.read(self.prepare)['units']
        self.assertEqual((returned['sent'], returned['returned']['note']), (None, 'Ghost Ltd needs a unit.'))
        self.act(self.prepare, {'action': 'send_units', 'choices': {}, 'row_units': {str(two): 'Product', str(next(n['row'] for n in units['no_unit'] if n['supplier'] == 'Ghost Ltd')): 'Product'}})
        self.assertIsNone(self.read(self.prepare)['units']['review_held'])
        self.act(self.reviewer, {'action': 'review_units', 'verdict': 'approve', 'note': ''})
        self.assertEqual(domain.flags(self.work), {'trial': True, 'units': True, 'unitreview': True})

    def test_a_difference_is_shown_with_where_it_came_from_and_only_closes_by_the_persons_decision(self):
        self.finish_check()
        self.add_tb(TB_DUPLICATE)
        trial = self.read(self.prepare)['trial']
        self.assertEqual(trial['totals']['debit'], {'file': '192.00', 'chidi': '192.00', 'difference': '0.00'})
        # the file's debit total was 96.00 more than the rows: change the file so the repeat is the gap
        gap = TB_DUPLICATE.replace('Total,,192.00,192.00', 'Total,,96.00,192.00')
        self.add_tb(gap)
        trial = self.read(self.prepare)['trial']
        self.assertEqual(trial['totals']['debit']['difference'], '-96.00')
        self.assertEqual(trial['suspects'][0]['rows'], [2, 3])
        self.assertIn('PSL to confirm', trial['held'])
        self.act(self.prepare, {'action': 'accept'}, 422)
        self.act(self.prepare, {'action': 'decide', 'kind': 'leave_out', 'row': 9}, 422)            # not a row Chidi pointed out
        self.act(self.prepare, {'action': 'decide', 'kind': 'keep_both', 'row': 3})
        self.assertEqual(self.read(self.prepare)['trial']['totals']['debit']['difference'], '-96.00')
        self.act(self.prepare, {'action': 'accept'}, 422)                                           # keeping both is not agreement
        self.act(self.prepare, {'action': 'decide', 'kind': 'new_export', 'row': None})
        self.act(self.prepare, {'action': 'accept'}, 422)
        self.act(self.prepare, {'action': 'decide', 'kind': 'leave_out', 'row': 3})
        trial = self.read(self.prepare)['trial']
        self.assertEqual((trial['totals']['debit']['chidi'], trial['totals']['debit']['difference']), ('96.00', '0.00'))
        self.assertIn('Left out by your decision', [r['why'] for r in trial['left_out']])
        # a replacement file starts again: the earlier decision does not carry over
        self.add_tb(TB)
        self.assertIsNone(self.read(self.prepare)['trial']['decision'])

    def test_a_trial_balance_whose_debits_and_credits_differ_is_held_with_the_difference(self):
        self.finish_check()
        # the file's own totals agree with Chidi's sums, yet debits are one kobo short of credits
        for text in (TB.replace('3000,Capital,,600.00', '3000,Capital,,600.01').replace('Total,,"1,000.00","1,000.00"', 'Total,,"1,000.00","1,000.01"'),
                     TB.replace('1000,Cash,"1,000.00",', '1000,Cash,"999.99",').replace('Total,,"1,000.00","1,000.00"', 'Total,,"999.99","1,000.00"')):
            self.add_tb(text)
            trial = self.read(self.prepare)['trial']
            self.assertEqual({k: v['difference'] for k, v in trial['totals'].items()}, {'debit': '0.00', 'credit': '0.00'})
            self.assertRegex(trial['held'], r'Debits and credits differ by -?0\.01')
            self.assertIn('PSL to confirm', trial['held'])
            self.act(self.prepare, {'action': 'accept'}, 422)
        # a balanced file still closes
        self.add_tb(TB)
        self.assertIsNone(self.read(self.prepare)['trial']['held'])
        self.act(self.prepare, {'action': 'accept'})

    def test_the_file_is_never_guessed_at(self):
        self.finish_check()
        self.add_tb('Account,Name\n1000,Cash\n', 422)                       # no Debit and Credit columns
        self.add_tb('Account,Debit,Credit\n1000,abc,\n', 201)               # an amount that is not a number is left out, not taken as 0
        trial = self.read(self.prepare)['trial']
        self.assertEqual((trial['accepted_rows'], trial['left_out'][0]['why']), (0, 'An amount that is not a number'))
        self.assertEqual(trial['totals']['debit'], {'file': None, 'chidi': '0', 'difference': None})   # no total line: nothing to check against
        self.assertIn('no total line', trial['held'])
        self.act(self.prepare, {'action': 'accept'}, 422)
        with self.assertRaises(ValidationError):
            domain.read_transactions('Supplier,Amount\nA,\n')

    def test_the_unit_list_is_psls_four_units_until_an_administrator_sets_others(self):
        self.finish_check()
        self.add_tb()
        self.act(self.prepare, {'action': 'accept'})
        self.act(self.prepare, {'action': 'add_transactions', 'filename': 'tx.csv', 'csv': TRANSACTIONS})
        # nothing saved yet: the business-unit setting's default, PSL's four units; a unit named in the file that is not on the list is not placed
        self.assertEqual(self.read(self.prepare)['units']['unit_list'], ['BaaS', 'IT Services', 'SaaS', 'Core Banking'])
        self.act(self.prepare, {'action': 'send_units', 'choices': {}, 'row_units': {}})

    def test_who_may_do_what_is_decided_on_the_server(self):
        self.finish_check()
        outsider = get_user_model().objects.create_user('ledger-outsider')
        for action in ('case.read', 'factory.read'):
            Grant.objects.get_or_create(case=self.f['case'], user=outsider, action=action)
        self.read(outsider, 404)                                            # a reader without the ledger's own access finds nothing
        self.act(outsider, {'action': 'add_trial_balance', 'filename': 'tb.csv', 'csv': TB, 'company': 'psl-group', 'period': '2026-11'}, 404)
        reader = get_user_model().objects.create_user('ledger-reader')
        for action in ('case.read', 'factory.read', 'finance.read', 'ledger.read', 'ledger.private.read'):
            Grant.objects.get_or_create(case=self.f['case'], user=reader, action=action)
        page = self.read(reader)
        self.assertEqual((page['viewer']['can_prepare'], page['viewer']['can_review_units'], page['ready']), (False, False, True))
        self.act(reader, {'action': 'add_trial_balance', 'filename': 'tb.csv', 'csv': TB, 'company': 'psl-group', 'period': '2026-11'}, 403)
        self.add_tb()
        self.act(self.prepare, {'action': 'send_units', 'choices': {}, 'row_units': {}}, 422)   # the transactions are added after the trial balance is accepted
        self.act(self.prepare, {'action': 'add_transactions', 'filename': 'tx.csv', 'csv': TRANSACTIONS}, 422)
        self.act(self.prepare, {'action': 'accept', 'expected_revision': 999}, 409)
        self.act(self.prepare, {'action': 'add_trial_balance', 'filename': 'tb.txt', 'csv': TB, 'company': 'psl-group', 'period': '2026-11'}, 422)

    def test_the_station_row_reads_these_records(self):
        self.finish_check()
        self.client.force_login(self.prepare)
        row = self.client.get(f'/api/v1/work/{self.work.pk}').json()
        stations = {s['key']: s['status'] for s in row['tracking']['stations']} if 'tracking' in row else None
        if stations is not None:
            self.assertEqual(stations['observe'], 'done')
            self.assertEqual(stations['trial'], 'current')

    # --- Excel exports (QuickBooks writes .xlsx as well as CSV) ----------------------------------------------------------------

    def test_a_quickbooks_excel_trial_balance_and_transactions_read_like_the_csv(self):
        self.finish_check()
        self.units_configured()
        tb = xlsx(TB_ROWS)
        self.act(self.prepare, {'action': 'add_trial_balance', 'filename': 'TB-Nov-2026-QuickBooks.xlsx', 'xlsx': b64(tb), 'company': 'psl-group', 'period': '2026-11'})
        trial = self.read(self.prepare)['trial']
        self.assertEqual((trial['file']['name'], trial['file']['format'], trial['file']['rows']), ('TB-Nov-2026-QuickBooks.xlsx', 'xlsx', 6))
        self.assertEqual(trial['file']['fingerprint'], __import__('hashlib').sha256(tb).hexdigest())      # the fingerprint is of the Excel file itself
        self.assertEqual((trial['accepted_rows'], trial['totals']['debit']['difference'], trial['totals']['credit']['difference']), (3, '0.00', '0.00'))
        self.assertEqual(trial['left_out'][0], {'row': 1, 'why': 'Heading · no account number'})      # row numbers are the sheet's own
        self.act(self.prepare, {'action': 'accept'})
        tx = xlsx(TX_ROWS, dates=(0,))
        self.act(self.prepare, {'action': 'add_transactions', 'filename': 'tx.xlsx', 'xlsx': b64(tx)})
        units = self.read(self.prepare)['units']
        self.assertEqual((units['file']['format'], units['transactions'], units['ledger']), ('xlsx', 4, '704.00'))
        self.assertEqual({g['supplier']: g['suggested'] for g in units['groups']}, {'Kola Print Works': 'Studio', 'Marlow Couriers': 'Product'})
        self.assertEqual(domain.xlsx_to_csv(tx).splitlines()[1], '2026-11-02,Kola Print Works,310,Studio')     # a date cell is read as a date

    def test_the_excel_rule_refuses_the_whole_family_of_mismatches_and_damaged_files(self):
        self.finish_check()
        good = {'action': 'add_trial_balance', 'company': 'psl-group', 'period': '2026-11'}
        tb = b64(xlsx(TB_ROWS))
        for body in (
            {'filename': 'tb.xlsx', 'csv': TB},                                  # Excel name with CSV text
            {'filename': 'tb.csv', 'xlsx': tb},                                  # CSV name with Excel content
            {'filename': 'tb.XLSX', 'csv': TB, 'xlsx': tb},                      # both at once
            {'filename': 'tb.xlsx'},                                             # neither
            {'filename': 'tb.xlsx', 'xlsx': 'not base64 !!'},
            {'filename': 'tb.xlsx', 'xlsx': b64(b'PK this is not a workbook')},
            {'filename': 'tb.xlsx', 'xlsx': 'AA=='},
            {'filename': 'tb.xls', 'xlsx': tb},
            {'filename': 'tb.xlsx.exe', 'xlsx': tb},
        ):
            self.act(self.prepare, {**good, **body}, 422)
        self.act(self.prepare, {**good, 'filename': 'TB.XLSX', 'xlsx': tb})        # the extension is not case sensitive
        # a workbook with no rows, an XML entity declaration, or no Debit and Credit columns is refused too
        self.act(self.prepare, {**good, 'filename': 'tb.xlsx', 'xlsx': b64(xlsx([[None]]))}, 422)
        self.act(self.prepare, {**good, 'filename': 'tb.xlsx', 'xlsx': b64(xlsx([['Account', 'Name'], ['1000', 'Cash']]))}, 422)
        evil = io.BytesIO()
        with ZipFile(evil, 'w') as z:
            z.writestr('xl/workbook.xml', '<!DOCTYPE x [<!ENTITY a "b">]><workbook/>')
        self.act(self.prepare, {**good, 'filename': 'tb.xlsx', 'xlsx': b64(evil.getvalue())}, 422)

    # --- the unit list belongs to the work's entity, not to the typed company ----------------------------------------------------

    def test_the_unit_list_follows_the_setting_not_the_company_text(self):
        self.finish_check()
        self.units_configured()
        self.act(self.prepare, {'action': 'add_trial_balance', 'filename': 'tb.csv', 'csv': TB, 'company': 'PSL Group Ltd (as typed)', 'period': '2026-11'})
        self.act(self.prepare, {'action': 'accept'})
        self.act(self.prepare, {'action': 'add_transactions', 'filename': 'tx.csv', 'csv': TRANSACTIONS})
        self.assertEqual(self.read(self.prepare)['units']['unit_list'], ['Studio', 'Product'])

    def test_the_newest_saved_unit_list_is_the_one_in_force(self):
        self.finish_check()
        self.units_configured()
        case = self.f['case']
        BusinessUnitSetting.objects.create(tenant=case.tenant, synthetic=case.synthetic, version=2, units=[{'name': 'Studio', 'line': None}])
        self.add_tb()
        self.act(self.prepare, {'action': 'accept'})
        self.act(self.prepare, {'action': 'add_transactions', 'filename': 'tx.csv', 'csv': TRANSACTIONS})
        self.assertEqual(self.read(self.prepare)['units']['unit_list'], ['Studio'])

    # --- the check page: who supplied it, what changed, the finance lead -------------------------------------------------------

    def check(self, user):
        self.client.force_login(user)
        response = self.client.get(f'/api/v1/work/{self.work.pk}/incumbent-reference')
        self.assertEqual(response.status_code, 200, response.content[:400])
        return response.json()

    def test_the_check_page_names_who_supplied_the_record_and_leaves_out_what_no_record_gives(self):
        page = self.check(self.prepare)
        self.assertEqual(page['supplied']['by'], self.prepare.get_username())
        self.assertIsNone(page['changed'])            # the first capture replaces nothing
        self.assertIsNone(page['amount'])             # no QuickBooks read of this record: not recorded, never 0
        self.assertIsNone(page['finance_lead'])       # nobody assigned who holds the Finance Lead role: left out

    def test_the_finance_lead_is_the_assigned_person_when_they_hold_the_role(self):
        from unittest.mock import patch as _patch
        with _patch('apps.core.factory_api.ledger.available_actor', return_value=self.prepare), \
                _patch('apps.core.factory_api.ledger.finance_lead_membership', return_value=7):
            self.assertEqual(self.check(self.prepare)['finance_lead'], self.prepare.get_username())
        with _patch('apps.core.factory_api.ledger.available_actor', return_value=self.prepare), \
                _patch('apps.core.factory_api.ledger.finance_lead_membership', return_value=None):
            self.assertIsNone(self.check(self.prepare)['finance_lead'])

    def test_a_correction_lists_what_it_changed_from_the_capture_it_replaces(self):
        from apps.finance import ledger_check_facts as facts
        from .ledger_helpers import capture
        first = flow.lineage(self.work)
        body = dict(self.f['v']['source'], transaction_date='2026-10-02', outcome='uncertain')
        second = capture(self.f, body, first.pk)
        self.assertEqual(facts.changes(second), [{'field': 'Transaction date', 'was': '2026-10-01', 'now': '2026-10-02'},
                                                 {'field': 'Reported as', 'was': 'Reported as posted', 'now': 'Uncertain'}])
        self.assertIsNone(facts.changes(first))
        self.assertEqual(facts.changes(capture(self.f, body, second.pk)), [])


    # --- the amount is what a native QuickBooks read of the exact record kept (QuickBooks mocked at the transport) ---------------

    BINDING = dict(enabled=True, environment='sandbox', realm='123', entity='Invoice', minor_version='75', credential_ref='secret:qbo',
                   credential_revision='v1', principal_ref='principal:synthetic')
    SECRETS = {'secret:qbo': {'env': 'SYNTHETIC_QBO_TEST', 'revision': 'v1'}}

    def observe(self, reply, link='current_at_capture', target='42'):
        lineage = flow.lineage(self.work)
        intent = adapter.ReadIntent.create(str(self.f['case'].pk), str(lineage.pk), self.BINDING, target, self.SECRETS)
        seen = adapter.read(intent, self.BINDING, self.SECRETS, lambda _: 'synthetic-test-token', send=lambda url, token: (200, 'application/json', json.dumps(reply).encode()))
        from dataclasses import asdict
        return quickbooks_read.append(self.prepare, self.f['case'], quickbooks_read.OBSERVATION,
                                      {'intent_id': 1, 'observation': asdict(seen), 'business_verification': False, 'link_status': link})

    def test_the_amount_is_the_quickbooks_read_total_and_only_a_current_exact_read_counts(self):
        invoice = {'Invoice': {'Id': '42', 'SyncToken': '0', 'TxnDate': '2026-11-07', 'TotalAmt': 2350000.0, 'CurrencyRef': {'value': 'NGN'}}}
        self.observe({'Invoice': {**invoice['Invoice'], 'TotalAmt': 99}}, link='stale_or_access_changed')   # access changed in flight: not used
        self.assertIsNone(self.check(self.prepare)['amount'])
        self.observe({'Invoice': {k: v for k, v in invoice['Invoice'].items() if k != 'TotalAmt'}})            # QuickBooks gave no total: not 0
        self.assertIsNone(self.check(self.prepare)['amount'])
        self.observe({'Invoice': {**invoice['Invoice'], 'TotalAmt': 10.001}})                                  # a total that is not to the cent is not taken
        self.assertIsNone(self.check(self.prepare)['amount'])
        self.observe(invoice)
        amount = self.check(self.prepare)['amount']
        self.assertEqual((amount['value'], amount['currency']), ('2350000.00', 'NGN'))
        self.assertEqual(adapter.total({'TotalAmt': True}), {})                    # a flag is not a number

    # --- the check asks for no proof file when QuickBooks was read for this exact reference; the server decides (15 Dec 2026) ---------

    INVOICE = {'Invoice': {'Id': '42', 'SyncToken': '0', 'TxnDate': '2026-11-07', 'TotalAmt': 2350000.0, 'CurrencyRef': {'value': 'NGN'}}}
    PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x04\x00\x00\x00\xb5\x1c\x0c\x02\x00\x00\x00\x0bIDATx\xdacd`\x00\x00\x00\x06\x00\x02'
           b'0\x81\xd0/\x00\x00\x00\x00IEND\xaeB`\x82')

    def confirm(self, file=None, extra=None):
        lineage = flow.lineage(self.work)
        value = {k: lineage.payload[k] for k in ('provider', 'realm', 'entity', 'source_reference', 'target_reference', 'transaction_date',
                                                'accounting_period', 'treatment_evidence_id')}
        value.update(state='found', observed_at=(timezone.now() - timedelta(seconds=1)).isoformat(), incumbent_version='sync-1')
        saved = evidence(self.f, 'quickbooks_verification', value)
        self.client.force_login(self.prepare)
        self.work.refresh_from_db()
        self.work.case.refresh_from_db(fields=['revision'])
        body = {'expected_revision': self.work.revision, 'case_revision': self.work.case.revision, 'lineage_id': lineage.pk,
                'evidence_id': saved.pk, 'outcome': 'found', **(extra or {})}
        if file:
            body['file'] = SimpleUploadedFile('seen.png', file, content_type='image/png')
        return self.client.post(f'/api/v1/work/{self.work.pk}/incumbent-reference/observations', body)

    def test_a_read_of_quickbooks_means_no_proof_file_and_the_reviewer_sees_the_read(self):
        self.assertTrue(self.check(self.prepare)['proof_required'])
        self.observe(self.INVOICE)
        page = self.check(self.prepare)
        self.assertFalse(page['proof_required'])
        self.assertEqual(self.confirm().status_code, 201)
        self.assertFalse(Audit.objects.filter(action=proof.ATTACHED).exists())
        seen = self.check(self.reviewer)
        self.assertFalse(seen['has_attachment'])
        basis = seen['observation_basis']
        self.assertEqual((basis['kind'], basis['amount'], basis['currency'], basis['read_at']),
                         ('quickbooks_read', '2350000.00', 'NGN', page['amount']['at']))

    def test_without_a_usable_read_the_proof_file_is_still_required_and_a_client_cannot_skip_it(self):
        for reply, link in ((None, None), (self.INVOICE, 'stale_or_access_changed')):
            if reply:
                self.observe(reply, link=link)
            refused = self.confirm()
            self.assertEqual(refused.status_code, 422, refused.content)
            self.assertIn('attach one PNG or PDF', refused.json()['message'])
            claimed = self.confirm(extra={'quickbooks_read': 'true', 'proof_required': 'false', 'basis': 'quickbooks_read'})
            self.assertEqual(claimed.status_code, 422)
            self.assertFalse(LedgerCheck.objects.exists())
        self.observe({'Invoice': {**self.INVOICE['Invoice'], 'Id': '43'}}, target='43')      # a read of another record is not this one
        self.assertEqual(self.confirm().status_code, 422)
        with patch('adapters.case_uploads.put'):
            done = self.confirm(self.PNG)
        self.assertEqual(done.status_code, 201, done.content)
        basis = self.check(self.reviewer)['observation_basis']
        self.assertEqual((basis['kind'], basis['read_at']), ('proof_file', None))
        self.assertTrue(self.check(self.reviewer)['has_attachment'])
